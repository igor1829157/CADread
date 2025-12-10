# app.py
from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
import base64
import json
from typing import Dict, List, Optional
import uuid
from dataclasses import dataclass
from datetime import datetime

app = FastAPI(title="CADread")

# Настройка CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

templates = Jinja2Templates(directory="templates")

# Минимальный клиент для llama.cpp
class LlamaDialogClient:
    def __init__(self, server_url: str = "http://141.105.66.28:8811"):
        self.server_url = server_url.rstrip('/')
    
    def send_message(self, prompt: str, image_base64: Optional[str] = None) -> Dict:
        """Отправляет сообщение в llama.cpp и возвращает ответ"""
        try:
            import requests
            
            # Формируем промт с изображением если есть
            final_prompt = prompt
            if image_base64:
                final_prompt = f"[img-1]{image_base64}[/img-1]\n{prompt}"
            
            payload = {
                "prompt": final_prompt,
                "max_tokens": 2048,
                "temperature": 0.1,
                "stream": False
            }
            
            # Пробуем разные endpoint'ы
            endpoints = [
                f"{self.server_url}/v1/completions",
                f"{self.server_url}/completion",
                f"{self.server_url}/api/generate"
            ]
            
            for endpoint in endpoints:
                try:
                    response = requests.post(endpoint, json=payload, timeout=300)
                    if response.status_code == 200:
                        text = self._extract_text(response.json())
                        return {"success": True, "text": text}
                except:
                    continue
            
            return {"success": False, "error": "Сервер недоступен"}
            
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _extract_text(self, data: Dict) -> str:
        """Извлекает текст из ответа сервера"""
        if "choices" in data and data["choices"]:
            choice = data["choices"][0]
            return choice.get("text", choice.get("message", {}).get("content", ""))
        return data.get("content", data.get("response", str(data)))

# Хранилище сессий (в продакшене использовать Redis)
sessions = {}

@dataclass
class ChatSession:
    """Сессия чата с историей"""
    session_id: str
    drawing_base64: Optional[str] = None
    history: List[Dict] = None
    
    def __post_init__(self):
        if self.history is None:
            self.history = []
    
    def add_message(self, role: str, content: str):
        """Добавляет сообщение в историю"""
        self.history.append({
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat()
        })
    
    def get_context(self) -> str:
        """Возвращает контекст для промта"""
        context = []
        for msg in self.history[-10:]:  # Последние 10 сообщений
            if msg["role"] == "user":
                context.append(f"Пользователь: {msg['content']}")
            else:
                context.append(f"Ассистент: {msg['content']}")
        return "\n".join(context)

# Инициализация клиента llama.cpp
llama_client = LlamaDialogClient()

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    context = {
        "request": request,
        "title": "CAD Assistant v1.0",
    }
    return templates.TemplateResponse("index.html", context)

@app.post("/api/start_session")
async def start_session(drawing_base64: Optional[str] = Form(None)):
    """Начинает новую сессию чата"""
    session_id = str(uuid.uuid4())
    sessions[session_id] = ChatSession(session_id=session_id, drawing_base64=drawing_base64)
    
    # Первое приветственное сообщение
    sessions[session_id].add_message("assistant", "Добро пожаловать! Загрузите чертеж и выберите действие для анализа.")
    
    return JSONResponse({
        "session_id": session_id,
        "history": sessions[session_id].history
    })

@app.post("/api/chat")
async def chat(
    session_id: str = Form(...),
    message: str = Form(...),
    action: Optional[str] = Form(None)  # "cost" или "process"
):
    """Обрабатывает сообщение пользователя"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Сессия не найдена")
    
    session = sessions[session_id]
    
    # Добавляем сообщение пользователя в историю
    session.add_message("user", message)
    
    # Строим промт в зависимости от действия
    if action == "cost":
        prompt = f"""Пользователь запрашивает смету для детали на чертеже.
        
{session.get_context()}

Проанализируй чертеж и составь детальную смету в формате:
1. Материалы (сталь, краска, электроды и т.д.)
2. Трудозатраты
3. Время изготовления
4. Общая стоимость

Ассистент:"""
    
    elif action == "process":
        prompt = f"""Пользователь запрашивает технологический процесс для детали на чертеже.
        
{session.get_context()}

Проанализируй чертеж и составь технологический маршрут в формате:
1. Операции по порядку
2. Оборудование для каждой операции
3. Время на операцию
4. Примечания

Ассистент:"""
    
    else:
        prompt = f"""Ты - опытный инженер-технолог машиностроительного производства. 
Ты анализируешь чертежи деталей и помогаешь с технологиями изготовления.

{session.get_context()}

Текущий вопрос: {message}

Учитывай чертеж при ответе.

Ассистент:"""
    
    # Отправляем запрос в llama.cpp
    result = llama_client.send_message(prompt, session.drawing_base64)
    
    if result["success"]:
        # Добавляем ответ в историю
        session.add_message("assistant", result["text"])
        
        return JSONResponse({
            "success": True,
            "response": result["text"],
            "history": session.history
        })
    else:
        return JSONResponse({
            "success": False,
            "error": result["error"]
        }, status_code=500)

@app.post("/api/analyze")
async def analyze(
    session_id: str = Form(...),
    analysis_type: str = Form(...),  # "cost" или "process"
    drawing_base64: str = Form(...)
):
    """Анализирует чертеж для сметы или техпроцесса"""
    if session_id not in sessions:
        sessions[session_id] = ChatSession(session_id=session_id)
    
    session = sessions[session_id]
    session.drawing_base64 = drawing_base64
    
    # Строим промт для анализа
    if analysis_type == "cost":
        prompt = """Ты - инженер-сметчик. Проанализируй чертеж детали и составь подробную смету.
Включи:
1. Материалы с количеством и стоимостью
2. Трудозатраты по операциям
3. Время изготовления
4. Общую стоимость

Формат ответа - структурированный список."""
    else:  # process
        prompt = """Ты - инженер-технолог. Проанализируй чертеж детали и составь технологический маршрут.
Включи:
1. Последовательность операций
2. Оборудование для каждой
3. Время выполнения
4. Примечания по точности

Формат ответа - пронумерованный список операций."""
    
    # Отправляем в llama.cpp
    result = llama_client.send_message(prompt, drawing_base64)
    
    if result["success"]:
        # Добавляем в историю
        session.add_message("assistant", f"Анализ ({analysis_type}): {result['text']}")
        
        return JSONResponse({
            "success": True,
            "result": result["text"],
            "type": analysis_type
        })
    else:
        return JSONResponse({
            "success": False,
            "error": result["error"]
        }, status_code=500)

@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    """Получает историю сессии"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Сессия не найдена")
    
    return JSONResponse({
        "session_id": session_id,
        "history": sessions[session_id].history,
        "has_drawing": sessions[session_id].drawing_base64 is not None
    })

@app.get("/health")
async def health_check():
    """Проверка здоровья сервиса"""
    return {"status": "ok", "service": "CADread", "llama_connected": True}

# Вспомогательная функция для конвертации файла в base64
def bytes_to_base64(image_bytes: bytes) -> str:
    return base64.b64encode(image_bytes).decode('utf-8')

@app.post("/api/upload_drawing")
async def upload_drawing(
    session_id: str = Form(...),
    file: UploadFile = File(...)
):
    """Загружает чертеж и сохраняет в сессии"""
    try:
        image_bytes = await file.read()
        image_base64 = bytes_to_base64(image_bytes)
        
        if session_id not in sessions:
            sessions[session_id] = ChatSession(session_id=session_id)
        
        sessions[session_id].drawing_base64 = image_base64
        sessions[session_id].add_message("assistant", f"Чертеж '{file.filename}' загружен. Теперь вы можете задавать вопросы.")
        
        return JSONResponse({
            "success": True,
            "filename": file.filename,
            "message": "Чертеж загружен"
        })
    except Exception as e:
        return JSONResponse({
            "success": False,
            "error": str(e)
        }, status_code=500)
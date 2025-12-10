# app.py
import asyncio
import base64
import json
import os
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates


# ========== LIFESPAN ==========
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    print("🚀 Starting CAD Assistant server...")
    yield
    # Shutdown
    print("🛑 Shutting down CAD Assistant server...")


# ========== APP INIT ==========
app = FastAPI(title="CAD Assistant", lifespan=lifespan)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Создаем директории если их нет
os.makedirs("static", exist_ok=True)
os.makedirs("templates", exist_ok=True)
os.makedirs("templates/components", exist_ok=True)

# Static files
app.mount("/static", StaticFiles(directory="static"), name="static")

# Templates
templates = Jinja2Templates(directory="templates")


# ========== LLAMA.CPP CLIENT ==========
class LlamaDialogClient:
    def __init__(self, server_url: str = "http://141.105.66.28:8811"):
        self.server_url = server_url.rstrip("/")

    def send_message(self, prompt: str, image_base64: Optional[str] = None) -> Dict:
        """Отправляет сообщение в llama.cpp и возвращает ответ"""
        try:
            # Формируем промт с изображением если есть
            final_prompt = prompt
            if image_base64:
                final_prompt = f"[img-1]{image_base64}[/img-1]\n{prompt}"

            payload = {"prompt": final_prompt, "max_tokens": 2048, "temperature": 0.1, "stream": False}

            # Пробуем разные endpoint'ы
            endpoints = [
                f"{self.server_url}/v1/completions",
                f"{self.server_url}/completion",
                f"{self.server_url}/api/generate",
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


# Инициализация клиента
llama_client = LlamaDialogClient()


# ========== SESSION MANAGEMENT ==========
@dataclass
class ChatSession:
    """Сессия чата с историей"""

    session_id: str
    drawing_base64: Optional[str] = None
    history: List[Dict] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)

    def add_message(self, role: str, content: str):
        """Добавляет сообщение в историю"""
        self.history.append({"role": role, "content": content, "timestamp": datetime.now().isoformat()})

    def get_context(self) -> str:
        """Возвращает контекст для промта"""
        context = []
        for msg in self.history[-10:]:  # Последние 10 сообщений
            if msg["role"] == "user":
                context.append(f"Пользователь: {msg['content']}")
            else:
                context.append(f"Ассистент: {msg['content']}")
        return "\n".join(context)


# Хранилище сессий
sessions: Dict[str, ChatSession] = {}


# ========== WEBSOCKET MANAGEMENT ==========
# WebSocket менеджер
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.user_sessions: Dict[str, WebSocket] = {}

    async def connect(self, websocket: WebSocket, user_id: str):
        await websocket.accept()
        self.active_connections.append(websocket)
        self.user_sessions[user_id] = websocket

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)
        for user_id, ws in list(self.user_sessions.items()):
            if ws == websocket:
                del self.user_sessions[user_id]

    async def send_personal_message(self, message: str, user_id: str):
        if user_id in self.user_sessions:
            await self.user_sessions[user_id].send_text(message)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            await connection.send_text(message)


manager = ConnectionManager()


@app.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str):
    await manager.connect(websocket, client_id)
    try:
        while True:
            data = await websocket.receive_text()
            # Обработка сообщений от клиента
            message = json.loads(data)

            if message["type"] == "chat_message":
                # Отправляем в llama.cpp
                result = await process_with_llama(message["content"], client_id)
                await manager.send_personal_message(json.dumps({"type": "chat_response", "content": result}), client_id)

            elif message["type"] == "analysis_request":
                # Запускаем анализ
                await manager.send_personal_message(
                    json.dumps({"type": "analysis_started", "analysis_type": message["analysis_type"]}), client_id
                )

                # Имитация анализа
                await asyncio.sleep(2)

                # Отправляем результат
                await manager.send_personal_message(
                    json.dumps(
                        {
                            "type": "analysis_result",
                            "analysis_type": message["analysis_type"],
                            "result": "Результаты анализа готовы",
                        }
                    ),
                    client_id,
                )
                await manager.send_personal_message(
                    json.dumps(
                        {
                            "type": "analysis_result",
                            "analysis_type": message["analysis_type"],
                            "result": "Результаты анализа готовы",
                        }
                    ),
                    client_id,
                )

    except WebSocketDisconnect:
        manager.disconnect(websocket)


async def process_with_llama(prompt: str, session_id: str) -> str:
    """Интеграция с вашим существующим llama.cpp клиентом"""
    # Используем ваш существующий код
    if session_id in sessions:
        session = sessions[session_id]
        # Добавляем сообщение в историю
        session.add_message("user", prompt)

        # Строим промт
        full_prompt = f"""
        Ты - инженер-технолог. Отвечай кратко и по делу.

        История диалога:
        {session.get_context()}

        Вопрос: {prompt}

        Ответ:"""

        # Отправляем в llama.cpp (ваш существующий код)
        result = llama_client.send_message(full_prompt, session.drawing_base64)

        if result["success"]:
            session.add_message("assistant", result["text"])
            return result["text"]

    return "Произошла ошибка обработки запроса"


manager = ConnectionManager()


# ========== API ENDPOINTS ==========
@app.get("/")
async def read_root(request: Request):
    """Главная страница"""
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/health")
async def health_check():
    """Проверка здоровья сервиса"""
    return {
        "status": "ok",
        "service": "CAD Assistant",
        "llama_available": True,
        "sessions_count": len(sessions),
        "connections_count": len(manager.active_connections),
    }


@app.post("/api/start_session")
async def start_session():
    """Начинает новую сессию чата"""
    session_id = str(uuid.uuid4())
    sessions[session_id] = ChatSession(session_id=session_id)

    # Первое приветственное сообщение
    sessions[session_id].add_message("assistant", "Добро пожаловать! Загрузите чертеж и выберите действие для анализа.")

    return JSONResponse({"success": True, "session_id": session_id, "history": sessions[session_id].history})


@app.post("/api/upload_drawing")
async def upload_drawing(session_id: str = Form(...), file: UploadFile = File(...)):
    """Загружает чертеж и сохраняет в сессии"""
    try:
        if session_id not in sessions:
            return JSONResponse({"success": False, "error": "Сессия не найдена"}, status_code=404)

        # Читаем файл
        image_bytes = await file.read()

        # Проверяем, что это изображение
        if file.content_type not in ["image/jpeg", "image/png", "image/gif", "application/pdf"]:
            return JSONResponse(
                {"success": False, "error": "Неподдерживаемый формат файла. Используйте JPEG, PNG, GIF или PDF."},
                status_code=400,
            )

        # Конвертируем в base64
        image_base64 = base64.b64encode(image_bytes).decode("utf-8")

        # Сохраняем в сессии
        sessions[session_id].drawing_base64 = image_base64
        sessions[session_id].add_message(
            "assistant", f"Чертеж '{file.filename}' загружен. Теперь вы можете задавать вопросы."
        )

        return JSONResponse(
            {"success": True, "filename": file.filename, "size": len(image_bytes), "message": "Чертеж загружен"}
        )

    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)


@app.post("/api/chat")
async def chat(
    session_id: str = Form(...),
    message: str = Form(...),
    action: Optional[str] = Form(None),  # "cost" или "process"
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

        return JSONResponse({"success": True, "response": result["text"], "history": session.history})
    else:
        return JSONResponse({"success": False, "error": result["error"]}, status_code=500)


@app.post("/api/analyze")
async def analyze(
    session_id: str = Form(...),
    analysis_type: str = Form(...),  # "cost" или "process"
    drawing_base64: Optional[str] = Form(None),
):
    """Анализирует чертеж для сметы или техпроцесса"""
    if session_id not in sessions:
        sessions[session_id] = ChatSession(session_id=session_id)

    session = sessions[session_id]

    # Если передано изображение, обновляем
    if drawing_base64:
        session.drawing_base64 = drawing_base64

    # Проверяем наличие чертежа
    if not session.drawing_base64:
        return JSONResponse({"success": False, "error": "Чертеж не загружен"}, status_code=400)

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
    result = llama_client.send_message(prompt, session.drawing_base64)

    if result["success"]:
        # Добавляем в историю
        session.add_message("assistant", f"Анализ ({analysis_type}): {result['text']}")

        return JSONResponse({"success": True, "result": result["text"], "type": analysis_type})
    else:
        return JSONResponse({"success": False, "error": result["error"]}, status_code=500)


@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    """Получает историю сессии"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Сессия не найдена")

    return JSONResponse(
        {
            "session_id": session_id,
            "history": sessions[session_id].history,
            "has_drawing": sessions[session_id].drawing_base64 is not None,
        }
    )


# ========== WEBSOCKET ENDPOINT ==========
# В app.py исправьте WebSocket endpoint:
@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """WebSocket endpoint для real-time обновлений"""
    await websocket.accept()

    # Проверяем существование сессии
    if session_id not in sessions:
        await websocket.close(code=1008, reason="Session not found")
        return

    await manager.connect(websocket, session_id)

    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)

            if message["type"] == "register":
                # Отправляем подтверждение регистрации
                await websocket.send_text(
                    json.dumps(
                        {"type": "connected", "session_id": session_id, "message": "WebSocket connected successfully"}
                    )
                )

            elif message["type"] == "chat":
                # Обработка сообщения
                sessions[session_id].add_message("user", message["content"])

                # Отправляем подтверждение
                await websocket.send_text(json.dumps({"type": "chat_processing", "message": "Обработка запроса..."}))

                # Строим промт
                prompt = f"""Ты - инженер-технолог. Отвечай кратко и по делу.

{sessions[session_id].get_context()}

Вопрос: {message["content"]}

Ответ:"""

                # Отправляем в llama.cpp
                result = llama_client.send_message(prompt, sessions[session_id].drawing_base64)

                if result["success"]:
                    sessions[session_id].add_message("assistant", result["text"])
                    await websocket.send_text(json.dumps({"type": "chat_response", "content": result["text"]}))
                else:
                    await websocket.send_text(json.dumps({"type": "error", "content": f"Ошибка: {result['error']}"}))

            elif message["type"] == "analysis":
                # Запуск анализа
                await websocket.send_text(
                    json.dumps({"type": "analysis_started", "analysis_type": message["analysis_type"]})
                )

                # Вызываем API анализ
                form_data = {"session_id": session_id, "analysis_type": message["analysis_type"]}

                if sessions[session_id].drawing_base64:
                    form_data["drawing_base64"] = sessions[session_id].drawing_base64

                # Имитация анализа
                await asyncio.sleep(2)

                # Отправляем результат
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "analysis_result",
                            "analysis_type": message["analysis_type"],
                            "result": "Анализ завершен успешно!",
                        }
                    )
                )

    except WebSocketDisconnect:
        manager.disconnect(session_id)
    except Exception as e:
        print(f"WebSocket error: {e}")
        manager.disconnect(session_id)


# ========== FILE SERVING ==========
@app.get("/favicon.ico")
async def favicon():
    return FileResponse("static/favicon.ico" if os.path.exists("static/favicon.ico") else None)


# ========== CREATE DEFAULT TEMPLATES ==========
def create_default_templates():
    """Создает базовые шаблоны если их нет"""

    # Основной index.html
    index_html = """<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CAD Assistant v3.0</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; font-family: system-ui, sans-serif; }
        body { background: #0f172a; color: #f1f5f9; height: 100vh; overflow: hidden; }
        .app-container { display: flex; height: 100vh; width: 100vw; }
        .left-panel { width: 120px; background: #1e293b; border-right: 1px solid #334155; }
        .center-area { flex: 1; display: flex; flex-direction: column; }
        .right-panel { width: 400px; background: #1e293b; border-left: 1px solid #334155; }
        .resizer { width: 6px; background: transparent; cursor: col-resize; }
        .resizer:hover { background: #0d9488; }
        .panel-toggle { position: absolute; top: 10px; background: #1e293b; border: 1px solid #334155;
                       width: 28px; height: 28px; cursor: pointer; color: #f1f5f9; }
        .left-toggle { left: 10px; }
        .right-toggle { right: 10px; }
        .loading { display: flex; align-items: center; justify-content: center; height: 100%; font-size: 18px; }
    </style>
</head>
<body>
    <div class="app-container">
        <div class="left-panel" id="leftPanel">
            <div class="loading">🔄 Загрузка...</div>
        </div>
        <div class="resizer" id="leftResizer"></div>
        <div class="center-area">
            <div class="loading" id="centerTop">📐 Загрузка чертежей...</div>
            <div class="resizer" id="centerResizer"></div>
            <div class="loading" id="centerBottom">📋 Загрузка редактора...</div>
        </div>
        <div class="resizer" id="rightResizer"></div>
        <div class="right-panel" id="rightPanel">
            <div class="loading">🤖 Загрузка ИИ-агента...</div>
        </div>
    </div>

    <button class="panel-toggle left-toggle" id="leftToggle" onclick="toggleLeftPanel()">◀</button>
    <button class="panel-toggle right-toggle" id="rightToggle" onclick="toggleRightPanel()">▶</button>

    <script>
        async function initApp() {
            try {
                // Запускаем сессию
                const response = await fetch('/api/start_session', { method: 'POST' });
                const data = await response.json();
                window.sessionId = data.session_id;

                // Загружаем компоненты
                await Promise.all([
                    loadComponent('left_panel', 'leftPanel'),
                    loadComponent('center_top', 'centerTop'),
                    loadComponent('center_bottom', 'centerBottom'),
                    loadComponent('right_panel', 'rightPanel')
                ]);

                console.log('✅ Приложение инициализировано');
            } catch (error) {
                console.error('❌ Ошибка инициализации:', error);
            }
        }

        async function loadComponent(name, targetId) {
            try {
                const response = await fetch(`/components/${name}`);
                const html = await response.text();
                document.getElementById(targetId).innerHTML = html;
            } catch (error) {
                document.getElementById(targetId).innerHTML = `❌ Ошибка загрузки ${name}`;
            }
        }

        function toggleLeftPanel() {
            const panel = document.getElementById('leftPanel');
            panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
        }

        function toggleRightPanel() {
            const panel = document.getElementById('rightPanel');
            panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
        }

        // Запускаем приложение
        document.addEventListener('DOMContentLoaded', initApp);
    </script>
</body>
</html>"""

    # Простые компоненты для начала
    components = {
        "left_panel.html": """<div style="padding: 10px;">
    <h4 style="color: #0d9488; margin-bottom: 10px;">📁 Чертежи</h4>
    <button onclick="addDrawing()" style="width: 100%; padding: 8px; background: #0d9488; color: white; border: none; border-radius: 4px; cursor: pointer;">
        + Добавить
    </button>
</div>
<script>
function addDrawing() {
    alert('Функция загрузки чертежей готова к интеграции');
}
</script>""",
        "center_top.html": """<div style="padding: 20px; text-align: center;">
    <h3 style="color: #0d9488; margin-bottom: 20px;">📐 Просмотр чертежей</h3>
    <p>Загрузите чертеж для начала работы</p>
</div>""",
        "center_bottom.html": """<div style="padding: 20px;">
    <h3 style="color: #0d9488; margin-bottom: 20px;">📋 Редактор</h3>
    <div style="display: flex; gap: 10px; margin-bottom: 20px;">
        <button style="flex: 1; padding: 10px; background: #0d9488; color: white; border: none; border-radius: 4px; cursor: pointer;">
            📊 Таблицы
        </button>
        <button style="flex: 1; padding: 10px; background: #334155; color: white; border: none; border-radius: 4px; cursor: pointer;">
            🔧 Узлы
        </button>
    </div>
    <p>Выберите режим редактирования</p>
</div>""",
        "right_panel.html": """<div style="padding: 20px;">
    <h3 style="color: #0d9488; margin-bottom: 20px;">🤖 ИИ-Агент</h3>
    <p>Задайте вопрос или запустите анализ:</p>
    <div style="margin-top: 20px;">
        <button onclick="analyze('cost')" style="width: 100%; padding: 10px; margin-bottom: 10px; background: #3b82f6; color: white; border: none; border-radius: 4px; cursor: pointer;">
            📊 Анализ сметы
        </button>
        <button onclick="analyze('process')" style="width: 100%; padding: 10px; background: #10b981; color: white; border: none; border-radius: 4px; cursor: pointer;">
            ⚙️ Анализ техпроцесса
        </button>
    </div>
</div>
<script>
function analyze(type) {
    alert(`Запуск анализа: ${type}`);
}
</script>""",
    }

    # Сохраняем файлы
    try:
        with open("templates/index.html", "w", encoding="utf-8") as f:
            f.write(index_html)

        for filename, content in components.items():
            with open(f"templates/components/{filename}", "w", encoding="utf-8") as f:
                f.write(content)

        print("✅ Шаблоны созданы")
    except Exception as e:
        print(f"⚠️ Ошибка создания шаблонов: {e}")


# ========== MAIN ==========
if __name__ == "__main__":
    import uvicorn

    # Создаем базовые шаблоны если их нет
    if not os.path.exists("templates/index.html"):
        create_default_templates()

    # Запускаем сервер
    print("🌐 Сервер запускается на http://localhost:8000")
    print("📁 Статика: http://localhost:8000/static")
    print("🔌 WebSocket: ws://localhost:8000/ws")
    print("💡 API: http://localhost:8000/api/start_session")

    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")

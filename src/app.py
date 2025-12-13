import base64
import io
import json
import logging
import os
import uuid
from datetime import datetime
from typing import Dict, List, Optional

import httpx
from fastapi import FastAPI, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from PIL import Image

# ========== КОНФИГУРАЦИЯ ==========
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

LLAMA_URL = "http://141.105.66.28:8811"

# ========== APP ==========
app = FastAPI(title="CADread")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ========== УТИЛИТЫ ==========
def process_image(image_bytes: bytes) -> Dict:
    """Обработка изображения"""
    try:
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGB")

        # Оптимальный размер
        width, height = img.size
        max_size = 512

        if width > max_size or height > max_size:
            if width > height:
                new_width = max_size
                new_height = int(height * (max_size / width))
            else:
                new_height = max_size
                new_width = int(width * (max_size / height))
            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)

        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=85)
        compressed = buffer.getvalue()

        model_base64 = base64.b64encode(compressed).decode("utf-8")
        display_base64 = base64.b64encode(image_bytes).decode("utf-8")

        return {
            "success": True,
            "model_base64": model_base64,
            "display_base64": display_base64,
            "width": img.width,
            "height": img.height,
        }
    except Exception as e:
        logger.error(f"Ошибка изображения: {e}")
        return {"success": False, "error": str(e)}


# ========== LLAMA КЛИЕНТ ==========
class LlamaClient:
    def __init__(self, url: str = LLAMA_URL):
        self.url = url.rstrip("/")

    async def send_request(self, prompt: str, image_base64: str = None) -> Dict:
        """Отправка запроса в llama.cpp"""
        try:
            # ПРАВИЛЬНЫЙ ФОРМАТ: изображение в поле 'image_data'
            payload = {
                "prompt": prompt,
                "n_predict": 1024,
                "temperature": 0.1,
                "stream": False,
                "stop": ["[/INST]", "</s>", "```"],
            }

            if image_base64:
                payload["image_data"] = [image_base64]

            async with httpx.AsyncClient(timeout=60) as client:
                # Пробуем оба endpoint
                endpoints = [f"{self.url}/completion", f"{self.url}/v1/completions"]

                for endpoint in endpoints:
                    try:
                        logger.info(f"Запрос к {endpoint}")
                        resp = await client.post(endpoint, json=payload, timeout=30)

                        if resp.status_code == 200:
                            data = resp.json()
                            text = self._extract_text(data)
                            return {"success": True, "text": text}
                    except Exception as e:
                        logger.error(f"Ошибка {endpoint}: {e}")
                        continue

                return {"success": False, "error": "Все endpoint'ы недоступны"}

        except Exception as e:
            logger.error(f"Ошибка запроса: {e}")
            return {"success": False, "error": str(e)}

    def _extract_text(self, data: Dict) -> str:
        """Извлечение текста"""
        try:
            if "content" in data:
                return data["content"]
            elif "choices" in data and data["choices"]:
                choice = data["choices"][0]
                return choice.get("text", choice.get("message", {}).get("content", ""))
            elif "response" in data:
                return data["response"]
            else:
                return str(data)
        except:
            return "Ошибка обработки ответа"


# ========== СЕССИИ ==========
sessions = {}
llama = LlamaClient()


class Session:
    def __init__(self, session_id: str):
        self.id = session_id
        self.drawings = []
        self.current_drawing = None
        self.websocket = None


# ========== API ENDPOINTS ==========
@app.get("/")
async def root():
    """Главная страница"""
    try:
        with open("index.html", "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    except:
        return HTMLResponse(content="<h1>CADread</h1>")


@app.post("/api/start")
async def start_session():
    """Создать сессию"""
    session_id = str(uuid.uuid4())[:8]
    sessions[session_id] = Session(session_id)
    logger.info(f"Сессия создана: {session_id}")

    return JSONResponse({"success": True, "session_id": session_id})


@app.post("/api/upload")
async def upload_drawing(session_id: str = Form(...), file: UploadFile = File(...)):
    """Загрузить чертеж"""
    try:
        if session_id not in sessions:
            return JSONResponse({"error": "Сессия не найдена"}, status_code=404)

        data = await file.read()
        image_info = process_image(data)

        if not image_info["success"]:
            return JSONResponse({"error": image_info.get("error")}, status_code=400)

        drawing = {
            "id": str(uuid.uuid4())[:8],
            "filename": file.filename,
            "model_base64": image_info["model_base64"],
            "display_url": f"data:image/jpeg;base64,{image_info['display_base64']}",
            "width": image_info["width"],
            "height": image_info["height"],
            "uploaded_at": datetime.now().isoformat(),
        }

        session = sessions[session_id]
        session.drawings.append(drawing)
        session.current_drawing = drawing

        logger.info(f"Чертеж загружен: {file.filename}")

        return JSONResponse({"success": True, "drawing": drawing})

    except Exception as e:
        logger.error(f"Ошибка загрузки: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/api/analyze")
async def analyze_drawing(session_id: str = Form(...)):
    """Анализ чертежа"""
    try:
        if session_id not in sessions:
            return JSONResponse({"error": "Сессия не найдена"}, status_code=404)

        session = sessions[session_id]
        if not session.current_drawing:
            return JSONResponse({"error": "Чертеж не загружен"}, status_code=400)

        drawing = session.current_drawing

        # Промпт для анализа сметы
        prompt = """Проанализируй чертеж и составь смету в формате JSON:

{
  "materials": [
    {"name": "материал", "quantity": число, "unit": "ед.изм", "cost": число}
  ],
  "operations": [
    {"name": "операция", "time": число, "cost": число}
  ],
  "summary": {"total": число}
}

Только JSON!"""

        result = await llama.send_request(prompt, drawing["model_base64"])

        if not result["success"]:
            return JSONResponse({"error": result.get("error")}, status_code=500)

        # Сохраняем ответ
        drawing["analysis"] = result["text"]

        return JSONResponse({"success": True, "analysis": result["text"]})

    except Exception as e:
        logger.error(f"Ошибка анализа: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/drawings/{session_id}")
async def get_drawings(session_id: str):
    """Получить чертежи"""
    if session_id not in sessions:
        return JSONResponse({"error": "Сессия не найдена"}, status_code=404)

    session = sessions[session_id]

    return JSONResponse(
        {
            "success": True,
            "drawings": session.drawings,
            "current_id": session.current_drawing["id"] if session.current_drawing else None,
        }
    )


@app.post("/api/chat")
async def chat_message(session_id: str = Form(...), message: str = Form(...)):
    """Отправить сообщение в чат"""
    try:
        if session_id not in sessions:
            return JSONResponse({"error": "Сессия не найдена"}, status_code=404)

        session = sessions[session_id]
        drawing = session.current_drawing

        # Формируем промпт
        if drawing:
            prompt = f"""Пользователь спрашивает: {message}

Чертеж: {drawing["filename"]}
Размеры: {drawing["width"]}x{drawing["height"]}

Ответь кратко и по делу, основываясь на чертеже:"""
        else:
            prompt = f"Пользователь спрашивает: {message}\n\nОтветь как инженер:"

        # Отправляем запрос
        image_base64 = drawing["model_base64"] if drawing else None
        result = await llama.send_request(prompt, image_base64)

        if not result["success"]:
            return JSONResponse({"error": result.get("error")}, status_code=500)

        return JSONResponse({"success": True, "response": result["text"]})

    except Exception as e:
        logger.error(f"Ошибка чата: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


# ========== WEBSOCKET ДЛЯ РЕАЛЬНОГО ВРЕМЕНИ ==========
@app.websocket("/ws/{session_id}")
async def websocket_handler(websocket: WebSocket, session_id: str):
    """WebSocket для реального общения"""
    await websocket.accept()

    if session_id not in sessions:
        await websocket.close(reason="Сессия не найдена")
        return

    session = sessions[session_id]
    session.websocket = websocket

    try:
        await websocket.send_json({"type": "connected", "message": "✅ WebSocket подключен"})

        while True:
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
            except:
                await websocket.send_json({"type": "error", "message": "Неверный формат JSON"})
                continue

            msg_type = message.get("type")

            if msg_type == "chat":
                # Обработка чата
                user_text = message.get("text", "").strip()
                if not user_text:
                    continue

                # Отправляем подтверждение
                await websocket.send_json({"type": "chat", "role": "ai", "text": "🤔 Думаю над ответом..."})

                # Получаем текущий чертеж
                drawing = session.current_drawing

                # Формируем промпт
                if drawing:
                    prompt = f"Вопрос: {user_text}\n\nОтветь на основе чертежа:"
                    image_base64 = drawing["model_base64"]
                else:
                    prompt = f"Вопрос: {user_text}\n\nОтветь:"
                    image_base64 = None

                # Отправляем в модель
                result = await llama.send_request(prompt, image_base64)

                if result["success"]:
                    await websocket.send_json(
                        {
                            "type": "chat",
                            "role": "ai",
                            "text": result["text"][:500],  # Ограничиваем длину
                        }
                    )
                else:
                    await websocket.send_json({"type": "chat", "role": "ai", "text": "Извините, произошла ошибка"})

            elif msg_type == "analysis_request":
                # Запрос на анализ
                await websocket.send_json({"type": "chat", "role": "ai", "text": "🔍 Начинаю анализ чертежа..."})

    except WebSocketDisconnect:
        logger.info(f"WebSocket отключен: {session_id}")
        if session_id in sessions:
            sessions[session_id].websocket = None
    except Exception as e:
        logger.error(f"WebSocket ошибка: {e}")

        logger.error(f"WebSocket ошибка: {e}")


# ========== ЗАПУСК ==========
if __name__ == "__main__":
    import uvicorn

    port = 80
    print(f"🚀 Сервер запущен: http://localhost:{port}")
    print(f"🤖 Модель: {LLAMA_URL}")

    uvicorn.run(app, host="0.0.0.0", port=port)

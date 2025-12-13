import asyncio
import base64
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

# ========== КОНФИГУРАЦИЯ ==========
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

LLAMA_URL = "http://141.105.66.28:8811"
PROMPTS_DIR = Path(__file__).parent.parent / "data" / "prompts"
PROMPTS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="CADread")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ========== СЕССИИ ==========
sessions: Dict[str, Dict] = {}
active_generations: Dict[str, asyncio.Task] = {}


def create_session() -> str:
    """Создание новой сессии"""
    session_id = str(uuid.uuid4())[:8]
    sessions[session_id] = {
        "id": session_id,
        "created_at": datetime.now().isoformat(),
        "drawings": [],
        "current_drawing": None,
        "chat_history": [],
    }
    logger.info(f"Создана сессия: {session_id}")
    return session_id


def get_session(session_id: str) -> Dict:
    """Получение сессии"""
    if session_id not in sessions:
        sessions[session_id] = {
            "id": session_id,
            "created_at": datetime.now().isoformat(),
            "drawings": [],
            "current_drawing": None,
            "chat_history": [],
        }
    return sessions[session_id]


# ========== ПРОМПТЫ ==========
def load_prompt(name: str) -> str:
    """Загрузка промпта из файла"""
    path = PROMPTS_DIR / f"{name}.md"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    logger.warning(f"Промпт {name} не найден, используется дефолтный")
    return ""


# ========== LLAMA.CPP КЛИЕНТ ==========
class LlamaClient:
    def __init__(self, base_url: str = LLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=60.0)

    async def close(self):
        """Закрытие клиента"""
        await self.client.aclose()

    async def generate(self, prompt: str, image_base64: Optional[str] = None, stream: bool = False) -> Dict:
        """
        Основной метод генерации текста через llama.cpp

        Args:
            prompt: Текст промпта
            image_base64: Base64 изображения (опционально)
            stream: Включить потоковую передачу

        Returns:
            Dict с результатом или ошибкой
        """
        # Формируем сообщения в формате OpenAI
        messages = []

        if image_base64:
            # Мультимодальный запрос с изображением
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                    ],
                }
            )
        else:
            # Текстовый запрос
            messages.append({"role": "user", "content": prompt})

        # Параметры запроса
        payload = {
            "model": "qwen3-vl",  # Имя модели (может быть любым)
            "messages": messages,
            "max_tokens": 2048,
            "temperature": 0.1,
            "top_p": 0.9,
            "stream": stream,
        }

        endpoint = f"{self.base_url}/v1/chat/completions"

        try:
            if stream:
                return await self._stream_request(endpoint, payload)
            else:
                return await self._regular_request(endpoint, payload)

        except Exception as e:
            logger.error(f"Ошибка запроса к llama.cpp: {e}")
            return {"success": False, "error": str(e)}

    async def _regular_request(self, endpoint: str, payload: Dict) -> Dict:
        """Обычный (не потоковый) запрос"""
        try:
            response = await self.client.post(endpoint, json=payload)

            if response.status_code == 200:
                data = response.json()

                # Извлекаем текст из ответа OpenAI формата
                if "choices" in data and len(data["choices"]) > 0:
                    choice = data["choices"][0]
                    if "message" in choice:
                        content = choice["message"].get("content", "")
                    elif "text" in choice:
                        content = choice["text"]
                    else:
                        content = str(data)

                    return {"success": True, "response": content.strip()}
                else:
                    return {"success": False, "error": "Нет choices в ответе"}
            else:
                error_text = response.text[:500]
                logger.error(f"HTTP ошибка {response.status_code}: {error_text}")
                return {"success": False, "error": f"HTTP {response.status_code}: {error_text}"}

        except httpx.RequestError as e:
            logger.error(f"Ошибка соединения: {e}")
            return {"success": False, "error": f"Ошибка соединения: {e}"}
        except json.JSONDecodeError as e:
            logger.error(f"Ошибка парсинга JSON: {e}")
            return {"success": False, "error": f"Ошибка парсинга ответа"}

    async def _stream_request(self, endpoint: str, payload: Dict) -> Dict:
        """Потоковый запрос с обработкой SSE"""
        try:
            headers = {
                "Accept": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            }

            async with self.client.stream("POST", endpoint, json=payload, headers=headers) as response:
                if response.status_code != 200:
                    error_text = await response.aread()
                    return {"success": False, "error": f"HTTP {response.status_code}: {error_text[:200]}"}

                # Собираем все токены
                full_response = []

                async for line in response.aiter_lines():
                    line = line.strip()

                    if not line or line.startswith(":"):
                        continue

                    if line.startswith("data: "):
                        data = line[6:]  # Убираем "data: "

                        if data == "[DONE]":
                            break

                        try:
                            chunk = json.loads(data)

                            if "choices" in chunk and len(chunk["choices"]) > 0:
                                delta = chunk["choices"][0].get("delta", {})
                                content = delta.get("content", "")

                                if content:
                                    full_response.append(content)

                        except json.JSONDecodeError:
                            continue

                # Собираем полный ответ
                result = "".join(full_response).strip()
                return {"success": True, "response": result}

        except Exception as e:
            logger.error(f"Ошибка потокового запроса: {e}")
            return {"success": False, "error": str(e)}


# Инициализация клиента
llama_client = LlamaClient()


# ========== API ENDPOINTS ==========
@app.get("/")
async def get_root():
    """Главная страница"""
    try:
        with open("index.html", "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    except Exception as e:
        logger.error(f"Ошибка загрузки index.html: {e}")
        return HTMLResponse(content="<h1>CADread</h1><p>index.html не найден</p>")


@app.post("/api/start")
async def start_session():
    """Создание новой сессии"""
    session_id = create_session()
    return JSONResponse({"success": True, "session_id": session_id})


@app.post("/api/upload")
async def upload_drawing(session_id: str = Form(...), file: UploadFile = File(...)):
    """Загрузка чертежа"""
    session = get_session(session_id)

    try:
        # Читаем файл
        content = await file.read()

        if len(content) == 0:
            raise HTTPException(400, "Файл пустой")

        # Проверяем, что это изображение
        if not file.content_type.startswith("image/"):
            raise HTTPException(400, "Только изображения поддерживаются")

        # Конвертируем в base64
        image_base64 = base64.b64encode(content).decode("utf-8")

        # Создаем объект чертежа
        drawing = {
            "id": str(uuid.uuid4())[:8],
            "filename": file.filename,
            "content_type": file.content_type,
            "base64": image_base64,
            "url": f"data:{file.content_type};base64,{image_base64}",
            "size": len(content),
            "uploaded_at": datetime.now().isoformat(),
        }

        # Добавляем в сессию
        session["drawings"].append(drawing)
        session["current_drawing"] = drawing

        logger.info(f"Загружен чертеж: {file.filename} ({len(content)} байт)")

        return JSONResponse(
            {
                "success": True,
                "drawing": {
                    "id": drawing["id"],
                    "filename": drawing["filename"],
                    "url": drawing["url"],
                    "size": drawing["size"],
                },
            }
        )

    except Exception as e:
        logger.error(f"Ошибка загрузки: {e}")
        raise HTTPException(500, f"Ошибка загрузки: {str(e)}")


@app.post("/api/analyze")
async def analyze_drawing(session_id: str = Form(...)):
    """Анализ чертежа для сметы"""
    session = get_session(session_id)

    if not session["current_drawing"]:
        raise HTTPException(400, "Нет загруженного чертежа")

    # Загружаем промпт для анализа сметы
    prompt_template = load_prompt("cost_analysis")
    if not prompt_template:
        prompt_template = """Ты инженер-сметчик. Проанализируй чертеж и верни ТОЛЬКО JSON в формате:
{
  "materials": [
    {"name": "Название материала", "quantity": число, "unit": "ед.изм", "cost": число}
  ],
  "operations": [
    {"name": "Операция", "time": число, "cost": число}
  ],
  "summary": {"total_material": число, "total_operations": число, "total": число}
}

Никаких пояснений, только JSON."""

    # Получаем изображение
    drawing = session["current_drawing"]

    # Отправляем запрос к модели
    result = await llama_client.generate(prompt_template, drawing["base64"], stream=False)

    if not result["success"]:
        raise HTTPException(500, f"Ошибка модели: {result.get('error', 'Неизвестная ошибка')}")

    return JSONResponse({"success": True, "analysis": result["response"]})


@app.get("/api/drawings/{session_id}")
async def get_drawings(session_id: str):
    """Получение списка чертежей сессии"""
    session = get_session(session_id)

    drawings = []
    for d in session["drawings"]:
        drawings.append(
            {
                "id": d["id"],
                "filename": d["filename"],
                "url": d["url"],
                "size": d["size"],
                "uploaded_at": d["uploaded_at"],
                "is_current": d["id"] == session["current_drawing"]["id"] if session["current_drawing"] else False,
            }
        )

    return JSONResponse(
        {
            "success": True,
            "drawings": drawings,
            "current_id": session["current_drawing"]["id"] if session["current_drawing"] else None,
        }
    )


@app.post("/api/drawing/switch")
async def switch_drawing(session_id: str = Form(...), drawing_id: str = Form(...)):
    """Переключение текущего чертежа"""
    session = get_session(session_id)

    for drawing in session["drawings"]:
        if drawing["id"] == drawing_id:
            session["current_drawing"] = drawing
            logger.info(f"Переключен чертеж на: {drawing['filename']}")

            return JSONResponse({"success": True, "message": f"Чертеж переключен на {drawing['filename']}"})

    raise HTTPException(404, "Чертеж не найден")


# ========== WEBSOCKET ДЛЯ ПОТОКОВОГО ЧАТА ==========
@app.websocket("/ws/{session_id}")
async def websocket_chat(websocket: WebSocket, session_id: str):
    """WebSocket для потокового чата"""
    await websocket.accept()

    session = get_session(session_id)
    logger.info(f"WebSocket подключен: {session_id}")

    try:
        while True:
            # Ждем сообщение от клиента
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "text": "Неверный формат JSON"})
                continue

            message_type = message.get("type")

            if message_type == "chat":
                # Останавливаем предыдущую генерацию, если есть
                if session_id in active_generations:
                    task = active_generations[session_id]
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    del active_generations[session_id]

                # Получаем текст сообщения
                user_message = message.get("text", "").strip()
                if not user_message:
                    continue

                # Добавляем в историю
                session["chat_history"].append(
                    {"role": "user", "content": user_message, "timestamp": datetime.now().isoformat()}
                )

                # Загружаем промпт для чата
                prompt_template = load_prompt("chat")
                if not prompt_template:
                    prompt_template = "Ты инженер-технолог. Отвечай кратко и по делу на вопросы о чертежах."

                # Формируем полный промпт с историей
                full_prompt = f"{prompt_template}\n\n"

                # Добавляем последние 3 сообщения из истории
                for msg in session["chat_history"][-3:]:
                    role = "Пользователь" if msg["role"] == "user" else "Ассистент"
                    full_prompt += f"{role}: {msg['content']}\n"

                full_prompt += f"Пользователь: {user_message}\nАссистент:"

                # Получаем текущий чертеж
                drawing = session["current_drawing"]
                image_base64 = drawing["base64"] if drawing else None

                # Создаем задачу генерации
                task = asyncio.create_task(stream_generation(websocket, session_id, full_prompt, image_base64))
                active_generations[session_id] = task

            elif message_type == "stop":
                # Останавливаем генерацию
                if session_id in active_generations:
                    task = active_generations[session_id]
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    del active_generations[session_id]

                    await websocket.send_json({"type": "stopped", "text": "Генерация остановлена"})

    except WebSocketDisconnect:
        logger.info(f"WebSocket отключен: {session_id}")

        # Очищаем задачу генерации
        if session_id in active_generations:
            task = active_generations[session_id]
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            del active_generations[session_id]

    except Exception as e:
        logger.error(f"Ошибка WebSocket: {e}")
        try:
            await websocket.send_json({"type": "error", "text": f"Ошибка: {str(e)}"})
        except:
            pass


async def stream_generation(websocket: WebSocket, session_id: str, prompt: str, image_base64: Optional[str] = None):
    """Потоковая генерация ответа"""
    try:
        session = get_session(session_id)

        # Отправляем начало генерации
        await websocket.send_json({"type": "start_generation"})

        # Выполняем генерацию
        result = await llama_client.generate(prompt, image_base64, stream=False)

        if result["success"]:
            response_text = result["response"]

            # Отправляем ответ по частям (симулируем поток)
            chunk_size = 10
            for i in range(0, len(response_text), chunk_size):
                chunk = response_text[i : i + chunk_size]
                await websocket.send_json({"type": "token", "token": chunk})
                await asyncio.sleep(0.01)  # Небольшая задержка для эффекта потока

            # Отправляем завершение
            await websocket.send_json({"type": "end_generation"})

            # Добавляем в историю
            session["chat_history"].append(
                {"role": "assistant", "content": response_text, "timestamp": datetime.now().isoformat()}
            )

        else:
            # Ошибка генерации
            await websocket.send_json(
                {"type": "error", "text": f"Ошибка генерации: {result.get('error', 'Неизвестная ошибка')}"}
            )

    except asyncio.CancelledError:
        # Генерация была отменена
        logger.info(f"Генерация отменена для сессии {session_id}")
        raise

    except Exception as e:
        logger.error(f"Ошибка в stream_generation: {e}")
        try:
            await websocket.send_json({"type": "error", "text": f"Ошибка: {str(e)}"})
        except:
            pass


# ========== ЗАПУСК СЕРВЕРА ==========
@app.on_event("startup")
async def startup_event():
    """Действия при запуске сервера"""
    logger.info("=" * 60)
    logger.info("🚀 Запуск CADread сервера")
    logger.info(f"📁 Промпты: {PROMPTS_DIR.absolute()}")
    logger.info(f"🤖 Модель: {LLAMA_URL}")
    logger.info("=" * 60)

    # Проверяем доступность llama.cpp сервера
    try:
        health_url = f"{LLAMA_URL}/health"
        async with httpx.AsyncClient() as client:
            response = await client.get(health_url, timeout=5.0)
            if response.status_code == 200:
                logger.info("✅ Сервер llama.cpp доступен")
            else:
                logger.warning(f"⚠️  Сервер llama.cpp ответил с кодом {response.status_code}")
    except Exception as e:
        logger.warning(f"⚠️  Не удалось проверить сервер llama.cpp: {e}")


@app.on_event("shutdown")
async def shutdown_event():
    """Действия при остановке сервера"""
    await llama_client.close()
    logger.info("Сервер остановлен")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=80, log_level="info", access_log=True)

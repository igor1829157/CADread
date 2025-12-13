import asyncio
import base64
import json
import logging
import uuid
from dataclasses import dataclass, field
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


# ========== DATA CLASSES ==========
@dataclass
class Drawing:
    id: str
    filename: str
    base64: str
    url: str
    size: int
    uploaded_at: str


@dataclass
class ChatMessage:
    role: str  # user, assistant, system
    content: str
    timestamp: str
    drawing_ids: List[str] = field(default_factory=list)  # ID чертежей, прикрепленных к сообщению


@dataclass
class Session:
    id: str
    drawings: Dict[str, Drawing] = field(default_factory=dict)  # ID -> Drawing
    messages: List[ChatMessage] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


# ========== SESSION MANAGEMENT ==========
sessions: Dict[str, Session] = {}
active_generations: Dict[str, asyncio.Task] = {}


def create_session() -> str:
    """Создание новой сессии"""
    session_id = str(uuid.uuid4())[:8]
    sessions[session_id] = Session(id=session_id)
    logger.info(f"Создана сессия: {session_id}")
    return session_id


def get_session(session_id: str) -> Session:
    """Получение сессии"""
    if session_id not in sessions:
        sessions[session_id] = Session(id=session_id)
    return sessions[session_id]


def add_drawing(session_id: str, drawing: Drawing) -> str:
    """Добавление чертежа в сессию"""
    session = get_session(session_id)
    session.drawings[drawing.id] = drawing

    # Добавляем системное сообщение о загрузке
    session.messages.append(
        ChatMessage(
            role="system",
            content=f"Загружен чертеж: {drawing.filename}",
            timestamp=datetime.now().isoformat(),
            drawing_ids=[drawing.id],
        )
    )

    logger.info(f"Добавлен чертеж {drawing.id} в сессию {session_id}")
    return drawing.id


# ========== PROMPT MANAGEMENT ==========
def load_prompt(name: str) -> str:
    """Загрузка промпта из файла"""
    path = PROMPTS_DIR / f"{name}.md"
    if path.exists():
        content = path.read_text(encoding="utf-8").strip()
        logger.info(f"Загружен промпт {name}: {len(content)} символов")
        return content
    logger.warning(f"Промпт {name} не найден")
    return ""


# ========== LLAMA.CPP CLIENT ==========
class LlamaClient:
    def __init__(self, base_url: str = LLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=120.0)

    async def close(self):
        await self.client.aclose()

    def _build_multimodal_prompt(self, text: str, drawings: List[Drawing]) -> List[Dict]:
        """
        Создает мультимодальный промпт с несколькими изображениями
        Формат для Qwen3-VL: [img-1]{base64}[/img-1] [img-2]{base64}[/img-2] ...
        """
        if not drawings:
            # Только текст, если нет чертежей
            return [{"role": "user", "content": text}]

        # Собираем все изображения в специальном формате
        image_tags = []
        for i, drawing in enumerate(drawings, 1):
            image_tags.append(f"[img-{i}]{drawing.base64}[/img-{i}]")

        # Комбинируем изображения и текст
        images_text = "\n".join(image_tags)
        full_content = f"{images_text}\n\n{text}"

        return [{"role": "user", "content": full_content}]

    async def chat_completion(self, messages: List[Dict], stream: bool = False) -> Dict:
        """
        Отправляет запрос к OpenAI-совместимому API llama.cpp
        """
        endpoint = f"{self.base_url}/v1/chat/completions"

        payload = {
            "model": "qwen3-vl",
            "messages": messages,
            "max_tokens": 4096,
            "temperature": 0.1,
            "top_p": 0.9,
            "stream": stream,
        }

        try:
            if stream:
                return await self._stream_request(endpoint, payload)
            else:
                return await self._regular_request(endpoint, payload)
        except Exception as e:
            logger.error(f"Ошибка запроса: {e}")
            return {"success": False, "error": str(e)}

    async def _regular_request(self, endpoint: str, payload: Dict) -> Dict:
        """Обычный запрос"""
        try:
            response = await self.client.post(endpoint, json=payload)

            if response.status_code == 200:
                data = response.json()

                if "choices" in data and data["choices"]:
                    message = data["choices"][0].get("message", {})
                    content = message.get("content", "")
                    return {"success": True, "response": content.strip()}
                else:
                    return {"success": False, "error": "Нет ответа от модели"}
            else:
                error_text = response.text[:200]
                logger.error(f"HTTP {response.status_code}: {error_text}")
                return {"success": False, "error": f"HTTP {response.status_code}"}

        except httpx.RequestError as e:
            logger.error(f"Ошибка соединения: {e}")
            return {"success": False, "error": f"Ошибка соединения: {e}"}

    async def _stream_request(self, endpoint: str, payload: Dict) -> Dict:
        """Потоковый запрос"""
        try:
            headers = {"Accept": "text/event-stream"}

            async with self.client.stream("POST", endpoint, json=payload, headers=headers) as response:
                if response.status_code != 200:
                    error_text = await response.aread()
                    return {"success": False, "error": f"HTTP {response.status_code}: {error_text[:200]}"}

                full_response = []

                async for line in response.aiter_lines():
                    line = line.strip()

                    if line.startswith("data: "):
                        data = line[6:]

                        if data == "[DONE]":
                            break

                        try:
                            chunk = json.loads(data)
                            if "choices" in chunk and chunk["choices"]:
                                delta = chunk["choices"][0].get("delta", {})
                                content = delta.get("content", "")
                                if content:
                                    full_response.append(content)
                        except json.JSONDecodeError:
                            continue

                result = "".join(full_response).strip()
                return {"success": True, "response": result}

        except Exception as e:
            logger.error(f"Ошибка stream: {e}")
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
    except:
        return HTMLResponse(content="<h1>CADread</h1><p>Загрузите чертежи и задавайте вопросы</p>")


@app.post("/api/start")
async def start_session():
    """Создание сессии"""
    session_id = create_session()
    return JSONResponse({"success": True, "session_id": session_id})


@app.post("/api/upload")
async def upload_drawing(session_id: str = Form(...), file: UploadFile = File(...)):
    """Загрузка чертежа"""
    session = get_session(session_id)

    try:
        content = await file.read()

        if len(content) == 0:
            raise HTTPException(400, "Файл пустой")

        if not file.content_type.startswith("image/"):
            raise HTTPException(400, "Только изображения")

        # Создаем объект чертежа
        drawing_id = str(uuid.uuid4())[:8]
        drawing = Drawing(
            id=drawing_id,
            filename=file.filename,
            base64=base64.b64encode(content).decode("utf-8"),
            url=f"data:{file.content_type};base64,{base64.b64encode(content).decode('utf-8')}",
            size=len(content),
            uploaded_at=datetime.now().isoformat(),
        )

        # Добавляем в сессию
        add_drawing(session_id, drawing)

        logger.info(f"Загружен чертеж: {file.filename}")

        return JSONResponse(
            {
                "success": True,
                "drawing": {
                    "id": drawing.id,
                    "filename": drawing.filename,
                    "url": drawing.url,
                    "size": drawing.size,
                    "uploaded_at": drawing.uploaded_at,
                },
            }
        )

    except Exception as e:
        logger.error(f"Ошибка загрузки: {e}")
        raise HTTPException(500, f"Ошибка загрузки: {str(e)}")


@app.get("/api/drawings/{session_id}")
async def get_session_drawings(session_id: str):
    """Получение всех чертежей сессии"""
    session = get_session(session_id)

    drawings_list = []
    for drawing in session.drawings.values():
        drawings_list.append(
            {
                "id": drawing.id,
                "filename": drawing.filename,
                "url": drawing.url,
                "size": drawing.size,
                "uploaded_at": drawing.uploaded_at,
            }
        )

    return JSONResponse({"success": True, "drawings": drawings_list, "total": len(drawings_list)})


@app.get("/api/messages/{session_id}")
async def get_session_messages(session_id: str):
    """Получение истории сообщений"""
    session = get_session(session_id)

    messages_list = []
    for msg in session.messages:
        messages_list.append(
            {"role": msg.role, "content": msg.content, "timestamp": msg.timestamp, "drawing_ids": msg.drawing_ids}
        )

    return JSONResponse({"success": True, "messages": messages_list})


@app.post("/api/analyze")
async def analyze_drawing(session_id: str = Form(...), drawing_id: Optional[str] = Form(None)):
    """Анализ конкретного чертежа для сметы"""
    session = get_session(session_id)

    if not session.drawings:
        raise HTTPException(400, "Нет загруженных чертежей")

    # Если не указан конкретный чертеж, берем последний
    if drawing_id:
        drawing = session.drawings.get(drawing_id)
        if not drawing:
            raise HTTPException(404, "Чертеж не найден")
        drawings_to_analyze = [drawing]
    else:
        # Берем последний чертеж
        last_drawing = list(session.drawings.values())[-1]
        drawings_to_analyze = [last_drawing]

    # Загружаем промпт для анализа
    prompt_template = load_prompt("cost_analysis")
    if not prompt_template:
        prompt_template = """Ты инженер-сметчик. Проанализируй чертеж и верни ТОЛЬКО JSON в формате:
{
  "materials": [
    {"name": "Материал", "quantity": число, "unit": "ед.изм", "cost": число}
  ],
  "operations": [
    {"name": "Операция", "time": число, "cost": число}
  ],
  "summary": {"total_material": число, "total_operations": число, "total": число}
}

Никаких пояснений, только JSON."""

    # Строим промпт с чертежами
    messages = llama_client._build_multimodal_prompt(prompt_template, drawings_to_analyze)

    # Отправляем запрос
    result = await llama_client.chat_completion(messages, stream=False)

    if not result["success"]:
        raise HTTPException(500, f"Ошибка модели: {result.get('error')}")

    # Добавляем ответ в историю
    session.messages.append(
        ChatMessage(
            role="assistant",
            content=result["response"],
            timestamp=datetime.now().isoformat(),
            drawing_ids=[d.id for d in drawings_to_analyze],
        )
    )

    return JSONResponse(
        {"success": True, "analysis": result["response"], "drawing_ids": [d.id for d in drawings_to_analyze]}
    )


# ========== WEBSOCKET FOR REAL-TIME CHAT ==========
@app.websocket("/ws/{session_id}")
async def websocket_chat(websocket: WebSocket, session_id: str):
    """WebSocket для чата со всеми чертежами"""
    await websocket.accept()

    session = get_session(session_id)
    logger.info(f"WebSocket подключен: {session_id}")

    try:
        # Отправляем текущее состояние
        await websocket.send_json(
            {
                "type": "session_state",
                "drawings": [{"id": d.id, "filename": d.filename, "url": d.url} for d in session.drawings.values()],
                "messages": [
                    {"role": m.role, "content": m.content, "drawing_ids": m.drawing_ids} for m in session.messages
                ],
            }
        )

        while True:
            # Ждем сообщение
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
            except:
                await websocket.send_json({"type": "error", "text": "Неверный JSON"})
                continue

            msg_type = message.get("type")

            if msg_type == "chat":
                # Останавливаем предыдущую генерацию
                if session_id in active_generations:
                    task = active_generations[session_id]
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    del active_generations[session_id]

                # Получаем текст и выбранные чертежи
                user_text = message.get("text", "").strip()
                selected_drawing_ids = message.get("drawing_ids", [])  # ID выбранных чертежей

                if not user_text:
                    continue

                # Определяем, какие чертежи использовать
                if selected_drawing_ids:
                    # Используем выбранные чертежи
                    drawings_for_chat = []
                    for drawing_id in selected_drawing_ids:
                        if drawing_id in session.drawings:
                            drawings_for_chat.append(session.drawings[drawing_id])
                        else:
                            await websocket.send_json({"type": "error", "text": f"Чертеж {drawing_id} не найден"})
                            continue
                else:
                    # Если чертежи не выбраны, используем ВСЕ чертежи сессии
                    drawings_for_chat = list(session.drawings.values())

                # Добавляем сообщение пользователя в историю
                user_message = ChatMessage(
                    role="user",
                    content=user_text,
                    timestamp=datetime.now().isoformat(),
                    drawing_ids=[d.id for d in drawings_for_chat],
                )
                session.messages.append(user_message)

                # Отправляем сообщение пользователя на клиент
                await websocket.send_json(
                    {
                        "type": "user_message",
                        "content": user_text,
                        "drawing_ids": [d.id for d in drawings_for_chat],
                        "timestamp": user_message.timestamp,
                    }
                )

                # Подготавливаем промпт для модели
                prompt_template = load_prompt("chat")
                if not prompt_template:
                    prompt_template = """Ты инженер-технолог. У тебя есть доступ ко всем загруженным чертежам.
Отвечай кратко и по делу, анализируя ВСЕ предоставленные чертежи.
Если нужно сравнить разные чертежи или найти общие элементы - сделай это.
Отвечай на основе ВСЕХ чертежей."""

                # Добавляем контекст из истории
                context = ""
                for msg in session.messages[-5:]:  # Последние 5 сообщений
                    role = "Пользователь" if msg.role == "user" else "Ассистент"
                    context += f"{role}: {msg.content}\n"

                full_prompt = f"{prompt_template}\n\n{context}Пользователь: {user_text}\n\nУчитывай ВСЕ чертежи при ответе.\nАссистент:"

                # Запускаем генерацию
                task = asyncio.create_task(
                    generate_with_all_drawings(websocket, session_id, full_prompt, drawings_for_chat)
                )
                active_generations[session_id] = task

            elif msg_type == "stop":
                # Остановка генерации
                if session_id in active_generations:
                    task = active_generations[session_id]
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    del active_generations[session_id]

                    await websocket.send_json({"type": "generation_stopped"})

    except WebSocketDisconnect:
        logger.info(f"WebSocket отключен: {session_id}")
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


async def generate_with_all_drawings(websocket: WebSocket, session_id: str, prompt: str, drawings: List[Drawing]):
    """Генерация ответа с учетом ВСЕХ чертежей"""
    try:
        session = get_session(session_id)

        # Отправляем начало генерации
        await websocket.send_json({"type": "start_generation"})

        # Строим мультимодальный промпт со всеми чертежами
        messages = llama_client._build_multimodal_prompt(prompt, drawings)

        # Выполняем запрос к модели
        result = await llama_client.chat_completion(messages, stream=False)

        if result["success"]:
            response_text = result["response"]

            # Симулируем потоковую передачу для эффекта набора
            chunk_size = 5
            for i in range(0, len(response_text), chunk_size):
                chunk = response_text[i : i + chunk_size]
                await websocket.send_json({"type": "token", "token": chunk})
                await asyncio.sleep(0.01)

            # Отправляем завершение
            await websocket.send_json({"type": "end_generation"})

            # Добавляем ответ в историю
            assistant_message = ChatMessage(
                role="assistant",
                content=response_text,
                timestamp=datetime.now().isoformat(),
                drawing_ids=[d.id for d in drawings],
            )
            session.messages.append(assistant_message)

            # Отправляем полное сообщение на клиент
            await websocket.send_json(
                {
                    "type": "assistant_message",
                    "content": response_text,
                    "drawing_ids": [d.id for d in drawings],
                    "timestamp": assistant_message.timestamp,
                }
            )

        else:
            await websocket.send_json({"type": "error", "text": f"Ошибка: {result.get('error', 'Неизвестная ошибка')}"})

    except asyncio.CancelledError:
        logger.info(f"Генерация отменена для {session_id}")
        raise
    except Exception as e:
        logger.error(f"Ошибка генерации: {e}")
        await websocket.send_json({"type": "error", "text": f"Ошибка генерации: {str(e)}"})


# ========== SERVER STARTUP ==========
@app.on_event("startup")
async def startup_event():
    logger.info("=" * 60)
    logger.info("🚀 CADread Server Starting")
    logger.info(f"🤖 Llama URL: {LLAMA_URL}")
    logger.info(f"📁 Prompts dir: {PROMPTS_DIR.absolute()}")
    logger.info("=" * 60)

    # Проверка доступности llama.cpp
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{LLAMA_URL}/health", timeout=5)
            if response.status_code == 200:
                logger.info("✅ Llama.cpp server is available")
            else:
                logger.warning(f"⚠️  Llama.cpp responded with {response.status_code}")
    except Exception as e:
        logger.warning(f"⚠️  Cannot reach llama.cpp: {e}")


@app.on_event("shutdown")
async def shutdown_event():
    await llama_client.close()
    logger.info("Server shutdown")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=80, log_level="info")

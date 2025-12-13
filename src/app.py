import asyncio
import base64
import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# ========== КОНФИГУРАЦИЯ ==========
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

LLAMA_URL = "http://141.105.66.28:8811"
UPLOAD_DIR = Path(__file__).parent.parent / "data" / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
PROMPTS_DIR = Path(__file__).parent.parent / "data" / "prompts"
PROMPTS_DIR.mkdir(parents=True, exist_ok=True)

# ========== СОХРАНЕНИЕ СЕССИЙ В ПАМЯТИ ==========
sessions: Dict[str, Dict] = {}


# ========== LIFECYCLE МЕНЕДЖЕР ==========
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Управление жизненным циклом приложения"""
    logger.info("🚀 Starting CADread server...")
    logger.info(f"📁 Upload directory: {UPLOAD_DIR.absolute()}")
    logger.info(f"🤖 AI endpoint: {LLAMA_URL}")
    logger.info(f"📝 Prompts directory: {PROMPTS_DIR.absolute()}")

    # Проверяем доступность llama.cpp сервера
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{LLAMA_URL}/health")
            if response.status_code == 200:
                logger.info("✅ llama.cpp server is available")
            else:
                logger.warning(f"⚠️ llama.cpp server returned status: {response.status_code}")
    except Exception as e:
        logger.error(f"❌ Cannot connect to llama.cpp server: {e}")

    yield

    # Cleanup on shutdown
    logger.info("🛑 Shutting down CADread server...")
    sessions.clear()


app = FastAPI(
    title="CADread",
    version="2.0.0",
    description="AI анализ инженерных чертежей с потоковой генерацией",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], allow_credentials=True
)


# ========== СЕССИИ ==========
def create_session() -> str:
    """Создание новой сессии"""
    session_id = str(uuid.uuid4())[:8]
    sessions[session_id] = {
        "id": session_id,
        "created_at": datetime.now().isoformat(),
        "drawings": [],
        "current_drawing_index": 0,
        "chat_history": [],
        "analysis_results": {},
        "tables": [],
        "active_generation": None,
    }
    logger.info(f"Создана сессия: {session_id}")
    return session_id


def get_session(session_id: str) -> Dict:
    """Получение сессии по ID"""
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Сессия не найдена")
    return sessions[session_id]


def cleanup_session(session_id: str):
    """Очистка сессии"""
    if session_id in sessions:
        session = sessions[session_id]
        # Останавливаем активную генерацию
        if session.get("active_generation"):
            try:
                session["active_generation"].cancel()
            except:
                pass
        # Удаляем сессию
        del sessions[session_id]
        logger.info(f"Сессия очищена: {session_id}")


# ========== ПРОМПТЫ ==========
def load_prompt(name: str) -> str:
    """Загрузка промпта из файла или возврат дефолтного"""
    path = PROMPTS_DIR / f"{name}.txt"

    if path.exists():
        try:
            return path.read_text(encoding="utf-8").strip()
        except Exception as e:
            logger.error(f"Ошибка загрузки промпта {name}: {e}")

    # Дефолтные промпты
    default_prompts = {
        "cost_analysis": """Ты инженер-сметчик. Проанализируй предоставленные чертежи и верни структурированные данные.

ВАЖНО: Всегда используй следующий формат для ответа:

<think>
Твои рассуждения и анализ чертежей здесь...
Опиши что видишь на чертежах, какие материалы используются, какие операции нужны.
</think>

{
  "materials": [
    {"name": "Сталь 45", "quantity": 2.5, "unit": "кг", "cost": 1500},
    {"name": "Алюминий АД31", "quantity": 1.2, "unit": "лист", "cost": 3200}
  ],
  "operations": [
    {"name": "Токарная обработка", "time": 2.5, "cost": 2500},
    {"name": "Фрезерная обработка", "time": 1.5, "cost": 1800}
  ],
  "summary": {
    "total_materials": 4700,
    "total_operations": 4300,
    "total": 9000,
    "estimated_time": "04:00"
  }
}

ИЛИ табличный формат:

<think>
Анализ чертежа показывает следующие материалы...
</think>

| Материал | Количество | Ед. изм. | Стоимость |
|----------|------------|----------|-----------|
| Сталь 45 | 2.5 | кг | 1500 |
| Алюминий | 1.0 | лист | 3200 |

| Операция | Время (ч) | Стоимость |
|----------|-----------|-----------|
| Токарная | 2.5 | 2500 |
| Фрезерная | 1.5 | 1800 |

Сводка:
- Общая стоимость материалов: 4700 руб
- Общая стоимость операций: 4300 руб
- Итого: 9000 руб
- Примерное время: 4 часа""",
        "chat": """Ты инженер-технолог с опытом анализа чертежей. Отвечай на вопросы профессионально и точно.

Всегда используй формат с рассуждениями:

<think>
Твои рассуждения и анализ вопроса здесь...
Подумай о том, что видишь на чертежах.
</think>

Твой окончательный ответ здесь.

Если в ответе есть табличные данные, используй markdown формат:

| Параметр | Значение | Ед. изм. |
|----------|----------|----------|
| Длина | 120 | мм |
| Ширина | 80 | мм |

Будь краток, но информативен.""",
    }

    return default_prompts.get(name, "Отвечай как инженер-технолог.")


# ========== LLAMA.CPP КЛИЕНТ С ПОТОКОВОЙ ГЕНЕРАЦИЕЙ ==========
class LlamaClient:
    def __init__(self, base_url: str = LLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=60.0)

    async def generate_stream(
        self, prompt: str, images_base64: List[str] = None, session_id: str = None
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Потоковая генерация ответа с поддержкой Qwen3-VL-Thinking"""

        # Формируем сообщения для модели
        messages = []
        content = [{"type": "text", "text": prompt}]

        if images_base64:
            for img_base64 in images_base64:
                if img_base64 and len(img_base64) > 100:
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_base64}"}})

        messages.append({"role": "user", "content": content})

        # Параметры для thinking-модели
        payload = {
            "model": "qwen3-vl",  # Или "qwen3-vl-thinking" если доступно
            "messages": messages,
            "stream": True,  # ВКЛЮЧАЕМ ПОТОКОВУЮ ПЕРЕДАЧУ
            "max_tokens": 4096,
            "temperature": 0.7,
            "top_p": 0.9,
            "stream_options": {"include_usage": True},
        }

        logger.info(f"Starting streaming generation for session {session_id}")

        try:
            async with self.client.stream(
                "POST", f"{self.base_url}/v1/chat/completions", json=payload, timeout=120.0
            ) as response:
                if response.status_code != 200:
                    error_text = await response.aread()
                    yield {"type": "error", "content": f"HTTP {response.status_code}: {error_text}"}
                    return

                full_response = ""
                async for line in response.aiter_lines():
                    line = line.strip()

                    if not line or line.startswith(": ping"):
                        continue

                    if line.startswith("data: "):
                        data = line[6:]  # Убираем "data: "

                        if data == "[DONE]":
                            break

                        try:
                            chunk = json.loads(data)

                            if "choices" in chunk and chunk["choices"]:
                                delta = chunk["choices"][0].get("delta", {})
                                content_chunk = delta.get("content", "")

                                if content_chunk:
                                    full_response += content_chunk
                                    yield {
                                        "type": "token",
                                        "token": content_chunk,
                                        "in_thinking": "<think>" in full_response and "</think>" not in full_response,
                                    }

                        except json.JSONDecodeError as e:
                            logger.warning(f"JSON decode error: {e}, line: {line}")
                            continue

                # После завершения потоковой передачи парсим полный ответ
                parsed_data = parse_ai_response(full_response)
                yield {"type": "complete", "full_response": full_response, "parsed_data": parsed_data}

        except Exception as e:
            logger.error(f"Ошибка потоковой генерации: {e}")
            yield {"type": "error", "content": str(e)}

    async def generate(self, prompt: str, images_base64: List[str] = None) -> Dict[str, Any]:
        """Синхронная генерация (для обратной совместимости)"""
        result = {"success": False, "response": "", "parsed_data": {}}

        try:
            async for chunk in self.generate_stream(prompt, images_base64):
                if chunk["type"] == "token":
                    result["response"] += chunk["token"]
                elif chunk["type"] == "complete":
                    result["success"] = True
                    result["parsed_data"] = chunk["parsed_data"]
                elif chunk["type"] == "error":
                    result["error"] = chunk["content"]
                    break
        except Exception as e:
            result["error"] = str(e)

        return result

    async def close(self):
        await self.client.aclose()


llama_client = LlamaClient()


# ========== УЛУЧШЕННЫЙ ПАРСИНГ ОТВЕТОВ AI ==========
def parse_ai_response(text: str) -> Dict[str, Any]:
    """Парсинг ответа AI с извлечением таблиц, JSON и рассуждений"""

    result = {
        "reasoning": "",
        "final_answer": "",
        "materials": [],
        "operations": [],
        "summary": {},
        "tables": [],
        "raw_tables": [],
    }

    # 1. Извлечение рассуждений из тегов <think>
    think_pattern = r"<think>(.*?)</think>"
    think_match = re.search(think_pattern, text, re.DOTALL | re.IGNORECASE)

    if think_match:
        result["reasoning"] = think_match.group(1).strip()
        # Удаляем thinking-блок из текста для дальнейшего парсинга
        text = re.sub(think_pattern, "", text, flags=re.DOTALL | re.IGNORECASE)

    result["final_answer"] = text.strip()

    # 2. Поиск JSON структур
    json_patterns = [
        r"```json\n(.*?)\n```",  # JSON в code block
        r"```\n(.*?)\n```",  # Любой code block
        r"\{.*?\}(?=\s*\{|\s*$)",  # Изолированные JSON объекты
    ]

    json_data = None
    for pattern in json_patterns:
        json_matches = re.findall(pattern, text, re.DOTALL)
        for match in json_matches:
            try:
                data = json.loads(match)
                if isinstance(data, dict):
                    json_data = data
                    break
            except json.JSONDecodeError:
                # Пытаемся найти JSON внутри текста
                inner_json = re.search(r"\{[\s\S]*\}", match)
                if inner_json:
                    try:
                        data = json.loads(inner_json.group())
                        if isinstance(data, dict):
                            json_data = data
                            break
                    except:
                        continue

    if json_data:
        # Извлекаем данные из JSON
        if "materials" in json_data and isinstance(json_data["materials"], list):
            result["materials"] = json_data["materials"]

        if "operations" in json_data and isinstance(json_data["operations"], list):
            result["operations"] = json_data["operations"]

        if "summary" in json_data and isinstance(json_data["summary"], dict):
            result["summary"] = json_data["summary"]

    # 3. Поиск таблиц в Markdown формате
    # Ищем паттерн: заголовок | заголовок | ... \n разделитель | разделитель | ... \n данные
    table_pattern = r"(?:\|.*\|\n)(?:\|[-:\s|]+\|\n)(?:(?:\|.*\|\n?)+)"
    table_matches = re.findall(table_pattern, text)

    for i, table_text in enumerate(table_matches):
        lines = [line.strip() for line in table_text.strip().split("\n") if line.strip()]

        if len(lines) >= 2:
            # Извлекаем заголовки (первая строка)
            headers = [cell.strip() for cell in lines[0].split("|") if cell.strip()]

            # Извлекаем данные (пропускаем вторую строку с разделителями)
            table_data = []
            for line in lines[2:]:
                cells = [cell.strip() for cell in line.split("|") if cell.strip()]
                if cells and len(cells) == len(headers):
                    table_data.append(cells)

            if table_data:
                table_id = f"table_{i}"
                table_title = f"Таблица {i + 1}"

                # Пытаемся определить тип таблицы по заголовкам
                table_type = "generic"
                headers_lower = [h.lower() for h in headers]

                if any(word in headers_lower for word in ["материал", "material", "наименование"]):
                    table_type = "materials"
                    table_title = "Материалы"
                elif any(word in headers_lower for word in ["операция", "operation", "процесс"]):
                    table_type = "operations"
                    table_title = "Операции"
                elif any(word in headers_lower for word in ["итог", "итого", "сумма", "summary"]):
                    table_type = "summary"
                    table_title = "Сводка"

                table_obj = {
                    "id": table_id,
                    "type": table_type,
                    "title": table_title,
                    "headers": headers,
                    "data": table_data,
                    "columns": [
                        {"title": header, "width": max(100, len(header) * 10), "type": "text"} for header in headers
                    ],
                    "raw_text": table_text,
                }

                result["tables"].append(table_obj)
                result["raw_tables"].append(table_text)

    # 4. Поиск CSV-подобных таблиц
    csv_pattern = r"(?:^|\n)([^,\n]+(?:,[^,\n]+){2,})(?:\n([^,\n]+(?:,[^,\n]+){2,}))+"
    csv_matches = re.findall(csv_pattern, text)

    for csv_match in csv_matches:
        if isinstance(csv_match, tuple):
            csv_lines = [line.strip() for line in csv_match if line.strip()]
        else:
            csv_lines = [csv_match.strip()]

        if len(csv_lines) >= 2:
            headers = [h.strip() for h in csv_lines[0].split(",")]
            table_data = []

            for line in csv_lines[1:]:
                cells = [cell.strip() for cell in line.split(",")]
                if len(cells) == len(headers):
                    table_data.append(cells)

            if table_data:
                table_id = f"csv_table_{len(result['tables'])}"

                result["tables"].append(
                    {
                        "id": table_id,
                        "type": "csv",
                        "title": "CSV Данные",
                        "headers": headers,
                        "data": table_data,
                        "columns": [
                            {"title": header, "width": max(100, len(header) * 10), "type": "text"} for header in headers
                        ],
                    }
                )

    # 5. Если не нашли JSON, но нашли материалы/операции в тексте
    if not result["materials"] and "materials" not in result.get("summary", {}):
        # Пытаемся извлечь из таблиц
        for table in result["tables"]:
            if table["type"] == "materials" and not result["materials"]:
                result["materials"] = [
                    {
                        "name": row[0] if len(row) > 0 else "",
                        "quantity": float(row[1]) if len(row) > 1 and row[1].replace(".", "", 1).isdigit() else 0,
                        "unit": row[2] if len(row) > 2 else "шт",
                        "cost": float(row[3]) if len(row) > 3 and row[3].replace(".", "", 1).isdigit() else 0,
                    }
                    for row in table["data"]
                ]

    return result


# ========== API ENDPOINTS ==========
@app.get("/", response_class=HTMLResponse)
async def get_root():
    return FileResponse("index.html")


@app.get("/health")
async def health_check():
    """Проверка здоровья сервера"""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{LLAMA_URL}/health")
            llama_ok = response.status_code == 200
    except:
        llama_ok = False

    return {
        "status": "ok",
        "service": "CADread API",
        "version": "2.0.0",
        "llama_server": "online" if llama_ok else "offline",
        "sessions_count": len(sessions),
        "timestamp": datetime.now().isoformat(),
    }


@app.post("/api/start")
async def start_session():
    """Создание новой сессии"""
    session_id = create_session()
    return {"success": True, "session_id": session_id}


@app.post("/api/upload")
async def upload_drawing(session_id: str = Form(...), file: UploadFile = File(...)):
    """Загрузка чертежа"""
    session = get_session(session_id)

    try:
        content = await file.read()
        if len(content) == 0:
            raise HTTPException(status_code=400, detail="Файл пустой")

        # Проверяем что это изображение
        if file.content_type and not file.content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="Файл должен быть изображением")

        # Сохраняем файл
        filename = f"{uuid.uuid4()}_{file.filename}"
        filepath = UPLOAD_DIR / filename
        filepath.write_bytes(content)

        # Конвертируем в base64
        image_base64 = base64.b64encode(content).decode("utf-8")

        drawing = {
            "id": str(uuid.uuid4())[:8],
            "filename": file.filename,
            "path": str(filepath),
            "base64": image_base64,
            "url": f"/uploads/{filename}",
            "size": len(content),
            "uploaded_at": datetime.now().isoformat(),
            "content_type": file.content_type or "image/jpeg",
        }

        session["drawings"].append(drawing)

        logger.info(f"Загружен чертеж: {file.filename} ({len(content)} bytes)")

        return {
            "success": True,
            "drawing": {
                "id": drawing["id"],
                "filename": drawing["filename"],
                "url": drawing["url"],
                "size": drawing["size"],
                "uploaded_at": drawing["uploaded_at"],
            },
            "total_drawings": len(session["drawings"]),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Ошибка загрузки: {e}")
        raise HTTPException(status_code=500, detail=f"Ошибка загрузки: {str(e)}")


@app.post("/api/analyze")
async def analyze_drawings(
    session_id: str = Form(...), drawing_ids: str = Form(""), prompt_type: str = Form("cost_analysis")
):
    """Анализ чертежей с извлечением таблиц"""
    session = get_session(session_id)

    if not session["drawings"]:
        raise HTTPException(status_code=400, detail="Нет загруженных чертежей")

    # Определяем какие чертежи анализировать
    selected_ids = drawing_ids.split(",") if drawing_ids else []
    images_to_analyze = []

    if selected_ids:
        for drawing in session["drawings"]:
            if drawing["id"] in selected_ids:
                images_to_analyze.append(drawing["base64"])
    else:
        images_to_analyze = [d["base64"] for d in session["drawings"][:5]]  # Ограничиваем 5 чертежами

    if not images_to_analyze:
        raise HTTPException(status_code=400, detail="Нет чертежей для анализа")

    # Загружаем промпт
    prompt = load_prompt(prompt_type)

    # Добавляем контекст о чертежах
    prompt += f"\n\nПроанализируй {len(images_to_analyze)} инженерных чертежей."
    prompt += (
        "\n\nВАЖНО: Всегда используй формат с <think> для рассуждений и структурированный вывод (JSON или таблицы)."
    )

    logger.info(f"Анализируем {len(images_to_analyze)} чертежей...")

    # Отправляем запрос к AI
    result = await llama_client.generate(prompt, images_to_analyze)

    if not result.get("success", False):
        error_msg = result.get("error", "Неизвестная ошибка")
        logger.error(f"Ошибка AI: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Ошибка AI: {error_msg}")

    # Используем распарсенные данные
    parsed_data = result.get("parsed_data", {})

    # Сохраняем результаты в сессии
    session["analysis_results"] = parsed_data

    # Формируем таблицы для отображения
    tables = []

    # Материалы из JSON
    if parsed_data.get("materials"):
        materials_data = []
        for item in parsed_data["materials"]:
            materials_data.append(
                [item.get("name", ""), item.get("quantity", 0), item.get("unit", "шт"), item.get("cost", 0)]
            )

        tables.append(
            {
                "id": "materials_json",
                "type": "materials",
                "title": "Материалы",
                "data": materials_data,
                "columns": [
                    {"title": "Материал", "width": 200, "type": "text"},
                    {"title": "Количество", "width": 100, "type": "numeric"},
                    {"title": "Ед. изм.", "width": 80, "type": "text"},
                    {"title": "Стоимость", "width": 120, "type": "numeric"},
                ],
            }
        )

    # Операции из JSON
    if parsed_data.get("operations"):
        operations_data = []
        for item in parsed_data["operations"]:
            operations_data.append([item.get("name", ""), item.get("time", 0), item.get("cost", 0)])

        tables.append(
            {
                "id": "operations_json",
                "type": "operations",
                "title": "Операции",
                "data": operations_data,
                "columns": [
                    {"title": "Операция", "width": 250, "type": "text"},
                    {"title": "Время (ч)", "width": 100, "type": "numeric"},
                    {"title": "Стоимость", "width": 120, "type": "numeric"},
                ],
            }
        )

    # Добавляем таблицы из парсинга
    for table in parsed_data.get("tables", []):
        tables.append(table)

    # Сохраняем таблицы в сессии
    session["tables"] = tables

    logger.info(f"Анализ завершен. Найдено таблиц: {len(tables)}")

    return {
        "success": True,
        "analysis": result.get("response", ""),
        "parsed_data": parsed_data,
        "tables": tables,
        "reasoning": parsed_data.get("reasoning", ""),
    }


@app.get("/api/drawings/{session_id}")
async def get_drawings(session_id: str):
    """Получение всех чертежей сессии"""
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
            }
        )

    return {
        "success": True,
        "drawings": drawings,
        "tables": session.get("tables", []),
        "analysis": session.get("analysis_results", {}),
        "session_info": {"id": session["id"], "created_at": session["created_at"], "drawings_count": len(drawings)},
    }


@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    """Удаление сессии"""
    if session_id in sessions:
        cleanup_session(session_id)
        return {"success": True, "message": "Сессия удалена"}
    else:
        raise HTTPException(status_code=404, detail="Сессия не найдена")


# ========== WEBSOCKET ДЛЯ ПОТОКОВОЙ ГЕНЕРАЦИИ ==========
@app.websocket("/ws/{session_id}")
async def websocket_chat(websocket: WebSocket, session_id: str):
    """WebSocket для потокового чата с AI"""
    await websocket.accept()

    try:
        session = get_session(session_id)
    except HTTPException:
        await websocket.close(code=1008, reason="Сессия не найдена")
        return

    logger.info(f"WebSocket подключен для сессии: {session_id}")

    try:
        while True:
            # Ожидаем сообщение от клиента
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "content": "Неверный формат JSON"})
                continue

            message_type = message.get("type")

            if message_type == "chat":
                # Обработка чат-сообщения
                user_message = message.get("text", "").strip()
                drawing_ids = message.get("drawing_ids", [])
                enable_thinking = message.get("enable_thinking", True)

                if not user_message:
                    await websocket.send_json({"type": "error", "content": "Пустое сообщение"})
                    continue

                # Добавляем в историю чата
                session["chat_history"].append(
                    {
                        "role": "user",
                        "content": user_message,
                        "timestamp": datetime.now().isoformat(),
                        "drawing_ids": drawing_ids,
                    }
                )

                # Формируем промпт
                prompt = load_prompt("chat")

                if enable_thinking:
                    prompt = "Используй формат с <think> для рассуждений.\n\n" + prompt

                prompt += f"\n\nВопрос пользователя: {user_message}\n"
                prompt += "Ответь на русском языке, будь точным и профессиональным."

                # Получаем изображения для анализа
                images_base64 = []
                if drawing_ids:
                    for drawing in session["drawings"]:
                        if drawing["id"] in drawing_ids:
                            images_base64.append(drawing["base64"])
                else:
                    # Берем последние 3 чертежа если не указаны конкретные
                    images_base64 = [d["base64"] for d in session["drawings"][-3:]]

                # Отправляем начало генерации
                await websocket.send_json({"type": "start_generation", "enable_thinking": enable_thinking})

                # Запускаем потоковую генерацию
                full_response = ""
                reasoning_content = ""
                in_thinking_block = False
                tables_found = []

                try:
                    async for chunk in llama_client.generate_stream(prompt, images_base64, session_id):
                        chunk_type = chunk.get("type")

                        if chunk_type == "token":
                            token = chunk.get("token", "")
                            is_thinking = chunk.get("in_thinking", False)

                            full_response += token

                            # Отслеживаем thinking-блоки
                            if not in_thinking_block and "<think>" in token:
                                in_thinking_block = True
                            elif in_thinking_block and "</think>" in token:
                                in_thinking_block = False

                            if in_thinking_block:
                                reasoning_content += token

                            # Отправляем токен клиенту
                            await websocket.send_json(
                                {"type": "token", "token": token, "in_thinking": in_thinking_block or is_thinking}
                            )

                        elif chunk_type == "complete":
                            # Парсим полный ответ
                            parsed_data = chunk.get("parsed_data", {})

                            # Отправляем распарсенные данные
                            await websocket.send_json(
                                {
                                    "type": "parsed_data",
                                    "reasoning": parsed_data.get("reasoning", ""),
                                    "final_answer": parsed_data.get("final_answer", ""),
                                    "has_tables": len(parsed_data.get("tables", [])) > 0,
                                }
                            )

                            # Отправляем таблицы если есть
                            tables = parsed_data.get("tables", [])
                            if tables:
                                await websocket.send_json({"type": "tables", "tables": tables})
                                tables_found = tables

                            # Завершаем генерацию
                            await websocket.send_json({"type": "end_generation"})

                            # Сохраняем в историю
                            session["chat_history"].append(
                                {
                                    "role": "assistant",
                                    "content": full_response,
                                    "parsed_data": parsed_data,
                                    "tables": tables_found,
                                    "timestamp": datetime.now().isoformat(),
                                }
                            )

                            break

                        elif chunk_type == "error":
                            await websocket.send_json(
                                {"type": "error", "content": chunk.get("content", "Ошибка генерации")}
                            )
                            break

                except Exception as e:
                    logger.error(f"Ошибка в потоковой генерации: {e}")
                    await websocket.send_json({"type": "error", "content": f"Ошибка генерации: {str(e)}"})

            elif message_type == "stop_generation":
                # Остановка генерации
                if session.get("active_generation"):
                    try:
                        session["active_generation"].cancel()
                        session["active_generation"] = None
                    except:
                        pass

                await websocket.send_json({"type": "generation_stopped"})

            elif message_type == "ping":
                # Поддержание соединения
                await websocket.send_json({"type": "pong", "timestamp": datetime.now().isoformat()})

    except WebSocketDisconnect:
        logger.info(f"WebSocket отключен для сессии: {session_id}")
    except Exception as e:
        logger.error(f"Ошибка WebSocket: {e}")
        try:
            await websocket.send_json({"type": "error", "content": f"Ошибка: {str(e)}"})
        except:
            pass


# ========== STATIC FILES ==========
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


# ========== ЗАГРУЗОЧНЫЕ ФАЙЛЫ ==========
# Создаем дефолтные промпты при запуске
def create_default_prompts():
    """Создание дефолтных промптов при первом запуске"""
    prompts = {
        "cost_analysis": """Ты инженер-сметчик. Проанализируй предоставленные чертежи и верни структурированные данные.

ВСЕГДА используй следующий формат:

<think>
[Твои рассуждения и анализ чертежей здесь. Опиши что видишь, какие материалы, размеры, особенности.]
</think>

{
  "materials": [
    {"name": "Сталь 45", "quantity": 2.5, "unit": "кг", "cost": 1500},
    {"name": "Алюминий АД31", "quantity": 1.2, "unit": "лист", "cost": 3200}
  ],
  "operations": [
    {"name": "Токарная обработка", "time": 2.5, "cost": 2500},
    {"name": "Фрезерная обработка", "time": 1.5, "cost": 1800}
  ],
  "summary": {
    "total_materials": 4700,
    "total_operations": 4300,
    "total": 9000,
    "estimated_time": "04:00"
  }
}

ИЛИ табличный формат:

<think>
[Анализ чертежа]
</think>

| Материал | Количество | Ед. изм. | Стоимость |
|----------|------------|----------|-----------|
| Сталь 45 | 2.5 | кг | 1500 |
| Алюминий | 1.0 | лист | 3200 |

| Операция | Время (ч) | Стоимость |
|----------|-----------|-----------|
| Токарная | 2.5 | 2500 |
| Фрезерная | 1.5 | 1800 |

Сводка: Общая стоимость 9000 руб, время 4 часа.""",
        "chat": """Ты инженер-технолог с 20-летним опытом. Отвечай на вопросы профессионально, но доступно.

Формат ответа:

<think>
Твои рассуждения здесь. Подумай шаг за шагом, проанализируй чертежи если они есть.
</think>

Твой финальный ответ здесь. Будь точным и информативным.

Если нужно показать данные в таблице:

| Параметр | Значение | Ед. изм. | Примечание |
|----------|----------|----------|------------|
| Длина | 120 | мм | Основной размер |
| Ширина | 80 | мм | Второстепенный |

Говори на русском языке. Если не уверен - уточни.""",
    }

    for name, content in prompts.items():
        path = PROMPTS_DIR / f"{name}.txt"
        if not path.exists():
            path.write_text(content, encoding="utf-8")
            logger.info(f"Создан промпт: {name}")


# Создаем промпты при импорте
create_default_prompts()

import asyncio
import base64
import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

LLAMA_URL = "http://141.105.66.28:8811"

sessions: Dict[str, Dict] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Запуск сервера CADread...")

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{LLAMA_URL}/health")
            if response.status_code == 200:
                logger.info("llama.cpp сервер доступен")
            else:
                logger.warning(f"llama.cpp сервер вернул статус: {response.status_code}")
    except Exception as e:
        logger.error(f"Не удалось подключиться к llama.cpp серверу: {e}")

    yield

    logger.info("Остановка сервера CADread...")
    sessions.clear()


app = FastAPI(
    title="CADread",
    version="1.0.0",
    description="AI анализ инженерных чертежей",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], allow_credentials=True
)


def create_session() -> str:
    session_id = str(uuid.uuid4())[:8]
    sessions[session_id] = {
        "id": session_id,
        "created_at": datetime.now().isoformat(),
        "drawings": [],
        "chat_history": [],
        "analysis_results": {},
        "tables": [],
    }
    logger.info(f"Создана сессия: {session_id}")
    return session_id


def get_session(session_id: str) -> Dict:
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Сессия не найдена")
    return sessions[session_id]


def load_prompt(name: str) -> str:
    prompts = {
        "materials_analysis": """Ты инженер-сметчик. Проанализируй предоставленные чертежи и определи список материалов.

ВСЕГДА используй следующий формат:

<think>
Твои рассуждения и анализ чертежей здесь...
</think>

ВЕРНИ ТОЛЬКО ТАБЛИЦУ МАТЕРИАЛОВ:

| Материал | Количество | Ед. изм. | Стоимость |
|----------|------------|----------|-----------|
| Сталь 45 | 2.5 | кг | 1500 |
| Алюминий АД31 | 1.2 | лист | 3200 |

ВАЖНО:
1. Используй только табличный формат
2. Единицы измерения: кг, лист, м, шт
3. Стоимость в рублях
4. Будь максимально точным на основе чертежей""",
        "operations_analysis": """Ты инженер-технолог. Проанализируй предоставленные чертежи и определи список технологических операций.

ВСЕГДА используй следующий формат:

<think>
Твои рассуждения и анализ чертежей здесь...
</think>

ВЕРНИ ТОЛЬКО ТАБЛИЦУ ОПЕРАЦИЙ:

| Операция | Время (ч) | Стоимость |
|----------|-----------|-----------|
| Токарная обработка | 2.5 | 2500 |
| Фрезерная обработка | 1.5 | 1800 |

ВАЖНО:
1. Используй только табличный формат
2. Время в часах с точностью до 0.5
3. Стоимость в рублях
4. Учитывай сложность деталей на чертежах""",
        "chat": """Ты инженер-технолог с опытом анализа чертежей. Отвечай на вопросы профессионально и точно.

Всегда используй формат с рассуждениями:

<think>
Твои рассуждения и анализ вопроса здесь...
Подумай о том, что видишь на чертежах.
</think>

Твой окончательный ответ здесь.

Будь краток, но информативен.""",
    }

    return prompts.get(name, "Отвечай как инженер-технолог.")


class LlamaClient:
    def __init__(self, base_url: str = LLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=60.0)

    async def generate_stream(
        self, prompt: str, images_base64: List[str] = None, session_id: str = None
    ) -> AsyncGenerator[Dict[str, Any], None]:
        messages = []
        content = [{"type": "text", "text": prompt}]

        if images_base64:
            for img_base64 in images_base64:
                if img_base64 and len(img_base64) > 100:
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_base64}"}})

        messages.append({"role": "user", "content": content})

        payload = {
            "model": "qwen3-vl",
            "messages": messages,
            "stream": True,
            "max_tokens": 4096,
            "temperature": 0.7,
            "top_p": 0.9,
            "stream_options": {"include_usage": True},
        }

        # Add strict format instructions to system message if not present
        if not any("КРИТИЧЕСКОЕ ТРЕБОВАНИЕ" in str(msg) for msg in messages):
            system_message = {
                "role": "system",
                "content": "ФОРМАТ ОТВЕТА: ВСЕГДА используй <think>рассуждения</think>ФИНАЛЬНЫЙ ОТВЕТ. НИКОГДА не смешивай рассуждения и ответ. ЗАКРЫВАЙ теги правильно. НАРУШЕНИЕ приведет к ошибке.",
            }
            messages.insert(0, system_message)
            payload["messages"] = messages

        logger.info(f"Начало потоковой генерации для сессии {session_id}")

        try:
            async with self.client.stream(
                "POST", f"{self.base_url}/v1/chat/completions", json=payload, timeout=120.0
            ) as response:
                if response.status_code != 200:
                    error_text = await response.aread()
                    yield {"type": "error", "content": f"HTTP {response.status_code}: {error_text}"}
                    return

                full_response = ""
                in_thinking = False
                thinking_depth = 0
                thinking_buffer = ""
                final_answer_buffer = ""
                async for line in response.aiter_lines():
                    line = line.strip()

                    if not line or line.startswith(": ping"):
                        continue

                    if line.startswith("data: "):
                        data = line[6:]

                        if data == "[DONE]":
                            break

                        try:
                            chunk = json.loads(data)

                            if "choices" in chunk and chunk["choices"]:
                                delta = chunk["choices"][0].get("delta", {})
                                content_chunk = delta.get("content", "")

                                if content_chunk:
                                    full_response += content_chunk

                                    # DeepSeek-style thinking detection
                                    think_open_count = content_chunk.count("<think>")
                                    think_close_count = content_chunk.count("</think>")
                                    thinking_depth += think_open_count - think_close_count
                                    thinking_depth = max(0, thinking_depth)
                                    in_thinking = thinking_depth > 0

                                    # Only yield tokens when not in thinking mode
                                    if not in_thinking:
                                        yield {
                                            "type": "token",
                                            "token": content_chunk,
                                            "in_thinking": in_thinking,
                                        }
                                    else:
                                        # Buffer thinking content
                                        thinking_buffer += content_chunk

                        except json.JSONDecodeError as e:
                            logger.warning(f"JSON decode error: {e}, line: {line}")
                            continue

                # Final parsing with robust error handling
                try:
                    parsed_data = parse_ai_response(full_response)
                except Exception as e:
                    logger.error(f"Error parsing AI response: {e}")
                    parsed_data = {
                        "reasoning": thinking_buffer.strip() if thinking_buffer else "",
                        "final_answer": final_answer_buffer.strip() if final_answer_buffer else full_response.strip(),
                        "materials": [],
                        "operations": [],
                        "tables": [],
                    }

                yield {"type": "complete", "full_response": full_response, "parsed_data": parsed_data}

        except Exception as e:
            logger.error(f"Ошибка потоковой генерации: {e}")
            yield {"type": "error", "content": str(e)}

    async def generate(self, prompt: str, images_base64: List[str] = None) -> Dict[str, Any]:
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


def parse_ai_response(text: str) -> Dict[str, Any]:
    result = {
        "reasoning": "",
        "final_answer": "",
        "materials": [],
        "operations": [],
        "tables": [],
    }

    try:
        # DeepSeek-style simple parsing
        if "<think>" in text and "</think>" in text:
            try:
                reasoning_start = text.index("<think>") + len("<think>")
                reasoning_end = text.index("</think>")
                result["reasoning"] = text[reasoning_start:reasoning_end].strip()
                remaining_text = text[:reasoning_start] + text[reasoning_end + len("</think>") :]
            except:
                remaining_text = text
        else:
            remaining_text = text

        # Extract tables
        table_pattern = r"(?:\|.*\|\n)(?:\|[-:\s|]+\|\n)(?:(?:\|.*\|\n?)+)"
        table_matches = re.findall(table_pattern, remaining_text)

        for i, table_text in enumerate(table_matches):
            lines = [line.strip() for line in table_text.strip().split("\n") if line.strip()]

            if len(lines) >= 2:
                headers = [cell.strip() for cell in lines[0].split("|") if cell.strip()]
                table_data = []
                for line in lines[2:]:
                    cells = [cell.strip() for cell in line.split("|") if cell.strip()]
                    if cells and len(cells) == len(headers):
                        table_data.append(cells)

                if table_data:
                    table_type = "generic"
                    headers_lower = [h.lower() for h in headers]

                    if any(word in headers_lower for word in ["материал", "material", "наименование"]):
                        table_type = "materials"
                    elif any(word in headers_lower for word in ["операция", "operation", "процесс"]):
                        table_type = "operations"

                    table_obj = {
                        "id": f"table_{i}",
                        "type": table_type,
                        "title": "Материалы" if table_type == "materials" else "Операции",
                        "headers": headers,
                        "data": table_data,
                        "columns": [
                            {"title": header, "width": max(100, len(header) * 10), "type": "text"} for header in headers
                        ],
                    }

                    result["tables"].append(table_obj)

        # Clean remaining text
        remaining_text = re.sub(table_pattern, "", remaining_text, flags=re.DOTALL)
        remaining_text = re.sub(r"<think[^>]*>", "", remaining_text)
        remaining_text = re.sub(r"</think>", "", remaining_text)

        result["final_answer"] = remaining_text.strip()

    except Exception as e:
        logger.error(f"Error parsing AI response: {e}")

    return result

    table_pattern = r"(?:\|.*\|\n)(?:\|[-:\s|]+\|\n)(?:(?:\|.*\|\n?)+)"
    table_matches = re.findall(table_pattern, text)

    for i, table_text in enumerate(table_matches):
        lines = [line.strip() for line in table_text.strip().split("\n") if line.strip()]

        if len(lines) >= 2:
            headers = [cell.strip() for cell in lines[0].split("|") if cell.strip()]
            table_data = []
            for line in lines[2:]:
                cells = [cell.strip() for cell in line.split("|") if cell.strip()]
                if cells and len(cells) == len(headers):
                    table_data.append(cells)

            if table_data:
                table_type = "generic"
                headers_lower = [h.lower() for h in headers]

                if any(word in headers_lower for word in ["материал", "material", "наименование"]):
                    table_type = "materials"
                elif any(word in headers_lower for word in ["операция", "operation", "процесс"]):
                    table_type = "operations"

                table_obj = {
                    "id": f"table_{i}",
                    "type": table_type,
                    "title": "Материалы" if table_type == "materials" else "Операции",
                    "headers": headers,
                    "data": table_data,
                    "columns": [
                        {"title": header, "width": max(100, len(header) * 10), "type": "text"} for header in headers
                    ],
                }

                result["tables"].append(table_obj)

    return result


@app.get("/", response_class=HTMLResponse)
async def get_root():
    return FileResponse("index.html")


@app.get("/health")
async def health_check():
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{LLAMA_URL}/health")
            llama_ok = response.status_code == 200
    except:
        llama_ok = False

    return {
        "status": "ok",
        "service": "CADread API",
        "llama_server": "online" if llama_ok else "offline",
        "sessions_count": len(sessions),
        "timestamp": datetime.now().isoformat(),
    }


@app.post("/api/start")
async def start_session():
    session_id = create_session()
    return {"success": True, "session_id": session_id}


@app.post("/api/upload")
async def upload_drawing(session_id: str = Form(...), file: UploadFile = File(...)):
    session = get_session(session_id)

    try:
        content = await file.read()
        if len(content) == 0:
            raise HTTPException(status_code=400, detail="Файл пустой")

        if file.content_type and not file.content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="Файл должен быть изображением")

        image_base64 = base64.b64encode(content).decode("utf-8")

        drawing = {
            "id": str(uuid.uuid4())[:8],
            "filename": file.filename,
            "base64": image_base64,
            "size": len(content),
            "uploaded_at": datetime.now().isoformat(),
            "content_type": file.content_type or "image/jpeg",
        }

        session["drawings"].append(drawing)

        logger.info(f"Загружен чертеж: {file.filename} ({len(content)} bytes)")

        return {
            "success": True,
            "drawing_id": drawing["id"],
            "drawing": {
                "id": drawing["id"],
                "filename": drawing["filename"],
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


@app.post("/api/analyze/materials")
async def analyze_materials(session_id: str = Form(...), drawing_ids: str = Form("")):
    session = get_session(session_id)

    if not session["drawings"]:
        raise HTTPException(status_code=400, detail="Нет загруженных чертежей")

    selected_ids = drawing_ids.split(",") if drawing_ids else []
    images_to_analyze = []

    if selected_ids:
        for drawing in session["drawings"]:
            if drawing["id"] in selected_ids:
                images_to_analyze.append(drawing["base64"])
    else:
        images_to_analyze = [d["base64"] for d in session["drawings"][:5]]

    if not images_to_analyze:
        raise HTTPException(status_code=400, detail="Нет чертежей для анализа")

    prompt = load_prompt("materials_analysis")
    prompt += f"\n\nПроанализируй {len(images_to_analyze)} инженерных чертежей для определения материалов."
    prompt += "\n\nВАЖНО: Верни только таблицу материалов в Markdown формате."

    logger.info(f"Анализируем материалы из {len(images_to_analyze)} чертежей...")

    result = await llama_client.generate(prompt, images_to_analyze)

    if not result.get("success", False):
        error_msg = result.get("error", "Неизвестная ошибка")
        logger.error(f"Ошибка AI: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Ошибка AI: {error_msg}")

    parsed_data = result.get("parsed_data", {})
    session["analysis_results"]["materials"] = parsed_data

    tables = []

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

    for table in parsed_data.get("tables", []):
        if table["type"] == "materials" or "материал" in table.get("title", "").lower():
            tables.append(table)

    if not tables:
        tables.append(
            {
                "id": "materials_default",
                "type": "materials",
                "title": "Материалы",
                "data": [["Нет данных", 0, "шт", 0]],
                "columns": [
                    {"title": "Материал", "width": 200, "type": "text"},
                    {"title": "Количество", "width": 100, "type": "numeric"},
                    {"title": "Ед. изм.", "width": 80, "type": "text"},
                    {"title": "Стоимость", "width": 120, "type": "numeric"},
                ],
            }
        )

    session["tables"] = [t for t in session.get("tables", []) if t["type"] != "materials"]
    session["tables"].extend(tables)

    logger.info(f"Анализ материалов завершен. Найдено материалов: {len(tables[0]['data']) if tables else 0}")

    return {
        "success": True,
        "analysis": result.get("response", ""),
        "parsed_data": parsed_data,
        "tables": tables,
        "reasoning": parsed_data.get("reasoning", ""),
    }


@app.post("/api/analyze/operations")
async def analyze_operations(session_id: str = Form(...), drawing_ids: str = Form("")):
    session = get_session(session_id)

    if not session["drawings"]:
        raise HTTPException(status_code=400, detail="Нет загруженных чертежей")

    selected_ids = drawing_ids.split(",") if drawing_ids else []
    images_to_analyze = []

    if selected_ids:
        for drawing in session["drawings"]:
            if drawing["id"] in selected_ids:
                images_to_analyze.append(drawing["base64"])
    else:
        images_to_analyze = [d["base64"] for d in session["drawings"][:5]]

    if not images_to_analyze:
        raise HTTPException(status_code=400, detail="Нет чертежей для анализа")

    prompt = load_prompt("operations_analysis")
    prompt += (
        f"\n\nПроанализируй {len(images_to_analyze)} инженерных чертежей для определения технологических операций."
    )
    prompt += "\n\nВАЖНО: Верни только таблицу операций в Markdown формате."

    logger.info(f"Анализируем операции из {len(images_to_analyze)} чертежей...")

    result = await llama_client.generate(prompt, images_to_analyze)

    if not result.get("success", False):
        error_msg = result.get("error", "Неизвестная ошибка")
        logger.error(f"Ошибка AI: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Ошибка AI: {error_msg}")

    parsed_data = result.get("parsed_data", {})
    session["analysis_results"]["operations"] = parsed_data

    tables = []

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

    for table in parsed_data.get("tables", []):
        if table["type"] == "operations" or "операция" in table.get("title", "").lower():
            tables.append(table)

    if not tables:
        tables.append(
            {
                "id": "operations_default",
                "type": "operations",
                "title": "Операции",
                "data": [["Нет данных", 0, 0]],
                "columns": [
                    {"title": "Операция", "width": 250, "type": "text"},
                    {"title": "Время (ч)", "width": 100, "type": "numeric"},
                    {"title": "Стоимость", "width": 120, "type": "numeric"},
                ],
            }
        )

    session["tables"] = [t for t in session.get("tables", []) if t["type"] != "operations"]
    session["tables"].extend(tables)

    logger.info(f"Анализ операций завершен. Найдено операций: {len(tables[0]['data']) if tables else 0}")

    return {
        "success": True,
        "analysis": result.get("response", ""),
        "parsed_data": parsed_data,
        "tables": tables,
        "reasoning": parsed_data.get("reasoning", ""),
    }


@app.get("/api/drawings/{session_id}")
async def get_drawings(session_id: str):
    session = get_session(session_id)

    drawings = []
    for d in session["drawings"]:
        drawings.append(
            {
                "id": d["id"],
                "filename": d["filename"],
                "base64": d["base64"],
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


@app.delete("/api/drawings/{drawing_id}")
async def delete_drawing(drawing_id: str, session_id: str):
    session = get_session(session_id)

    drawing_to_delete = None
    for drawing in session["drawings"]:
        if drawing["id"] == drawing_id:
            drawing_to_delete = drawing
            break

    if not drawing_to_delete:
        raise HTTPException(status_code=404, detail="Чертеж не найден")

    try:
        session["drawings"] = [d for d in session["drawings"] if d["id"] != drawing_id]
        logger.info(f"Удален чертеж: {drawing_to_delete['filename']}")

        return {"success": True, "message": "Чертеж удален", "remaining_drawings": len(session["drawings"])}
    except Exception as e:
        logger.error(f"Ошибка удаления чертежа: {e}")
        raise HTTPException(status_code=500, detail=f"Ошибка удаления: {str(e)}")


@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    if session_id in sessions:
        del sessions[session_id]
        return {"success": True, "message": "Сессия удалена"}
    else:
        raise HTTPException(status_code=404, detail="Сессия не найдена")


@app.websocket("/ws/{session_id}")
async def websocket_chat(websocket: WebSocket, session_id: str):
    await websocket.accept()

    try:
        session = get_session(session_id)
    except HTTPException:
        await websocket.close(code=1008, reason="Сессия не найдена")
        return

    logger.info(f"WebSocket подключен для сессии: {session_id}")

    try:
        while True:
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "content": "Неверный формат JSON"})
                continue

            message_type = message.get("type")

            if message_type == "chat":
                user_message = message.get("text", "").strip()
                drawing_ids = message.get("drawing_ids", [])
                enable_thinking = message.get("enable_thinking", True)

                if not user_message:
                    await websocket.send_json({"type": "error", "content": "Пустое сообщение"})
                    continue

                session["chat_history"].append(
                    {
                        "role": "user",
                        "content": user_message,
                        "timestamp": datetime.now().isoformat(),
                        "drawing_ids": drawing_ids,
                    }
                )

                prompt = load_prompt("chat")

                if enable_thinking:
                    prompt = "Используй формат с <think> для рассуждений.\n\n" + prompt

                prompt += f"\n\nВопрос пользователя: {user_message}\n"
                prompt += "Ответь на русском языке, будь точным и профессиональным."

                images_base64 = []
                if drawing_ids:
                    for drawing in session["drawings"]:
                        if drawing["id"] in drawing_ids:
                            images_base64.append(drawing["base64"])
                else:
                    images_base64 = [d["base64"] for d in session["drawings"][-3:]]

                await websocket.send_json({"type": "start_generation", "enable_thinking": enable_thinking})

                full_response = ""
                tables_found = []

                try:
                    async for chunk in llama_client.generate_stream(prompt, images_base64, session_id):
                        chunk_type = chunk.get("type")

                        if chunk_type == "token":
                            token = chunk.get("token", "")
                            is_thinking = chunk.get("in_thinking", False)

                            full_response += token

                            await websocket.send_json({"type": "token", "token": token, "in_thinking": is_thinking})

                        elif chunk_type == "complete":
                            parsed_data = chunk.get("parsed_data", {})

                            await websocket.send_json(
                                {
                                    "type": "parsed_data",
                                    "reasoning": parsed_data.get("reasoning", ""),
                                    "final_answer": parsed_data.get("final_answer", ""),
                                    "has_tables": len(parsed_data.get("tables", [])) > 0,
                                }
                            )

                            tables = parsed_data.get("tables", [])
                            if tables:
                                await websocket.send_json({"type": "tables", "tables": tables})
                                tables_found = tables

                            await websocket.send_json({"type": "end_generation"})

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
                await websocket.send_json({"type": "generation_stopped"})

            elif message_type == "ping":
                await websocket.send_json({"type": "pong", "timestamp": datetime.now().isoformat()})

    except WebSocketDisconnect:
        logger.info(f"WebSocket отключен для сессии: {session_id}")
    except Exception as e:
        logger.error(f"Ошибка WebSocket: {e}")
        try:
            await websocket.send_json({"type": "error", "content": f"Ошибка: {str(e)}"})
        except:
            pass


app.mount("/static", StaticFiles(directory="static"), name="static")

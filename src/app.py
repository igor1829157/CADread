import base64
import json
import logging
import os
import re
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

LLAMA_URL = "http://141.105.66.28:8811"

sessions: dict[str, dict] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting CADread server...")

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{LLAMA_URL}/health")
            if response.status_code == 200:
                logger.info("llama.cpp server is available")
            else:
                logger.warning(f"llama.cpp server returned status: {response.status_code}")
    except Exception as e:
        logger.error(f"Failed to connect to llama.cpp server: {e}")

    yield

    logger.info("Stopping CADread server...")
    sessions.clear()


app = FastAPI(
    title="CADread",
    version="1.0.0",
    description="AI analysis of engineering drawings",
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
    logger.info(f"Session created: {session_id}")
    return session_id


def get_session(session_id: str) -> dict:
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    return sessions[session_id]


class LlamaClient:
    def __init__(self, base_url: str = LLAMA_URL):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=60.0)

    async def generate_stream(
        self, prompt: str, images_base64: list[str] | None = None, session_id: str | None = None
    ) -> AsyncGenerator[dict[str, Any], None]:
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

        logger.info(f"Starting stream generation for session {session_id}")

        try:
            async with self.client.stream(
                "POST", f"{self.base_url}/v1/chat/completions", json=payload, timeout=120.0
            ) as response:
                if response.status_code != 200:
                    error_text = await response.aread()
                    yield {"type": "error", "content": f"HTTP {response.status_code}: {error_text}"}
                    return

                full_response = ""

                yield {"type": "start_generation"}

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
                                    yield {"type": "token", "token": content_chunk}

                        except json.JSONDecodeError as e:
                            logger.warning(f"JSON decode error: {e}, line: {line}")
                            continue

                try:
                    parsed_data = parse_ai_response(full_response)
                except Exception as e:
                    logger.error(f"Error parsing AI response: {e}")
                    parsed_data = {
                        "reasoning": "",
                        "final_answer": full_response.strip(),
                        "materials": [],
                        "operations": [],
                        "tables": [],
                    }

                yield {"type": "complete", "full_response": full_response, "parsed_data": parsed_data}

        except Exception as e:
            logger.error(f"Stream generation error: {e}")
            yield {"type": "error", "content": str(e)}

    async def generate(self, prompt: str, images_base64: list[str] | None = None) -> dict[str, Any]:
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


def parse_ai_response(text: str) -> dict[str, Any]:
    result = {
        "reasoning": "",
        "final_answer": "",
        "materials": [],
        "operations": [],
        "tables": [],
    }

    try:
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
                        "title": "Materials" if table_type == "materials" else "Operations",
                        "headers": headers,
                        "data": table_data,
                        "columns": [
                            {"title": header, "width": max(100, len(header) * 10), "type": "text"} for header in headers
                        ],
                    }

                    result["tables"].append(table_obj)

        text_without_tables = re.sub(table_pattern, "", text, flags=re.DOTALL)
        result["final_answer"] = text_without_tables.strip()

    except Exception as e:
        logger.error(f"Error parsing AI response: {e}")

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
            raise HTTPException(status_code=400, detail="File is empty")

        if file.content_type and not file.content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="File must be an image")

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

        logger.info(f"Drawing uploaded: {file.filename} ({len(content)} bytes)")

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
        logger.error(f"Upload error: {e}")
        raise HTTPException(status_code=500, detail=f"Upload error: {str(e)}")


@app.post("/api/analyze/materials")
async def analyze_materials(session_id: str = Form(...), drawing_ids: str = Form("")):
    session = get_session(session_id)

    if not session["drawings"]:
        raise HTTPException(status_code=400, detail="No drawings uploaded")

    selected_ids = drawing_ids.split(",") if drawing_ids else []
    images_to_analyze = []

    if selected_ids:
        for drawing in session["drawings"]:
            if drawing["id"] in selected_ids:
                images_to_analyze.append(drawing["base64"])
    else:
        images_to_analyze = [d["base64"] for d in session["drawings"][:5]]

    if not images_to_analyze:
        raise HTTPException(status_code=400, detail="No drawings to analyze")

    prompt = "Analyze the provided engineering drawings and determine the list of materials."
    prompt += f"\n\nAnalyze {len(images_to_analyze)} engineering drawings to determine materials."
    prompt += "\n\nReturn only the materials table in Markdown format."

    logger.info(f"Analyzing materials from {len(images_to_analyze)} drawings...")

    result = await llama_client.generate(prompt, images_to_analyze)

    if not result.get("success", False):
        error_msg = result.get("error", "Unknown error")
        logger.error(f"AI error: {error_msg}")
        raise HTTPException(status_code=500, detail=f"AI error: {error_msg}")

    parsed_data = result.get("parsed_data", {})
    session["analysis_results"]["materials"] = parsed_data

    tables = []

    if parsed_data.get("materials"):
        materials_data = []
        for item in parsed_data["materials"]:
            materials_data.append(
                [item.get("name", ""), item.get("quantity", 0), item.get("unit", "pcs"), item.get("cost", 0)]
            )

        tables.append(
            {
                "id": "materials_json",
                "type": "materials",
                "title": "Materials",
                "data": materials_data,
                "columns": [
                    {"title": "Material", "width": 200, "type": "text"},
                    {"title": "Quantity", "width": 100, "type": "numeric"},
                    {"title": "Unit", "width": 80, "type": "text"},
                    {"title": "Cost", "width": 120, "type": "numeric"},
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
                "title": "Materials",
                "data": [["No data", 0, "pcs", 0]],
                "columns": [
                    {"title": "Material", "width": 200, "type": "text"},
                    {"title": "Quantity", "width": 100, "type": "numeric"},
                    {"title": "Unit", "width": 80, "type": "text"},
                    {"title": "Cost", "width": 120, "type": "numeric"},
                ],
            }
        )

    session["tables"] = [t for t in session.get("tables", []) if t["type"] != "materials"]
    session["tables"].extend(tables)

    logger.info(f"Materials analysis completed. Found materials: {len(tables[0]['data']) if tables else 0}")

    return {
        "success": True,
        "analysis": result.get("response", ""),
        "parsed_data": parsed_data,
        "tables": tables,
    }


@app.post("/api/analyze/operations")
async def analyze_operations(session_id: str = Form(...), drawing_ids: str = Form("")):
    session = get_session(session_id)

    if not session["drawings"]:
        raise HTTPException(status_code=400, detail="No drawings uploaded")

    selected_ids = drawing_ids.split(",") if drawing_ids else []
    images_to_analyze = []

    if selected_ids:
        for drawing in session["drawings"]:
            if drawing["id"] in selected_ids:
                images_to_analyze.append(drawing["base64"])
    else:
        images_to_analyze = [d["base64"] for d in session["drawings"][:5]]

    if not images_to_analyze:
        raise HTTPException(status_code=400, detail="No drawings to analyze")

    prompt = "Analyze the provided engineering drawings and determine the list of technological operations."
    prompt += f"\n\nAnalyze {len(images_to_analyze)} engineering drawings to determine technological operations."
    prompt += "\n\nReturn only the operations table in Markdown format."

    logger.info(f"Analyzing operations from {len(images_to_analyze)} drawings...")

    result = await llama_client.generate(prompt, images_to_analyze)

    if not result.get("success", False):
        error_msg = result.get("error", "Unknown error")
        logger.error(f"AI error: {error_msg}")
        raise HTTPException(status_code=500, detail=f"AI error: {error_msg}")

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
                "title": "Operations",
                "data": operations_data,
                "columns": [
                    {"title": "Operation", "width": 250, "type": "text"},
                    {"title": "Time (h)", "width": 100, "type": "numeric"},
                    {"title": "Cost", "width": 120, "type": "numeric"},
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
                "title": "Operations",
                "data": [["No data", 0, 0]],
                "columns": [
                    {"title": "Operation", "width": 250, "type": "text"},
                    {"title": "Time (h)", "width": 100, "type": "numeric"},
                    {"title": "Cost", "width": 120, "type": "numeric"},
                ],
            }
        )

    session["tables"] = [t for t in session.get("tables", []) if t["type"] != "operations"]
    session["tables"].extend(tables)

    logger.info(f"Operations analysis completed. Found operations: {len(tables[0]['data']) if tables else 0}")

    return {
        "success": True,
        "analysis": result.get("response", ""),
        "parsed_data": parsed_data,
        "tables": tables,
    }


@app.post("/api/generate/process-map")
@app.post("/api/analyze/process_map")
async def generate_process_map(session_id: str = Form(...), drawing_ids: str = Form("")):
    logger.info(f"Starting process map generation for session: {session_id}")
    session = get_session(session_id)

    if not session["drawings"]:
        logger.error("No drawings uploaded in session")
        raise HTTPException(status_code=400, detail="No drawings uploaded")

    selected_ids = drawing_ids.split(",") if drawing_ids else []
    images_to_analyze = []

    if selected_ids:
        for drawing in session["drawings"]:
            if drawing["id"] in selected_ids:
                images_to_analyze.append(drawing["base64"])
    else:
        images_to_analyze = [d["base64"] for d in session["drawings"][:5]]

    if not images_to_analyze:
        logger.error("No drawings to analyze")
        raise HTTPException(status_code=400, detail="No drawings to analyze")

    logger.info(f"Number of images to analyze: {len(images_to_analyze)}")

    # Load the operations analysis prompt
    try:
        prompt_file = "../data/prompts/operations_analysis.txt"
        if not os.path.exists(prompt_file):
            logger.warning(f"Prompt file not found, creating default: {prompt_file}")
            os.makedirs(os.path.dirname(prompt_file), exist_ok=True)
            default_prompt = """Ты инженер-технолог. Проанализируй предоставленные чертежи и определи список технологических операций.

ВСЕГДА используй следующий формат:

<think>
Твои рассуждения и анализ чертежей здесь...
Опиши какие операции нужны для изготовления деталей по чертежам.
</think>

ВЕРНИ ТОЛЬКО ТАБЛИЦУ ОПЕРАЦИЙ:

| Операция | Время (ч) | Стоимость |
|----------|-----------|-----------|
| Токарная обработка | 2.5 | 2500 |
| Фрезерная обработка | 1.5 | 1800 |
| Сверление отверстий | 0.5 | 800 |
| Шлифовка поверхностей | 1.0 | 1200 |

ВАЖНО:
1. Используй только табличный формат
2. Время в часах с точностью до 0.5
3. Стоимость в рублях
4. Минимум 2 операции, максимум 15
5. Учитывай сложность деталей на чертежах"""
            with open(prompt_file, "w", encoding="utf-8") as f:
                f.write(default_prompt)

        with open(prompt_file, "r", encoding="utf-8") as f:
            prompt = f.read()
        logger.info(f"Operations analysis prompt loaded successfully. Length: {len(prompt)}")
    except Exception as e:
        logger.error(f"Error loading operations analysis prompt: {e}")
        raise HTTPException(status_code=500, detail="Error loading operations analysis prompt")

    logger.info(f"Generating operations analysis from {len(images_to_analyze)} drawings...")

    result = await llama_client.generate(prompt, images_to_analyze)
    logger.info(f"Llama response received: {result}")
    if not result.get("success", False):
        error_msg = result.get("error", "Unknown error")
        logger.error(f"AI error: {error_msg}")
        logger.error(f"Full result: {result}")
        raise HTTPException(status_code=500, detail=f"AI error: {error_msg}")

    if not result.get("success", False):
        error_msg = result.get("error", "Unknown error")
        logger.error(f"AI error: {error_msg}")
        raise HTTPException(status_code=500, detail=f"AI error: {error_msg}")

    # Return the raw markdown response
    raw_response = result.get("response", "")
    logger.info(f"Operations analysis completed. Response length: {len(raw_response)}")

    return {
        "success": True,
        "analysis": raw_response,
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
        raise HTTPException(status_code=404, detail="Drawing not found")

    try:
        session["drawings"] = [d for d in session["drawings"] if d["id"] != drawing_id]
        logger.info(f"Drawing deleted: {drawing_to_delete['filename']}")

        return {"success": True, "message": "Drawing deleted", "remaining_drawings": len(session["drawings"])}
    except Exception as e:
        logger.error(f"Error deleting drawing: {e}")
        raise HTTPException(status_code=500, detail=f"Deletion error: {str(e)}")


@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    if session_id in sessions:
        del sessions[session_id]
        return {"success": True, "message": "Session deleted"}
    else:
        raise HTTPException(status_code=404, detail="Session not found")


@app.websocket("/ws/{session_id}")
async def websocket_chat(websocket: WebSocket, session_id: str):
    await websocket.accept()

    try:
        session = get_session(session_id)
    except HTTPException:
        await websocket.close(code=1008, reason="Session not found")
        return

    logger.info(f"WebSocket connected for session: {session_id}")

    try:
        while True:
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "content": "Invalid JSON format"})
                continue

            message_type = message.get("type")

            if message_type == "chat":
                user_message = message.get("text", "").strip()
                drawing_ids = message.get("drawing_ids", [])

                if not user_message:
                    await websocket.send_json({"type": "error", "content": "Empty message"})
                    continue

                session["chat_history"].append(
                    {
                        "role": "user",
                        "content": user_message,
                        "timestamp": datetime.now().isoformat(),
                        "drawing_ids": drawing_ids,
                    }
                )

                prompt = "You are an engineer with experience in analyzing drawings. Answer the user's question professionally and accurately."
                prompt += f"\n\nUser question: {user_message}\n"
                prompt += "Respond in Russian, be precise and professional."

                images_base64 = []
                if drawing_ids:
                    for drawing in session["drawings"]:
                        if drawing["id"] in drawing_ids:
                            images_base64.append(drawing["base64"])
                else:
                    images_base64 = [d["base64"] for d in session["drawings"][-3:]]

                await websocket.send_json({"type": "start_generation"})

                full_response = ""
                tables_found = []

                try:
                    async for chunk in llama_client.generate_stream(prompt, images_base64, session_id):
                        chunk_type = chunk.get("type")

                        if chunk_type == "token":
                            token = chunk.get("token", "")
                            full_response += token

                            await websocket.send_json({"type": "token", "token": token})

                        elif chunk_type == "complete":
                            parsed_data = chunk.get("parsed_data", {})

                            await websocket.send_json(
                                {
                                    "type": "parsed_data",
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
                                {"type": "error", "content": chunk.get("content", "Generation error")}
                            )
                            break

                except Exception as e:
                    logger.error(f"Error in stream generation: {e}")
                    await websocket.send_json({"type": "error", "content": f"Generation error: {str(e)}"})

            elif message_type == "stop_generation":
                await websocket.send_json({"type": "generation_stopped"})

            elif message_type == "ping":
                await websocket.send_json({"type": "pong", "timestamp": datetime.now().isoformat()})

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected for session: {session_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        try:
            await websocket.send_json({"type": "error", "content": f"Error: {str(e)}"})
        except:
            pass


llama_client = LlamaClient()
app.mount("/static", StaticFiles(directory="static"), name="static")

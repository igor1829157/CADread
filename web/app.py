from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
import os

app = FastAPI(title="CADread")

# Правильный путь - templates находится в той же папке что и app.py
templates = Jinja2Templates(directory="templates")

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    context = {
        "request": request,
        "title": "CAD Assistant v1.0",
    }
    return templates.TemplateResponse("index.html", context)

@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "CADread"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
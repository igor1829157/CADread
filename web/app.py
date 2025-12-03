import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

# Создаём экземпляр приложения FastAPI
app = FastAPI(title="CADread")

# Настраиваем место хранения шаблонов (папка templates)
templates = Jinja2Templates(directory="templates")


# Главный маршрут, который отдаёт HTML-страницу
@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    # Передаём в шаблон переменные, если они нужны
    context = {
        "request": request,
        "title": "CADread - Анализ чертежей",
        "message": "Добро пожаловать в систему анализа инженерных чертежей!",
    }
    return templates.TemplateResponse("index.html", context)

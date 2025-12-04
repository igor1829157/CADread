mod? infra

# Запуск FastAPI сервера через группу web
serve:
    uv run --group web \
    uvicorn web:app --host 0.0.0.0 --port 8000 --reload

# Очистка проекта
clean:
    rm -rf dist
    rm -rf */__pycache__
    rm -rf *.egg-info
    rm -rf .ruff_cache
    uv clean

# Установка зависимостей для разработки
dev:
    uv sync --group dev

# Форматирование кода
format:
    ruff format .

# Исправление кода
fix:
    ruff check . --fix

# Форматирование и исправление кода
lint: fix format

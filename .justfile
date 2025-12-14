mod? infra

# Запуск FastAPI сервера через группу web
serve PORT="8006":
    cd src; uv run \
    uvicorn app:app --host 0.0.0.0 --port {{PORT}} --reload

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
    ruff check . --fix --unsafe-fixes

# Форматирование и исправление кода
lint: fix format

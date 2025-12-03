# Показать все доступные команды (запускать просто `just`)
default:
    just --list --unsorted

# Запустить сервер разработки с горячей перезагрузкой
serve:
    cd web && uvicorn web:app --host 0.0.0.0 --port 8000 --reload --workers 2

# Остановить все процессы uvicorn
stop:
    pkill -f "uvicorn.*web:app" || true

# Проверить статус веб-сервера
status:
    pgrep -af "uvicorn.*web:app" || echo "Сервер не запущен"

# Показать логи веб-сервера (последние 50 строк)
logs:
    tail -n 50 nohup.out 2>/dev/null || echo "Файл логов отсутствует"

# Статус всех системных сервисов проекта
services-status:
    echo "=== Веб-сервер (uvicorn) ==="
    @just status
    echo "\n=== Модель (llama.cpp) ==="
    pgrep -af "llama-server" || echo "Не запущена"
    echo "\n=== ClickHouse ==="
    docker ps --filter "name=clickhouse" --format "table {{.Names}}\t{{.Status}}"
    echo "\n=== JupyterHub ==="
    systemctl is-active jupyterhub 2>/dev/null || echo "Неактивен"

# Обновить зависимости Python
deps:
    uv sync --all-extras

# Очистить кэши и временные файлы
clean:
    find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find . -type f -name "*.pyc" -delete 2>/dev/null || true
    rm -rf .pytest_cache .coverage htmlcov 2>/dev/null || true
    echo "Кэш очищен"

set dotenv-load := true

[windows]
set shell := ["powershell.exe", "-Command"]

export UV_SYSTEM_CERTS := "1"

# Установка / обновление зависимостей (uv)
deps:
    uv sync

# Линтинг проекта (ruff)
lint:
    uv run ruff check --fix

# Форматирование кода (ruff)
format:
    uv run ruff format

# Проверка типов (ty)
typecheck:
    uv run ty check --fix

# Тесты с покрытием
test:
    uv run pytest -q --cov=src

# Все проверки сразу
check: format
    uv run ruff check
    uv run ty check
    just test

# Установка git-хуков (prek)
hooks:
    prek install

# Локальный запуск CLI
run-local *args:
    uv run src/main.py {{args}}

# Сборка образа и запуск CLI в контейнере (данные и конфиг монтируются с хоста)
build:
    docker compose build checker

run *args:
    docker compose run --rm checker {{args}}

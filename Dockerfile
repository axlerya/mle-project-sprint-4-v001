# syntax=docker/dockerfile:1
# Сервис рекомендаций треков (FastAPI).
#
#   docker compose up --build        # см. compose.yaml и README
#
# Офлайн-данные (parquet) в образ не входят: при старте сервис читает их
# из /app/data/recsys, а если файлов нет, скачивает из S3 по ключам из
# окружения (S3_*, AWS_*). Ключи передаются только через окружение.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Зависимости отдельным слоем: пересобираются только при их изменении.
COPY requirements-service.txt .
RUN pip install -r requirements-service.txt

COPY alembic.ini recommendations_service.py ./
COPY migrations ./migrations
COPY service ./service
COPY src ./src

# Не root. Каталоги данных принадлежат пользователю app: тома,
# смонтированные поверх них, наследуют владельца при первом запуске.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p data/recsys data/service \
    && chown -R app:app data
USER app

EXPOSE 8000

# Первый старт может скачивать ~500 МБ из S3, отсюда длинный start-period.
HEALTHCHECK --interval=30s --timeout=5s --start-period=300s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); sys.exit(r.status != 200)"]

CMD ["uvicorn", "recommendations_service:app", "--host", "0.0.0.0", "--port", "8000"]

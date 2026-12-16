FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Сначала зависимости — чтобы они кэшировались между сборками
COPY main/dev/backend/requirements.txt main/dev/backend/requirements.txt
RUN pip install --no-cache-dir -r main/dev/backend/requirements.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 ca-certificates \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY main/dev/ main/dev/
WORKDIR /app/main/dev

# Railway передаёт порт в переменной PORT
CMD ["sh", "-c", "python -m uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

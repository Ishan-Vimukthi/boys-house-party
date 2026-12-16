FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN addgroup --system app && adduser --system --ingroup app app \
    && mkdir -p /data && chown -R app:app /app /data

USER app

ENV HOST=0.0.0.0 \
    PORT=8000 \
    DATABASE_PATH=/data/boys_house_party.sqlite3

VOLUME ["/data"]
EXPOSE 8000

CMD ["sh", "-c", "gunicorn --worker-class gthread --workers 1 --threads 32 --bind 0.0.0.0:${PORT} app:app"]

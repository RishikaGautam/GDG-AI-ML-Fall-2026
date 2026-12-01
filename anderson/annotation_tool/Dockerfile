# DebateLens annotation tool: one container serving the API, the built website and the audio.
FROM node:20-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg sqlite3 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir -U yt-dlp
COPY annot/ annot/
COPY --from=web /web/dist web/dist
ENV ANNOT_DB=/data/annotations.db \
    ANNOT_DATA_DIR=/data/media \
    ANNOT_AUTH=1 \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8000
# One worker: SQLite + the in-process download queue expect a single process.
CMD ["uvicorn", "annot.app:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1"]

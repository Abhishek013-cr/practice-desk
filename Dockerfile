# Practice Desk - one image for the API (also serving the built React app) and the worker.
# Stage 1: build the frontend
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build

# Stage 2: Python runtime (CPU only)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    FRONTEND_DIST=/app/frontend_dist HF_HOME=/app/.models FASTEMBED_CACHE_PATH=/app/.models/fastembed
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist /app/frontend_dist
# download OCR + embedding models at build time so the first job does not wait (and works offline)
RUN python -c "from app.extraction import ocr; ocr.warm_up()" && \
    python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/app/.models/fastembed')"
RUN useradd -m -u 1000 app && chown -R app /app
USER app
EXPOSE 8000
# ROLE=api | worker | all (all = api + worker in one container, for single-service free hosting)
ENV ROLE=all PORT=8000
CMD ["sh", "/app/start.sh"]

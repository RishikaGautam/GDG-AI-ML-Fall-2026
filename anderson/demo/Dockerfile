# DebateLens demo with our trained model, CPU only. Build from the repo root (docker-compose.yml does this),
# because the server imports the model code from tyler/.
#   docker compose up --build        then open http://localhost:8100

# 1. Build the web app
FROM node:22-slim AS web
WORKDIR /web
COPY anderson/demo/web/package.json anderson/demo/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY anderson/demo/web/ ./
RUN npm run build

# 2. Python server
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf
# CPU-only torch (the default wheel would pull in ~2 GB of CUDA libraries). Versions match training.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 torchaudio \
 && pip install transformers==5.22.2 numpy pandas soundfile fastapi uvicorn
# The model builds WavLM from Hugging Face before loading our weights over it: download it now
# so the container needs no internet at run time.
RUN python -c "from transformers import AutoModel; AutoModel.from_pretrained('microsoft/wavlm-base-plus')"
ENV HF_HUB_OFFLINE=1

WORKDIR /app
COPY tyler/model.py tyler/data.py tyler/infer.py tyler/
COPY anderson/demo/server anderson/demo/server
COPY --from=web /web/dist anderson/demo/web/dist

WORKDIR /app/anderson/demo
ENV HOST=0.0.0.0 PORT=8100 DEMO_SCORER=tyler DEMO_CKPT=/models/best.pt DEMO_DEVICE=cpu
EXPOSE 8100
CMD ["python", "-m", "server"]

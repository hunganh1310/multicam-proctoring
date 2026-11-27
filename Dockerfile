# ---- Build frontend ----
FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

# ---- Backend + mô hình ----
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/requirements.txt .
# PyTorch bản CPU (nhẹ hơn nhiều so với bản CUDA mặc định)
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchvision \
    && pip install --no-cache-dir -r requirements.txt
COPY backend/ .
RUN python scripts/download_models.py
COPY --from=web /web/dist /app/frontend/dist
ENV PROCTOR_FRONTEND_DIST=/app/frontend/dist \
    PROCTOR_DATA_DIR=/data \
    PYTHONUNBUFFERED=1
EXPOSE 8443
CMD ["sh", "-c", "python -m app.seed && python run.py"]

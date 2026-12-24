# ---- Build frontend ----
FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

# ---- Backend + mô hình ----
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libegl1 libgles2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/requirements.txt .
# PyTorch bản CPU (nhẹ hơn nhiều so với bản CUDA mặc định)
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 torchvision==0.29.2 \
    && pip install --no-cache-dir -r requirements.txt
COPY backend/ .
RUN python scripts/download_models.py
COPY --from=web /web/dist /app/frontend/dist
ENV PROCTOR_FRONTEND_DIST=/app/frontend/dist \
    PROCTOR_DATA_DIR=/data \
    PYTHONUNBUFFERED=1
# 8000: HTTP sau Caddy khi APP_ENV=production; 8443: HTTPS tự ký cho chế độ Demo LAN
EXPOSE 8000 8443
# Không seed ở đây: production không tạo tài khoản demo. Chế độ LAN seed trong docker-compose.yml.
CMD ["python", "run.py"]

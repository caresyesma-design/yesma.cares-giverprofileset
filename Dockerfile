# 只用 Chromium。同步腳本只開 chromium，不裝 Firefox 與 WebKit。
FROM python:3.12-slim-bookworm

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
ENV HOST=0.0.0.0
ENV PORT=8080

COPY backend/requirements.txt /app/backend/requirements.txt
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 libglib2.0-0 libgl1 libgomp1 \
 && pip install --no-cache-dir -r /app/backend/requirements.txt \
 && playwright install --with-deps chromium \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/* /root/.cache /tmp/*

COPY backend /app/backend
COPY frontend/static /app/frontend/static
COPY scripts /app/scripts

# 上傳檔與本機備援資料庫寫在容器磁碟。容器重建後這些檔案不會保留。
RUN mkdir -p /app/frontend/static/uploads/certs /app/frontend/static/uploads/contracts

WORKDIR /app/backend
EXPOSE 8080

CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]

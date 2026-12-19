FROM node:24-bookworm-slim AS frontend-build

WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime

ARG SIM_APP_VERSION=1.0.0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    PIP_NO_CACHE_DIR=1 \
    SIM_APP_VERSION=${SIM_APP_VERSION}

WORKDIR /app

RUN groupadd --gid 1000 sim \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin sim \
    && mkdir -p /app/data \
    && chown -R sim:sim /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY --from=frontend-build /build/dist ./frontend/dist
COPY LICENSE THIRD_PARTY_NOTICES.md README.md ./

USER sim
EXPOSE 8000
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]

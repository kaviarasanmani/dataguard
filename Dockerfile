# Multi-stage Dockerfile for DataGuard REST API & CLI
FROM python:3.12-slim AS builder

WORKDIR /build
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/

RUN pip install --upgrade pip && \
    pip wheel --wheel-dir /wheels ".[api,postgres]"

FROM python:3.12-slim AS runtime

RUN groupadd --gid 1000 dataguard && \
    useradd --uid 1000 --gid dataguard --create-home dataguard

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATAGUARD_DB_URL=sqlite:///./.dataguard/dataguard.db

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels "dataguard[api,postgres]" && \
    rm -rf /wheels

COPY configs/ ./configs/
COPY datasets/ ./datasets/

RUN mkdir -p /app/.dataguard /app/reports && \
    chown -R dataguard:dataguard /app

USER dataguard
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["dataguard", "serve", "--host", "0.0.0.0", "--port", "8000"]

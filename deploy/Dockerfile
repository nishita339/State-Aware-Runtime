# Multi-stage Dockerfile for State-Aware Durable Runtime Server
FROM python:3.11-slim as builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY research/verisense/src/ ./research/verisense/src/

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir . && \
    pip install --no-cache-dir fastapi uvicorn[standard] websockets aiofiles

# Production Runtime Image
FROM python:3.11-slim as runtime

WORKDIR /app

# Security: Create non-privileged service user
RUN groupadd -r verisense && useradd -r -g verisense -s /bin/false verisense

# Copy installed packages from builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

COPY pyproject.toml README.md ./

# Create data directories with appropriate permissions
RUN mkdir -p /app/state /app/logs /app/workspace && \
    chown -R verisense:verisense /app

USER verisense

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    VERISENSE_HOST=0.0.0.0 \
    VERISENSE_PORT=8000 \
    VERISENSE_WORKERS=4 \
    VERISENSE_STORAGE_DIR=/app/state \
    VERISENSE_LOG_DIR=/app/logs \
    VERISENSE_WORKSPACE_DIR=/app/workspace

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

ENTRYPOINT ["uvicorn", "state_aware_runtime.server.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]

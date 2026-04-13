FROM python:3.12-slim-bookworm AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/agent-router.db \
    EMBED_PROVIDER=onnx_local \
    EMBED_MODEL_PATH=/opt/app/models/bge-small-en-v1.5 \
    SEED_DEFAULT_CATALOG=true \
    LOG_FORMAT=json

RUN groupadd --gid 10001 app && useradd --uid 10000 --gid 10001 --create-home app

# Install uv from the default package index.
RUN python -m pip install --no-cache-dir uv
# Create SQLite data volume mount point with correct ownership.
RUN mkdir -p /data /opt/app && chown 10000:10001 /data /opt/app

USER 10000
COPY --chown=10000:10001 . /opt/app
WORKDIR /opt/app
RUN uv sync --frozen --no-dev

ARG DOWNLOAD_EMBED_MODEL=true
RUN if [ "$DOWNLOAD_EMBED_MODEL" = "true" ]; then \
      .venv/bin/python scripts/download_model.py; \
    fi

FROM build AS test

WORKDIR /opt/app
# Add dev dependencies (pytest, coverage, etc.) into the inherited venv.
RUN uv sync --frozen
RUN .venv/bin/pytest -v \
    --cov-report=term \
    --cov-report=html \
    --cov-report=xml:coverage.xml \
    --cov=agent_router

FROM build AS run

WORKDIR /opt/app
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s --retries=3 \
  CMD .venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')" || exit 1
CMD [".venv/bin/uvicorn", "agent_router.main:app", "--host", "0.0.0.0", "--port", "8080"]

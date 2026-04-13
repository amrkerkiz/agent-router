FROM python:3.12-slim
WORKDIR /app
# Install uv from the default package index.
RUN python -m pip install --no-cache-dir uv
# Application code
COPY pyproject.toml uv.lock ./
COPY agent_router/ ./agent_router/
COPY migrations/ ./migrations/
COPY alembic.ini ./
# Project source is present before uv installs the local package.
RUN uv sync --frozen --no-dev
RUN mkdir -p /data
VOLUME ["/data"]
ENV DB_PATH=/data/agent-router.db \
    SEED_DEFAULT_CATALOG=true
# Local dev port (NB: production uses port 8080 via the root Dockerfile and deployment manifest)
EXPOSE 3721

# gunicorn manages worker lifecycle; uvicorn workers handle async
CMD ["uv", "run", "gunicorn", "-w", "1", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:3721", "--timeout", "30", "--graceful-timeout", "10", "--access-logfile", "-", "agent_router.main:app"]

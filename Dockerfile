FROM python:3.12-slim-bullseye AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --gid 10001 app && useradd --uid 10000 --gid 10001 --create-home app

# Install uv via pip pointed explicitly at the Walmart PyPI mirror.
ARG PIP_INDEX_URL=https://pypi.ci.artifacts.walmart.com/artifactory/api/pypi/external-pypi/simple
ARG PIP_TRUSTED_HOST=pypi.ci.artifacts.walmart.com
RUN python -m pip install --index-url ${PIP_INDEX_URL} --trusted-host ${PIP_TRUSTED_HOST} uv
# Create SQLite data volume mount point with correct ownership.
RUN mkdir -p /data && chown 10000:10001 /data

USER 10000
COPY . /opt/app
WORKDIR /opt/app
# pyproject.toml [tool.uv] configures the Walmart PyPI mirror.
RUN uv sync --frozen --no-dev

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
ENV DB_PATH=/data/agent-router.db
EXPOSE 8080
CMD [".venv/bin/uvicorn", "agent_router.main:app", "--host", "0.0.0.0", "--port", "8080"]

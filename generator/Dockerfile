# syntax=docker/dockerfile:1
# Build from the repo root:  docker build -f generator/Dockerfile -t <user>/grover-event-generator .

ARG PYTHON_IMAGE=python:3.12-slim

# ---------- build: resolve from the workspace lockfile, install only this member ----------
FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src

# Dependencies first (cached layer): only manifests + lockfile.
COPY pyproject.toml uv.lock README.md ./
COPY generator/pyproject.toml generator/pyproject.toml
COPY pipeline/pyproject.toml pipeline/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package event-generator --no-install-workspace

COPY generator/ generator/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package event-generator --no-editable

# ---------- runtime: just the venv, non-root ----------
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="grover-event-generator" \
      org.opencontainers.image.description="Writes 2-16 KB NDJSON rental-lifecycle event files to S3 (dt=YYYY-MM-DD prefixes)" \
      org.opencontainers.image.source="https://github.com/IliaOzhmegov/s3-snowflake-event-ingestion"

RUN useradd --create-home --uid 10001 app
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1
USER 10001
WORKDIR /home/app

ENTRYPOINT ["event-generator"]

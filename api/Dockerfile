# syntax=docker/dockerfile:1

FROM node:22-alpine AS overlay_builder

WORKDIR /overlay

COPY api/overlay/package.json api/overlay/package-lock.json api/overlay/.npmrc /overlay/
RUN npm ci

COPY api/overlay/ /overlay/

RUN npm run build

# Smoke-check: ensure overlay artifact exists and is non-empty
RUN test -s /overlay/dist/overlay.html


FROM python:3.15-slim AS api_builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --only-group api


FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Install nginx for reverse proxy
RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx \
    && rm -rf /var/lib/apt/lists/*

COPY --from=api_builder /app/.venv /app/.venv
COPY api/ /app/api
COPY api/docker-entrypoint.sh /app/docker-entrypoint.sh

# OBS overlay (single-file HTML built by overlay_builder)
RUN mkdir -p /app/overlay
COPY --from=overlay_builder /overlay/dist/overlay.html /app/overlay/index.html

# nginx config lives in this folder
RUN mv /app/api/nginx.conf /etc/nginx/nginx.conf

RUN chmod +x /app/docker-entrypoint.sh

RUN adduser --disabled-password --gecos '' appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 80

CMD ["/app/docker-entrypoint.sh"]

# syntax=docker/dockerfile:1

FROM node:26-alpine AS overlay_builder

WORKDIR /overlay

COPY api/overlay/package.json api/overlay/package-lock.json /overlay/
RUN npm ci

COPY api/overlay/ /overlay/

RUN npm run build

# Smoke-check: ensure overlay artifact exists and is non-empty
RUN test -s /overlay/dist/overlay.html


FROM node:26-alpine AS miniapp_builder

WORKDIR /miniapp

COPY api/miniapp/package.json api/miniapp/package-lock.json /miniapp/
RUN npm ci

COPY api/miniapp/ /miniapp/

RUN npm run build

# Smoke-check: ensure Mini App fallback page exists and is non-empty
RUN test -s /miniapp/build/index.html


FROM python:3.15-slim AS python_builder

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-default-groups --group api --group bot


FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# nginx reverse proxy, curl for healthcheck, ffmpeg/ImageMagick for media import
RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx curl ffmpeg imagemagick \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --gid 1000 appuser \
    && adduser --disabled-password --gecos '' --uid 1000 --gid 1000 appuser \
    && mkdir -p /app/overlay /app/miniapp \
    && chown appuser:appuser /app /app/overlay /app/miniapp

COPY --chown=appuser:appuser --from=python_builder /app/.venv /app/.venv
COPY --chown=appuser:appuser api/ /app/api
COPY --chown=appuser:appuser bot/ /app/bot
COPY --chown=appuser:appuser core/ /app/core
ARG GUEST_PAYMENTS_NAMES_URL=https://raw.githubusercontent.com/mdanina/nen-imena-dataset/refs/heads/main/data/names.csv
RUN curl -fsSL --retry 3 "$GUEST_PAYMENTS_NAMES_URL" -o /app/core/services/guest_payments/names.csv \
    && test -s /app/core/services/guest_payments/names.csv \
    && chown appuser:appuser /app/core/services/guest_payments/names.csv
COPY --chown=appuser:appuser docker-entrypoint.sh /app/docker-entrypoint.sh

# OBS overlay (single-file HTML built by overlay_builder)
COPY --chown=appuser:appuser --from=overlay_builder /overlay/dist/overlay.html /app/overlay/index.html

# Admin Mini App (SvelteKit SPA static build)
COPY --chown=appuser:appuser --from=miniapp_builder /miniapp/build /app/miniapp

# DJ controller page (static, no build step)
COPY --chown=appuser:appuser api/pads/ /app/pads

# nginx config lives in the api folder
RUN mv /app/api/nginx.conf /etc/nginx/nginx.conf

RUN chmod +x /app/docker-entrypoint.sh

USER appuser

EXPOSE 80

CMD ["/app/docker-entrypoint.sh"]

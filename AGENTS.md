# AGENTS.md

## Project Overview

Party contests Telegram bot with a FastAPI backend. The API owns the database and all business data; the bot communicates with it exclusively over HTTP. The API also serves an OBS overlay and a WebSocket-controlled Spotify player.

## Tech Stack

- **Python 3.15** only (`requires-python = ">=3.15"`, `.python-version`, Docker `python:3.15-slim`). Do not add compatibility code for older Python versions.
- **uv** for dependency management and locking (`pyproject.toml`, `uv.lock`). There are no `requirements.txt` files.
- Bot: aiogram v3, requests, qrcode.
- API: FastAPI, SQLAlchemy 2.x, Alembic, psycopg (PostgreSQL) / SQLite, httpx, uvicorn.
- Tests: pytest, pytest-asyncio.
- Overlay (`api/overlay/`): TypeScript, esbuild, sass, Vitest, jsdom, managed with npm.

## Repository Layout

- `api/` – FastAPI application. Entrypoint: `api/main.py` (`create_app()` in `api/app.py`). Routers: `api/app.py`, `api/photos.py`, `api/slot.py`, `api/vouchers.py`, `api/voucher_messages.py`, `api/spotify_oauth.py`, `api/spotify_playlist.py`. DB layer: `api/db.py`, `api/db_sa.py`.
- `api/alembic/` – Alembic migrations; `api/db.py::init_db()` runs `upgrade head` automatically.
- `api/overlay/` – OBS overlay sources, build tooling and Vitest tests. Build output is `dist/overlay.html`.
- `bot/` – aiogram bot. Entrypoint: `bot/main.py`. HTTP API client: `bot/api_repos.py`. Routers, middlewares, schedulers and integrations live in subpackages.
- `bot/plugins/contests/` – contest plugins; `bot/plugins/system/` – non-contest features (photos, player, tracks).
- `tests/` – pytest suite split into `tests/api/` and `tests/bot/`. Shared fixture `db` creates an in-memory SQLite database.
- `scripts/export_openapi.py` – exports the FastAPI OpenAPI schema.
- `openapi.json` – tracked schema artifact; `tests/api/test_openapi_sync.py` fails if it is stale.
- `compose.yaml`, `api/Dockerfile`, `bot/Dockerfile` – Docker setup. Both images build from the repository root context because they share `pyproject.toml` and `uv.lock`.

## Common Commands

```bash
# Install all dependency groups with Python 3.15
uv sync

# Run the test suite
uv run pytest -q

# Regenerate OpenAPI schema after API route/schema changes
uv run python scripts/export_openapi.py --out openapi.json

# Run services locally
uv run python -m api.main
uv run python -m bot.main

# Overlay
cd api/overlay
npm ci
npm test
npm run build

# Docker (context must be repository root)
docker build -f api/Dockerfile .
docker build -f bot/Dockerfile .
```

## Dependencies and Lockfile

`pyproject.toml` uses PEP 735 dependency groups:

- `api` – backend/runtime dependencies for the API image.
- `bot` – bot runtime dependencies.
- `dev` – test dependencies.

Add dependencies to the correct group, then refresh the lockfile:

```bash
uv add --group api <package>
uv add --group bot <package>
uv add --group dev <package>
uv lock
```

Do not move service dependencies into `[project].dependencies`: Docker builds use `uv sync --locked --only-group api|bot`, which installs only the selected group. Keep the `api` and `bot` groups isolated so each image stays minimal.

Docker images use uv only in builder stages; the final images contain only `/app/.venv` (no uv). The overlay build uses `npm ci` with `package-lock.json`; `api/overlay/.npmrc` sets `legacy-peer-deps=true` because sass 2 conflicts with Vite's declared peer range.

## Runtime Configuration

Copy `.env.example` to `.env` and fill values. Main variables:

- `BOT_TOKEN`, `ADMIN_ID` – Telegram bot token and admin Telegram user ID.
- `BOT_API_TOKEN` – shared API token; API requests use `Authorization: Bearer <token>` or `X-API-Token: <token>`. WebSocket `/ws/player` also accepts `?token=<token>`.
- `DB_PATH`, `DATABASE_URL` – SQLite path or PostgreSQL URL (`postgresql+psycopg://...`).
- `API_BASE_URL` – API address used by the bot (default `http://127.0.0.1:8080`; Compose sets `http://api:8080`).
- `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` – optional Spotify integration.

API auth middleware protects endpoints except documented public routes (for example `/health`). Never commit `.env` or secrets.

## Architecture Notes

- The bot must not access the database directly; use `bot/api_repos.py` and the HTTP API.
- API models/repositories live in `api/db_sa.py`. Schema changes require a new Alembic revision under `api/alembic/versions/` and, when API routes/schemas change, regenerated `openapi.json`.
- Contest plugins are auto-discovered by `bot/plugins/loader.py` from `bot/plugins/contests/<plugin>/plugin.py`, which must export a `Plugin` class implementing `ContestPlugin` (`bot/plugins/interfaces.py`): `name`, `slug`, `register_user`, `register_admin`, `user_menu_button`, `admin_menu_button`. Callback data must use the `<slug>:` prefix.
- System plugins live under `bot/plugins/system/<plugin>/plugin.py` and export `Plugin` implementing `SystemPlugin`. Optional hooks: `register_group(router)` and `start(bot)` returning a background `asyncio.Task`.
- Existing Python modules commonly start with `from __future__ import annotations`; preserve surrounding style and conventions.

## Testing Notes

- Run `uv run pytest -q` before finishing changes.
- `tests/api/test_openapi_sync.py` compares a canonical fingerprint of `openapi.json` with `create_app().openapi()`; regenerate the file if it fails after intentional API changes.
- Tests use an injected in-memory DB fixture and fakes; avoid requiring real Telegram, Spotify or network access.
- One timing-sensitive test in `tests/bot/test_vouchers_sync.py` has been observed to flake; rerun before treating a failure as a regression.
- No linter or type checker is configured. For overlay changes, run `npm test` and `npm run build` in `api/overlay/`.

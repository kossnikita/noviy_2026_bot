# AGENTS.md

## Project Overview

Party contests Telegram bot with a FastAPI backend. A single Python process (`core/runtime.py`, entrypoint `python -m core.runtime`) runs uvicorn (FastAPI), aiogram polling and schedulers in one event loop. The bot accesses the database directly through the shared `core/` services; the HTTP API is kept for the OBS overlay, Spotify OAuth and external clients. The API also serves the OBS overlay and a WebSocket-controlled Spotify player. Nginx runs as a separate process in the same container.

## Tech Stack

- **Python 3.15** only (`requires-python = ">=3.15"`, `.python-version`, Docker `python:3.15-slim`). Do not add compatibility code for older Python versions.
- **Node.js 26 LTS** for frontend build tooling only (`.node-version`, Docker `node:26-alpine`); no Node in the runtime image.
- **uv** for dependency management and locking (`pyproject.toml`, `uv.lock`). There are no `requirements.txt` files.
- Bot: aiogram v3, requests, qrcode.
- API: FastAPI, SQLAlchemy 2.x, Alembic, psycopg (PostgreSQL) / SQLite, httpx, uvicorn.
- Tests: pytest, pytest-asyncio.
- Overlay (`api/overlay/`): SvelteKit 3 SPA (`ssr = false`, `@sveltejs/adapter-static`, `paths.base = '/overlay'`), Svelte 5, TypeScript, plain CSS, Vitest, jsdom, managed with npm; static output in `build/` (served by nginx at `/overlay/`), runtime config at `/app/overlay/config.js`; Node only at build time.
- Admin Mini App (`api/miniapp/`): SvelteKit 3 SPA (`ssr = false`, `@sveltejs/adapter-static`), Svelte 5, TypeScript, Vitest, managed with npm; static output in `build/`, Node only at build time.

## Repository Layout

- `core/` – shared database/services layer:
  - `core/models.py`, `core/db.py` (engine, transactions, keyed locks), `core/constants.py`, `core/errors.py`, `core/security.py`, `core/env.py`, `core/logging_config.py`.
  - `core/media_processing.py` – ffmpeg/ImageMagick media processing per `td-ws-contract.md`; `core/storage.py` – local/S3 storage backends for processed media.
  - `core/services/td.py` – TouchDesigner event journal/state/commands service and `TdEventBus`; `api/ws_td.py` – `/ws/td` WebSocket endpoint; `api/ws_pads.py`, `api/pads_hub.py` – DJ pads `/ws/pads` endpoint and its in-memory relay to `/ws/td`.
  - `core/services/` – domain services split by aggregate: `users.py`, `chats.py`, `blacklist.py`, `settings.py`, `admin.py`, `api_tokens.py`, `tracks.py`, `outbox.py`, `vouchers.py`, `voucher_messages.py`, `photos.py`, `prizes.py`, plus shared `common.py`; `core/services/guest_payments/` is a package with the collection/participant service (`collections.py`), the scoped payment DB service (`service.py`), pure fee/statement/matching helpers, and `GuestPaymentsWorkflowService` (`workflow.py`). `core/services/__init__.py` is the public facade.
  - `core/player/` – shared player package: `state.py` (playback state), `broadcast.py` (WebSocket queue/clients), `spotify.py` (serialized Spotify sync/actions), `service.py` (`PlayerService`).
  - `core/bootstrap.py`, `core/startup.py`, `core/migrations.py`, `core/context.py` (`Services` container + wiring), `core/spotify_store.py`, `core/spotify_playlist.py`, and the composition root `core/runtime.py`.
- `api/` – FastAPI application. Entrypoint: `api/main.py` (API-only standalone); `create_app()` in `api/app.py` (accepts ready `db`, `services`, `player` or creates defaults). Cross-cutting layers: `api/deps.py` (FastAPI dependencies), `api/auth.py` (API token + Telegram initData for `/miniapp`, active admin check), `api/miniapp_auth.py`, `api/miniapp_api/` (Mini App router package: `home.py`, `users.py`, `tracks.py`, `finance.py`, `api_tokens.py`), `api/errors.py`, `api/lifespan.py`, `api/schemas.py`. Route modules: `api/users.py`, `api/chats.py`, `api/blacklist.py`, `api/settings.py`, `api/tracks.py`, `api/player.py`, `api/ws_player.py`, `api/health.py`, `api/photos.py`, `api/slot.py`, `api/vouchers.py`, `api/voucher_messages.py`, `api/spotify_oauth.py`. Database engine/helpers live in `core/db.py`, models in `core/models.py`.
- `api/alembic/` – Alembic migrations; startup runs `upgrade head` with a migration lock (Postgres advisory lock / SQLite file lock) and bootstrap once.
- `api/overlay/` – OBS overlay sources (SvelteKit SPA). Build output is `build/` (served by nginx at `/overlay/`); runtime configuration is generated at `/app/overlay/config.js`; tests live in `src/lib/**/*.test.ts`.
- `api/miniapp/` – admin Mini App sources (SvelteKit SPA). Build output is `build/` (served by nginx at `/miniapp/`); API routes are under `/api/miniapp/` and require Telegram WebApp `initData` (`X-Telegram-Init-Data`), admin check via `users.is_admin`.
- `api/pads/index.html` – DJ controller page served by nginx at `/pads/`: Web MIDI to `/api/ws/pads`; on a local page (`file://`/`localhost`) it also holds a direct `ws://` channel to a TD Web Server DAT, preferring it for sends and keeping `/api/ws/pads` as hot standby (see `td-ws-contract.md` section 7). Plain HTML, no build step.
- `bot/` – aiogram bot. Entrypoint: `bot/main.py` (standalone bot) / `bot/app.py` factories; `bot/commands.py`, `bot/tasks.py`, `bot/config.py`, `bot/state_timeouts.py`. `bot/context.py` holds `BotContext` with core services. Routers, middlewares, schedulers, integrations and `bot/utils/` live in subpackages.
- `bot/plugins/contests/` – contest plugins; `bot/plugins/system/` – non-contest features (photos, player, tracks). Tracks plugin is split into `plugin.py`, `user_handlers.py`, `admin_handlers.py`, `ui.py`, `states.py`, `access.py`, schedulers; admin bot router is a package (`bot/routers/admin/`).
- `tests/` – pytest suite split into `tests/api/`, `tests/bot/`, and `tests/core/`. Shared fixture `db` creates an in-memory SQLite database.
- `scripts/export_openapi.py` – exports the FastAPI OpenAPI schema.
- `openapi.json` – tracked schema artifact; `tests/api/test_openapi_sync.py` fails if it is stale.
- `Dockerfile`, `docker-entrypoint.sh`, `compose.yaml` – Docker setup. One application image contains `api/`, `bot/`, `core/`, overlay, DJ pads, admin Mini App static build and nginx; Compose runs one `app` service plus `postgres`. Node is used only in builder stages.

## Common Commands

```bash
# Install all dependency groups with Python 3.15
uv sync

# Run linter and type checker
uv run ruff check .
uv run ty check

# Run the test suite
uv run pytest -q

# Regenerate OpenAPI schema after API route/schema changes
uv run python scripts/export_openapi.py --out openapi.json

# Run services locally
uv run python -m core.runtime   # API + bot + migrations in one process
uv run python -m api.main       # API only
uv run python -m bot.main       # bot only

# Overlay
cd api/overlay
npm ci
npm test
npm run check
npm run build

# Admin Mini App
cd api/miniapp
npm ci
npm test
npm run check
npm run build

# Docker (context must be repository root)
docker build -f Dockerfile .
docker compose up -d --build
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

Do not move service dependencies into `[project].dependencies`: Docker builds use `uv sync --locked --no-default-groups --group api --group bot`, which installs both runtime groups into the single image. Keep the `api` and `bot` groups isolated so standalone installations remain minimal.

Docker images use uv only in builder stages; the final image contains only `/app/.venv` (no uv). Frontend builds use Node.js 26 LTS (`node:26-alpine`) and `npm ci` with committed `package-lock.json` files; no Node runtime is included in the final image.

## Runtime Configuration

Copy `.env.example` to `.env` and fill values. Main variables:

- `BOT_TOKEN`, `ADMIN_ID` – Telegram bot token and bootstrap admin Telegram user ID (validated by `core.runtime`). Any `/start` from `ADMIN_ID` sets `users.is_admin=True`; runtime admin permissions are checked only by `users.is_admin` (managed via `/users` API).
- `MINI_APP_URL` – optional explicit HTTPS URL of the admin Mini App; if unset derived as `<PUBLIC_BASE_URL>/miniapp/` when `PUBLIC_BASE_URL` is HTTPS. Static files are served by nginx at `/miniapp/`; API uses `X-Telegram-Init-Data` validated with `BOT_TOKEN`.
- `BOT_API_TOKEN` – shared token for the external HTTP API/overlay/WebSocket; API requests use `Authorization: Bearer <token>` or `X-API-Token: <token>`. The bot does not use it.
- `PADS_TOKEN` – send-only token of the DJ pads WebSocket `/ws/pads`; empty disables the endpoint.
- `DB_PATH`, `DATABASE_URL` – SQLite path or PostgreSQL URL (`postgresql+psycopg://...`). Compose uses PostgreSQL.
- `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI` – optional Spotify integration.
- `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_API_BASE_URL`, `TELEGRAM_LOCAL_DATA_DIR` – local Bot API server (`telegram-bot-api` compose service) used by the bot; `STORAGE_BACKEND=local|s3`, `PUBLIC_BASE_URL` and `S3_*` configure processed-media storage (S3 URLs are presigned GET links, default TTL 24h via `S3_PRESIGN_TTL_SECONDS`) and absolute `/media/` links; TouchDesigner connects to `/ws/td`.
- `DATA_DIR`, `PHOTOS_DIR` – optional data/photos directories (defaults `/app/data`, `/app/data/img`; shared volume `/app/data`).

API auth middleware protects endpoints except documented public routes (for example `/health`). Never commit `.env` or secrets.

## Architecture Notes

- Bot handlers, plugins and schedulers use core services through `BotContext` (`bot/context.py`) and wrap blocking DB/network calls in `asyncio.to_thread`. Do not add HTTP calls from bot code to the internal API.
- All multi-step mutations go through core services in transactions with DB constraints and keyed locks (`Db.run_tx`, `app_locks`); for SQLite WAL/foreign_keys/busy_timeout are enabled. External API routes are thin `Depends`-injected wrappers over the same services.
- Async Telegram effects use the durable outbox (`delivery_jobs`) with leases; voucher DM delivery, message cleanup and tracks-close announcements are claimed and retried idempotently.
- Models live in `core/models.py`, database helpers in `core/db.py`. Schema changes require a new Alembic revision under `api/alembic/versions/` and, when API routes/schemas change, regenerated `openapi.json`.
- `PlayerService` (`core/player/service.py`) is shared by FastAPI WebSocket/HTTP and the bot. State changes are protected by a short asyncio lock; state snapshots are broadcast through a single ordered queue with monotonic versions; Spotify operations are serialized under a sync lock and reload playlists via `asyncio.to_thread`. Supports both async (httpx) and sync Spotify clients via `SpotifyCoordinator._call`.
- Contest plugins are auto-discovered by `bot/plugins/loader.py` from `bot/plugins/contests/<plugin>/plugin.py`, which must export a `Plugin` class implementing `ContestPlugin` (`bot/plugins/interfaces.py`): `name`, `slug`, `register_user`, `register_admin`, `user_menu_button`, `admin_menu_button`. Callback data must use the `<slug>:` prefix.
- System plugins live under `bot/plugins/system/<plugin>/plugin.py` and export `Plugin` implementing `SystemPlugin`; they may accept `BotContext` in `__init__`. Optional hooks: `register_group(router)` and `start(bot)` returning a background `asyncio.Task`.
- Existing Python modules commonly start with `from __future__ import annotations`; preserve surrounding style and conventions.

## Testing Notes

- Run `uv run pytest -q` before finishing changes.
- `tests/api/test_openapi_sync.py` compares a canonical fingerprint of `openapi.json` with `create_app().openapi()`; regenerate the file if it fails after intentional API changes.
- Tests use injected in-memory SQLite fixtures and fakes; avoid requiring real Telegram, Spotify or network access. Concurrency tests use temporary file-backed SQLite databases.
- Run `uv run ruff check .` and `uv run ty check` along with the test suite. For overlay changes, run `npm test`, `npm run check` and `npm run build` in `api/overlay/`; for Mini App changes, run `npm test`, `npm run check` and `npm run build` in `api/miniapp/`.

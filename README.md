# Party Contests Telegram Bot

Modular Telegram bot for party contests with admin panel and drop-in contest plugins.

The Telegram bot, FastAPI backend, OBS overlay API and WebSocket player run in a single Python process (`core.runtime`) and share one database through the `core/` layer. Nginx is the only additional process in the container and serves the overlay, DJ pads page, admin Mini App and uploaded photos.

## Features

- Admin panel with stats and broadcast
- SQLite for local development, PostgreSQL in Docker Compose
- Modular contest plugins (user + admin UI)
- Works in private chats and group chats
- Shared OBS overlay and WebSocket-controlled Spotify player
- Env-configured: token, admin ID, DB URL/path, API token

## Quick Start

1) Create .env from template and fill values:

    ```bash
    cp .env.example .env
    ```

    Set:

    - `BOT_TOKEN` – Telegram bot token
    - `ADMIN_ID` – numeric Telegram user ID used to bootstrap the first admin: any `/start` from this user sets `users.is_admin=True`. All runtime admin checks use only `users.is_admin`; additional admins are managed via `/users` API
    - `DB_PATH` – path to SQLite DB (default: database.sqlite3)
    - `BOT_API_TOKEN` – shared token for external API/overlay/WebSocket clients
    - `EVENT_TIMEZONE` – optional timezone for parsing admin-entered track close times (default: `UTC`, e.g. `Europe/Moscow`)
    - `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` – Telegram API credentials for the local Bot API server (https://my.telegram.org)
    - `TELEGRAM_API_BASE_URL` – local Bot API URL used by the bot (default: `http://telegram-bot-api:8081`)
    - `TELEGRAM_LOCAL_DATA_DIR` – shared directory where the local Bot API stores downloaded files (default: `/app/data/telegram-bot-api`)
    - `STORAGE_BACKEND` – `local` (default, serves processed media from `/img/`) or `s3` (Garage/S3-compatible; configure `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_REGION`, `S3_PUBLIC_BASE_URL`, `S3_PREFIX`, `S3_PRESIGN_TTL_SECONDS` (presigned GET URL TTL, default `86400`)
    - `PHOTOS_DIR` – local storage directory for processed media (default: `/app/data/img`)
    - `PUBLIC_BASE_URL` – absolute HTTPS base URL for `media.new` links (`<PUBLIC_BASE_URL>/media/<id>.<ext>`) and the default admin Mini App URL (`<PUBLIC_BASE_URL>/miniapp/`); served by nginx from `/media/`
    - `MINI_APP_URL` – optional explicit HTTPS URL for the admin Mini App; if unset, derived from `PUBLIC_BASE_URL`; if no HTTPS URL is configured, the bot hides the Mini App button in `/admin`

    API requests must include a token:
    - `Authorization: Bearer <BOT_API_TOKEN>` (recommended)
    - or `X-API-Token: <BOT_API_TOKEN>`

2) Run the full stack with Docker Compose:

    ```bash
    docker compose up -d --build
    ```

    The single `app` service runs the runtime (API + bot + migrations) and nginx
    on port 80, exposed as `8080`. It depends on a healthy `postgres` service and
    a `telegram-bot-api` service (local Bot API in `--local` mode on port 8081),
    and persists `/app/data` through the `./data` volume. Both `app` and
    `telegram-bot-api` use UID/GID 1000 so they can access the shared media cache.

    Before the first start with the local Bot API, call `logOut` on the cloud Bot
    API for the bot token. Do not run the cloud and local Bot API servers at the
    same time. Media sent to group chats is processed with ffmpeg/ImageMagick and
    only the processed file is stored (`PHOTOS_DIR` or S3); the local Bot API cache
    is cleaned after import.

    TouchDesigner connects to the event WebSocket `wss://<host>/ws/td?token=<BOT_API_TOKEN>&since=<seq>`
    (or `/api/ws/td` via nginx). The bot imports group media and sends `media.new` events with
    stable IDs `m_<hex>` and absolute links; guest/admin commands control the screen state and
    emit `command` / `control` / `media.removed` events; events are persisted in `td_events` and
    replayed from `since`. See `td-ws-contract.md` for the protocol.

    DJ pads: the page in Chrome on the Mac reads the controller over USB and talks to TouchDesigner over
    both channels at once. The direct channel `ws://<td-ip>:<port>/pads?token=<DIRECT_TOKEN>` goes over
    the local network to the TD Web Server DAT and is preferred for sending; the API channel
    `wss://<host>/ws/pads?token=<PADS_TOKEN>` (or `/api/ws/pads` via nginx) stays connected as a hot
    standby. If one channel fails, the page switches to the other immediately and restores held buttons
    and knobs with `fx.state`. The direct channel requires opening the page locally on the Mac
    (`file://` or `http://localhost`), because an HTTPS page cannot open `ws://` to a LAN IP; the page
    at `https://<host>/pads/` works only through the API. `DIRECT_TOKEN` is configured in TD and kept
    separate from `PADS_TOKEN`; `PADS_TOKEN` is a send-only token for `/ws/pads`, and an empty value
    disables that API endpoint. `fx` / `fx.state` messages from `/ws/pads` are relayed to every `/ws/td`
    client immediately, without the event journal; TD treats `fx` from both channels as equal inputs.
    See `td-ws-contract.md` section 7 for the direct protocol.

    Or build/run the image manually:

    ```bash
    docker build -t noviy_2026_bot:latest .
    docker run -d --name noviy --env-file .env -v ./data:/app/data -p 8080:80 noviy_2026_bot:latest
    ```

3) Add the bot to your group chat if desired. The bot records known group chats when added.

## Admin Commands

- `/admin` – Open the editable admin panel (settings and broadcast preview)
- `/announce <text>` – Quick text broadcast to all known group chats
- `/tracks_close <time>` – Schedule closing track list changes
- `/tracks_limit <number>` – Per-user track limit (0 = unlimited)
- `/blacklist_add`, `/blacklist_remove`, `/blacklist_list` – Manage blacklist

Track requests (`/track`, `/mytracks`) work only in private chat with the bot.
Admin panel, player controls and other admin commands are available to every user with `users.is_admin=True` (including the bootstrap admin from `ADMIN_ID`).

## Admin Mini App

Administrators (`users.is_admin=True`, not blacklisted) can open the Mini App from the «Открыть Mini App» button in `/admin`. It is served at `/miniapp/` and authenticated by Telegram WebApp `initData` (validated server-side with `BOT_TOKEN`). The home screen shows the main switches and opens three sections: users (search, editing, adding, admin/ban flags, collection participation toggles), tracks (manual acceptance pause that does not change the auto-close timer, list and settings), and collections/payments (multiple named payment collections with their own fixed fee, currency, tolerance and reminder flag; participants management; scoped manual payments, PDF statement review, paid/unpaid lists, one-tap payment confirmation for unpaid participants, cancellation and second participant assignment). API routes live under `/api/miniapp/` and require the `X-Telegram-Init-Data` header. Collections and their settings are managed in the Mini App; `GUEST_FEE_AMOUNT`, `GUEST_FEE_CURRENCY` and `GUEST_FEE_TOLERANCE_PERCENT` are used only by the initial migration to create the first «Дом» collection. `GUEST_FEE_REMINDER_TIME` controls daily reminders for collections with reminders enabled.

Frontend sources are in `api/miniapp/` (SvelteKit SPA with self-hosted fonts and the «Пульт» design system documented in `DESIGN.md`; built to static files; Node is only needed for build):

```bash
cd api/miniapp
npm ci
npm test
npm run check
npm run build
```

## Extending with Contests

Drop a new plugin under `bot/plugins/contests/<your_plugin>/plugin.py` that exports a `Plugin` implementing the `ContestPlugin` protocol.

- Register user and admin handlers using your unique `slug` as callback/data prefix
- Provide `user_menu_button()` and optional `admin_menu_button()` to appear in menus

See: `bot/plugins/contests/sample_quiz/` for a minimal example.

## Notes

- Python 3.15 is required (`requires-python = ">=3.15"`, Docker images use `python:3.15-slim`).
- Node.js 26 LTS is required for frontend builds (`.node-version`, Docker builder stages use `node:26-alpine`); runtime containers do not include Node.
- Python dependencies are managed with `uv`: `pyproject.toml` and `uv.lock` replace `requirements.txt`.
  Run `uv sync` to install all groups, then `uv run pytest -q` for tests.
- This project uses `aiogram` v3 API.
- Runtime entrypoint: `python -m core.runtime` (runs migrations, FastAPI/uvicorn and aiogram polling in one event loop).
- Local dev entrypoints: `uv run python -m core.runtime`, `uv run python -m api.main` (API only), `uv run python -m bot.main` (bot only).

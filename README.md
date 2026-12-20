# Party Contests Telegram Bot

Modular Telegram bot for party contests with admin panel and drop-in contest plugins.

The Telegram bot, FastAPI backend, OBS overlay API and WebSocket player run in a single Python process (`core.runtime`) and share one database through the `core/` layer. Nginx is the only additional process in the container and serves the overlay and uploaded photos.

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
    - `ADMIN_ID` – numeric Telegram user ID of the admin
    - `DB_PATH` – path to SQLite DB (default: database.sqlite3)
    - `BOT_API_TOKEN` – shared token for external API/overlay/WebSocket clients
    - `EVENT_TIMEZONE` – optional timezone for parsing admin-entered track close times (default: `UTC`, e.g. `Europe/Moscow`)

    API requests must include a token:
    - `Authorization: Bearer <BOT_API_TOKEN>` (recommended)
    - or `X-API-Token: <BOT_API_TOKEN>`

2) Run the full stack with Docker Compose:

    ```bash
    docker compose up -d --build
    ```

    The single `app` service runs the runtime (API + bot + migrations) and nginx
    on port 80, exposed as `8080`. It depends on a healthy `postgres` service and
    persists `/app/data` through the `./data` volume.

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
Player controls are available only to the DJ (`ADMIN_ID`).

## Extending with Contests

Drop a new plugin under `bot/plugins/contests/<your_plugin>/plugin.py` that exports a `Plugin` implementing the `ContestPlugin` protocol.

- Register user and admin handlers using your unique `slug` as callback/data prefix
- Provide `user_menu_button()` and optional `admin_menu_button()` to appear in menus

See: `bot/plugins/contests/sample_quiz/` for a minimal example.

## Notes

- Python 3.15 is required (`requires-python = ">=3.15"`, Docker images use `python:3.15-slim`).
- Python dependencies are managed with `uv`: `pyproject.toml` and `uv.lock` replace `requirements.txt`.
  Run `uv sync` to install all groups, then `uv run pytest -q` for tests.
- This project uses `aiogram` v3 API.
- Runtime entrypoint: `python -m core.runtime` (runs migrations, FastAPI/uvicorn and aiogram polling in one event loop).
- Local dev entrypoints: `uv run python -m core.runtime`, `uv run python -m api.main` (API only), `uv run python -m bot.main` (bot only).

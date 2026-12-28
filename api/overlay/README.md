# OBS Overlay

Исходники оверлея для OBS: SvelteKit 3 SPA (`ssr = false`, `@sveltejs/adapter-static`, `paths.base = '/overlay'`), Svelte 5, TypeScript, обычный CSS (без препроцессора), тесты на Vitest/jsdom.

## Команды

Требуется Node.js 26 LTS (см. `.node-version` в корне репозитория).

```bash
cd api/overlay
npm ci
npm test
npm run check
npm run build
```

- `npm run dev` / `npm run preview` — локальный просмотр с прокси `/api` (включая WebSocket) на `http://127.0.0.1:8080`.
- `npm run build` — статическая сборка в `build/` (`index.html`, `_app/...`, `config.js`). В Docker-образе содержимое `build/` копируется в `/app/overlay` и раздаётся nginx по `/overlay/`.
- Отдельный single-file артефакт `dist/overlay.html` и открытие через `file://` больше не поддерживаются: SvelteKit-сборка требует HTTP-origin (`/overlay/` за nginx либо dev/preview-сервер).

## Структура

- `src/routes/+page.svelte` — состояние и жизненный цикл оверлея (WS, опрос фото, Spotify, тосты).
- `src/lib/components/` — Svelte-компоненты слоёв, HUD, панели Spotify и тоста.
- `src/lib/overlay/` — сервисы конфигурации, API, WebSocket, фото, Spotify и `slot_win` без DOM-сайд-эффектов.
- `src/lib/utils.ts` — общие хелперы.
- `src/lib/**/*.test.ts` — Vitest-тесты.
- `src/app.css` — глобальные стили оверлея.
- `static/config.js` — дефолтная runtime-конфигурация для dev/preview; в контейнере файл перезаписывается entrypoint'ом.

## Конфигурация в runtime

`docker-entrypoint.sh` при старте контейнера генерирует `/app/overlay/config.js` из переменных окружения (секреты не попадают в build-артефакт):

- `OVERLAY_API_TOKEN` — токен API (можно пустым, но запросы к защищённым методам будут отклонены)
- `WS_URL` — явный URL WebSocket плеера; если пуст, используется текущий origin
- `PHOTO_POLL_INTERVAL_MS`, `PHOTO_DISPLAY_MS`, `QUEUE_POLL_INTERVAL_MS` — интервалы опроса и показа
- `WS_TOKEN_MODE` — `none` | `query:token` | `query:access_token` | `subprotocol:bearer`

`window.__NOVIY_OVERLAY__` инициализируется в `app.html` до подключения `/overlay/config.js`. Для локального просмотра можно отредактировать `static/config.js` (или создать рядом с `build/index.html` свой `config.js`) с объектом `window.__NOVIY_OVERLAY__ = {...}` и запустить `npm run dev` / `npm run preview` или локальный HTTP-сервер.

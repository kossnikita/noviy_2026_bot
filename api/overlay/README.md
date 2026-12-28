# OBS Overlay

Исходники оверлея для OBS: TypeScript + esbuild, обычный CSS (без препроцессора), тесты на Vitest/jsdom.

## Сборка и тесты

Требуется Node.js 26 LTS (см. `.node-version` в корне репозитория).

```bash
cd api/overlay
npm ci
npm test
npm run build
```

Результат сборки — самодостаточный `dist/overlay.html`; в Docker-образе он копируется в `/app/overlay/index.html` и раздаётся nginx по `/overlay/`.

## Конфигурация в runtime

`docker-entrypoint.sh` при старте контейнера генерирует `/app/overlay/config.js` из переменных окружения (секреты не попадают в build-артефакт):

- `OVERLAY_API_TOKEN` — токен API (можно пустым, но запросы к защищённым методам будут отклонены)
- `WS_URL` — явный URL WebSocket плеера; если пуст, используется текущий origin
- `PHOTO_POLL_INTERVAL_MS`, `PHOTO_DISPLAY_MS`, `QUEUE_POLL_INTERVAL_MS` — интервалы опроса и показа
- `WS_TOKEN_MODE` — `none` | `query:token` | `query:access_token` | `subprotocol:bearer`

Для локального просмотра собранного HTML можно создать рядом `config.js` с объектом `window.__NOVIY_OVERLAY__ = {...}` и открыть страницу через локальный HTTP-сервер.

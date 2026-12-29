# noviy_2026_bot — API

Бэкенд — FastAPI.

- OpenAPI схема: `GET /openapi.json`
- Swagger UI: `GET /docs`
- ReDoc: `GET /redoc`

По умолчанию сервер запускается из [api/main.py](api/main.py) на `http://localhost:8080`.

## Общие правила

- Формат данных: JSON
- Ошибки (FastAPI `HTTPException`): `{"detail": "..."}`
- Аутентификация: **обязательна** для всех методов

### Аутентификация

Без токена доступ запрещён (`401`).

Передавайте токен одним из способов:
- `Authorization: Bearer <BOT_API_TOKEN>` (рекомендуется)
- `X-API-Token: <BOT_API_TOKEN>`

Для WebSocket `/ws/player` токен можно передать:
- заголовком `Authorization: Bearer <BOT_API_TOKEN>` или `X-API-Token: <BOT_API_TOKEN>`
- или query параметром `?token=<BOT_API_TOKEN>`

### Пагинация

Во всех списках используются параметры:
- `limit` (int, default 100 или 200)
- `offset` (int, default 0)

## Health

### `GET /health`

Ответ:
```json
{"ok": true}
```

## Users

Модель `UserOut`:
```json
{
  "id": 123,
  "username": "some_user",
  "first_name": "Ivan",
  "last_name": "Ivanov",
  "is_admin": false,
  "is_blacklisted": false,
  "registered_at": "2025-12-21T12:34:56.000000",
  "last_active": "2025-12-21T12:34:56.000000"
}
```

### `GET /users`

Параметры: `limit`, `offset`

Ответ: массив `UserOut`.

Флаг `is_admin` — единственный признак администратора в боте и админ-панели; изменить его можно через `PUT /users/{user_id}`. `ADMIN_ID` из окружения только выставляет `is_admin=true` при `/start`.

### `GET /users/{user_id}`

- `404` если пользователь не найден.

Ответ: `UserOut`.

### `POST /users`

Тело запроса (`UserCreate`):
```json
{
  "id": 123,
  "username": "some_user",
  "first_name": "Ivan",
  "last_name": "Ivanov",
  "is_admin": false,
  "is_blacklisted": false
}
```

- `201` создано
- `409` если пользователь с таким `id` уже существует

Ответ: `UserOut`.

### `PUT /users/{user_id}`

Тело запроса (`UserUpdate`) — любые поля опциональны:
```json
{
  "username": "new_name",
  "is_admin": true
}
```

- `404` если пользователь не найден

Ответ: `UserOut`.

### `DELETE /users/{user_id}`

- `204` успешное удаление
- `404` если пользователь не найден

## Chats

Модель `ChatOut`:
```json
{
  "chat_id": 1001,
  "type": "group",
  "title": "My Group",
  "created_at": "2025-12-21T12:34:56.000000"
}
```

### `GET /chats`

Параметры: `limit`, `offset`

Ответ: массив `ChatOut`.

### `GET /chats/{chat_id}`

- `404` если чат не найден

Ответ: `ChatOut`.

### `POST /chats`

Тело запроса (`ChatCreate`):
```json
{
  "chat_id": 1001,
  "type": "group",
  "title": "My Group"
}
```

- `201` создано
- `409` если чат уже существует

Ответ: `ChatOut`.

### `PUT /chats/{chat_id}`

Тело запроса (`ChatUpdate`) — любые поля опциональны:
```json
{
  "title": "New Title"
}
```

- `404` если чат не найден

Ответ: `ChatOut`.

### `DELETE /chats/{chat_id}`

- `204` успешное удаление
- `404` если чат не найден

## Blacklist

Ключ записи — `tag` (на сервере нормализуется: убирается ведущий `@`, приводится к lower-case).

Модель `BlacklistOut`:
```json
{
  "tag": "some_tag",
  "note": "optional note",
  "created_at": "2025-12-21T12:34:56.000000"
}
```

### `GET /blacklist`

Параметры: `limit`, `offset`

Ответ: массив `BlacklistOut`.

### `GET /blacklist/{tag}`

- `tag` можно передавать с `@` или без
- `404` если тега нет

Ответ: `BlacklistOut`.

### `POST /blacklist`

Тело запроса (`BlacklistCreate`):
```json
{
  "tag": "@Some_Tag",
  "note": "optional"
}
```

- `201` создано
- `409` если тег уже существует

Ответ: `BlacklistOut`.

### `PUT /blacklist/{tag}`

Тело запроса (`BlacklistUpdate`):
```json
{
  "note": "new note"
}
```

- `404` если тега нет

Ответ: `BlacklistOut`.

### `DELETE /blacklist/{tag}`

- `204` успешное удаление
- `404` если тега нет

## Settings

Модель `SettingOut`:
```json
{"key": "some_key", "value": "some_value"}
```

### `GET /settings`

Параметры: `limit` (default 200), `offset`

Ответ: массив `SettingOut`.

### `GET /settings/{key}`

- `404` если ключ не найден

Ответ: `SettingOut`.

### `PUT /settings/{key}`

Upsert (создаёт или обновляет).

Тело (`SettingUpsert`):
```json
{"value": "new_value"}
```

Ответ: `SettingOut`.

### `DELETE /settings/{key}`

- `204` успешное удаление
- `404` если ключ не найден

## Spotify tracks

Модель `SpotifyTrackOut`:
```json
{
  "id": 1,
  "spotify_id": "6rqhFgbbKwnb9MLmUQDhG6",
  "name": "Track name",
  "artist": "Artist",
  "url": "https://open.spotify.com/track/...",
  "added_by": 123,
  "added_at": "2025-12-21T12:34:56.000000"
}
```

### `GET /spotify-tracks`

Параметры: `limit`, `offset`

Ответ: массив `SpotifyTrackOut`.

### `GET /spotify-tracks/{track_id}`

- `404` если трек не найден

Ответ: `SpotifyTrackOut`.

### `POST /spotify-tracks`

Тело (`SpotifyTrackCreate`):
```json
{
  "spotify_id": "6rqhFgbbKwnb9MLmUQDhG6",
  "name": "Track name",
  "artist": "Artist",
  "url": "https://open.spotify.com/track/...",
  "added_by": 123
}
```

- `201` создано
- `409` если `spotify_id` уже существует

Ответ: `SpotifyTrackOut`.

### `PUT /spotify-tracks/{track_id}`

Тело (`SpotifyTrackUpdate`) — любые поля опциональны:
```json
{
  "name": "New name",
  "artist": "New artist"
}
```

- `404` если трек не найден

Ответ: `SpotifyTrackOut`.

### `DELETE /spotify-tracks/{track_id}`

- `204` успешное удаление
- `404` если трек не найден

## Photos

Модель `PhotoOut` содержит `id`, `name`, `url`, `added_by`, `added_at`, метаданные медиа (`media_type`, `width`, `height`, `duration`, `file_size`, `sha256`, ...), `public_id`, `tags`, `person`, `removed_at`, `removed_reason`.

### `GET /photos`

Параметры: `limit` (default 100), `offset`, `after_id` (курсор по возрастанию `id`).

Ответ: массив `PhotoOut`, новые сверху (при `after_id` — по возрастанию).

### `GET /photos/{photo_id}`

- `404` если фото не найдено

Ответ: `PhotoOut`.

### `POST /photos`

Тело (`PhotoCreate`):
```json
{"name": "a.jpg", "url": "/img/a.jpg", "added_by": 123}
```

- `201` создано
- `409` если `name` уже существует

Ответ: `PhotoOut`.

### `POST /photos/upload`

Multipart: `file` + `added_by` (form). Сохраняет файл в `PHOTOS_DIR`.

- `201` создано

Ответ: `PhotoOut`.

### `DELETE /photos/{photo_id}`

Soft-delete: выставляет `removed_at`/`removed_reason="api"`; при наличии `public_id` дополнительно публикует событие `media.removed` в журнал TouchDesigner.

- `204` успешное удаление
- `404` если фото нет или уже удалено

## Finance

Зеркало финансовых маршрутов Mini App (`/miniapp/finance/*`) для машинных клиентов: те же пути без префикса `/miniapp`, те же схемы и коды ошибок. Аутентификация — `BOT_API_TOKEN`. Аудит-поля `created_by`/`cancelled_by` заполняются `null` (контекст администратора отсутствует).

Коллекции:
- `GET /finance/collections` — список сборов со статистикой.
- `POST /finance/collections` — `{title, fee_amount, currency, tolerance_percent, reminders_enabled?}`; `201` с карточкой сбора; ошибки валидации → `422`.
- `GET /finance/collections/{id}` — карточка сбора; нет сбора → `404`.
- `PATCH /finance/collections/{id}` — `{title?, fee_amount?, tolerance_percent?, reminders_enabled?}`; смена валюты запрещена (`422`); пустое тело или `null` в обязательных полях → `422`.

Участники сбора:
- `GET /finance/collections/{id}/participants?q=&limit=&offset=` — `{items, total}`, элементы содержат поля `UserOut` и `paid: bool`.
- `POST /finance/collections/{id}/participants` `{user_id}` — идемпотентно добавляет участника; нет пользователя/сбора → `404`.
- `DELETE /finance/collections/{id}/participants/{user_id}` — идемпотентно удаляет; активная оплата → `409`; `204`.
- `POST /finance/collections/{id}/participants/copy-from/{source_collection_id}` — идемпотентно копирует недостающих участников; `source == target` → `422`; нет источника → `404`; возвращает `{added}`.

Scoped-финансы сбора:
- `GET /finance/collections/{id}/summary` — сводка сбора.
- `POST /finance/collections/{id}/manual/lookup` `{query}` — поиск среди участников сбора; `{status, candidate, reason}`.
- `POST /finance/collections/{id}/manual/payments` `{query, user_id}` — создаёт оплату 1×; `{status, payment}`; не найден среди участников → `404`, несовпадение `user_id` → `409`.
- `POST /finance/collections/{id}/statements/analyze` (multipart `file`) — PDF до 20 МиБ; возвращает `{rows, errors}`.
- `POST /finance/collections/{id}/statements/confirm` `{user_id, amount_minor, currency, guests_covered, details}` — подтверждает строку; не участник → `409`; повтор возвращает `already_paid`.
- `GET /finance/collections/{id}/payments?limit=&offset=` — активные оплаты сбора.
- `GET /finance/collections/{id}/unpaid?limit=&offset=` — участники без активной оплаты.
- `POST /finance/collections/{id}/unpaid/{user_id}/pay` — ручной перевод 1×; повтор возвращает `already_paid`, не участник — `409`, нет пользователя — `404`.

Оплаты по глобальному `payment_id`:
- `GET /finance/payments/{id}` — карточка активной оплаты.
- `POST /finance/payments/{id}/second-user/lookup` `{query}` — поиск второго участника среди участников сбора оплаты.
- `POST /finance/payments/{id}/second-user` `{user_id}` — назначение второго участника; не участник сбора → `409`.
- `POST /finance/payments/{id}/cancel` — отмена оплаты (`cancelled_by = null`).

## API tokens

Зеркало `/miniapp/api-tokens` для машинных клиентов (аутентификация — `BOT_API_TOKEN`).

- `GET /api-tokens` — `{items, total}`; элементы `{id, name, created_at, is_protected}`, новые сверху. Сырой токен и хеш в ответ не входят.
- `POST /api-tokens` `{name, token_hash}` — создать токен. `name` 1–100 символов, уникально после trim, префикс `env:` зарезервирован; `token_hash` — строго 64 lowercase hex-символа. `201` с `{id, name, created_at, is_protected}`; невалидные поля → `422`, дубликат имени или хеша → `409`.
- `DELETE /api-tokens/{token_id}` — `204`. Нет токена → `404`; хеш совпадает с текущим `BOT_API_TOKEN` → `409`.

## Admin Mini App

Маршруты Mini App доступны по префиксу `/miniapp` (снаружи через nginx: `/api/miniapp/...`) и **не используют** `BOT_API_TOKEN`. Аутентификация — заголовок `X-Telegram-Init-Data` с сырой строкой `Telegram.WebApp.initData`:

- подпись проверяется HMAC-SHA256 с `BOT_TOKEN` и константой `WebAppData`;
- `auth_date` должен быть не старше 24 часов;
- пользователь должен быть активным администратором: `users.is_admin=True` и `users.is_blacklisted=False`.

Ошибки: `401` при отсутствии/невалидном/просроченном initData, `403` если пользователь не активный админ, `503` если аутентификация не настроена.

### Обзор и доступ

- `GET /miniapp/me` — данные текущего администратора из валидированного initData.
- `GET /miniapp/overview` — `{access, users, tracks, finance}` для домашнего экрана: переключатели доступа, счётчики пользователей, состояние приёма треков и сводка сборов (`available = collections_count > 0`, `collections_count`, суммарные `unpaid_count` и `payments_count`, `totals_minor: dict[str, int]` по валютам сборов).
- `PUT /miniapp/access/new-users` `{enabled: bool}` — идемпотентно включает/выключает приём новых пользователей.
- `PUT /miniapp/access/guest-features` `{enabled: bool}` — идемпотентно включает/выключает гостевые команды и медиа.

### Пользователи

- `GET /miniapp/users?q=&limit=&offset=` — поиск по ID, username, имени и фамилии, `{items, total}` (`limit` 1..100).
- `POST /miniapp/users` — создать пользователя по `id`; поля `username`, `first_name`, `last_name`, `is_admin`, `is_blacklisted`. Дубликат ID → `409`.
- `GET /miniapp/users/{user_id}` — карточка пользователя.
- `PATCH /miniapp/users/{user_id}` — частичное обновление; явный `null` или пустая строка очищают текстовые поля. Нельзя снять `is_admin` или включить `is_blacklisted` самому себе → `409`.
- `GET /miniapp/users/{user_id}/collections` — все сборы с `participates: bool`, параметрами взноса и флагом напоминаний; нет пользователя → `404`.
- `PUT /miniapp/users/{user_id}/collections/{collection_id}` `{participates: bool}` — идемпотентный точечный тумблер участия. `false` при активной оплате участника в этом сборе → `409`; нет пользователя или сбора → `404`. Полный набор участий одним запросом не принимается.

### Треки

- `GET /miniapp/tracks` — параметры `limit` (1..200, default 50), `offset` (>= 0); `{items, total}`, новые сверху.
- `GET /miniapp/tracks/settings` — `{max_tracks_per_user, max_track_duration_ms, tracks_close_at_ts, tracks_closed, tracks_accepting_enabled, tracks_accepting, event_timezone}`.
- `PATCH /miniapp/tracks/settings` — только тонкие настройки: `max_tracks_per_user` (int ≥ 0), `max_track_duration_ms` (int > 0), `tracks_close_at_ts` (Unix UTC > 0 или `null`). Таймер и анонс обрабатываются `SettingsService.apply_track_settings`.
- `PUT /miniapp/tracks/acceptance` `{enabled: bool}` — ручной переключатель приёма новых треков. Не меняет `tracks_close_at_ts`, отметку анонса и задания автозакрытия; при истёкшем таймере приём остаётся закрытым.

### Сборы и финансы

Взнос и допуск больше не глобальные: каждый сбор (`payment_collections`) хранит `title`, `fee_amount_minor`, `currency` (фиксируется при создании), `tolerance_percent` (`0 <= x < 50`) и `reminders_enabled`. Администраторы не исключаются системно: если админ добавлен в участники сбора, он учитывается в должниках, напоминаниях, матчинге и ручной оплате как обычный участник. Отдельного поля/флага «платит за дом» нет.

Коллекции:
- `GET /miniapp/finance/collections` — список сборов с `participants_count`, `paid_count`, `unpaid_count`, `total_minor: int`, `payments_count` и параметрами взноса.
- `POST /miniapp/finance/collections` — `{title, fee_amount, currency, tolerance_percent, reminders_enabled?}`; валюта нормализуется в верхний регистр; ошибки валидации → `422`; `201` с карточкой сбора.
- `GET /miniapp/finance/collections/{id}` — карточка сбора со статистикой; нет сбора → `404`.
- `PATCH /miniapp/finance/collections/{id}` — `{title?, fee_amount?, tolerance_percent?, reminders_enabled?}`; смена валюты запрещена (`422`); пустое тело или `null` в обязательных полях → `422`.

Участники сбора:
- `GET /miniapp/finance/collections/{id}/participants?q=&limit=&offset=` — `{items, total}`, элементы содержат поля `UserOut` и `paid: bool` (активная оплата в этом сборе).
- `POST /miniapp/finance/collections/{id}/participants` `{user_id}` — идемпотентно добавляет участника; нет пользователя/сбора → `404`; возвращает обновлённую карточку сбора.
- `DELETE /miniapp/finance/collections/{id}/participants/{user_id}` — идемпотентно удаляет; активная оплата пользователя (как первого или второго участника) в этом сборе → `409`; `204`.
- `POST /miniapp/finance/collections/{id}/participants/copy-from/{source_collection_id}` — идемпотентно копирует недостающих участников; `source == target` → `422`; нет источника → `404`; возвращает `{added}`.

Scoped-финансы сбора:
- `GET /miniapp/finance/collections/{id}/summary` — сводка сбора: `fee_amount_minor`, `currency`, `tolerance_percent`, `reminders_enabled`, `unique_payers`, `payments_count`, `anonymous_halves`, `total_minor: int`, `unpaid_count`, `participants_count`, `paid_count`.
- `POST /miniapp/finance/collections/{id}/manual/lookup` `{query}` — поиск только среди участников сбора; `{status, candidate, reason}`; статусы `ok`, `already_paid`, `not_participant`, `not_found`.
- `POST /miniapp/finance/collections/{id}/manual/payments` `{query, user_id}` — повторно проверяет кандидата среди участников и создаёт оплату 1×; `{status, payment}` (`created` или `already_paid`); не найден среди участников → `404`, несовпадение `user_id` → `409`.
- `POST /miniapp/finance/collections/{id}/statements/analyze` (multipart `file`) — PDF до 20 МиБ; возвращает `{rows, errors}`. Строки содержат статус (`pending`, `already_paid`, `name_not_found`, `not_participant`, `wrong_amount`, `wrong_currency`, `blocked`), кандидата, сумму, валюту, тип `1×`/`2×` и причину.
- `POST /miniapp/finance/collections/{id}/statements/confirm` `{user_id, amount_minor, currency, guests_covered, details}` — подтверждает строку; сумма, число гостей и параметры взноса перепроверяются по актуальным настройкам сбора; не участник → `409`; повтор возвращает `already_paid`.
- `GET /miniapp/finance/collections/{id}/payments?limit=&offset=` — активные оплаты сбора.
- `GET /miniapp/finance/collections/{id}/unpaid?limit=&offset=` — участники сбора без активной оплаты в этом сборе.
- `POST /miniapp/finance/collections/{id}/unpaid/{user_id}/pay` — зачисляет ручной перевод 1× для выбранного участника (имя, фамилия и тег сохраняются в основании); повтор возвращает `already_paid`, не участник — `409`, нет пользователя — `404`.

Оплаты по глобальному `payment_id` (сбор определяется по самой оплате):
- `GET /miniapp/finance/payments/{id}` — карточка активной оплаты (включает `collection_id`).
- `POST /miniapp/finance/payments/{id}/second-user/lookup` `{query}` — поиск второго участника только среди участников сбора оплаты; возможен статус `not_participant`.
- `POST /miniapp/finance/payments/{id}/second-user` `{user_id}` — назначение второго участника; не участник сбора → `409`.
- `POST /miniapp/finance/payments/{id}/cancel` — отмена оплаты с фиксацией `cancelled_by`.

Старые unscoped-маршруты (`/miniapp/finance`, `/miniapp/finance/settings`, `/miniapp/finance/unpaid`, `/miniapp/finance/manual/*`, `/miniapp/finance/statements/*`, `/miniapp/finance/payments` без id) удалены.

### API токены

Токены внешнего API хранятся в таблице `api_tokens` только как SHA-256 (hex) от сырого токена. Сырой токен генерируется в браузере Mini App (32 случайных байта → 64 hex-символа), хешируется через Web Crypto и на сервер передаётся только `token_hash`; сырой токен показывается администратору один раз после создания и в БД не хранится. Созданный токен сразу подходит для `Authorization: Bearer <токен>` и `X-API-Token` на остальных маршрутах API.

- `GET /miniapp/api-tokens` — `{items, total}`; элементы `{id, name, created_at, is_protected}`, новые сверху. `name` — метка токена (для старых записей без метки — `token #<id>`). `is_protected=true`, если хеш совпадает с хешем текущего `BOT_API_TOKEN`; такой токен нельзя удалить. Сырой токен и хеш в ответ не входят.
- `POST /miniapp/api-tokens` `{name, token_hash}` — создать токен. `name` обязательно, обрезается по краям, 1–100 символов, уникально после trim, префикс `env:` зарезервирован; `token_hash` — строго 64 lowercase hex-символа. `201` с `{id, name, created_at, is_protected}`; невалидные поля → `422`, дубликат имени или хеша → `409`. Сырой токен и хеш не возвращаются и не логируются.
- `DELETE /miniapp/api-tokens/{token_id}` — `204`. Нет токена → `404`; хеш совпадает с текущим `BOT_API_TOKEN` → `409` (токен задан через переменную окружения).

## WebSocket: Player

### `WS /ws/player`

Подключение: `ws://<host>:8080/ws/player`

Сервер **сразу** после подключения отправляет текущее состояние:

```json
{
  "type": "state",
  "playing": false,
  "index": 0,
  "current": {
    "id": 1,
    "spotify_id": "...",
    "name": "...",
    "artist": "...",
    "url": "...",
    "added_by": 123,
    "added_at": "2025-12-21T12:34:56.000000"
  },
  "playlist": [
    {"id": 1, "spotify_id": "...", "name": "...", "artist": "...", "url": "...", "added_by": 123, "added_at": "..."}
  ]
}
```

### Команды клиента

Клиент отправляет JSON с полем `op`:

- `{"op": "ping"}` → `{"type": "pong"}`
- `{"op": "get_state"}` или `{"op": "state"}` → текущее `type=state`
- `{"op": "get_playlist"}` или `{"op": "playlist"}` →
  ```json
  {"type": "playlist", "index": 0, "playlist": [ ... ]}
  ```
- `{"op": "refresh_playlist"}` или `{"op": "refresh"}` → перечитывает плейлист из БД и рассылает `type=state` всем
- `{"op": "play"}` → `playing=true` и рассылка `type=state`
- `{"op": "pause"}` → `playing=false` и рассылка `type=state`
- `{"op": "next"}` / `{"op": "next_track"}` → сдвиг индекса вперёд и рассылка `type=state`
- `{"op": "prev"}` / `{"op": "previous"}` / `{"op": "prev_track"}` → сдвиг индекса назад и рассылка `type=state`
- `{"op": "set_index", "index": 3}` или `{"op": "seek", "index": 3}` → установка индекса и рассылка `type=state`

### Ошибки WS

Сервер может ответить:
- `{"type": "error", "message": "Missing op"}`
- `{"type": "error", "message": "Unknown op: ..."}`
- `{"type": "error", "message": "Invalid index"}`
- `{"type": "error", "message": "Index out of range"}`

## Экспорт OpenAPI в файл

Для передачи схемы как файла (например, для генерации типов на фронте):

```bash
python scripts/export_openapi.py --out openapi.json
```

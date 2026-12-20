#!/bin/bash
set -u

mkdir -p /app/data/img /app/data/telegram-bot-api/tmp /tmp/nginx_client_body /tmp/nginx_proxy /tmp/nginx_fastcgi /tmp/nginx_uwsgi /tmp/nginx_scgi

# Generate OBS overlay runtime config from env.
# This keeps all secrets/config out of build-time and injects them only at container start.
escape_js_string() {
  # Minimal JS string escaping for our config values.
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

: "${PHOTO_POLL_INTERVAL_MS:=2000}"
: "${PHOTO_DISPLAY_MS:=10000}"
: "${QUEUE_POLL_INTERVAL_MS:=2000}"

WS_TOKEN_MODE_COMPUTED="${WS_MODE:-${WS_AUTH_MODE:-${WS_TOKEN_MODE:-none}}}"

if [ -z "${OVERLAY_API_TOKEN:-}" ]; then
  echo "[entrypoint] warn: OVERLAY_API_TOKEN is empty; overlay API requests may fail" >&2
fi

mkdir -p /app/overlay
cat > /app/overlay/config.js <<EOF
// Auto-generated at container start from env.
window.__NOVIY_OVERLAY__ = Object.assign(window.__NOVIY_OVERLAY__ || {}, {
  OVERLAY_API_TOKEN: "$(escape_js_string "${OVERLAY_API_TOKEN:-}")",
  WS_URL: "$(escape_js_string "${WS_URL:-}")",
  PHOTO_POLL_INTERVAL_MS: ${PHOTO_POLL_INTERVAL_MS},
  PHOTO_DISPLAY_MS: ${PHOTO_DISPLAY_MS},
  QUEUE_POLL_INTERVAL_MS: ${QUEUE_POLL_INTERVAL_MS},
  WS_TOKEN_MODE: "$(escape_js_string "${WS_TOKEN_MODE_COMPUTED}")"
});
EOF

# Ensure app data is writable even when mounted as a volume
chown -R appuser:appuser /app/data 2>/dev/null || true

STOPPING=0
RUNTIME_PID=""
NGINX_PID=""
on_signal() {
  STOPPING=1
  if [ -n "$RUNTIME_PID" ]; then
    kill -TERM "$RUNTIME_PID" 2>/dev/null || true
  fi
  if [ -n "$NGINX_PID" ]; then
    kill -TERM "$NGINX_PID" 2>/dev/null || true
  fi
}
trap on_signal TERM INT

# Start FastAPI + aiogram runtime in one process/event loop
python -m core.runtime &
RUNTIME_PID=$!

# Start nginx reverse proxy on :80
nginx -g 'daemon off;' &
NGINX_PID=$!

echo "[entrypoint] started runtime pid=$RUNTIME_PID, nginx pid=$NGINX_PID" >&2

STATUS=1
while :; do
  EXITED_PID=""
  wait -n -p EXITED_PID "$RUNTIME_PID" "$NGINX_PID"
  WAIT_STATUS=$?

  if [ "$STOPPING" -eq 1 ]; then
    RUNTIME_STATUS=0
    NGINX_STATUS=0
    if [ "$EXITED_PID" = "$RUNTIME_PID" ]; then
      RUNTIME_STATUS="$WAIT_STATUS"
    elif [ "$EXITED_PID" = "$NGINX_PID" ]; then
      NGINX_STATUS="$WAIT_STATUS"
    fi
    if [ "$EXITED_PID" != "$RUNTIME_PID" ]; then
      wait "$RUNTIME_PID" 2>/dev/null
      RUNTIME_STATUS=$?
    fi
    if [ "$EXITED_PID" != "$NGINX_PID" ]; then
      wait "$NGINX_PID" 2>/dev/null
      NGINX_STATUS=$?
    fi
    if [ "$RUNTIME_STATUS" -eq 0 ] && [ "$NGINX_STATUS" -eq 0 ]; then
      STATUS=0
    elif [ "$RUNTIME_STATUS" -ne 0 ]; then
      STATUS="$RUNTIME_STATUS"
    else
      STATUS="$NGINX_STATUS"
    fi
    break
  fi

  if [ "$EXITED_PID" = "$RUNTIME_PID" ]; then
    echo "[entrypoint] runtime exited status=$WAIT_STATUS" >&2
    STATUS="$WAIT_STATUS"
    kill -TERM "$NGINX_PID" 2>/dev/null || true
    wait "$NGINX_PID" 2>/dev/null || true
    break
  fi
  if [ "$EXITED_PID" = "$NGINX_PID" ]; then
    echo "[entrypoint] nginx exited status=$WAIT_STATUS" >&2
    STATUS="$WAIT_STATUS"
    kill -TERM "$RUNTIME_PID" 2>/dev/null || true
    wait "$RUNTIME_PID" 2>/dev/null || true
    break
  fi

  # Unexpected wait result (e.g. interrupted wait): give children a moment
  # and keep supervising.
  sleep 1
done

if [ "$STOPPING" -eq 1 ] && [ "$STATUS" -eq 0 ]; then
  exit 0
fi
if [ "$STATUS" -ne 0 ]; then
  exit "$STATUS"
fi
exit 1

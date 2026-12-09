#!/usr/bin/env bash
# Run the 6h chained poll loop with periodic state sync (9 Dec 2026).
#
# Flow: seed the loop's local state file from the tracked bot-state.json
# (resume), start the loop in the background, sync the local state into
# the tracked file every LOOP_SYNC_INTERVAL_SECONDS (default 900) while
# it runs, wait for it, then do a final sync. Exits with the loop's
# status. In trial mode the loop talks to a local stub Telegram server
# (stub-telegram.py, loopback only) with a dummy token, and NO state is
# ever pushed — the local file is printed as evidence instead.
#
# Usage: run-poll-loop.sh [max-minutes] [mode]
#   max-minutes  loop wall-clock bound (default 330; job timeout is 360)
#   mode         live | trial (default live)
# Env: TELEGRAM_BOT_TOKEN (live), ALLOWED_CHAT_IDS,
#      BOT_STATE_FILE (default $PWD/bot-state.local.json),
#      LOOP_SYNC_INTERVAL_SECONDS (default 900),
#      STUB_PORT (trial stub port, default 18099)
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAX_MINUTES="${1:-330}"
MODE="${2:-live}"
LOOP_STATE="${BOT_STATE_FILE:-$PWD/bot-state.local.json}"
export BOT_STATE_FILE="$LOOP_STATE"
INTERVAL="${LOOP_SYNC_INTERVAL_SECONDS:-900}"
STUB_PID=""

cleanup_stub() {
  if [ -n "$STUB_PID" ]; then
    kill "$STUB_PID" 2>/dev/null || true
  fi
}

# 1. Resume: seed the local state from the last committed offset.
# A missing/corrupt tracked file is loud but not fatal: the loop then
# starts from offset 0 and getUpdates re-delivers unacked updates.
# Trial mode never touches the live state: it seeds a synthetic offset
# just below the stub's canned update id instead.
if [ "$MODE" = "trial" ]; then
  python3 -c "import json; json.dump({'offset': 9000001, 'allowed_chat_ids': [111], 'last_check': None, 'last_poll': None}, open('$LOOP_STATE', 'w'))"
  echo "run-poll-loop: trial mode — seeded synthetic local state (offset 9000001)"
elif cp bot-state.json "$LOOP_STATE" 2>/dev/null; then
  _off="$(python3 -c "import json; print(json.load(open('bot-state.json')).get('offset'))" 2>/dev/null || echo unknown)"
  echo "run-poll-loop: seeded local state from bot-state.json (offset ${_off})"
else
  echo "::warning::run-poll-loop: could not seed from bot-state.json — loop starts from offset 0"
fi

# 2. Trial mode: stub Telegram on loopback, dummy token, no pushes.
if [ "$MODE" = "trial" ]; then
  export LOOP_TRIAL=1
  export TELEGRAM_BOT_TOKEN="trial-dummy-token"
  STUB_PORT="${STUB_PORT:-18099}"
  export TELEGRAM_API_BASE_URL="http://127.0.0.1:${STUB_PORT}"
  python3 "$SCRIPT_DIR/stub-telegram.py" "$STUB_PORT" > stub-telegram.log 2>&1 &
  STUB_PID=$!
  _ready=0
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${STUB_PORT}/', timeout=2)" 2>/dev/null; then
      _ready=1
      break
    fi
    sleep 1
  done
  if [ "$_ready" != "1" ]; then
    echo "::error::run-poll-loop: stub Telegram server did not come up"
    cleanup_stub
    exit 1
  fi
  echo "run-poll-loop: trial mode — stub Telegram on 127.0.0.1:${STUB_PORT}"
fi

# 3. Loop in the background (-u: unbuffered, so rounds stream to the log).
python3 -u bot.py --poll-loop --max-minutes "$MAX_MINUTES" &
LOOP_PID=$!

# 4. Periodic backstop sync while the loop is alive (15 s slices so the
# final sync follows loop exit promptly instead of a full interval).
_elapsed=0
while kill -0 "$LOOP_PID" 2>/dev/null; do
  if [ "$_elapsed" -ge "$INTERVAL" ]; then
    bash "$SCRIPT_DIR/sync-loop-state.sh" "Loop state: $(date -u +%Y-%m-%dT%H:%M)" || echo "::warning::run-poll-loop: periodic sync failed, continuing"
    _elapsed=0
  fi
  sleep 15
  _elapsed=$((_elapsed + 15))
done
wait "$LOOP_PID"
LOOP_STATUS=$?

# 5. Final sync (trial mode prints the local state instead of pushing).
bash "$SCRIPT_DIR/sync-loop-state.sh" "Loop state: $(date -u +%Y-%m-%dT%H:%M)" || echo "::warning::run-poll-loop: final sync failed"
cleanup_stub
echo "run-poll-loop: loop exited with status $LOOP_STATUS"
exit "$LOOP_STATUS"

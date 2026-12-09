#!/usr/bin/env bash
# watchdog-recover.sh — A2: catch up a missed check window.
#
# Called by poll-watchdog.yml ("Catch up a missed check window").
# Recovers ONLY the most recent missed window, while:
#   * its age (from window start) is at most ~6h (21600s) — older
#     windows are left alone; the bot posts all current items, so an
#     old catch-up would just re-post what the next window posts;
#   * the completion marker (.github/last-check-completed) is below
#     its key (a completed window is never re-dispatched);
#   * no check-feeds run is queued or in progress (a single
#     `gh run list` also supplies the failure count below);
#   * the retry cap is not reached: at most 2 watchdog retries per
#     window, counted from FAILED check-feeds runs created since the
#     window start. (Cancelled runs do NOT count — a cancelled queued
#     check leaves the marker absent and IS recovered.)
# Dispatch passes window_key so the run is gated by the same B1 rule.
# NEVER writes the marker.
#
# Alert channel: when a window is still incomplete after its cap, the
# watchdog sends a Telegram message (curl to api.telegram.org, reusing
# the existing TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID secrets only).
# No alert is sent before the cap — an in-flight or first-failure
# window is still being recovered.
#
# On any GitHub API error: do NOT dispatch, log, exit 0 — the next
# watchdog run retries. This step never fails the workflow run: it is
# best-effort recovery, and a red run every cycle would be noise with
# no alert channel of its own.
#
# Env: GITHUB_REPOSITORY (repo, set by the runner), MARKER_FILE
# (default .github/last-check-completed), TELEGRAM_BOT_TOKEN,
# TELEGRAM_CHAT_ID (alert only; missing secrets -> warning, no alert).
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/window.sh"

MAX_AGE_SECONDS=21600  # ~6h
RETRY_CAP=2

REPO="${GITHUB_REPOSITORY:-}"
if [ -z "$REPO" ]; then
  echo "::warning::watchdog-recover: GITHUB_REPOSITORY is not set — not dispatching, will retry next run."
  exit 0
fi
MARKER_FILE="${MARKER_FILE:-.github/last-check-completed}"

read -r KEY START_EPOCH START_ISO <<< "$(most_recent_window)"
NOW_EPOCH="$(date -u +%s)"
AGE=$((NOW_EPOCH - START_EPOCH))
if [ "$AGE" -gt "$MAX_AGE_SECONDS" ]; then
  echo "Most recent window $KEY started ${AGE}s ago (>6h) — too old to recover, skipping."
  exit 0
fi

MARKER="$(tr -d '[:space:]' < "$MARKER_FILE" 2>/dev/null || true)"
if [ -n "$MARKER" ] && ! valid_window_key "$MARKER"; then
  echo "::warning::watchdog-recover: ignoring malformed completion marker '$MARKER'."
  MARKER=""
fi
if marker_ge "$MARKER" "$KEY"; then
  echo "Window $KEY already completed (marker $MARKER) — nothing to recover."
  exit 0
fi

# One `gh run list` for both guards: active runs + failures since
# the window start. On API error: do NOT dispatch, retry next run.
ERR_FILE="$(mktemp)"
if RUNS_JSON="$(gh run list --workflow check-feeds.yml --limit 50 \
    --json status,conclusion,createdAt --repo "$REPO" 2>"$ERR_FILE")"; then
  COUNTS="$(printf '%s' "$RUNS_JSON" | START_ISO="$START_ISO" python3 -c \
    'import json, os, sys
try:
    runs = json.load(sys.stdin)
except Exception:
    print("unknown unknown"); raise SystemExit
start = os.environ["START_ISO"]
active = sum(1 for r in runs
             if r.get("status") in ("queued", "in_progress"))
failed = sum(1 for r in runs
             if r.get("conclusion") == "failure"
             and (r.get("createdAt") or "") >= start)
print(f"{active} {failed}")' 2>/dev/null || echo "unknown unknown")"
  rm -f "$ERR_FILE"
else
  echo "::warning::watchdog-recover: could not list check-feeds runs — NOT dispatching, will retry next run."
  [ -s "$ERR_FILE" ] && cat "$ERR_FILE"
  rm -f "$ERR_FILE"
  exit 0
fi

read -r ACTIVE FAILED <<< "$COUNTS"
case "$ACTIVE $FAILED" in
  "unknown unknown")
    echo "::warning::watchdog-recover: could not parse check-feeds runs list — NOT dispatching, will retry next run."
    exit 0
    ;;
esac
if [ "$ACTIVE" -gt 0 ]; then
  echo "check-feeds already queued/in progress ($ACTIVE run(s)) — window $KEY is being handled, skipping recovery."
  exit 0
fi
if [ "$FAILED" -ge "$RETRY_CAP" ]; then
  echo "::warning::watchdog-recover: window $KEY still incomplete after $FAILED failed check-feeds run(s) (cap $RETRY_CAP) — alerting, no further automatic recovery for this window."
  if [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ]; then
    MSG="site-to-rss: window $KEY still incomplete after $FAILED failed check-feeds run(s). No further automatic recovery will be attempted for this window — please check the Actions runs."
    if curl -s -f -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
        -d "chat_id=${TELEGRAM_CHAT_ID}" \
        -d "text=${MSG}" > /dev/null; then
      echo "watchdog-recover: Telegram alert sent for window $KEY."
    else
      echo "::warning::watchdog-recover: failed to send Telegram alert for window $KEY."
    fi
  else
    echo "::warning::watchdog-recover: TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID not set — cannot send the alert for window $KEY."
  fi
  exit 0
fi

if gh workflow run check-feeds.yml --ref main --repo "$REPO" \
    -f window_key="$KEY" 2>/tmp/watchdog-recover-dispatch.err; then
  rm -f /tmp/watchdog-recover-dispatch.err
  echo "watchdog-recover: dispatched late check-feeds for missed window $KEY (age ${AGE}s, $FAILED prior failure(s))."
  exit 0
fi
echo "::warning::watchdog-recover: failed to dispatch check-feeds for window $KEY — will retry next run."
[ -s /tmp/watchdog-recover-dispatch.err ] && cat /tmp/watchdog-recover-dispatch.err
rm -f /tmp/watchdog-recover-dispatch.err
exit 0

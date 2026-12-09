#!/usr/bin/env bash
# dispatch-check.sh — dispatch check-feeds.yml for the current window.
#
# Called by bot-poll.yml ("Dispatch check-feeds in window"). Rules
# (Claude final arbiter, fixes A1 + new dispatch):
#   * Window key comes from window.sh (current UTC time), or from $1
#     when a caller passes an explicit key (tests only).
#   * Outside a window: exit 0, nothing dispatched.
#   * Skip if the completion marker (.github/last-check-completed) is
#     at or past the window key — the marker means "check COMPLETED",
#     and it is written by check-feeds.yml after a successful check,
#     never here.
#   * Skip if one check-feeds run is queued or in progress (a single
#     `gh run list`). If that API call fails, dispatch proceeds anyway
#     — the check-feeds concurrency group serialises runs and its B1
#     gate turns any surplus run into a no-op.
#   * Retry `gh workflow run` 3x with 20s gaps (DISPATCH_RETRY_DELAY
#     overrides the gap in tests); print gh's stderr VERBATIM on each
#     failure (rate-limit logging only — no grep for "rate limit").
#     Exit 1 after 3 failures; the Commit/Chain steps still run
#     because they have `if: always()` in bot-poll.yml.
#   * NEVER writes the marker.
#
# Env: GITHUB_REPOSITORY (repo, set by the runner), MARKER_FILE
# (default .github/last-check-completed), DISPATCH_RETRY_DELAY
# (default 20). Requires `gh` (GH_TOKEN) and python3 (runs-list
# parsing; if parsing fails the guard is skipped, fail-open).
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/window.sh"

REPO="${GITHUB_REPOSITORY:-}"
if [ -z "$REPO" ]; then
  echo "::error::dispatch-check: GITHUB_REPOSITORY is not set."
  exit 1
fi
MARKER_FILE="${MARKER_FILE:-.github/last-check-completed}"
RETRY_DELAY="${DISPATCH_RETRY_DELAY:-20}"

KEY="${1:-}"
if [ -z "$KEY" ]; then
  KEY="$(window_key_now)"
fi
if [ -z "$KEY" ]; then
  echo "Outside check windows ($(date -u +%H:%M) UTC), nothing to dispatch."
  exit 0
fi

# Completion gate: a later (or equal) marker means this window is done.
MARKER="$(tr -d '[:space:]' < "$MARKER_FILE" 2>/dev/null || true)"
if [ -n "$MARKER" ] && ! valid_window_key "$MARKER"; then
  echo "::warning::dispatch-check: ignoring malformed completion marker '$MARKER' (expected YYYY-MM-DD-06/08/18)."
  MARKER=""
fi
if marker_ge "$MARKER" "$KEY"; then
  echo "check-feeds already completed for window $KEY (marker $MARKER), skipping."
  exit 0
fi

# In-flight guard: one `gh run list`, fail-open on API error.
if RUNS_JSON="$(gh run list --workflow check-feeds.yml --limit 20 \
    --json status --repo "$REPO" 2>/tmp/dispatch-check-runs.err)"; then
  ACTIVE="$(printf '%s' "$RUNS_JSON" | python3 -c \
    'import json, sys
try:
    runs = json.load(sys.stdin)
except Exception:
    print("unknown"); raise SystemExit
print(sum(1 for r in runs
           if r.get("status") in ("queued", "in_progress")))' 2>/dev/null || echo "unknown")"
  case "$ACTIVE" in
    "" | unknown)
      echo "::warning::dispatch-check: could not parse check-feeds runs list, dispatching anyway."
      ;;
    0) ;;
    *)
      echo "check-feeds already queued/in progress ($ACTIVE run(s)), skipping dispatch for window $KEY."
      exit 0
      ;;
  esac
else
  echo "::warning::dispatch-check: could not list check-feeds runs, dispatching anyway."
  [ -s /tmp/dispatch-check-runs.err ] && cat /tmp/dispatch-check-runs.err
fi
rm -f /tmp/dispatch-check-runs.err

# Dispatch with retries; gh's stderr is printed verbatim on failure.
for attempt in 1 2 3; do
  ERR_FILE="$(mktemp)"
  if gh workflow run check-feeds.yml --ref main --repo "$REPO" \
      -f window_key="$KEY" 2>"$ERR_FILE"; then
    rm -f "$ERR_FILE"
    echo "Dispatched check-feeds for window $KEY (attempt $attempt)."
    exit 0
  fi
  echo "::warning::Dispatch attempt $attempt failed for window $KEY; gh said:"
  cat "$ERR_FILE"
  rm -f "$ERR_FILE"
  if [ "$attempt" -lt 3 ]; then
    sleep "$RETRY_DELAY"
  fi
done
echo "::error::Failed to dispatch check-feeds for window $KEY after 3 attempts."
exit 1

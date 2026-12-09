#!/usr/bin/env bash
# check-gate.sh — B1 skip gate for check-feeds.yml.
#
# Derives the window key and decides whether this run should skip:
#   * schedule event: key from github.event.schedule (the cron string)
#     via window.sh — "0 6" -> -06, "30 8" -> -08, "0 18" -> -18,
#     using the run's UTC date. There is deliberately NO
#     "schedule run outside any window -> exit 0" rule: late crons
#     land outside the window by design (GitHub fires them ~50 min
#     late), and they are the backup when the poll dispatch missed.
#     An unrecognised cron string therefore runs UNGATED (fail open).
#   * workflow_dispatch with an optional window_key input: the given
#     key gates the run; with no input the run is UNGATED (manual runs
#     always run). A malformed input is ignored with a warning.
#   * ONE rule for gated runs: skip iff the completion marker
#     (.github/last-check-completed) is at or past the key. A missing
#     or malformed marker means "not completed" (fail open).
#
# Writes `skip` (true/false) and `window_key` (possibly empty) to
# $GITHUB_OUTPUT for the workflow to consume. Never fails the run:
# any doubt runs the check. NEVER writes the marker — the "Record
# completed window" step in check-feeds.yml does that, only after a
# successful check (if: success()).
#
# Env: GATE_EVENT_NAME, GATE_EVENT_SCHEDULE, GATE_INPUT_WINDOW_KEY,
# MARKER_FILE (default .github/last-check-completed), GITHUB_OUTPUT.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/window.sh"

MARKER_FILE="${MARKER_FILE:-.github/last-check-completed}"
EVENT_NAME="${GATE_EVENT_NAME:-}"
EVENT_SCHEDULE="${GATE_EVENT_SCHEDULE:-}"
INPUT_KEY="${GATE_INPUT_WINDOW_KEY:-}"

KEY=""
case "$EVENT_NAME" in
  schedule)
    KEY="$(window_key_from_cron "$EVENT_SCHEDULE")"
    if [ -z "$KEY" ]; then
      echo "::warning::check-gate: unrecognised schedule '$EVENT_SCHEDULE' — running ungated (late-cron backup)."
    fi
    ;;
  workflow_dispatch)
    if [ -n "$INPUT_KEY" ]; then
      if valid_window_key "$INPUT_KEY"; then
        KEY="$INPUT_KEY"
      else
        echo "::warning::check-gate: ignoring malformed window_key input '$INPUT_KEY' — running ungated."
      fi
    else
      echo "Manual run without window_key — running ungated."
    fi
    ;;
  *)
    echo "Event '$EVENT_NAME' has no window mapping — running ungated."
    ;;
esac

SKIP="false"
if [ -n "$KEY" ]; then
  MARKER="$(tr -d '[:space:]' < "$MARKER_FILE" 2>/dev/null || true)"
  if [ -n "$MARKER" ] && ! valid_window_key "$MARKER"; then
    echo "::warning::check-gate: ignoring malformed completion marker '$MARKER' (expected YYYY-MM-DD-06/08/18)."
    MARKER=""
  fi
  if marker_ge "$MARKER" "$KEY"; then
    SKIP="true"
    echo "Window $KEY already completed (marker $MARKER) — skipping this check."
  else
    echo "Window $KEY not completed yet (marker '${MARKER:-<none>}') — running the check."
  fi
fi

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "skip=$SKIP"
    echo "window_key=$KEY"
  } >> "$GITHUB_OUTPUT"
else
  echo "skip=$SKIP window_key=$KEY"
fi
exit 0

#!/usr/bin/env bash
# Sync the poll-loop's local offset state into the tracked
# bot-state.json and push it (chained 6h poll loop, 9 Dec 2026).
#
# The loop itself NEVER writes the tracked file (Phase B invariant):
# it writes only the local file (BOT_STATE_FILE, default
# bot-state.local.json), atomically after every handled update. This
# script is the only writer of the tracked file: copy local -> tracked,
# then push-state.sh (commit + push with rebase + field-wise merge, so
# a concurrent check-feeds push never loses either side's offset —
# merge-state.py keeps max(offset) and the newest time fields).
#
# Usage: sync-loop-state.sh [commit-message]
# Env:   BOT_STATE_FILE (default bot-state.local.json),
#        LOOP_TRIAL=1 skips the push entirely (trial mode must never
#        commit a fake offset to main) and just prints the local state.
# Exit 0 when there is nothing to sync; the push failure is loud
# (push-state.sh exits 1) instead of silent.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MSG="${1:-Loop state: $(date -u +%Y-%m-%dT%H:%M)}"
LOOP_STATE="${BOT_STATE_FILE:-bot-state.local.json}"
if [ "${LOOP_TRIAL:-0}" = "1" ]; then
  echo "sync-loop-state: trial mode — NOT pushing state"
  if [ -f "$LOOP_STATE" ]; then
    echo "sync-loop-state: local state file:"
    cat "$LOOP_STATE"
  else
    echo "sync-loop-state: no local state file yet ($LOOP_STATE)"
  fi
  exit 0
fi
if [ ! -f "$LOOP_STATE" ]; then
  echo "sync-loop-state: no local state file ($LOOP_STATE), nothing to sync"
  exit 0
fi
cp "$LOOP_STATE" bot-state.json
bash "$SCRIPT_DIR/push-state.sh" "$MSG"

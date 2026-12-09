#!/usr/bin/env bash
# Chain the next bot-poll-loop run (chained 6h poll loop, 9 Dec 2026).
#
# Same pattern as bot-poll.yml's "Chain next poll" step: a run dispatches
# its successor explicitly with `gh workflow run` (workflow_dispatch).
# That is one of the two event types GitHub lets a GITHUB_TOKEN create
# (docs: "workflow_dispatch and repository_dispatch events always
# create workflow runs" — every other GITHUB_TOKEN-triggered event,
# including the periodic offset-commit pushes, starts nothing, so the
# chain cannot recurse through pushes).
#
# Exactly-one-poller guard: if another run of this workflow is already
# non-completed, skip dispatch — that run owns the chain. The workflow's
# concurrency group (bot-poll-loop, cancel-in-progress: false) is the
# second layer: a dispatched run queues behind a live one.
#
# Usage: chain-poll-loop.sh <workflow-file> <repo> <run-id> <mode> <max-minutes> <chain-budget>
#   chain-budget  -1 = unlimited, 0 = do not chain, N > 0 = chain at most
#                 N further runs (each chained run gets N-1)
# Env: GH_TOKEN (used by the gh CLI). Retries dispatch 3 times, then
# fails loudly (exit 1) so a broken chain is visible, not silent.
set -u
WORKFLOW="${1:?workflow file required}"
REPO="${2:?repo required}"
RUN_ID="${3:?run id required}"
MODE="${4:-live}"
MAX_MINUTES="${5:-330}"
BUDGET="${6:--1}"
case "$BUDGET" in
  -1|0|[0-9]|[0-9][0-9]|[0-9][0-9][0-9]) ;;
  *) echo "::error::chain-poll-loop: invalid chain budget: $BUDGET"; exit 1 ;;
esac
if [ "$BUDGET" = "0" ]; then
  echo "chain-poll-loop: chain budget exhausted, not chaining"
  exit 0
fi
PENDING=$(gh api "repos/${REPO}/actions/workflows/${WORKFLOW}/runs?per_page=10" --jq "[.workflow_runs[] | select(.status != \"completed\" and .id != ${RUN_ID})] | length" 2>/dev/null || echo "unknown")
case "$PENDING" in
  ""|unknown)
    echo "::warning::chain-poll-loop: could not list pending runs, dispatching anyway."
    ;;
  0)
    ;;
  *)
    echo "chain-poll-loop: another $WORKFLOW run is already pending ($PENDING), skipping self-dispatch."
    exit 0
    ;;
esac
NEXT_BUDGET="$BUDGET"
if [ "$BUDGET" != "-1" ]; then
  NEXT_BUDGET=$((BUDGET - 1))
fi
for attempt in 1 2 3; do
  if gh workflow run "$WORKFLOW" --ref main --repo "$REPO" \
      -f mode="$MODE" -f max_minutes="$MAX_MINUTES" \
      -f chain_budget="$NEXT_BUDGET"; then
    echo "chain-poll-loop: dispatched next $WORKFLOW run (attempt $attempt, chain_budget=$NEXT_BUDGET)."
    exit 0
  fi
  echo "::warning::chain-poll-loop: self-dispatch attempt $attempt failed, retrying in 20s."
  sleep 20
done
echo "::error::chain-poll-loop: self-dispatch failed after 3 attempts; chain is broken until manual dispatch."
exit 1

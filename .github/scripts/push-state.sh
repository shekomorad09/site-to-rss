#!/usr/bin/env bash
# Commit + push repo state safely. NEVER silently drops a push:
# on a rebase conflict, bot-state.json is merged field-by-field
# (merge-state.py: newest last_check/last_poll/last_check_attempt/
# offset from either side wins) and seen.json is merged the same
# way (merge-seen.py: union of guids, newest seen_at per guid),
# and the completion marker .github/last-check-completed is merged
# as newest VALID window string wins (B2 — a stale marker must never
# un-record a completed window, and a malformed value must never win);
# any other conflicted file keeps the UPSTREAM version; the push is
# then retried. If the push still fails after 3 attempts the job
# FAILS loudly (exit 1) instead of reporting success.
#
# Stage mapping during `git pull --rebase` (do NOT swap these):
#   :2: is upstream (new main)      -> "theirs"
#   :3: is the commit being replayed (our run) -> "ours"
# Usage: push-state.sh "commit message"
set -u
export LC_ALL=C
MSG="${1:-Update state}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
git config user.name "site-to-rss bot"
git config user.email "actions@github.com"
git add -A
if git diff --cached --quiet; then
  echo "push-state: nothing to commit"
  exit 0
fi
git commit -m "$MSG"
for attempt in 1 2 3; do
  if git pull --rebase origin main; then
    if git push; then
      echo "push-state: pushed on attempt $attempt"
      exit 0
    fi
    echo "::warning::push-state: git push failed (attempt $attempt)"
  elif [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then
    echo "::warning::push-state: rebase conflict (attempt $attempt)"
    if git diff --name-only --diff-filter=U | grep -qx "bot-state.json"; then
      git show :3:bot-state.json > /tmp/push-state-ours.json
      git show :2:bot-state.json > /tmp/push-state-theirs.json
      if python3 "$SCRIPT_DIR/merge-state.py" \
          /tmp/push-state-ours.json /tmp/push-state-theirs.json \
          bot-state.json; then
        git add bot-state.json
      else
        git rebase --abort
        echo "::error::push-state: bot-state.json merge failed"
        exit 1
      fi
    fi
    if git diff --name-only --diff-filter=U | grep -qx "seen.json"; then
      git show :3:seen.json > /tmp/push-state-seen-ours.json
      git show :2:seen.json > /tmp/push-state-seen-theirs.json
      if python3 "$SCRIPT_DIR/merge-seen.py" \
          /tmp/push-state-seen-ours.json /tmp/push-state-seen-theirs.json \
          seen.json; then
        git add seen.json
      else
        git rebase --abort
        echo "::error::push-state: seen.json merge failed"
        exit 1
      fi
    fi
    # B2: completion marker (.github/last-check-completed) — newest
    # VALID window string wins (YYYY-MM-DD-06/08/18 sorts
    # chronologically). Validate the format before comparing: a
    # malformed value never wins. One valid side wins over a
    # malformed/missing side; if neither side is valid, keep the
    # upstream version (same as any other file below).
    if git diff --name-only --diff-filter=U | grep -qx ".github/last-check-completed"; then
      ours_m="$(git show :3:.github/last-check-completed 2>/dev/null | tr -d '[:space:]')"
      theirs_m="$(git show :2:.github/last-check-completed 2>/dev/null | tr -d '[:space:]')"
      valid_m() {
        [[ "$1" =~ ^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])-(06|08|18)$ ]]
      }
      if valid_m "$ours_m" && valid_m "$theirs_m"; then
        if [[ "$ours_m" > "$theirs_m" || "$ours_m" == "$theirs_m" ]]; then
          printf '%s\n' "$ours_m" > .github/last-check-completed
        else
          printf '%s\n' "$theirs_m" > .github/last-check-completed
        fi
        echo "::warning::push-state: marker conflict — newest valid wins ($ours_m vs $theirs_m)"
      elif valid_m "$ours_m"; then
        printf '%s\n' "$ours_m" > .github/last-check-completed
        echo "::warning::push-state: marker conflict — ours valid, theirs malformed/missing ('$theirs_m'), keeping ours ($ours_m)"
      elif valid_m "$theirs_m"; then
        printf '%s\n' "$theirs_m" > .github/last-check-completed
        echo "::warning::push-state: marker conflict — theirs valid, ours malformed/missing ('$ours_m'), keeping theirs ($theirs_m)"
      else
        echo "::warning::push-state: marker conflict — neither side valid ('$ours_m' vs '$theirs_m'), keeping upstream version"
        git checkout --ours -- .github/last-check-completed
      fi
      git add .github/last-check-completed
    fi
    # Any other conflicted file: keep the UPSTREAM version (stage :2:).
    # Only the poll run modifies sources.json / templates.json /
    # adapter-requests.json, and the *.xml feeds are derived files
    # rebuilt on the next check — so the upstream copy is the
    # correct one here, and silently keeping ours could resurrect
    # a stale config or a stale feed. Loud on purpose.
    # NOTE: during a rebase, --ours IS stage :2: (upstream, the
    # branch we are rebasing onto); --theirs would be :3: (our run).
    git diff --name-only --diff-filter=U | while IFS= read -r f; do
      echo "::warning::push-state: $f conflict — keeping upstream version (only poll modifies this file / feeds are regenerable)"
      git checkout --ours -- "$f"
      git add "$f"
    done
    if ! GIT_EDITOR=true git rebase --continue; then
      git rebase --abort
      echo "::error::push-state: rebase --continue failed"
      exit 1
    fi
    continue
  else
    echo "::error::push-state: git pull failed (not a rebase conflict)"
    exit 1
  fi
  sleep 5
done
echo "::error::push-state: push failed after 3 attempts"
exit 1

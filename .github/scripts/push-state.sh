#!/usr/bin/env bash
# Commit + push repo state safely. NEVER silently drops a push:
# on a rebase conflict, bot-state.json is merged field-by-field
# (merge-state.py: newest last_check/last_poll/offset from either
# side wins) and any other conflicted file keeps our version; the
# push is then retried. If the push still fails after 3 attempts
# the job FAILS loudly (exit 1) instead of reporting success.
# Usage: push-state.sh "commit message"
set -u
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
      git show :2:bot-state.json > /tmp/push-state-ours.json
      git show :3:bot-state.json > /tmp/push-state-theirs.json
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
    # Any other conflicted file: we are the state writer, keep ours.
    for f in $(git diff --name-only --diff-filter=U); do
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

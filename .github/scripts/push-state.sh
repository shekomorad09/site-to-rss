#!/usr/bin/env bash
# Commit + push repo state safely. NEVER silently drops a push and
# NEVER silently regresses state: BEFORE committing, the working-tree
# bot-state.json / seen.json are ALWAYS merged field-by-field with
# origin/main's versions (merge-state.py: newest last_check/last_poll/
# last_check_attempt/offset from either side wins; merge-seen.py:
# union of guids, newest seen_at per guid). Always-merge is required
# because a clean fast-forward merges nothing: the poll loop's local
# state is seeded once at run start and sync-loop-state.sh copies it
# over the tracked file every 15 min, so the second sync after a
# check-feeds push used to overwrite the merged state with stale
# last_check / seen guids and fast-forward — silent regression,
# duplicate re-posts (12 Dec 2026). The same field-wise merge runs
# again on a rebase conflict below, as a race backstop; the
# completion marker .github/last-check-completed is merged there as
# newest VALID window string wins (B2 — a stale marker must never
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
# Always-merge pre-step (see header): fetch origin/main and merge its
# bot-state.json / seen.json into the working tree BEFORE committing,
# so a stale working-tree copy can never fast-forward over newer
# state. Ours = working tree (this run), theirs = origin/main — the
# same argument order as the rebase-conflict merge below. A fetch
# failure is fatal: never push unmerged state.
if ! git fetch origin main; then
  echo "::error::push-state: git fetch origin main failed — refusing to push unmerged state"
  exit 1
fi
premerge_state() {
  # $1 = tracked file, $2 = merge script, $3 = temp-file tag
  if ! git cat-file -e "origin/main:$1" 2>/dev/null; then
    echo "push-state: $1 not on origin/main yet — nothing to pre-merge"
    return 0
  fi
  if [ ! -f "$1" ]; then
    echo "::warning::push-state: $1 missing from working tree — restoring origin/main version"
    git show "origin/main:$1" > "$1"
    return 0
  fi
  cp "$1" "/tmp/push-state-$3-ours.json"
  git show "origin/main:$1" > "/tmp/push-state-$3-theirs.json"
  if ! python3 "$SCRIPT_DIR/$2" \
      "/tmp/push-state-$3-ours.json" "/tmp/push-state-$3-theirs.json" \
      "$1"; then
    echo "::error::push-state: pre-merge of $1 with origin/main failed"
    exit 1
  fi
}
premerge_state bot-state.json merge-state.py state
premerge_state seen.json merge-seen.py seen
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

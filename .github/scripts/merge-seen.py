#!/usr/bin/env python3
"""Merge two seen.json versions after a git rebase conflict.

Usage: merge-seen.py <ours> <theirs> <output>
  ours   — our run's version (the state this run wrote)
  theirs — the new main's version (a concurrent run's state)

During `git pull --rebase`, stage :2: is upstream (new main) and
:3: is the commit being replayed (our run) — so callers must pass
:3: as ours and :2: as theirs (see push-state.sh).

Merge rules (seen.json v2 format):
  guids            — union of both lists (sorted in the output).
  seen_at          — per guid the MAX timestamp wins; a guid missing
                     from seen_at counts as the oldest
                     ("1970-01-01T00:00:00Z").
  deliveries       — union per delivery-id per chat; "sent" wins
                     (a recorded delivery is never un-recorded).
  last_check,
  last_check_attempt — the max wins (plain string comparison works
                     for ISO UTC timestamps).
  pruning          — AFTER the union, guids are pruned to the newest
                     KEEP (200) by seen_at, so the always-merge in
                     push-state.sh can no longer resurrect pruned
                     guids and defeat the weekly pruning (the bound
                     is enforced on every merge, not just weekly).
                     A guid with a pending deliveries entry is NEVER
                     pruned (its per-chat "sent" record is the
                     duplicate guard for an in-flight delivery), and
                     deliveries entries themselves are never dropped
                     here. Bound: len(guids) <= KEEP + (pending
                     delivery guids), and pruning never takes the
                     file below KEEP entries. Keep KEEP in sync with
                     maintenance.py.
  Any other key    — preserved from theirs, then ours-wins for
                     unknown keys (mirrors merge-state.py).

Missing keys default to {} / None; a legacy flat list of guids is
treated as {"guids": [...]}. Stdlib only.
"""
import json
import os
import sys

EPOCH = "1970-01-01T00:00:00Z"
# Newest guids kept after every merge (see docstring). Keep in sync
# with maintenance.KEEP — tests.py T26 asserts they match.
KEEP = 200


def _as_dict(data):
    """seen.json as a dict; a legacy flat guid list becomes
    {"guids": [...]}; anything else becomes {}."""
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        return {"guids": data}
    return {}


def merge_seen(ours, theirs):
    ours = _as_dict(ours)
    theirs = _as_dict(theirs)
    out = dict(theirs)
    guids = sorted(set(ours.get("guids") or [])
                   | set(theirs.get("guids") or []))
    if guids:
        out["guids"] = guids
    else:
        out.pop("guids", None)
    seen_at = {}
    for src in (theirs.get("seen_at") or {},
                ours.get("seen_at") or {}):
        if isinstance(src, dict):
            for guid, ts in src.items():
                ts = ts or EPOCH
                if guid not in seen_at or ts > seen_at[guid]:
                    seen_at[guid] = ts
    # Backfill: a guid with no seen_at entry at all counts as oldest.
    for guid in guids:
        seen_at.setdefault(guid, EPOCH)
    if seen_at:
        out["seen_at"] = seen_at
    else:
        out.pop("seen_at", None)
    deliveries = {}
    for src in (theirs.get("deliveries") or {},
                ours.get("deliveries") or {}):
        if isinstance(src, dict):
            for did, chats in src.items():
                if not isinstance(chats, dict):
                    continue
                merged_chats = dict(deliveries.get(did) or {})
                for chat, status in chats.items():
                    # "sent" wins: a recorded delivery is never lost.
                    if status == "sent" or chat not in merged_chats:
                        merged_chats[chat] = status
                deliveries[did] = merged_chats
    if deliveries:
        out["deliveries"] = deliveries
    else:
        out.pop("deliveries", None)
    # Post-union prune (see docstring): bound growth on EVERY merge so
    # a stale origin copy cannot resurrect pruned guids. Pending
    # deliveries are protected; deliveries are never dropped.
    if len(guids) > KEEP:
        ranked = sorted(guids, key=lambda g: seen_at.get(g) or EPOCH)
        kept = set(ranked[-KEEP:]) | (set(deliveries) & set(guids))
        guids = sorted(kept)
        out["guids"] = guids
        seen_at = {g: ts for g, ts in seen_at.items() if g in kept}
        out["seen_at"] = seen_at
    for f in ("last_check", "last_check_attempt"):
        o, t = ours.get(f), theirs.get(f)
        if o and (not t or o > t):
            out[f] = o
    for k, v in ours.items():
        if k not in ("guids", "seen_at", "deliveries",
                     "last_check", "last_check_attempt"):
            out[k] = v
    return out


def main():
    ours_p, theirs_p, out_p = sys.argv[1:4]
    with open(ours_p, encoding="utf-8") as f:
        ours = json.load(f)
    with open(theirs_p, encoding="utf-8") as f:
        theirs = json.load(f)
    merged = merge_seen(ours, theirs)
    tmp_p = out_p + ".tmp"
    with open(tmp_p, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp_p, out_p)


if __name__ == "__main__":
    main()

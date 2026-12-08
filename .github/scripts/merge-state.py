#!/usr/bin/env python3
"""Merge two bot-state.json versions after a git rebase conflict.

Usage: merge-state.py <ours> <theirs> <output>
  ours   — our run's version (the state this run wrote)
  theirs — the new main's version (a concurrent run's state)

Rule: start from theirs, then take the newest value of each
time/offset field from either side, union allowed_chat_ids, and
merge pending dicts (ours wins per chat id). Nothing is lost:
a last_check, last_poll, or offset advance from either side
survives the merge. Stdlib only.
"""
import json
import sys

TIME_FIELDS = ("last_check", "last_poll")


def merge(ours, theirs):
    out = dict(theirs)
    for f in TIME_FIELDS:
        o, t = ours.get(f), theirs.get(f)
        if o and (not t or o > t):
            out[f] = o
    o_off, t_off = ours.get("offset"), theirs.get("offset")
    if isinstance(o_off, int) and isinstance(t_off, int):
        out["offset"] = max(o_off, t_off)
    elif o_off is not None:
        out["offset"] = o_off
    ids = []
    for src in (theirs.get("allowed_chat_ids") or [],
                ours.get("allowed_chat_ids") or []):
        for c in src:
            if c not in ids:
                ids.append(c)
    if ids:
        out["allowed_chat_ids"] = ids
    pend = dict(theirs.get("pending") or {})
    pend.update(ours.get("pending") or {})
    if pend:
        out["pending"] = pend
    else:
        out.pop("pending", None)
    for k, v in ours.items():
        if k not in ("last_check", "last_poll", "offset",
                     "allowed_chat_ids", "pending"):
            out[k] = v
    return out


def main():
    ours_p, theirs_p, out_p = sys.argv[1:4]
    with open(ours_p, encoding="utf-8") as f:
        ours = json.load(f)
    with open(theirs_p, encoding="utf-8") as f:
        theirs = json.load(f)
    merged = merge(ours, theirs)
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    main()

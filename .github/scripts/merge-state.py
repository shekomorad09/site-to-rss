#!/usr/bin/env python3
"""Merge two bot-state.json versions after a git rebase conflict.

Usage: merge-state.py <ours> <theirs> <output>
  ours   — our run's version (the state this run wrote)
  theirs — the new main's version (a concurrent run's state)

Rule: start from theirs, then take the newest value of each
time/offset field from either side, union allowed_chat_ids, and
merge pending dicts per chat (the entry with the newest "at"
wins; entries older than that chat's pending_cleared timestamp
are dropped). failed_updates are unioned by update_id, newest
first, capped at 20. pending_cleared keeps the newest timestamp
per chat. Nothing is lost: a last_check, last_poll,
last_check_attempt, or offset advance from either side survives
the merge. Stdlib only.
"""
import json
import os
import sys

TIME_FIELDS = ("last_check", "last_poll", "last_check_attempt")
FAILED_UPDATES_CAP = 20


def _at(entry):
    """Timestamp of a pending / failed-update entry; missing = oldest."""
    if isinstance(entry, dict):
        return entry.get("at") or ""
    return ""


def merge(ours, theirs):
    out = dict(theirs)
    for f in TIME_FIELDS:
        o, t = ours.get(f), theirs.get(f)
        if o and (not t or o > t):
            out[f] = o
    o_off, t_off = ours.get("offset"), theirs.get("offset")
    if type(o_off) is int and type(t_off) is int:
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
    # pending_cleared: newest timestamp per chat wins; kept in output.
    cleared = {}
    for src in (theirs.get("pending_cleared") or {},
                ours.get("pending_cleared") or {}):
        if isinstance(src, dict):
            for chat, ts in src.items():
                if ts and (chat not in cleared or ts > cleared[chat]):
                    cleared[chat] = ts
    if cleared:
        out["pending_cleared"] = cleared
    else:
        out.pop("pending_cleared", None)
    # pending: per chat the entry with the newest "at" wins; then
    # drop any entry older than that chat's pending_cleared time.
    pend = {}
    for src in (theirs.get("pending") or {},
                ours.get("pending") or {}):
        if isinstance(src, dict):
            for chat, entry in src.items():
                if chat not in pend or _at(entry) > _at(pend[chat]):
                    pend[chat] = entry
    pend = {chat: entry for chat, entry in pend.items()
            if chat not in cleared or _at(entry) >= cleared[chat]}
    if pend:
        out["pending"] = pend
    else:
        out.pop("pending", None)
    # failed_updates: union by update_id, newest first by "at", cap 20.
    failed = {}
    for src in (theirs.get("failed_updates") or [],
                ours.get("failed_updates") or []):
        if isinstance(src, list):
            for entry in src:
                if not isinstance(entry, dict):
                    continue
                uid = entry.get("update_id")
                if uid is None:
                    continue
                if uid not in failed or _at(entry) > _at(failed[uid]):
                    failed[uid] = entry
    failed_list = sorted(failed.values(), key=_at, reverse=True)
    failed_list = failed_list[:FAILED_UPDATES_CAP]
    if failed_list:
        out["failed_updates"] = failed_list
    else:
        out.pop("failed_updates", None)
    for k, v in ours.items():
        if k not in TIME_FIELDS + ("offset", "allowed_chat_ids",
                                   "pending", "pending_cleared",
                                   "failed_updates"):
            out[k] = v
    return out


def main():
    ours_p, theirs_p, out_p = sys.argv[1:4]
    with open(ours_p, encoding="utf-8") as f:
        ours = json.load(f)
    with open(theirs_p, encoding="utf-8") as f:
        theirs = json.load(f)
    merged = merge(ours, theirs)
    tmp_p = out_p + ".tmp"
    with open(tmp_p, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp_p, out_p)


if __name__ == "__main__":
    main()

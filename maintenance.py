#!/usr/bin/env python3
"""Weekly maintenance for site-to-rss (see weekly-maintenance.yml,
Sundays 07:00 UTC).

- Prune seen.json: keep only the newest 200 guids (KEEP; the same
  bound merge-seen.py enforces after every push-state merge, so the
  always-merge cannot resurrect pruned guids). A guid with a pending
  deliveries entry is never pruned and deliveries entries are never
  dropped by pruning — the per-chat "sent" record is the duplicate
  guard for an in-flight delivery. Bound: len(guids) <= KEEP +
  (pending delivery guids). "Newest" is
  decided by the seen_at timestamps in the v2 format
  ({"guids": [...], "seen_at": {guid: "ISO UTC ts"}, "deliveries":
  {...}, ...}); a guid with no seen_at entry counts as the oldest.
  Without seen_at (legacy data) pruning falls back to keeping the
  tail of the stored list order — list order is NOT a reliable age
  signal (the guids list is stored sorted, which says nothing about
  which entry is newest). Pruned guids are also dropped from
  seen_at (deliveries are preserved whole). The file's structure
  is preserved as-is:
  a bare list or a per-source dict {key: [guids]} are handled the
  same way. Nothing is rewritten unless something was actually pruned.
- Refresh the "## Status" section in README.md with the last
  maintenance date (UTC), the number of registered sources, and the
  total seen items.

Stdlib only. Safe to run by hand: python3 maintenance.py
"""
import json
import os
import re
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Keep in sync with .github/scripts/merge-seen.py KEEP (T26 checks).
KEEP = 200
# A guid with no seen_at entry counts as the oldest.
EPOCH = "1970-01-01T00:00:00Z"


def prune_guids(guids, seen_at=None, keep=KEEP, protect=frozenset()):
    """Dedupe, keep only the newest `keep` entries.

    With seen_at (v2 dict): keep the `keep` guids with the NEWEST
    seen_at timestamps (missing timestamp = epoch, i.e. oldest);
    the result is returned sorted, matching the v2 format's sorted
    guids list.
    Without seen_at: legacy-only fallback — keep the tail of the
    stored list order (the old behaviour).
    """
    deduped = list(dict.fromkeys(guids))
    protected = set(protect) & set(deduped)
    if seen_at is None:
        if len(deduped) <= keep:
            return deduped
        return [g for g in deduped
                if g in protected or g in set(deduped[-keep:])]
    if len(deduped) <= keep:
        return sorted(deduped)
    ranked = sorted(deduped, key=lambda g: seen_at.get(g) or EPOCH)
    return sorted(set(ranked[-keep:]) | protected)


def prune_seen(data, keep=KEEP):
    """Prune seen data, preserving its structure.
    Returns (new_data, removed_count).

    v2 dict ({"guids": [...], "seen_at": {...}, "deliveries": ...}):
    guids are pruned by seen_at, and pruned guids are also dropped
    from seen_at and deliveries. Flat list / per-source dict inputs
    keep the old behaviour.
    """
    if isinstance(data, list):
        new = prune_guids(data, keep=keep)
        return new, len(data) - len(new)
    if isinstance(data, dict):
        if isinstance(data.get("guids"), list):
            seen_at = data.get("seen_at")
            if not isinstance(seen_at, dict):
                seen_at = None
            deliveries = data.get("deliveries")
            protect = (set(deliveries)
                       if isinstance(deliveries, dict) else set())
            new = prune_guids(data["guids"], seen_at, keep=keep,
                              protect=protect)
            kept = set(new)
            out = dict(data)
            out["guids"] = new
            if isinstance(data.get("seen_at"), dict):
                out["seen_at"] = {g: ts for g, ts in
                                  data["seen_at"].items() if g in kept}
            # deliveries preserved whole: a pending per-chat "sent"
            # record must survive pruning or that chat could be
            # re-sent the same item (duplicate).
            return out, len(data["guids"]) - len(new)
        # per-source dict: {key: [guids, ...]} — prune each list
        out, removed = {}, 0
        for k, v in data.items():
            if isinstance(v, list):
                nv = prune_guids(v, keep=keep)
                removed += len(v) - len(nv)
                out[k] = nv
            else:
                out[k] = v
        return out, removed
    return data, 0


def count_seen(data):
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        if isinstance(data.get("guids"), list):
            return len(data["guids"])
        return sum(len(v) for v in data.values() if isinstance(v, list))
    return 0


def update_readme_status(readme_path, sources_count, seen_total,
                         when=None):
    """Rewrite the '## Status' section in place (or append it if
    missing). Returns the timestamp string that was written."""
    when = when or datetime.now(timezone.utc)
    stamp = when.strftime("%Y-%m-%d %H:%M UTC")
    block = ("## Status\n\n"
             f"- آخر صيانة أسبوعية: {stamp}\n"
             f"- المصادر المسجلة: {sources_count}\n"
             f"- عناصر شافها البوت قبل كده (seen): {seen_total}\n\n")
    with open(readme_path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"^## Status\n", text, re.M)
    if m:
        nxt = re.search(r"^## ", text[m.end():], re.M)
        end = m.end() + nxt.start() if nxt else len(text)
        text = text[:m.start()] + block + text[end:]
    else:
        text = text.rstrip("\n") + "\n\n" + block
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(text)
    return stamp


def main():
    seen_path = os.path.join(BASE_DIR, "seen.json")
    with open(seen_path, encoding="utf-8") as f:
        seen = json.load(f)
    new_seen, removed = prune_seen(seen)
    if removed:
        tmp_path = seen_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(new_seen, f, ensure_ascii=False, indent=2,
                      sort_keys=True)
            f.write("\n")
        os.replace(tmp_path, seen_path)
    with open(os.path.join(BASE_DIR, "sources.json"),
              encoding="utf-8") as f:
        sources = json.load(f)
    stamp = update_readme_status(
        os.path.join(BASE_DIR, "README.md"), len(sources),
        count_seen(new_seen))
    print(f"maintenance: pruned {removed} guids, "
          f"sources={len(sources)}, seen={count_seen(new_seen)}, "
          f"status={stamp}")


if __name__ == "__main__":
    main()

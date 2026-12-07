#!/usr/bin/env python3
"""Weekly maintenance for site-to-rss (see weekly-maintenance.yml,
Sundays 07:00 UTC).

- Prune seen.json: keep only the newest 200 guids. The list is stored
  sorted (check_and_post writes sorted guids), so the newest entries
  are at the end; pruning drops the oldest from the front. The file's
  structure is preserved as-is: {"guids": [...], "last_check": ...};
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
KEEP = 200


def prune_guids(guids, keep=KEEP):
    """Dedupe (keep order), keep only the newest `keep` entries."""
    deduped = list(dict.fromkeys(guids))
    return deduped[-keep:] if len(deduped) > keep else deduped


def prune_seen(data, keep=KEEP):
    """Prune seen data, preserving its structure.
    Returns (new_data, removed_count)."""
    if isinstance(data, list):
        new = prune_guids(data, keep)
        return new, len(data) - len(new)
    if isinstance(data, dict):
        if isinstance(data.get("guids"), list):
            new = prune_guids(data["guids"], keep)
            out = dict(data)
            out["guids"] = new
            return out, len(data["guids"]) - len(new)
        # per-source dict: {key: [guids, ...]} — prune each list
        out, removed = {}, 0
        for k, v in data.items():
            if isinstance(v, list):
                nv = prune_guids(v, keep)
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
        with open(seen_path, "w", encoding="utf-8") as f:
            json.dump(new_seen, f, ensure_ascii=False, indent=2,
                      sort_keys=True)
            f.write("\n")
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

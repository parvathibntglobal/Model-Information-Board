"""What the rare-pair rule adds to the News page's story grouping (2026-12-31).

    python docs/measurements/news-story-grouping-2026-12-31.py <headlines.json> \\
        [pair_title_max pair_min_words]

Runs judge/news_stories.py `group` itself twice over saved headlines - the pair
rule off, then on - and prints the counts and every multi-source group that is
new or changed, for reading by hand. The file is publishers' headlines only:
{"stored": [every stored title], "items": [{id, source_key, title, at, models}]}.
Offline: no database, no network. Findings: news-story-grouping-2026-12-31.md.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from judge import news_stories as ns  # noqa: E402

OFF = 10**6  # no two headlines share this many words: the rule never fires


def groups(items: list[dict], df_titles: Counter, df_pairs: Counter, r: dict) -> list[list[dict]]:
    stories = ns.group([dict(i) for i in items], df_titles=df_titles, df_pairs=df_pairs, r=r)
    return [s for s in stories if len({i["source_key"] for i in s}) > 1]


def main(path: str, *limits: str) -> None:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    r = ns.rules()
    if limits:
        r = r | {"pair_title_max": int(limits[0]), "pair_min_words": int(limits[1])}
    stop = r["stop_words"]
    items = sorted(({**i, "at": datetime.fromisoformat(i["at"]), "models": set(i["models"])}
                    for i in data["items"]), key=lambda i: i["at"])
    df_titles = Counter(w for t in data["stored"] for w in ns.content_words(t, stop))
    df_pairs = Counter(p for t in data["stored"] for p in ns.pairs(ns.words(t), stop))
    before = groups(items, df_titles, df_pairs, r | {"pair_min_words": OFF})
    after = groups(items, df_titles, df_pairs, r)
    had = {frozenset(i["id"] for i in s) for s in before}
    changed = [s for s in after if frozenset(i["id"] for i in s) not in had]
    print(f"{len(items)} headlines, {items[0]['at']:%Y-%m-%d} to {items[-1]['at']:%Y-%m-%d}; "
          f"{len(data['stored'])} stored titles")
    print(f"pair_title_max {r['pair_title_max']}, pair_min_words {r['pair_min_words']}")
    print(f"multi-source groups: {len(before)} without the pair rule, {len(after)} with it; "
          f"{len(changed)} new or changed")
    for n, s in enumerate(changed, 1):
        print(f"\n{n}.")
        for i in s:
            print(f"   {i['at']:%m-%d %H:%M} {i['source_key']:16s} {i['title'][:130]}")


if __name__ == "__main__":
    main(*sys.argv[1:])

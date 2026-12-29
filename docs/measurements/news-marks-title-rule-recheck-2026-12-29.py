"""News marks (#814), the re-check promised on 2026-12-21: is the title-only rule
right on stories it was not chosen from? Read-only. Run from the repo root:

    MIB_DSN=<database url> python docs/measurements/news-marks-title-rule-recheck-2026-12-29.py

Add `list <file>` to write every pair of the population to <file>, for reading by hand.
Without it, the verdicts in the .tsv beside this file are recounted against the
stories `judge.news_stories.full_view` builds now.

Population, fixed on the PR before any story was read: every story whose first
headline is dated after 2026-12-21, and every story-model pair in it.

The bar, fixed at the same time, over the pairs named in a TITLE: at least 85%
are the story's subject AND at most 1 is a wrong name match; under 20 pairs, a
week is added before deciding. Verdicts S / M / W are those of
news-marks-model-list-check-2026-12-21.py.

A judged pair that is no longer in the view is reported as not found, and a pair
in the view with no verdict is reported as unjudged. Neither is counted.
"""
from __future__ import annotations

import collections
import csv
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import psycopg  # noqa: E402

from judge import news, news_stories  # noqa: E402

TSV = pathlib.Path(__file__).with_suffix(".tsv")
AFTER = "2026-12-21"  # a first headline dated later than this day

with psycopg.connect(os.environ["MIB_DSN"], options="-c default_transaction_read_only=on") as conn:
    view = news_stories.full_view(conn)
    names, _ = news.model_names(conn, min_chars=news._contract()["story"]["min_name_chars"])
pattern = news.name_pattern(names)


def named(text: str) -> set[str]:
    return set(news.mentioned_models(text or "", names, len(names), pattern, trace=False))


stories = view["stories"]
new = [s for s in stories if s.get("first_at") and str(s["first_at"])[:10] > AFTER]
undated = sum(1 for s in stories if not s.get("first_at"))
pairs = {}
for s in new:
    titles = set().union(*(named(h["title"]) for h in s["headlines"]))
    for m in s["models"]:
        pairs[(s["key"], m["id"])] = (s, "title" if m["id"] in titles else "brief only")
print(f"stories: {len(stories)}, first dated after {AFTER}: {len(new)}, "
      f"undated and left out: {undated}, with a model: {sum(1 for s in new if s['models'])}")
place = collections.Counter(w for _, w in pairs.values())
print(f"pairs: {len(pairs)}, named in a title: {place['title']}, brief only: {place['brief only']}")

if len(sys.argv) > 2 and sys.argv[1] == "list":
    rows = [{"story_key": k, "first_at": str(s["first_at"])[:10], "model": m, "where": w,
             "headlines": [{"title": h["title"], "names_it": m in named(h["title"]),
                            "source": h.get("source"), "brief": h.get("summary")}
                           for h in s["headlines"]]}
            for (k, m), (s, w) in sorted(pairs.items())]
    pathlib.Path(sys.argv[2]).write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit()

with open(TSV, encoding="utf-8") as f:
    judged = {(r["story_key"], r["model"]): r["verdict"] for r in csv.DictReader(f, delimiter="\t")}
gone, unjudged = sorted(set(judged) - set(pairs)), sorted(set(pairs) - set(judged))
print(f"judged pairs: {len(judged)}, not found now: {len(gone)}, "
      f"in the view but unjudged: {len(unjudged)}")
for k in (gone + unjudged)[:20]:
    print("  ", "not found:" if k in judged else "unjudged:", k)
count = collections.Counter((pairs[k][1], judged[k]) for k in judged if k in pairs)
for where in ("title", "brief only"):
    row = {v: count[(where, v)] for v in "SMW"}
    print(f"{where:10s} subject {row['S']:3d} | mention {row['M']:3d} | "
          f"wrong {row['W']} | of {sum(row.values())}")

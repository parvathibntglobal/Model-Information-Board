"""Site review phase 6 part D, step 1 (#798): how often is a News story's model
list right? Recounts the hand judgments in
news-marks-model-list-check-2026-12-21.tsv against the stories
`judge.news_stories.full_view` builds now, and splits them by where the model
is named: in some headline's TITLE, or only in a brief.

Read-only. Run from the repo root:
    MIB_DSN=<database url> python docs/measurements/news-marks-model-list-check-2026-12-21.py

Verdicts (one per story-model pair, read by hand on 2026-12-21):
  S  subject  the story is about this model (its release, a test of it, a
              comparison it is part of, a change to it)
  M  mention  the right model is named, but the story is about something else
  W  wrong    the name points to a different model

A story whose key or model list has changed since 2026-12-21 is reported as
not found, never counted: the judgments describe the stories as they were.
"""
from __future__ import annotations

import collections
import csv
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import psycopg  # noqa: E402

from judge import news, news_stories  # noqa: E402

TSV = pathlib.Path(__file__).with_suffix(".tsv")

with open(TSV, encoding="utf-8") as f:
    judged = {(r["story_key"], r["model"]): r["verdict"]
              for r in csv.DictReader(f, delimiter="\t")}

with psycopg.connect(os.environ["MIB_DSN"], options="-c default_transaction_read_only=on") as conn:
    view = news_stories.full_view(conn)
    names, _ = news.model_names(conn, min_chars=news._contract()["story"]["min_name_chars"])
pattern = news.name_pattern(names)

stories = view["stories"]
with_models = [s for s in stories if s["models"]]
print(f"stories now: {len(stories)}, with a model: {len(with_models)}, "
      f"window from {view.get('since')}")

seen, place = set(), collections.Counter()
for s in with_models:
    in_title = {m for h in s["headlines"]
                for m in news.mentioned_models(h["title"], names, len(names), pattern, trace=False)}
    for m in s["models"]:
        v = judged.get((s["key"], m["id"]))
        if v is None:
            continue
        seen.add((s["key"], m["id"]))
        place[("title" if m["id"] in in_title else "brief only", v)] += 1

missing = sorted(set(judged) - seen)
print(f"judged pairs: {len(judged)}, found now: {len(seen)}, not found: {len(missing)}")
for k in missing[:20]:
    print("   not found:", k)
total = collections.Counter(judged[k] for k in seen)
print(f"subject {total['S']} | mention {total['M']} | wrong {total['W']} | of {len(seen)}")
for where in ("title", "brief only"):
    row = {v: place[(where, v)] for v in "SMW"}
    print(f"{where:10s} subject {row['S']:3d} | mention {row['M']:3d} | "
          f"wrong {row['W']} | of {sum(row.values())}")

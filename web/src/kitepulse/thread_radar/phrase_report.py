"""Which X phrase brought the best posts? One report, a section per topic.

    py -3.12 web/src/kitepulse/thread_radar/phrase_report.py var/thread-radar/<stamp>
    py -3.12 web/src/kitepulse/thread_radar/phrase_report.py var/thread-radar-try/<stamp>
    py -3.12 web/src/kitepulse/thread_radar/phrase_report.py var/thread-radar-try \
        --out var/thread-radar-try/report.txt
    py -3.12 web/src/kitepulse/thread_radar/phrase_report.py <folder> --csv phrases.csv

Reads threads.jsonl (run.py) or result.json (try_one_phrase.py). Given a
parent folder, reads every run in it, and a topic tried in several runs is
taken from the newest only. No API call, no model call.

Each X post is credited to a phrase:
- a search of ONE phrase credits that phrase (the search brought the post,
  even where X matched the words apart, as unquoted searches did before
  2026-11-25);
- a search of several phrases joined by OR (try_one_phrase.py --topic)
  credits every phrase that appears in the post as written, and
  "(no phrase as written)" when none does.

Columns, per phrase:
    returned  posts X returned for it
    filtered  posts prefilter.py dropped before the model (bait, a near copy,
              an author past the cap); 0 in runs before 2026-11-25
    judged    posts the model judged (the rest were filtered, duplicates, too
              old, or past the per-search limit; threads.jsonl says which)
    high, medium, low   the fit code set from the model's score
    failed    the model's answer failed a code check, or the call failed
    promo     judged posts the model called showing_own_tool or
              news_or_release (announcements and self-promotion)
Sorted by high, then medium. Below the table, every high, medium and low post
is listed under its phrase by its X link. Every count is of THIS run's posts only: one run
of one 30-day window, Top order, so a phrase with 0 high here may do better in
another week.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

PROMO = ("showing_own_tool", "news_or_release")
NO_PHRASE = "(no phrase as written)"
COLS = ("returned", "filtered", "judged", "high", "medium", "low", "failed", "promo")
FILTERED = "prefilter: "     # prefilter.PREFIX; not imported, so this file needs no engine


def _bare(p: str) -> str:
    return p.strip().strip('"').lower()


def words(s: str) -> str:
    """Letters and digits only, one space between words, the way X compares a
    phrase: "5-hour limit" matches "5 hour limit". A literal comparison
    credited takahiro_ish's "5 hour limit" (a high post) to no phrase in probe
    20261125T075034Z."""
    return " ".join(re.sub(r"[^\w]+", " ", s.lower()).split())


def load_posts(folder: Path) -> list[dict]:
    if (folder / "threads.jsonl").exists():
        # split("\n"), not splitlines(): a tweet can hold U+2028 (see run.py).
        text = (folder / "threads.jsonl").read_text(encoding="utf-8")
        return [json.loads(ln) for ln in text.split("\n") if ln.strip()]
    if (folder / "result.json").exists():
        return json.loads((folder / "result.json").read_text(encoding="utf-8"))["posts"]
    sys.exit(f"no threads.jsonl or result.json in {folder}")


def credited(post: dict) -> tuple[str, list[str]]:
    """(topic, phrases credited with this post)."""
    topic, _, searched = post.get("found_by", "").partition(": ")
    parts = [p for p in searched.split(" OR ") if p.strip()]
    if len(parts) <= 1:
        return topic, [searched or "(unknown)"]
    text = f" {words(post.get('text', ''))} "
    hits = [p for p in parts if f" {words(p)} " in text]
    return topic, hits or [NO_PHRASE]


def tally(posts: list[dict]) -> dict[tuple[str, str], dict]:
    rows: dict[tuple[str, str], dict] = defaultdict(lambda: dict.fromkeys(COLS, 0)
                                                    | {"high_posts": [], "medium_posts": [],
                                                       "low_posts": []})
    for t in posts:
        if t.get("platform") != "x":
            continue
        topic, phrases = credited(t)
        m = t.get("model") or {}
        args = m.get("arguments") or {}
        kind = args.get("thread_kind") or (m.get("post_check") or {}).get("thread_kind")
        # A post the model was asked about; a dropped or unjudged one has no
        # model answer (or a not_sorted one when the model step had stopped).
        judged = m.get("state") not in (None, "not_sorted")
        for ph in phrases:
            r = rows[(topic, ph)]
            r["returned"] += 1
            r["filtered"] += (t.get("drop_reason") or "").startswith(FILTERED)
            if not judged:
                continue
            r["judged"] += 1
            fit = m.get("fit")
            if m.get("state") in ("invalid", "failed") and not fit:
                r["failed"] += 1
            elif fit in ("high", "medium", "low"):
                r[fit] += 1
                r[f"{fit}_posts"].append({"url": t.get("url")})
            r["promo"] += kind in PROMO
    return rows


def _is_run(folder: Path) -> bool:
    return (folder / "threads.jsonl").exists() or (folder / "result.json").exists()


def collect(folders: list[Path]) -> tuple[list[dict], list[str]]:
    """Every post from the given run folders. A folder that is not a run is
    read as a parent of runs (e.g. var/thread-radar-try). Runs are taken
    newest first, and a topic already read from a newer run is skipped in an
    older one, so a topic tried twice is reported once, from its last try."""
    runs: list[Path] = []
    for f in folders:
        if _is_run(f):
            runs.append(f)
        elif f.is_dir():
            runs += [d for d in f.iterdir() if d.is_dir() and _is_run(d)]
        else:
            sys.exit(f"no run folder at {f}")
    if not runs:
        sys.exit(f"no threads.jsonl or result.json in {[str(f) for f in folders]}")
    posts, used, seen, empty = [], [], set(), []
    for run in sorted(set(runs), key=lambda d: d.name, reverse=True):
        mine = [t for t in load_posts(run) if t.get("platform") == "x"]
        if not mine:
            # A search X answered with no posts still ran: name its topic,
            # or "0 posts" would read as "topic not tried" (surveillance-fear,
            # 20261125T120359Z).
            topic = _empty_run_topic(run)
            if topic and topic not in seen:
                used.append(f"{run.name}: {topic} (X returned 0 posts)")
                empty.append(topic)
                seen.add(topic)
            continue
        new = {credited(t)[0] for t in mine} - seen
        keep = [t for t in mine if credited(t)[0] in new]
        if keep:
            posts += keep
            used.append(f"{run.name}: {', '.join(sorted(new))}")
        seen |= new
    return posts, used, empty


X_KEYWORDS = Path(__file__).resolve().parent / "config" / "x_keywords.yaml"


def _empty_run_topic(run: Path) -> str | None:
    """The topic of a try_one_phrase.py run with no posts: result.json's
    `topic`, or, for runs written before it was stored (2026-11-25), the topic
    whose x_keywords.yaml phrases are all in the searched phrase."""
    f = run / "result.json"
    if not f.exists():
        return None
    res = json.loads(f.read_text(encoding="utf-8"))
    if res.get("topic"):
        return res["topic"]
    import yaml
    searched = {_bare(p) for p in res.get("phrase", "").split(" OR ")}
    topics = yaml.safe_load(X_KEYWORDS.read_text(encoding="utf-8"))["topics"]
    for key, t in topics.items():
        if {_bare(str(p)) for p in t["phrases"]} <= searched:
            return key
    return None


def is_topic_run(folder: Path) -> bool:
    """A try_one_phrase.py --topic run: its search joined the phrases by OR."""
    f = folder / "result.json"
    if not f.exists():
        return False
    return " OR " in json.loads(f.read_text(encoding="utf-8")).get("phrase", "")


def write_topic_report(parent: Path, out_file: Path) -> list[str]:
    """Rebuild one report from every --topic run under `parent`, the newest
    run per topic. Single-phrase probes are left out. Called by
    try_one_phrase.py after each --topic run."""
    runs = [d for d in parent.iterdir() if d.is_dir() and is_topic_run(d)]
    posts, used, empty = collect(runs)
    lines = report(tally(posts), used, empty)
    out_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return used


def report(rows: dict[tuple[str, str], dict], used: list[str],
           empty: list[str] = ()) -> list[str]:
    out = [f"Thread Radar X phrase report, from {len(used)} run(s):"]
    out += [f"  {u}" for u in used]
    out.append("A post credited to several phrases counts once under each, so the "
               "phrase rows can add up to more than the posts.")
    head = f"  {'phrase':34} " + " ".join(f"{c:>8}" for c in COLS)
    grand = dict.fromkeys(COLS, 0)
    for topic in sorted({k[0] for k in rows} | set(empty)):
        if topic in empty:
            out += ["", "=" * len(head), f"TOPIC: {topic}", "=" * len(head),
                    "  X returned 0 posts for this topic's search."]
            continue
        keys = sorted((k for k in rows if k[0] == topic),
                      key=lambda k: (-rows[k]["high"], -rows[k]["medium"],
                                     -rows[k]["judged"], k))
        out += ["", "=" * len(head), f"TOPIC: {topic}", "=" * len(head), head]
        for k in keys:
            out.append(f"  {k[1][:34]:34} " + " ".join(f"{rows[k][c]:8}" for c in COLS))
        tot = {c: sum(rows[k][c] for k in keys) for c in COLS}
        out.append(f"  {'TOTAL':34} " + " ".join(f"{tot[c]:8}" for c in COLS))
        for c in COLS:
            grand[c] += tot[c]
        for title, key in (("High", "high_posts"), ("Medium", "medium_posts"),
                           ("Low", "low_posts")):
            listed = [(k[1], p["url"]) for k in keys for p in rows[k][key]]
            if not listed:
                out.append(f"\n{title} posts: none")
                continue
            out.append(f"\n{title} posts, by phrase:")
            out += [f"  {ph[:34]:34} {url}" for ph, url in listed]
    out += ["", "=" * len(head),
            f"  {'ALL TOPICS':34} " + " ".join(f"{grand[c]:8}" for c in COLS)]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("folder", type=Path, nargs="+",
                    help="run folder(s), or a parent folder of runs (e.g. var/thread-radar-try)")
    ap.add_argument("--out", type=Path, help="also write the report to this text file")
    ap.add_argument("--csv", type=Path, help="also write the table to this CSV file")
    args = ap.parse_args()

    posts, used, empty = collect(args.folder)
    rows = tally(posts)
    order = sorted(rows, key=lambda k: (k[0], -rows[k]["high"], -rows[k]["medium"], k))
    lines = report(rows, used, empty)
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nReport: {args.out}")
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["topic", "phrase", *COLS, "high_urls", "medium_urls", "low_urls"])
            for k in order:
                w.writerow([*k, *(rows[k][c] for c in COLS),
                            *(" ".join(p["url"] for p in rows[k][f"{f}_posts"])
                              for f in ("high", "medium", "low"))])
        print(f"\nCSV: {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

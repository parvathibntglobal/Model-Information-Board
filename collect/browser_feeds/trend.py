"""D: does steering move the feed? Each session's tier mix, in order, beside
what a person did by hand after the session before it.

The goal (anooj, 2026-12-09) is a feed whose organic posts are all relevant,
Tier 1 first. This reads what is already recorded and computes nothing new:

- per session: organic posts, and how many of them were Tier 1, 2, 3, 0 and
  maker, each over the organic count (rule 7);
- the accounts followed when it started (`seed_accounts`, where recorded);
- what the person recorded with `acted` after the session before it
  (bookmarked, not interested, followed...), since that is what could have
  moved this session's mix;
- the random sample's verdicts for that session: useful of judged.

ROWS ARE COMPARABLE ONLY WHEN THE SAME RULES LABELLED THEM. A session keeps
the labels of its last relabel, so a session labelled under other rules,
another parser or another set of model names is marked, and `reparse` brings
it level. No trend line, rate of change or score is computed: one feed, a
handful of sessions, and an algorithm that also moves on its own (news, the
time of day) - the counts are shown and a person reads them.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from collect.browser_feeds import review, sample, verdicts

TIERS = ("1", "2", "3", "0", "maker")


def _actions(root: Path, platform: str) -> dict[str, list[dict[str, Any]]]:
    p = review.actions_path(root, platform)
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                e = json.loads(line)
                out[e["after_session"]].append(e)
    return out


def _labels(rec: dict[str, Any]) -> tuple:
    rel = rec["relevance"]
    return (rel.get("rules"), rec.get("parser_version"), rel.get("model_names"))


def rows(root: Path, platform: str) -> list[dict[str, Any]]:
    recs = review.records(root, platform)
    if not recs:
        return []
    acts = _actions(root, platform)
    drawn = {s["session_id"]: s for s in sample.samples(root, platform)}
    judged = verdicts.load(root, platform)
    newest = _labels(recs[-1])
    out = []
    before: str | None = None
    for rec in recs:
        rel = rec["relevance"]
        tiers = rel["tiers"]
        smp = drawn.get(rec["session_id"])
        sample_row = None
        if smp is not None:
            v = [(judged.get(d["post_id"]) or {}).get("verdict") for d in smp["drawn"]]
            sample_row = {
                "drawn": len(v),
                "judged": sum(1 for x in v if x),
                "useful": sum(1 for x in v if x == "useful"),
            }
        follows = rec.get("seed_accounts")
        after = acts.get(before, []) if before else []
        done: dict[str, int] = defaultdict(int)
        for e in after:
            for k in review.ACTIONS:
                if e.get(k) is not None:
                    done[k] += e[k]
        out.append(
            {
                "session_id": rec["session_id"],
                "feed": rec.get("feed") or "home",  # sessions before feeds read home
                "started_at": rec["started_at"],
                "outcome": rec.get("outcome"),
                "organic": rel["organic"],
                "tiers": {t: tiers.get(t, 0) for t in TIERS},
                "followed": len(follows) if follows is not None else None,
                "acted_before": dict(done) if after else None,
                "sample": sample_row,
                "same_labels_as_newest": _labels(rec) == newest,
            }
        )
        before = rec["session_id"]
    return out


def report_lines(rs: list[dict[str, Any]]) -> list[str]:
    if not rs:
        return ["no labelled session yet"]
    head = (
        f"{'session':22} {'feed':<9} {'organic':>7}  "
        + "  ".join(f"{'T' + t if t != 'maker' else 'maker':>6}" for t in TIERS)
        + f"  {'follows':>7}  {'sample useful':>13}  done by hand after the session before"
    )
    lines = [head]
    for r in rs:
        n = r["organic"]
        cells = "  ".join(f"{r['tiers'][t]:>3}/{n:<2}" for t in TIERS)
        f = "-" if r["followed"] is None else str(r["followed"])
        s = r["sample"]
        s_txt = "-" if s is None else f"{s['useful']} of {s['judged']} ({s['drawn']} drawn)"
        a = r["acted_before"]
        a_txt = (
            "first session"
            if r is rs[0]
            else "nothing recorded"
            if a is None
            else ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in a.items())
        )
        mark = "" if r["same_labels_as_newest"] else " *"
        lines.append(
            f"{r['session_id']:22} {r['feed']:<9} {n:>7}  {cells}  {f:>7}  {s_txt:>13}  "
            f"{a_txt}{mark}"
        )
    lines.append(
        "  Each tier is a count over that session's organic posts. 'follows' = accounts "
        "followed when it started ('-' = not recorded then)."
    )
    if any(not r["same_labels_as_newest"] for r in rs):
        lines.append(
            "  * labelled under other rules, parser or model names than the newest session: "
            "reparse it before comparing."
        )
    by_feed: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in rs:
        if r["sample"]:
            t = by_feed[r["feed"]]
            t[0] += 1
            t[1] += r["sample"]["useful"]
            t[2] += r["sample"]["judged"]
    if len(by_feed) > 1:
        lines.append("  sample useful by feed (the comparison the feeds are for):")
        for f, (n, u, j) in sorted(by_feed.items()):
            lines.append(f"    {f:<9} {u} useful of {j} judged, over {n} sessions")
    lines.append(
        "  No trend is computed: the feed also moves on its own, so read several sessions, "
        "not one step."
    )
    return lines

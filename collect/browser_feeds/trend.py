"""D: does steering move the feed? Each session's SELECTED share, in order,
beside what a person did by hand after the session before it.

The goal (anooj, 2026-12-09) is a feed whose organic posts are worth
selecting. This reads what is already recorded and computes nothing new:

- per session: organic posts, and how many of them selection marked SELECTED,
  over the organic count (rule 7), with who decided them (the model's reply,
  the team's code-only fallback while a reply waits, or a trusted account);
- condition 8's measure, Tier 1 + 2 of the Industry AI tiers (tiers.py, code
  only), with the model-based industry count beside it, never in its place;
  a session the fallback partly decided is marked and not counted;
- the accounts followed when it started (`seed_accounts`, where recorded);
- what the person recorded with `acted` after the session before it
  (bookmarked, not interested, followed...), since that is what could have
  moved this session;
- the random sample's verdicts for that session: useful of judged.

ROWS ARE COMPARABLE ONLY WHEN THE SAME SELECTION LABELLED THEM: the same
method, prompt version, parser and model names. A session labelled otherwise
is marked, and `reparse` brings it level. A session decided partly by the
fallback is not comparable with one the model answered either; the decided-by
column shows it. No trend line, rate of change or score is computed: one
feed, a handful of sessions, and an algorithm that also moves on its own
(news, the time of day) - the counts are shown and a person reads them.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from collect.browser_feeds import review, sample, verdicts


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
    s = rec["selection"]
    return (
        s.get("method"),
        s.get("prompt_sha256"),
        rec.get("parser_version"),
        (s.get("model_names") or {}).get("terms"),
    )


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
        sel = rec["selection"]
        smp = drawn.get(rec["session_id"])
        sample_row = None
        if smp is not None:
            v = [(judged.get(d["post_id"]) or {}).get("verdict") for d in smp["drawn"]]
            sample_row = {
                "drawn": len(v),
                "judged": sum(1 for x in v if x),
                "useful": sum(1 for x in v if x == "useful"),
                "by_tier": smp.get("method") != sample.METHOD,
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
                "organic": sel["organic"],
                "selected": sel["selected"],
                # Condition 8's measure: Tier 1 + 2 (tiers.py, code only) over the
                # tiers' organic count. None where the tiers were not recorded.
                "tier12": (rec.get("industry_tiers") or {}).get("condition8"),
                "tier_organic": (rec.get("industry_tiers") or {}).get("organic"),
                # The model-based figure shown beside it; None before it was counted.
                "industry": sel.get("industry"),
                # Condition 8 counts a session only under one decider (no fallback).
                "one_decider": sel.get("round3_complete"),
                "by": dict(sel.get("by") or {}),
                "followed": len(follows) if follows is not None else None,
                "acted_before": dict(done) if after else None,
                "sample": sample_row,
                "same_labels_as_newest": _labels(rec) == newest,
            }
        )
        before = rec["session_id"]
    return out


def by_text(by: dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(by.items())) or "-"


def report_lines(rs: list[dict[str, Any]]) -> list[str]:
    if not rs:
        return ["no selected session yet (run `select <platform>`)"]
    head = (
        f"{'session':22} {'feed':<9} {'SELECTED':>10}  {'Tier 1+2':>9}  {'industry':>9}  "
        f"{'follows':>7}  {'sample useful':>13}  "
        "decided by; done by hand after the session before"
    )
    lines = [head]
    for r in rs:
        n = r["organic"]
        f = "-" if r["followed"] is None else str(r["followed"])
        s = r["sample"]
        s_txt = "-"
        if s is not None:
            s_txt = f"{s['useful']} of {s['judged']} ({s['drawn']} drawn)"
            s_txt += " t" if s["by_tier"] else ""
        a = r["acted_before"]
        a_txt = (
            "first session"
            if r is rs[0]
            else "nothing recorded"
            if a is None
            else ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in a.items())
        )
        mark = "" if r["same_labels_as_newest"] else " *"
        mark += " m" if r["one_decider"] is False else ""  # None = selected before it was recorded
        sel = f"{r['selected']}/{n}"
        t12 = "-" if r["tier12"] is None else f"{r['tier12']}/{r['tier_organic']}"
        ind = "-" if r["industry"] is None else f"{r['industry']}/{n}"
        lines.append(
            f"{r['session_id']:22} {r['feed']:<9} {sel:>10}  {t12:>9}  {ind:>9}  {f:>7}  "
            f"{s_txt:>13}  {by_text(r['by'])}; {a_txt}{mark}"
        )
    lines.append(
        "  SELECTED is a count over that session's organic posts. 'follows' = accounts "
        "followed when it started ('-' = not recorded then). 'fallback' in decided-by = the "
        "team's code-only composite, while that session's Round 3 replies wait."
    )
    lines.append(
        "  Tier 1+2 = the Industry AI tiers' Tier 1 + 2 over their organic count (code only, "
        "decides nothing): CONDITION 8'S MEASURE, read against the share before 2026-12-12. "
        "'-' = tiers not recorded: reparse it."
    )
    lines.append(
        "  industry = SELECTED posts whose own Round 3 user interest is at the industry "
        "note's bar: a second, MODEL-BASED figure beside it, never the measure."
    )
    if any(r["one_decider"] is False for r in rs):
        lines.append(
            "  m = decided partly by the code-only fallback (a reply waiting, an invalid "
            "answer, or a post the reply left out): condition 8 does not count it until "
            "its Round 3 is answered."
        )
    if any(r["sample"] and r["sample"]["by_tier"] for r in rs):
        lines.append(
            "  t = a sample drawn per Industry AI tier (before 2026-12-11), not an "
            "equal-chance draw."
        )
    if any(not r["same_labels_as_newest"] for r in rs):
        lines.append(
            "  * selected under another method, prompt, parser or model names than the newest "
            "session: reparse it before comparing."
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

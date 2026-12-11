"""A random sample of each session's posts, for a person to judge.

Judging every post stops being possible once sessions run unattended (anooj,
2026-12-09: 40 a session can be judged, 200 over three sessions cannot). The
verdicts exist to measure the selection - how often is a SELECTED post useful,
how often is a SKIPPED one useful anyway - and a measure needs posts chosen by
chance, not by the status it checks. So each session draws
`review.sample.size` of its organic posts (with text), each with equal chance.

Each status's drawn posts are then an equal-chance draw of that status, so
"useful in n of m judged, out of N with the status" is an honest figure for
it, whatever the status is when the measure runs: a Round 3 reply that comes
after the draw changes the status, not the chance a post had of being drawn.
The review page's sample table does not show the status, so it cannot steer
a verdict.

The draw is seeded by the session id and written ONCE, beside the session, as
`<session>.sample.json`. Samples drawn before 2026-12-11 (method
browser_feeds.sample/1) were drawn per Industry AI tier, with rare tiers
over-drawn on purpose: they are not an equal-chance draw of a status, so the
measure leaves them out and says how many it left out.
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds.config import Sample
from collect.browser_feeds.state import session_path

METHOD = "browser_feeds.sample/2"
SUFFIX = ".sample.json"
#: What a drawn post is counted under when selection has not labelled it.
UNLABELLED = "not selected yet"


def eligible(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Posts a sample may draw: organic (not an ad), with text that was read."""
    return [
        p
        for p in posts
        if p.get("post_id") and p.get("promoted") is not True and p.get("text") is not None
    ]


def draw(posts: list[dict[str, Any]], rule: Sample, seed: str) -> list[dict[str, Any]]:
    """The drawn posts as {position, post_id}, by position."""
    rng = random.Random(f"{METHOD}:{seed}")
    pool = eligible(posts)
    picked = rng.sample(pool, min(rule.size, len(pool)))
    return [
        {"position": p["position"], "post_id": p["post_id"]}
        for p in sorted(picked, key=lambda p: p["position"])
    ]


def sample_path(root: Path, session: dict[str, Any]) -> Path:
    return session_path(root, session, SUFFIX)


def ensure(root: Path, session: dict[str, Any], rule: Sample) -> dict[str, Any]:
    """The session's sample: read when drawn before, else drawn now and written.

    Written with exclusive create, so a draw is never replaced, even when the
    rule in the contract changes later; the file records the rule it used."""
    p = sample_path(root, session)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    rec = {
        "session_id": session["session_id"],
        "platform": session["platform"],
        "method": METHOD,
        "drawn_at": datetime.now().astimezone().isoformat(),
        "rule": {"size": rule.size},
        "pool": len(eligible(session["posts"])),
        "drawn": draw(session["posts"], rule, session["session_id"]),
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    return rec


def samples(root: Path, platform: str) -> list[dict[str, Any]]:
    """Every sample drawn for the platform, oldest session first."""
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((root / "sessions").glob(f"*/{platform}-*{SUFFIX}"))
    ]


def statuses_of(recs: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """(session id, post id) -> SELECTED / SKIPPED, from the session records now,
    for the posts a sample could draw."""
    out = {}
    for rec in recs:
        for p in eligible(rec.get("posts", [])):
            s = (p.get("selection") or {}).get("status")
            if s:
                out[(rec["session_id"], p["post_id"])] = s
    return out


def measure(
    smps: list[dict[str, Any]],
    judged: dict[str, dict[str, Any]],
    recs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Per status, over every equal-chance sample: posts with the status in the
    sampled sessions, drawn, judged, useful. The status is the one on the
    session record now. `judged` is verdicts.load's latest verdict per post id."""
    statuses = statuses_of(recs)
    fair = [s for s in smps if s.get("method") == METHOD]
    rows: dict[str, Counter] = defaultdict(Counter)
    for s in fair:
        sid = s["session_id"]
        for (rid, _), st in statuses.items():
            if rid == sid:
                rows[st]["with_status"] += 1
        for d in s["drawn"]:
            r = rows[statuses.get((sid, d["post_id"]), UNLABELLED)]
            r["drawn"] += 1
            v = (judged.get(d["post_id"]) or {}).get("verdict")
            if v is not None:
                r["judged"] += 1
                r["useful"] += v == "useful"
    order = {"SELECTED": 0, "SKIPPED": 1, UNLABELLED: 2}
    return {
        "sessions": len(fair),
        "left_out_by_tier": len(smps) - len(fair),
        "by_status": {
            st: {k: rows[st][k] for k in ("with_status", "drawn", "judged", "useful")}
            for st in sorted(rows, key=lambda t: order.get(t, 9))
        },
    }


def report_lines(m: dict[str, Any]) -> list[str]:
    left = m["left_out_by_tier"]
    note = (
        f"  {left} earlier sample(s) drawn per tier are left out: not an equal-chance draw "
        "of a status."
        if left
        else None
    )
    if not m["sessions"]:
        lines = ["random sample: no equal-chance sample drawn yet (the review page draws one)"]
        return lines + ([note] if note else [])
    lines = [f"random sample, {m['sessions']} session(s), by each drawn post's status now:"]
    for st, c in m["by_status"].items():
        lines.append(
            f"  {st:16} {c['useful']} useful of {c['judged']} judged; "
            f"{c['drawn']} drawn of {c['with_status']} posts with the status"
        )
    return lines + ([note] if note else [])

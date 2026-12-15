"""A person's verdict on a post: useful or not useful. The measure for "detailed".

The team's bar (2026-12-09) is posts that are fresh, really detailed and not
"AI junk": something an article on the site could be built from. "not_useful"
covers junk AND a well-made post we have no use for (a tool's own launch:
anooj judged one "not important", not junk). No recorded signal (format,
length, figures, cut short) has been measured against that bar, so none of
them changes a status (rule 8). This file is how they get measured: a person
judges posts they reviewed, and `measure` counts, for each signal's value -
selection's status and who decided it among them - how many judged posts
were useful, each count beside the number judged (rule 7). It draws no
conclusion. These counts are over every judged post, picked by a person;
the fair measure of selection is the random sample's (`sample.measure`).

Stored in state/<platform>-verdicts.jsonl, append-only: post id, session,
verdict, an optional note, when. A later verdict on the same post replaces an
earlier one when read. No post words are kept here, so verdicts outlive the
30-day clearing of the text.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds import detail
from collect.browser_feeds.state import StateError, person_note

VERDICTS = ("useful", "not_useful")
#: Takes a post's verdict back: appended like a verdict, so the file keeps the
#: history, and `load` then reads the post as not judged.
CLEAR = "clear"
#: Where a person gave the verdict: the `judge` command, a button on the review
#: page that `hand` serves (judge_page.py), or the deployed Admin's To do, stored
#: on the board and recorded here by scripts/sync_lane_admin.py (2026-12-15,
#: PROPOSED, feat/browser-sources-admin).
VIA = ("command", "page", "board")


def verdicts_path(root: Path, platform: str) -> Path:
    return root / "state" / f"{platform}-verdicts.jsonl"


def record(
    root: Path,
    platform: str,
    session: dict[str, Any],
    positions: list[int],
    verdict: str,
    note: str | None,
    *,
    via: str,
) -> list[dict[str, Any]]:
    """Append one verdict per position of `session`. Refuses the whole call if
    any position is not in the session, so a typo writes nothing. `via` says
    where the person gave it: "command" (judge) or "page" (a button)."""
    if via not in VIA:
        raise StateError(f"via must be one of {VIA}, got {via!r}")
    if verdict not in (*VERDICTS, CLEAR):
        raise StateError(f"verdict must be one of {(*VERDICTS, CLEAR)}, got {verdict!r}")
    if not positions:
        raise StateError("name at least one post by its # on the review page")
    note = person_note(note, required=False)
    by_pos = {p["position"]: p for p in session["posts"]}
    missing = [n for n in positions if n not in by_pos]
    if missing:
        raise StateError(
            f"{session['session_id']} has no post {missing}; its posts are 1 to {len(by_pos)}"
        )
    at = datetime.now().astimezone().isoformat()
    entries = [
        {
            "at": at,
            "session_id": session["session_id"],
            "position": n,
            "post_id": by_pos[n]["post_id"],
            "verdict": verdict,
            "note": note,
            "via": via,
        }
        for n in positions
    ]
    p = verdicts_path(root, platform)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return entries


def load(root: Path, platform: str) -> dict[str, dict[str, Any]]:
    """The latest verdict per post id; a post whose latest entry is `clear` is
    not judged."""
    p = verdicts_path(root, platform)
    out: dict[str, dict[str, Any]] = {}
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            e = json.loads(line)
            if e["verdict"] == CLEAR:
                out.pop(e["post_id"], None)
            else:
                out[e["post_id"]] = e
    return out


# ── measuring the signals against the verdicts ───────────────────────────


def _features(post: dict[str, Any]) -> dict[str, Any]:
    """Each recorded signal of a post, as a (name -> value) the counts group by.
    The status is the one on the session record now, so a verdict given before
    a Round 3 reply is counted against the model's answer once it comes."""
    s = post.get("selection") or {}
    d = detail.of(post) or {}
    return {
        "status": s.get("status"),
        "decided_by": s.get("answered_by"),
        "round1": (s.get("round1") or {}).get("status"),
        "channel_type": s.get("channel_type"),
        "format": d.get("format"),
        "cut_short": d.get("truncated"),
        "quotes_a_post": d.get("quoted"),
        "has_figures": (d["figures"] > 0) if "figures" in d else None,
    }


def measure(recs: list[dict[str, Any]], verdicts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Counts of useful over judged, per value of each recorded signal.

    A post judged in two sessions is counted once, from the latest session
    that showed it (its labels are the newest). A judged post no kept session
    holds is counted as `unmatched`, never silently dropped.
    """
    latest: dict[str, dict[str, Any]] = {}
    for rec in recs:
        for post in rec["posts"]:
            if post["post_id"] in verdicts:
                latest[post["post_id"]] = post
    unmatched = sorted(set(verdicts) - set(latest))
    table: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    numbers: dict[str, dict[str, list[float]]] = {v: defaultdict(list) for v in VERDICTS}
    for pid, post in latest.items():
        v = verdicts[pid]["verdict"]
        for name, value in _features(post).items():
            table[name][str(value)][v] += 1
        d = detail.of(post) or {}
        for key in ("words", "figures", "age_hours"):
            if d.get(key) is not None:
                numbers[v][key].append(d[key])
    return {
        "judged": len(latest),
        "verdicts": dict(Counter(verdicts[p]["verdict"] for p in latest)),
        "unmatched": unmatched,
        "by_signal": {
            name: {
                value: {"useful": c["useful"], "judged": c["useful"] + c["not_useful"]}
                for value, c in sorted(vals.items())
            }
            for name, vals in table.items()
        },
        "medians": {
            v: {k: {"median": statistics.median(xs), "n": len(xs)} for k, xs in numbers[v].items()}
            for v in VERDICTS
        },
    }


def report_lines(m: dict[str, Any]) -> list[str]:
    lines = [
        f"judged posts: {m['judged']} ({', '.join(f'{k} {v}' for k, v in m['verdicts'].items())})"
    ]
    if m["unmatched"]:
        lines.append(f"  judged but in no kept session: {len(m['unmatched'])}")
    for name, vals in m["by_signal"].items():
        cells = "; ".join(
            f"{val}: {c['useful']} useful of {c['judged']}" for val, c in vals.items()
        )
        lines.append(f"  {name:28} {cells}")
    for v, ks in m["medians"].items():
        if ks:
            cells = ", ".join(f"{k} {x['median']:g} (n={x['n']})" for k, x in ks.items())
            lines.append(f"  median for {v:6}  {cells}")
    lines.append(
        "  words are what the feed showed; a cut-short post is longer. Counts, not "
        "conclusions: no signal changes a status until a person decides it should."
    )
    return lines

"""SELECTED / SKIPPED: the team's multi-signal composite, from what we measured.

Adopted from the team's multi-signal selection (ytvideocollection,
src/agents/multi_signal_selection_agent.py and
prompts/multi_signal_selection_prompt.txt, read 2026-12-10):

    each signal scored 0-10; composite = sum(weight x signal)
    SELECT if ANY override signal >= `override_at`, or composite >= `select_at`
    otherwise SKIP ("if in doubt, skip", their X selection prompt)

Our signals, each from something this branch measured against a person's verdicts
(contract `importance:`):

    jev_useful  10 x Jev's useful probability (jev.py)
    account     10 x the account's useful rate in EARLIER sessions' verdicts
    category    10 x the useful rate of Jev's category in EARLIER sessions' verdicts
    substance   10 when the post is not `short` (junk.py), else 0
    virality    the velocity tier (virality.py) mapped to 0-10

Where ours differs from theirs, and why:

- CODE decides. In theirs the model returns the status and the composite is only
  stored; here no model sees the composite or the rule (rule 2: Jev proposes a
  probability, code decides).
- A MISSING SIGNAL IS NOT 0 (rule 6). Theirs falls back to 0. Here a missing
  signal is left out and the weights of the present ones are scaled to sum to 1;
  the post records which were missing. A post with no Jev answer is UNSCORED,
  never SKIPPED: nothing read it.
- NO LOOKAHEAD. `account` and `category` use only verdicts on posts from sessions
  that STARTED BEFORE this one, which is what a session could have known.
- Their weights are for YouTube signals we do not have (breaking news, sentiment,
  user interest). Ours were set on 2026-12-10 after reading the four kept
  sessions' measurements (CHOSEN_AT), so those sessions are in sample; only
  sessions after it test the weights.

Shadow: it decides nothing. The status is never on the review page;
`browser_feeds.py select <p>` prints it only for sessions whose random sample a
person has finished judging, so judging stays blind.
"""

from __future__ import annotations

from typing import Any

from collect.browser_feeds.config import Importance
from collect.browser_feeds.jev import eligible
from collect.browser_feeds.review import account_of

METHOD = "browser_feeds.importance/1"
#: When the weights were set, after reading the kept sessions' verdicts.
CHOSEN_AT = "2026-12-10T12:05:00+05:30"
SIGNALS = ("jev_useful", "account", "category", "substance", "virality")


def _rate(rows: list[bool], minimum: int) -> float | None:
    return 10.0 * sum(rows) / len(rows) if len(rows) >= minimum else None


def signals_of(post, prior_account, prior_category, cfg: Importance) -> dict[str, float | None]:
    j = post.get("jev") or {}
    jc = post.get("jev_category") or {}
    junk = post.get("junk") or {}
    tier = (post.get("virality") or {}).get("tier")
    return {
        "jev_useful": 10.0 * j["useful"] if j.get("status") == "ok" else None,
        "account": _rate(prior_account, cfg.record_min),
        "category": (
            _rate(prior_category.get(jc["category"], []), cfg.record_min)
            if jc.get("status") == "ok"
            else None
        ),
        "substance": (
            None if junk.get("flags") is None else (0.0 if "short" in junk["flags"] else 10.0)
        ),
        "virality": cfg.virality_points.get(tier) if tier else None,
    }


def decide(sig: dict[str, float | None], cfg: Importance) -> dict[str, Any]:
    present = {k: v for k, v in sig.items() if v is not None}
    missing = [k for k in SIGNALS if sig.get(k) is None]
    if sig.get("jev_useful") is None:
        return {"status": "UNSCORED", "reason": "no Jev answer", "missing": missing}
    total_w = sum(cfg.weights[k] for k in present)
    composite = round(sum(cfg.weights[k] * v for k, v in present.items()) / total_w, 2)
    strong = [k for k in cfg.override_signals if (present.get(k) or 0) >= cfg.override_at]
    if strong:
        status, reason = "SELECTED", f"{', '.join(strong)} >= {cfg.override_at:g}"
    elif composite >= cfg.select_at:
        status, reason = "SELECTED", f"composite {composite:g} >= {cfg.select_at:g}"
    else:
        status, reason = "SKIPPED", f"composite {composite:g} < {cfg.select_at:g}, no override"
    return {
        "status": status,
        "reason": reason,
        "composite": composite,
        "signals": {k: round(v, 2) for k, v in present.items()},
        "missing": missing,
    }


def score_all(platform: str, recs, judged, cfg: Importance) -> list[dict[str, Any]]:
    """Every eligible organic post of every session, decided with what was known
    when its session started. Oldest session first."""
    out = []
    recs = sorted(recs, key=lambda r: r.get("started_at", ""))
    for rec in recs:
        account: dict[str, list[bool]] = {}
        category: dict[str, list[bool]] = {}
        for earlier in recs:
            if earlier.get("started_at", "") >= rec.get("started_at", ""):
                break
            for p in eligible(earlier.get("posts", [])):
                v = (judged.get(p["post_id"]) or {}).get("verdict")
                if v not in ("useful", "not_useful"):
                    continue
                a = account_of(platform, p)
                if a:
                    account.setdefault(a, []).append(v == "useful")
                jc = p.get("jev_category") or {}
                if jc.get("status") == "ok":
                    category.setdefault(jc["category"], []).append(v == "useful")
        for p in eligible(rec.get("posts", [])):
            sig = signals_of(p, account.get(account_of(platform, p) or "", []), category, cfg)
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            out.append(
                {
                    "session_id": rec["session_id"],
                    "started_at": rec.get("started_at", ""),
                    "post_id": p["post_id"],
                    "position": p.get("position"),
                    "useful": v == "useful" if v in ("useful", "not_useful") else None,
                    "jev": (p.get("jev") or {}).get("useful"),
                    "code_tier": (p.get("relevance") or {}).get("tier"),
                    **decide(sig, cfg),
                }
            )
    return out


def sample_done(drawn: set[str], judged: dict[str, Any]) -> bool:
    """Every post drawn for the session's sample has a verdict."""
    return bool(drawn) and all(
        (judged.get(pid) or {}).get("verdict") in ("useful", "not_useful") for pid in drawn
    )


def _called(rows, pred) -> str:
    called = [r for r in rows if pred(r)]
    tp = sum(1 for r in called if r["useful"])
    return (
        f"called {len(called)}, of which useful {tp}; "
        f"found {tp} of {sum(1 for r in rows if r['useful'])} useful"
    )


def report_lines(rows: list[dict[str, Any]], held: list[str], cfg: Importance) -> list[str]:
    lines = [
        f"SELECTED / SKIPPED (shadow; select at composite >= {cfg.select_at:g}, or "
        f"{' / '.join(cfg.override_signals)} >= {cfg.override_at:g}):"
    ]
    if held:
        lines.append(f"  held back, sample not fully judged yet: {', '.join(held)}")
    for when, keep in (
        ("weights' own sessions (in sample)", lambda r: r["started_at"] <= CHOSEN_AT),
        ("after the weights were set", lambda r: r["started_at"] > CHOSEN_AT),
    ):
        part = [r for r in rows if keep(r)]
        if not part:
            lines.append(f"  {when}: none yet")
            continue
        status: dict[str, int] = {}
        for r in part:
            status[r["status"]] = status.get(r["status"], 0) + 1
        judged = [r for r in part if r["useful"] is not None and r["status"] != "UNSCORED"]
        lines.append(
            f"  {when}: {len(part)} organic posts, "
            + ", ".join(f"{k} {v}" for k, v in sorted(status.items()))
            + f"; {len(judged)} judged, {sum(r['useful'] for r in judged)} useful"
        )
        lines.append(f"    SELECTED         {_called(judged, lambda r: r['status'] == 'SELECTED')}")
        lines.append(f"    Jev >= 0.5 alone {_called(judged, lambda r: r['jev'] >= 0.5)}")
        lines.append(f"    code Tier 1      {_called(judged, lambda r: r['code_tier'] == '1')}")
        skipped = [r for r in judged if r["status"] == "SKIPPED"]
        lines.append(
            f"    SKIPPED          {len(skipped)} judged, of which useful "
            f"{sum(r['useful'] for r in skipped)} (what skipping would lose)"
        )
    lines.append(
        "  Every post was judged by a person whose verdicts also set the weights on "
        "the in-sample sessions; only sessions after the weights test them."
    )
    return lines

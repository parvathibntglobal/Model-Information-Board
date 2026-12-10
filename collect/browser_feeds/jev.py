"""TypeSafe Jev's shadow answers about a session's posts (anooj, 2026-12-10).

After a session has labelled its posts and closed the browser, each organic post
is sent to Jev once with the questions frozen in contract/browser_feeds.yaml
(`jev.questions`): would a reader want it (noul), which tier by meaning (choice),
what kind of post (choice). The answer goes on the post as `jev` and decides
nothing: no tier, no sample, no page. The review page does not show it, so the
person judging the sample is not anchored on it.

CODE CHECKS EVERY ANSWER (rule 2: the model proposes, code checks). A noul must be
a number from 0 to 1 and a choice one of the question's own keys. Anything else
is stored as `invalid` with what came back, never corrected. A call that fails is
`failed`: a missing answer is never read as "not useful" (rule 6).

Its cost is OpenRouter's own figure from each response (`usage.cost`), summed on
the session record; a session stops asking at `max_cost_usd_per_session` and
records the rest as `over_budget`, and past `max_per_session` as `over_cap`.

Rule 2 also means this module is a model caller. It runs on one person's machine,
reaches no page and writes no table; it needs its own CLAUDE.md entry and
Parvathi's review before any PR.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from collect.browser_feeds.config import Config, Jev

METHOD = "browser_feeds.jev/1"
#: Cut-offs the scores report at: 0.5 fixed before the first trial; 0.2 chosen IN
#: SAMPLE on the trial of 2026-12-10 10:13 (77 judged feed posts), so it is tested
#: only on sessions after that trial.
CUTOFFS = (0.5, 0.2)
#: The trial's first run. Sessions that started after it are new to every cut-off.
TRIAL_AT = "2026-12-10T10:13:21+05:30"
RETRY = ("failed", "over_cap", "over_budget")


class JevError(RuntimeError):
    """Jev cannot be asked at all (no key); raised before a session starts."""


def questions_sha256(j: Jev) -> str:
    return hashlib.sha256(json.dumps(j.questions, indent=2, sort_keys=True).encode()).hexdigest()


def api_key(j: Jev) -> str:
    """The key from the environment, else from `env_file`; never printed."""
    v = os.environ.get(j.key_env, "").strip()
    if v:
        return v
    p = Path(j.env_file)
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{j.key_env}="):
                v = line.split("=", 1)[1].strip().strip('"').strip("'")
                if v:
                    return v
    raise JevError(f"jev: {j.key_env} is not set in the environment or in {j.env_file}")


def check(cfg: Config) -> None:
    """Refuse a run whose posts Jev could not be asked about, before the browser opens."""
    if cfg.jev.enabled:
        api_key(cfg.jev)


def eligible(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Organic posts with text and a tier: what the sample could draw, plus tier None
    excluded (no text read). An ad is never asked about."""
    return [
        p
        for p in posts
        if p.get("promoted") is not True
        and (p.get("text") or "").strip()
        and (p.get("relevance") or {}).get("tier") not in (None, "ad")
    ]


def state_of(post: dict[str, Any]) -> dict[str, Any]:
    """What Jev is shown. Never a verdict, a note or the code's tier."""
    m = post.get("media") or {}
    s: dict[str, Any] = {
        "platform": post["platform"],
        "author": post.get("author"),
        "text": post["text"],
    }
    if post.get("community"):
        s["subreddit"] = post["community"]
    s["media"] = {k: m.get(k) for k in ("photos", "videos", "card") if k in m}
    return s


def checked(questions: dict, answers: Any) -> tuple[dict[str, Any], list[str]]:
    """Each question's answer as code accepts it, and what it refused."""
    out: dict[str, Any] = {}
    problems: list[str] = []
    if not isinstance(answers, dict):
        return out, ["no answers object"]
    for qid, q in questions.items():
        a = answers.get(qid)
        if not isinstance(a, dict):
            problems.append(f"{qid}: missing")
            continue
        if q["type"] == "noul":
            v = a.get("noul")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
                problems.append(f"{qid}: noul {v!r} is not a number from 0 to 1")
            else:
                out[qid] = float(v)
        else:
            v = a.get("choice")
            if v not in q["criteria"]:
                problems.append(f"{qid}: choice {v!r} is not one of {list(q['criteria'])}")
            else:
                out[qid] = v
                conf = a.get("confidence")
                if isinstance(conf, (int, float)) and not isinstance(conf, bool):
                    out[f"{qid}_confidence"] = float(conf)
    return out, problems


def ask_session(cfg: Config, rec: dict[str, Any], *, client, key: str) -> dict[str, Any]:
    """Ask Jev about each eligible post that has no answer yet (or a retryable one).

    Writes `post["jev"]` and returns the session's summary (also put on the record)."""
    j = cfg.jev
    todo = [
        p for p in eligible(rec["posts"]) if (p.get("jev") or {}).get("status") in (None, *RETRY)
    ]
    cost, asked = 0.0, 0
    for p in todo:
        if asked >= j.max_per_session:
            p["jev"] = {"status": "over_cap"}
            continue
        if cost >= j.max_cost_usd_per_session:
            p["jev"] = {"status": "over_budget"}
            continue
        asked += 1
        body = {"model": j.model, "state": state_of(p), "questions": j.questions}
        try:
            r = client.post(j.endpoint, json=body, headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as exc:
            p["jev"] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:300]}
            continue
        if r.status_code != 200:
            p["jev"] = {"status": "failed", "http_status": r.status_code, "error": r.text[:300]}
            continue
        try:
            data = r.json()
        except ValueError:
            p["jev"] = {"status": "failed", "error": "response is not JSON"}
            continue
        usage = data.get("usage") or {}
        c = usage.get("cost")
        c = float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else None
        cost += c or 0.0
        answers, problems = checked(j.questions, data.get("answers"))
        entry = {"build": data.get("model"), "cost_usd": c, "id": data.get("id")}
        if problems:
            entry |= {"status": "invalid", "problems": problems, "raw": data.get("answers")}
        else:
            entry |= {"status": "ok", **answers}
        p["jev"] = entry
    return summarise(cfg, rec)


def summarise(cfg: Config, rec: dict[str, Any]) -> dict[str, Any]:
    posts = eligible(rec["posts"])
    status = Counter((p.get("jev") or {}).get("status", "not_asked") for p in posts)
    costs = [(p.get("jev") or {}).get("cost_usd") for p in posts]
    s = {
        "method": METHOD,
        "model": cfg.jev.model,
        "questions_sha256": questions_sha256(cfg.jev),
        "shadow": True,
        "eligible": len(posts),
        "status": dict(status),
        "cost_usd": round(sum(c for c in costs if c), 6),
        "cost_unknown": sum(
            1
            for p in posts
            if (p.get("jev") or {}).get("status") in ("ok", "invalid")
            and (p.get("jev") or {}).get("cost_usd") is None
        ),
        "asked_at": datetime.now().astimezone().isoformat(),
    }
    rec["jev"] = s
    return s


def ask_with_client(cfg: Config, rec: dict[str, Any], *, user_agent: str) -> dict[str, Any]:
    """ask_session with the board's identifying client (collect/http.build_client)."""
    from collect.http import build_client

    key = api_key(cfg.jev)
    with build_client(user_agent=user_agent, timeout=cfg.jev.timeout_seconds) as client:
        return ask_session(cfg, rec, client=client, key=key)


def report_lines(s: dict[str, Any]) -> list[str]:
    st = ", ".join(f"{k} {v}" for k, v in sorted(s.get("status", {}).items())) or "none"
    line = (
        f"  Jev (shadow, decides nothing): {s.get('eligible', 0)} organic posts; {st}; "
        f"cost ${s.get('cost_usd', 0):.4f}"
    )
    if s.get("cost_unknown"):
        line += f" ({s['cost_unknown']} answers carried no cost)"
    return [line]


# ── scoring against a person's verdicts ──────────────────────────────────


def scores(
    recs: list[dict[str, Any]], judged: dict[str, dict[str, Any]], drawn: dict[str, set[str]]
) -> dict[str, Any]:
    """Jev's answers against the verdicts, split by WHEN the session ran.

    `recs` are session records; `judged` verdicts.load's latest verdict per post;
    `drawn` each session's sampled post ids. A session that started after the trial
    (TRIAL_AT) is new to both cut-offs; an earlier one is the trial's own data."""
    groups: dict[str, dict[str, list]] = {}
    for rec in recs:
        when = "after the trial" if rec.get("started_at", "") > TRIAL_AT else "trial sessions"
        sampled = drawn.get(rec.get("session_id", ""), set())
        for p in eligible(rec["posts"]):
            a = p.get("jev") or {}
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            if a.get("status") != "ok" or v not in ("useful", "not_useful"):
                continue
            row = (a["useful"], a.get("tier"), p["relevance"]["tier"], v == "useful")
            for scope in ("all judged", "random sample only"):
                if scope == "random sample only" and p["post_id"] not in sampled:
                    continue
                groups.setdefault(when, {}).setdefault(scope, []).append(row)
    return groups


def _line(rows: list, pred) -> str:
    tp = sum(1 for r in rows if pred(r) and r[3])
    called = sum(1 for r in rows if pred(r))
    return (
        f"called useful {called}, of which useful {tp}; "
        f"found {tp} of {sum(1 for r in rows if r[3])} useful"
    )


def _auc(rows: list) -> float | None:
    pos = [r[0] for r in rows if r[3]]
    neg = [r[0] for r in rows if not r[3]]
    if not pos or not neg:
        return None
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def score_lines(groups: dict[str, dict[str, list]]) -> list[str]:
    if not groups:
        return ["Jev: no judged post has a Jev answer yet"]
    lines = ["Jev against your verdicts (shadow; counts, not a ruling):"]
    for when in ("trial sessions", "after the trial"):
        for scope, rows in sorted(groups.get(when, {}).items()):
            u = sum(1 for r in rows if r[3])
            lines.append(f"  {when}, {scope}: {u} useful of {len(rows)} judged")
            for c in CUTOFFS:
                lines.append(f"    Jev useful >= {c:<4}  {_line(rows, lambda r, c=c: r[0] >= c)}")
            lines.append(f"    Jev tier_1         {_line(rows, lambda r: r[1] == 'tier_1')}")
            lines.append(f"    code Tier 1        {_line(rows, lambda r: r[2] == '1')}")
            auc = _auc(rows)
            if auc is not None:
                lines.append(
                    f"    ordering: a useful post has the higher Jev probability in "
                    f"{auc:.0%} of useful/not-useful pairs (50% = chance)"
                )
    lines.append(
        "  'trial sessions' are the data the 0.2 cut-off was chosen on; only 'after the "
        "trial' tests it. The random sample over-draws rare tiers, so its rows are not a "
        "rate for the whole feed."
    )
    return lines

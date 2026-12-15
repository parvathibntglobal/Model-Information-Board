"""TypeSafe Jev's shadow answers about a session's posts (anooj, 2026-12-10).

After a session has labelled its posts and closed the browser, each organic post
is sent to Jev once with the questions frozen in contract/browser_feeds.yaml
(`jev.questions`): would a reader want it (noul), which tier by meaning (choice),
what kind of post (choice). The answer goes on the post as `jev` and decides
nothing: no status, no sample, no page. The review page does not show it, so the
person judging the sample is not anchored on it.

CODE CHECKS EVERY ANSWER (rule 2: the model proposes, code checks). A noul must be
a number from 0 to 1 and a choice one of the question's own keys. Anything else
is stored as `invalid` with what came back, never corrected. A call that fails is
`failed`: a missing answer is never read as "not useful" (rule 6).

Its cost is OpenRouter's own figure from each response (`usage.cost`), summed on
the session record; a session stops asking at `max_cost_usd_per_session` and
records the rest as `over_budget`, and past `max_per_session` as `over_cap`.

Rule 2 also means this module is a model caller (CLAUDE.md, "Jev on browser-feed
posts", PROPOSED with #743). It runs on one person's machine and reaches no page.
EVERY ANSWERED CALL IS A spend_ledger ROW, stage `browser_feed`, at the cost
OpenRouter reported (#743 review, condition 4). This module may not import
judge/ (the lane boundary), so `scripts/browser_feeds.py` writes the rows from
the session records after each `run` and `jev`, and marks each entry with its
row's id (`ledger_id`) so no call is recorded twice.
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

from collect.browser_feeds import selection
from collect.browser_feeds.config import Config, Jev

#: 2: a quoting post is shown with the quoted post's author and words.
#: 3: a daily.dev post is shown with its tags.
METHOD = "browser_feeds.jev/3"
#: Cut-offs the scores report at: 0.5 fixed before the first trial; 0.2 chosen IN
#: SAMPLE on the trial of 2026-12-10 10:13 (77 judged feed posts), so it is tested
#: only on sessions after that trial.
CUTOFFS = (0.5, 0.2)
#: The trial's first run. Sessions that started after it are new to every cut-off.
TRIAL_AT = "2026-12-10T10:13:21+05:30"
RETRY = ("failed", "over_cap", "over_budget")
#: Each question set, asked in its own call, and the field its answers go in (on
#: the post, and its summary on the record). `jev` is the frozen trial set;
#: `jev_category` the team's 17 categories (contract `jev.category_questions`).
FIELDS = ("jev", "jev_category")


class JevError(RuntimeError):
    """Jev cannot be asked at all (no key); raised before a session starts."""


def questions_for(j: Jev, field: str = "jev") -> dict:
    if field == "jev":
        return j.questions
    if field == "jev_category":
        return j.category_questions
    raise ValueError(f"no Jev question set is stored as {field!r}")


def fields_asked(j: Jev) -> tuple[str, ...]:
    """The sets a session asks: the trial set always, the categories when listed."""
    return tuple(f for f in FIELDS if questions_for(j, f))


def questions_sha256(j: Jev, field: str = "jev") -> str:
    qs = questions_for(j, field)
    return hashlib.sha256(json.dumps(qs, indent=2, sort_keys=True).encode()).hexdigest()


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
    """Organic posts with words: what the sample could draw, less a post whose
    text was read empty. An ad is never asked about."""
    return [p for p in posts if selection.organic(p) and (p.get("text") or "").strip()]


def state_of(post: dict[str, Any]) -> dict[str, Any]:
    """What Jev is shown. Never a verdict, a note or selection's status."""
    m = post.get("media") or {}
    s: dict[str, Any] = {
        "platform": post["platform"],
        "author": post.get("author"),
        "text": post["text"],
    }
    if post.get("community"):
        s["subreddit"] = post["community"]
    s["media"] = {k: m.get(k) for k in ("photos", "videos", "card") if k in m}
    q = post.get("quoted_post")
    if q and (q.get("text") or "").strip():
        # The post it quotes, so a quote with a short comment is judged with
        # what it comments on (jev/2, 2026-12-11).
        s["quoted_post"] = {"author": q.get("author"), "text": q["text"]}
    if post.get("tags"):
        # daily.dev's topic tags: most of its cards are a title alone (jev/3).
        s["tags"] = post["tags"]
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
                # Every option's probability, when Jev gives them all as numbers
                # from 0 to 1 for the question's own keys; otherwise none is kept
                # (a partial set would read as zeros for the rest - rule 6).
                probs = a.get("probabilities")
                if (
                    isinstance(probs, dict)
                    and set(probs) == set(q["criteria"])
                    and all(
                        isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1
                        for x in probs.values()
                    )
                ):
                    out[f"{qid}_probabilities"] = {k: float(x) for k, x in probs.items()}
    return out, problems


def ask_session(
    cfg: Config, rec: dict[str, Any], *, client, key: str, field: str = "jev"
) -> dict[str, Any]:
    """Ask Jev one question set about each eligible post that has no answer to it
    yet (or a retryable one). Each set has its own cap and budget per session.

    Writes `post[field]` and returns the session's summary (also put on the record)."""
    j = cfg.jev
    questions = questions_for(j, field)
    todo = [
        p for p in eligible(rec["posts"]) if (p.get(field) or {}).get("status") in (None, *RETRY)
    ]
    cost, asked = 0.0, 0
    for p in todo:
        if asked >= j.max_per_session:
            p[field] = {"status": "over_cap"}
            continue
        if cost >= j.max_cost_usd_per_session:
            p[field] = {"status": "over_budget"}
            continue
        asked += 1
        body = {"model": j.model, "state": state_of(p), "questions": questions}
        try:
            r = client.post(j.endpoint, json=body, headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as exc:
            p[field] = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:300]}
            continue
        if r.status_code != 200:
            p[field] = {"status": "failed", "http_status": r.status_code, "error": r.text[:300]}
            continue
        try:
            data = r.json()
        except ValueError:
            p[field] = {"status": "failed", "error": "response is not JSON"}
            continue
        usage = data.get("usage") or {}
        c = usage.get("cost")
        c = float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else None
        cost += c or 0.0
        answers, problems = checked(questions, data.get("answers"))
        entry = {
            "build": data.get("model"),
            "cost_usd": c,
            "id": data.get("id"),
            # For its spend_ledger row (scripts/browser_feeds.py `spend`): when,
            # and the tokens OpenRouter counted, None where it gave none.
            "at": datetime.now().astimezone().isoformat(),
            "input_tokens": _count(usage.get("prompt_tokens")),
            "output_tokens": _count(usage.get("completion_tokens")),
        }
        if problems:
            entry |= {"status": "invalid", "problems": problems, "raw": data.get("answers")}
        else:
            entry |= {"status": "ok", **answers}
        p[field] = entry
    return summarise(cfg, rec, field)


def _count(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def summarise(cfg: Config, rec: dict[str, Any], field: str = "jev") -> dict[str, Any]:
    posts = eligible(rec["posts"])
    status = Counter((p.get(field) or {}).get("status", "not_asked") for p in posts)
    costs = [(p.get(field) or {}).get("cost_usd") for p in posts]
    s = {
        "method": METHOD,
        "model": cfg.jev.model,
        "questions_sha256": questions_sha256(cfg.jev, field),
        "shadow": True,
        "eligible": len(posts),
        "status": dict(status),
        "cost_usd": round(sum(c for c in costs if c), 6),
        "cost_unknown": sum(
            1
            for p in posts
            if (p.get(field) or {}).get("status") in ("ok", "invalid")
            and (p.get(field) or {}).get("cost_usd") is None
        ),
        "asked_at": datetime.now().astimezone().isoformat(),
    }
    rec[field] = s
    return s


def ask_with_client(cfg: Config, rec: dict[str, Any], *, user_agent: str) -> dict[str, Any]:
    """Every question set the contract lists, with the board's identifying client
    (collect/http.build_client). Returns each set's summary by field."""
    from collect.http import build_client

    key = api_key(cfg.jev)
    with build_client(user_agent=user_agent, timeout=cfg.jev.timeout_seconds) as client:
        return {
            f: ask_session(cfg, rec, client=client, key=key, field=f) for f in fields_asked(cfg.jev)
        }


def report_lines(s: dict[str, Any], label: str = "Jev") -> list[str]:
    st = ", ".join(f"{k} {v}" for k, v in sorted(s.get("status", {}).items())) or "none"
    line = (
        f"  {label} (shadow, decides nothing): {s.get('eligible', 0)} organic posts; {st}; "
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
            row = (a["useful"], a.get("tier"), selection.status_of(p), v == "useful")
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
            lines.append(f"    SELECTED           {_line(rows, lambda r: r[2] == 'SELECTED')}")
            auc = _auc(rows)
            if auc is not None:
                lines.append(
                    f"    ordering: a useful post has the higher Jev probability in "
                    f"{auc:.0%} of useful/not-useful pairs (50% = chance)"
                )
    lines.append(
        "  'trial sessions' are the data the 0.2 cut-off was chosen on; only 'after the "
        "trial' tests it. Samples drawn before 2026-12-11 over-draw rare tiers, so "
        "'random sample only' is not a rate for the whole feed while they are in it. "
        "SELECTED is selection's status now, so a session whose Round 3 replies wait counts "
        "the fallback's answer."
    )
    return lines


# ── the team's 17 categories (jev_category) against the verdicts ─────────

NONE = "none_of_these"


def forced_pick(answer: dict[str, Any]) -> str | None:
    """The team's reading: their categoriser must name a category even when none
    fits, so take the most likely category that is not none_of_these. Needs every
    option's probability; without them there is no forced pick (never a guess)."""
    if answer.get("category") != NONE:
        return answer.get("category")
    probs = answer.get("category_probabilities")
    if not probs:
        return None
    rest = {k: v for k, v in probs.items() if k != NONE}
    return max(rest, key=lambda k: rest[k]) if rest else None


def category_scores(recs, judged, drawn) -> dict[str, dict[str, list]]:
    """Per category, the verdicts of the judged organic posts Jev put there.

    Keys: "all posts" (verdict None for an unjudged post), "all judged", "random
    sample only" by Jev's own choice; "none_of_these, forced" the judged posts Jev
    put in none_of_these, by the category the team's rule would have forced."""
    out: dict[str, dict[str, list]] = {
        "all posts": {},
        "all judged": {},
        "random sample only": {},
        "none_of_these, forced": {},
    }
    for rec in recs:
        sampled = drawn.get(rec.get("session_id", ""), set())
        for p in eligible(rec.get("posts", [])):
            a = p.get("jev_category") or {}
            if a.get("status") != "ok":
                continue
            cat = a["category"]
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            useful = v == "useful" if v in ("useful", "not_useful") else None
            out["all posts"].setdefault(cat, []).append(useful)
            if useful is None:
                continue
            out["all judged"].setdefault(cat, []).append(useful)
            if p["post_id"] in sampled:
                out["random sample only"].setdefault(cat, []).append(useful)
            if cat == NONE:
                forced = forced_pick(a) or "no probabilities"
                out["none_of_these, forced"].setdefault(forced, []).append(useful)
    return out


def category_lines(groups: dict[str, dict[str, list]]) -> list[str]:
    every = groups["all posts"]
    if not every:
        return ["Jev categories: no post has a category answer yet"]
    judged, smp = groups["all judged"], groups["random sample only"]
    lines = [
        "the team's categories as Jev read them, against your verdicts (shadow):",
        f"  {'category':<30} {'posts':>5}  {'all judged':>14}  {'sample only':>14}",
    ]
    for cat in sorted(every, key=lambda c: (-len(every[c]), c)):
        j, s = judged.get(cat, []), smp.get(cat, [])
        lines.append(
            f"  {cat:<30} {len(every[cat]):>5}  "
            f"{sum(j):>4} useful of {len(j):<3} {sum(s):>3} useful of {len(s):<3}"
        )
    forced = groups["none_of_these, forced"]
    if forced:
        lines.append(
            "  judged posts Jev put in none_of_these, by the category the team's rule "
            "(always pick one) would have forced:"
        )
        for cat, rows in sorted(forced.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            lines.append(f"    {cat:<28} {sum(rows)} useful of {len(rows)}")
    return lines

"""SELECTED / SKIPPED for feed posts: the YouTube lane's selection, adopted whole.

anooj, 2026-12-11: "start making our logic just like that, even with the
filtering" - the lane in mib-yt-build (the team's multi-signal selection, as
ported on feat/youtube-lane-build, with its PORT FIXes and our lane rules).
Decided the same day: this REPLACES the Industry AI tiers as the label; the
MODEL'S ANSWER is the status, as in the lane; and Claude Code is the model,
answering by hand, as the lane's llm_by_hand.

The steps, in the lane's order (each names where the lane does it):

    Round 1    the team's keyword pre-score (ai_video_discovery_agent):
               SELECTED at `round1_select_at`, else SKIPPED.
    trusted    trusted_accounts are SELECTED without the model
               (multi_signal_selection_agent, step 1b).
    pre-score  the team's virality and user-interest scores, from code (step 2).
    Round 3    the team's prompt, `chunk_size` posts per request (step 3). The
               request is written to the exchange folder; Claude Code writes
               the reply beside it. No reply yet: the team's code-only
               composite decides (their fallback when the model call fails).
    merge      the team's (step 4): virality and user interest are the higher of
               model and code; breaking news and velocity are capped by age;
               the composite is recomputed from the 7 signals at their weights.
               The STATUS is the model's answer.
    PORT FIX #7  a Round 1 SKIPPED stays SKIPPED below `round3_overturn_min_ai`
               (ours: unless the model's own userInterest reaches
               `round3_overturn_min_interest`, the prompt's industry note).
    lane rules  1 age factor, 2 news accounts (here); 3 duplicates across
               accounts over every kept session (resolve_duplicates).

What is ours, because a feed post is not a video: which count is "views",
"likes" and "comments" per platform (contract `selection.engagement`); the
registry's model names among Round 1's keywords (`with_model_names`); our
velocity tier as the team's engagement tag (`selection.engagement_tags`); a
post's first 200 characters as its title and its first 400 as its description
(the team cuts descriptions at 400); its account (review.account_of) as its
channel. A followed account is "reliable", a maker-list account the team's
"official_company"; trusted and news accounts are hand-kept lists, as the
lane's trust tags and channel types are set by hand.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds import model_names
from collect.browser_feeds import team_scoring as team
from collect.browser_feeds.config import Config, Selection

METHOD = "browser_feeds.selection/1"
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "multi_signal_selection_prompt.txt"
TEAM_WEIGHTS = team.DEFAULT_WEIGHTS


class LaneInputsMissing(RuntimeError):
    """No lane-inputs file: selection cannot run (`browser_feeds.py lane-inputs`)."""


# ---------------------------------------------------------------------------
# The lane's inputs: user interests and the keyword library
# ---------------------------------------------------------------------------


def read_lane_inputs(sel: Selection) -> dict[str, Any]:
    """Read the lane's interests and keywords from its database, read-only, as the
    team's load_all_user_interests and _load_keywords_from_db do, into the state file."""
    import psycopg
    from psycopg.rows import dict_row

    url = os.environ.get(sel.lane_database_env)
    if not url:
        raise LaneInputsMissing(f"{sel.lane_database_env} is not set")
    interests: set[str] = set()
    keywords: set[str] = set()
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET default_transaction_read_only = on")
        for row in conn.execute(
            "SELECT role, industry, goals, interests, tracked_entities, known_competitors"
            " FROM ai_pis_user_profiles"
        ):
            for field in ("role", "industry"):
                v = row.get(field)
                if isinstance(v, str) and v.strip():
                    interests.add(v.strip().lower())
            for field in ("goals", "interests", "tracked_entities", "known_competitors"):
                v = row.get(field)
                if isinstance(v, str):
                    try:
                        v = json.loads(v)
                    except ValueError:
                        v = [v]
                for item in v or []:
                    if isinstance(item, str) and item.strip():
                        interests.add(item.strip().lower())
        for row in conn.execute(
            "SELECT watch_query, keyword_sets FROM user_monitors WHERE is_active = TRUE"
        ):
            wq = row.get("watch_query")
            if isinstance(wq, str) and wq.strip():
                interests.update(w for w in wq.strip().lower().split() if len(w) >= 3)
                interests.add(wq.strip().lower())
            ks = row.get("keyword_sets")
            vals = (
                [x for v in ks.values() if isinstance(v, list) for x in v]
                if isinstance(ks, dict)
                else ks or []
            )
            interests.update(x.strip().lower() for x in vals if isinstance(x, str) and x.strip())
        for row in conn.execute("SELECT slug, description FROM personas WHERE active = TRUE"):
            d = row.get("description")
            if isinstance(d, str):
                interests.update(w for w in d.lower().split() if len(w) >= 4)
        for row in conn.execute(
            "SELECT keyword, COALESCE(aliases, '[]'::jsonb) AS aliases FROM relevance_keywords"
            " WHERE is_active = TRUE AND priority_type IN ('primary', 'secondary')"
        ):
            kw = str(row.get("keyword") or "").strip().lower()
            if kw:
                keywords.add(kw)
            keywords.update(
                str(a).strip().lower() for a in row.get("aliases") or [] if str(a).strip()
            )
    interests = {i for i in interests if len(i) >= 3 and i not in team.INTEREST_STOPWORDS}
    out = {
        "read_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": f"${sel.lane_database_env} (the YouTube lane's database)",
        "interests": sorted(interests),
        "keywords": sorted(keywords),
    }
    path = Path(sel.lane_inputs_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def load_lane_inputs(sel: Selection) -> dict[str, Any]:
    path = Path(sel.lane_inputs_file)
    if not path.exists():
        raise LaneInputsMissing(f"{path} is missing: run `browser_feeds.py lane-inputs`")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {**raw, "interests": set(raw["interests"]), "keywords": set(raw["keywords"])}


_BRACKETED = re.compile(r"\s*\([^)]*\)")


def _model_form_ok(term: str) -> bool:
    """The lane's rule for a name (model_names.select): 4+ characters and a digit;
    and a letter, so a bare version number is never a term."""
    return len(term) >= 4 and any(c.isdigit() for c in term) and any(c.isalpha() for c in term)


def model_name_terms(names: tuple[str, ...] | list[str], drop_leading: tuple) -> set[str]:
    """Round 1 terms from registry model names (contract `model_names_drop_leading`):
    the name without a bracketed tag, its family-and-version stem (the words up to
    the first with a digit), and both without a leading word in `drop_leading`."""
    out: set[str] = set()
    for name in names:
        words = " ".join(_BRACKETED.sub("", name).lower().split()).split()
        forms = [words]
        if len(words) > 1 and words[0] in drop_leading:
            forms.append(words[1:])
        for ws in forms:
            out.add(" ".join(ws))
            first_digit = next((i for i, w in enumerate(ws) if any(c.isdigit() for c in w)), None)
            if first_digit is not None:
                out.add(" ".join(ws[: first_digit + 1]))
    return {t for t in out if _model_form_ok(t)}


def load_inputs(cfg: Config) -> dict:
    """Everything selection reads besides the posts: the lane's interests and
    keywords (state file) and the registry's model names. Refuses loudly when
    either file is missing (LaneInputsMissing), so a session never runs on a
    keyword list that silently lost its names."""
    try:
        return with_model_names(load_lane_inputs(cfg.selection), cfg)
    except model_names.ModelNamesError as e:
        raise LaneInputsMissing(str(e)) from e


def round1_terms(inputs: dict) -> set[str]:
    """Round 1's keywords: the lane's library plus the registry's model names."""
    return inputs["keywords"] | inputs["model_terms"]


def with_model_names(inputs: dict, cfg: Config) -> dict:
    """The lane inputs plus the registry's model names as Round 1 terms. A missing
    names file refuses (model_names.read); "" in the contract means none, and the
    summary says so."""
    names, read_line = model_names.read(cfg.selection.model_names_file)
    terms = model_name_terms(names, cfg.selection.model_names_drop_leading)
    return {
        **inputs,
        "model_terms": terms,
        "model_names": {"names": len(names), "terms": len(terms), "read": read_line},
    }


# ---------------------------------------------------------------------------
# A post as the team's video row
# ---------------------------------------------------------------------------


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _count(eng: dict, names: list[str]) -> int | None:
    for n in names:
        v = eng.get(n)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def organic(post: dict) -> bool:
    return bool(post.get("post_id")) and not post.get("promoted")


def as_video(
    post: dict, platform: str, sel: Selection, followed: set[str], makers: set[str]
) -> dict:
    from collect.browser_feeds.review import account_of

    text = " ".join((post.get("text") or "").split())
    eng = post.get("engagement") or {}
    names = sel.engagement.get(platform, {"views": [], "likes": [], "comments": []})
    account = account_of(platform, post) or ""
    if account in sel.trusted_accounts.get(platform, ()):
        trust = "trusted"
    elif account in followed:
        trust = "reliable"
    else:
        trust = "unknown"
    if account in sel.news_accounts.get(platform, ()):
        ctype = "media_outlet"
    elif account in makers:
        ctype = "official_company"
    else:
        ctype = None
    tier = (post.get("virality") or {}).get("tier")
    return {
        "yt_video_id": post["post_id"],
        "yt_channel_id": account or None,
        "title": text[:200],
        "description": text[:400],
        "language": post.get("lang"),
        "duration_sec": None,
        "view_count": _count(eng, names["views"]),
        "like_count": _count(eng, names["likes"]),
        "comment_count": _count(eng, names["comments"]),
        "published_at": _when(post.get("created_at")),
        "tags": list(post.get("tags") or []),
        "channel_type": ctype,
        "engagement_tag": sel.engagement_tags.get(tier) if tier else None,
        "channel_score": None,
        "channel_trust_tag": trust,
    }


def round1(video: dict, keywords: set[str], sel: Selection) -> tuple[float, str]:
    s = team.score_ai_relevance(video["title"].lower(), video["description"].lower(), keywords)
    return round(s, 3), ("SELECTED" if s >= sel.round1_select_at else "SKIPPED")


def payload_item(v: dict, pre: dict, keyword_score: float) -> dict:
    """build_llm_payload's item, field for field."""
    pub = v["published_at"]
    days_old = (datetime.now(UTC) - pub).days if pub else None
    return {
        "videoId": v["yt_video_id"],
        "title": v["title"],
        "description": v["description"],
        "language": (v.get("language") or "").lower(),
        "durationSec": v["duration_sec"],
        "channelId": v["yt_channel_id"],
        "viewCount": v["view_count"],
        "viewVelocity": team.compute_view_velocity(v["view_count"], pub),
        "publishedDate": pub.strftime("%Y-%m-%d") if pub else None,
        "daysOld": days_old,
        "badges": v["tags"],
        "channelType": v["channel_type"],
        "contentOrigin": "promotional" if v["channel_type"] == "official_company" else None,
        "engagementTag": v["engagement_tag"],
        "viralityScore": round(pre["virality_score"], 1),
        "userInterestScore": round(pre["user_interest_score"], 1),
        "channelScore": v["channel_score"],
        "channelTrustTag": v["channel_trust_tag"],
        "keywordRelevanceScore": keyword_score,
    }


# ---------------------------------------------------------------------------
# The by-hand exchange
# ---------------------------------------------------------------------------


def prompt_text() -> str:
    """LF line ends whatever the checkout gives (core.autocrlf), so the prompt's
    version does not change with the machine that reads it."""
    return PROMPT_PATH.read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def prompt_version() -> str:
    return hashlib.sha256(prompt_text().encode("utf-8")).hexdigest()[:16]


def exchange_paths(sel: Selection, session_id: str, n: int) -> tuple[Path, Path]:
    """One folder per prompt version: a reply answers the prompt it was written
    for, so a changed prompt finds no reply and asks again (rule 6: an answer to
    a different question is not this one's answer). Older folders stay as the record."""
    d = Path(sel.exchange_dir) / session_id / prompt_version()
    return d / f"{n:02d}.prompt.txt", d / f"{n:02d}.reply.txt"


def write_request(sel: Selection, session_id: str, n: int, items: list[dict]) -> Path:
    """The team's request, as text: the prompt is the system message, the items the user message."""
    prompt_path, _ = exchange_paths(sel, session_id, n)
    prompt_path.parent.mkdir(parents=True, exist_ok=True)
    body = f"SYSTEM:\n{prompt_text()}\n\nUSER:\n{json.dumps(items, ensure_ascii=False)}\n"
    prompt_path.write_text(body, encoding="utf-8")
    return prompt_path


def read_reply(path: Path) -> list[dict] | None:
    """call_llm's parsing: JSON, else JSON inside a fence; `decisions` must be a list."""
    if not path.exists():
        return None
    content = path.read_text(encoding="utf-8")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        m = re.search(r"```(?:json)?\s*(.*?)```", content, re.DOTALL)
        if not m:
            raise ValueError(f"{path.name}: cannot parse the reply as JSON") from None
        parsed = json.loads(m.group(1))
    decisions = parsed.get("decisions", [])
    if not isinstance(decisions, list):
        raise ValueError(f"{path.name}: expected a 'decisions' array")
    return decisions


# ---------------------------------------------------------------------------
# One session
# ---------------------------------------------------------------------------


def select_session(
    record: dict, cfg: Config, inputs: dict, makers: set[str], *, write: bool = True
) -> dict:
    """Label every organic post of one session record, in place; return the summary.

    Writes the Round 3 requests that have no reply yet (write=True); a reply
    already beside its request is read and its answers are the status.
    """
    sel = cfg.selection
    platform = record["platform"]
    followed = {a.lower() for a in record.get("seed_accounts") or []}
    posts = [p for p in record.get("posts", []) if organic(p)]
    videos = {p["post_id"]: as_video(p, platform, sel, followed, makers) for p in posts}
    keywords = round1_terms(inputs)
    r1 = {pid: round1(v, keywords, sel) for pid, v in videos.items()}
    model_interest: dict[str, float] = {}  # the model's own userInterest, for PORT FIX #7
    results: dict[str, dict] = {}

    # 1b. Trusted accounts: SELECTED without the model.
    rest = []
    for pid, v in videos.items():
        if v["channel_trust_tag"] == "trusted":
            results[pid] = {
                "importance_score": 90.0,
                "final_status": "SELECTED",
                "reason": "Auto-selected: trusted account.",
                "rationale": "Account is on the hand-kept trusted list.",
                "signals": {k: 0 for k in team.SIGNALS} | {"channel_quality": 10},
                "breakdown": {"auto_selected": True, "trust_tag": "trusted"},
                "answered_by": "trusted",
            }
        else:
            rest.append(pid)

    # 2. Pre-scores, from code.
    pre = {
        pid: {
            "virality_score": team.compute_virality_score(
                view_count=videos[pid]["view_count"],
                like_count=videos[pid]["like_count"],
                comment_count=videos[pid]["comment_count"],
                duration_sec=None,
                published_at=videos[pid]["published_at"],
                engagement_tag=videos[pid]["engagement_tag"],
            ),
            "user_interest_score": team.compute_user_interest_score(
                videos[pid]["title"], videos[pid]["description"], inputs["interests"]
            ),
        }
        for pid in rest
    }

    # 3-4. Round 3, chunk by chunk.
    chunks = [rest[i : i + sel.chunk_size] for i in range(0, len(rest), sel.chunk_size)]
    requests = {"written": 0, "answered": 0, "waiting": 0}
    for n, chunk in enumerate(chunks, start=1):
        prompt_path, reply_path = exchange_paths(sel, record["session_id"], n)
        decisions = read_reply(reply_path)
        if decisions is None:
            if write:
                write_request(
                    sel,
                    record["session_id"],
                    n,
                    [payload_item(videos[pid], pre[pid], r1[pid][0]) for pid in chunk],
                )
                requests["written"] += 1
            requests["waiting"] += 1
        else:
            requests["answered"] += 1
        by_id = {str(d.get("videoId", "")): d for d in decisions or []}
        for pid in chunk:
            d = by_id.get(pid)
            problems = decision_problems(d) if d is not None else []
            if d is None or problems:
                # The team's step 5: not returned -> the code-only composite. Ours:
                # an answer code cannot read takes the same path, stored as invalid
                # with its reasons and never corrected (rule 2's condition 3).
                v = dict(videos[pid], relevance_score=10 * r1[pid][0])
                res = team.compute_importance_score(v, user_interests=inputs["interests"])
                res["final_status"] = res["status_recommendation"]
                res["rationale"] = res.get("reason", "")
                res["answered_by"] = (
                    "fallback"
                    if decisions is None
                    else "fallback (invalid answer)"
                    if problems
                    else "fallback (not in the reply)"
                )
                if problems:
                    res.setdefault("breakdown", {})["invalid"] = problems
            else:
                res = merge(d, videos[pid], pre[pid])
                res["answered_by"] = sel.answered_by
                model_interest[pid] = float(d["scores"]["user_interest"])
                # The model's OWN user interest, before the merge takes the higher of
                # it and the code's pre-score: the industry note's score (condition 8).
                res["breakdown"]["model_user_interest"] = d["scores"]["user_interest"]
                rule = prompt_rule_status(d["scores"])
                if d["status"] != rule:
                    # The prompt's rule is written down and code can check it, so
                    # code's rule decides, never the model's word over it (Parvathi,
                    # #746 review). The model's status is kept beside it, counted
                    # as a disagreement.
                    res["final_status"] = rule
                    res["breakdown"]["model_status"] = d["status"]
                    res["breakdown"]["disagrees_with_prompt_rule"] = True
            results[pid] = res

    # PORT FIX #7, then lane rules 1 and 2.
    kept_skips = interest_overturns = 0
    for pid, res in results.items():
        ai = float((res.get("signals") or {}).get("ai_relevance") or 0)
        ui = model_interest.get(pid, 0.0)
        if res["answered_by"] == "trusted":  # the lane applies PORT FIX #7 to Round 3 results only
            continue
        if r1[pid][1] != "SKIPPED" or res["final_status"] != "SELECTED":
            continue
        if ai >= sel.round3_overturn_min_ai:
            continue
        if ui >= sel.round3_overturn_min_interest:  # ours: the prompt's industry note
            res.setdefault("breakdown", {})["round1_skip_overturned_by_interest"] = ui
            interest_overturns += 1
            continue
        res["final_status"] = "SKIPPED"
        res["reason"] = (
            "Skipped: the keyword pre-score skipped it, and Round 3's AI relevance "
            f"{ai:g} is below {sel.round3_overturn_min_ai:g} and its user interest "
            f"{ui:g} below {sel.round3_overturn_min_interest:g}. "
            f"(Round 3 said: {res.get('reason', '')})"
        )[:400]
        res.setdefault("breakdown", {})["round1_skip_kept"] = True
        kept_skips += 1
    aged = news = 0
    for pid, res in results.items():
        v = videos[pid]
        bd = res.setdefault("breakdown", {})
        factor, days = team.age_factor(
            v["published_at"], sel.age_full_days, sel.age_min_factor, sel.retention_days
        )
        if factor is None:
            bd["age_unknown"] = True
        else:
            before = float(res.get("importance_score") or 0)
            res["importance_score"] = round(before * factor, 2)
            bd.update({"age_days": days, "age_factor": factor, "importance_before_age": before})
            aged += factor < 1.0
        # The lane's news rule reads Round 3 results only; a trusted post is not one.
        if (
            v["channel_type"] == "media_outlet"
            and res["final_status"] == "SELECTED"
            and res["answered_by"] != "trusted"
        ):
            score = float(res.get("importance_score") or 0)
            if score < sel.news_min_importance:
                res["final_status"] = "SKIPPED"
                res["reason"] = (
                    f"Skipped: news account, and its score {score:g} "
                    f"is below {sel.news_min_importance:g}."
                )
                bd["news_channel_skipped"] = True
                news += 1

    for p in posts:
        res = results[p["post_id"]]
        p["selection"] = {
            "status": res["final_status"],
            "importance": res.get("importance_score"),
            "signals": res.get("signals"),
            "reason": res.get("reason", ""),
            "rationale": res.get("rationale", ""),
            "round1": {"score": r1[p["post_id"]][0], "status": r1[p["post_id"]][1]},
            "answered_by": res["answered_by"],
            "breakdown": res.get("breakdown", {}),
            "trust_tag": videos[p["post_id"]]["channel_trust_tag"],
            "channel_type": videos[p["post_id"]]["channel_type"],
        }
    statuses = [p["selection"]["status"] for p in posts]
    summary = {
        "method": METHOD,
        "prompt_sha256": prompt_version(),
        "lane_inputs_read_at": inputs.get("read_at"),
        "model_names": inputs["model_names"],
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "organic": len(posts),
        "selected": statuses.count("SELECTED"),
        "skipped": statuses.count("SKIPPED"),
        # Condition 8's industry posts: SELECTED, and the model's own user
        # interest at the industry note's bar. A post with no Round 3 answer
        # (trusted, fallback) has no such score and is not counted.
        "industry": sum(
            1
            for p in posts
            if p["selection"]["status"] == "SELECTED"
            and (p["selection"]["breakdown"].get("model_user_interest") or 0)
            >= sel.round3_overturn_min_interest
        ),
        "invalid_answers": sum(1 for p in posts if "invalid" in p["selection"]["breakdown"]),
        # Answers whose status the prompt's own rule overrode (code's rule decided).
        "disagrees_with_prompt_rule": sum(
            1 for p in posts if p["selection"]["breakdown"].get("disagrees_with_prompt_rule")
        ),
        # Condition 8 counts a session only when ONE decider labelled it: no post
        # left to the code-only fallback (a reply waiting, an invalid answer, or a
        # post the reply left out). Trusted posts take no model and do not mix it.
        "round3_complete": not any(
            p["selection"]["answered_by"].startswith("fallback") for p in posts
        ),
        "by": _count_by(posts),
        "requests": requests,
        "round1_skips_kept": kept_skips,
        "round1_skips_overturned_by_interest": interest_overturns,
        "age_lowered": aged,
        "news_skipped": news,
    }
    record["selection"] = summary
    return summary


def _count_by(posts: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for p in posts:
        k = p["selection"]["answered_by"]
        out[k] = out.get(k, 0) + 1
    return out


# The prompt's own Selection Rules: "SELECT if ANY single signal >= 7" and "SELECT
# if composite weighted score >= 5.0 out of 10" - 50 on _composite's 0-100 scale,
# with the same weights. A test reads both sentences in the prompt, so the two
# cannot drift apart.
PROMPT_RULE_COMPOSITE = 50.0


def decision_problems(decision: dict) -> list[str]:
    """Why code cannot read this answer; [] when it can. Nothing is corrected:
    the caller stores the reasons and the code-only composite decides the post."""
    out = []
    status = decision.get("status")
    if status not in ("SELECTED", "SKIPPED"):
        out.append(f"status {status!r} is not SELECTED or SKIPPED")
    scores = decision.get("scores")
    if not isinstance(scores, dict):
        return out + ["no scores object"]
    for k in team.SIGNALS:
        v = scores.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10:
            out.append(f"{k} {v!r} is not an integer from 0 to 10")
    return out


def prompt_rule_status(scores: dict) -> str:
    """The status the prompt's own rule gives these scores (they passed decision_problems)."""
    s = {k: float(scores[k]) for k in team.SIGNALS}
    if max(s.values()) >= team.SELECT_SINGLE_SIGNAL_THRESHOLD:
        return "SELECTED"
    return "SELECTED" if team._composite(s, TEAM_WEIGHTS) >= PROMPT_RULE_COMPOSITE else "SKIPPED"


def merge(decision: dict, video: dict, pre: dict) -> dict:
    """The team's merge of one model decision with the code pre-scores (step 4)."""
    llm = decision.get("scores") or {}

    def num(k: str) -> float:
        v = llm.get(k, 0)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0

    signals = {
        "ai_relevance": num("ai_relevance"),
        "virality": max(num("virality"), pre["virality_score"]),
        "user_interest": max(num("user_interest"), pre["user_interest_score"]),
        "breaking_news": num("breaking_news"),
        "channel_quality": num("channel_quality"),
        "sentiment": num("sentiment"),
        "content_velocity": num("content_velocity"),
    }
    pub = video["published_at"]
    if pub:
        days_old = (datetime.now(UTC) - pub).days
        if days_old > 30:
            signals["breaking_news"] = min(signals["breaking_news"], 1)
            signals["content_velocity"] = min(signals["content_velocity"], 2)
        elif days_old > 7:
            signals["breaking_news"] = min(signals["breaking_news"], 3)
        elif days_old > 3:
            signals["breaking_news"] = min(signals["breaking_news"], 5)
    composite = team._composite(signals, TEAM_WEIGHTS)
    status = decision.get("status", "SKIPPED")
    return {
        "importance_score": composite,
        "virality_score": pre["virality_score"],
        "user_interest_score": pre["user_interest_score"],
        "final_status": status if status in ("SELECTED", "SKIPPED") else "SKIPPED",
        "reason": str(decision.get("reason", ""))[:400],
        "rationale": str(decision.get("rationale", ""))[:600],
        "signals": signals,
        "breakdown": {
            "signals": signals,
            "weights": TEAM_WEIGHTS,
            "composite": composite,
            "llm_composite": decision.get("composite_score", 0),
        },
    }


# ---------------------------------------------------------------------------
# Lane rule 3, over every kept session
# ---------------------------------------------------------------------------


def resolve_duplicates(records: list[dict], sel: Selection) -> list[dict]:
    """SELECTED posts from different accounts, alike in their first 200 characters:
    keep one (pick_kept), SKIP the rest naming it. Returns the records changed."""
    from collect.browser_feeds.review import account_of

    rows, where = [], {}
    for rec in records:
        for p in rec.get("posts", []):
            s = p.get("selection") or {}
            if s.get("status") != "SELECTED" or not organic(p):
                continue
            key = (rec["session_id"], p["post_id"])
            if key in where:
                continue
            row = {
                "key": key,
                "yt_channel_id": account_of(rec["platform"], p) or f"?{p['post_id']}",
                "title": " ".join((p.get("text") or "").split())[:200],
                "importance_score": s.get("importance") or 0,
                "published_at": _when(p.get("created_at")),
                "trust_tag": s.get("trust_tag"),
            }
            rows.append(row)
            where[key] = (rec, p)
    changed: dict[str, dict] = {}
    for g in team.duplicate_groups(rows, sel.duplicate_similarity):
        kept = team.pick_kept(g)
        for r in g:
            if r is kept:
                continue
            rec, p = where[r["key"]]
            p["selection"]["status"] = "SKIPPED"
            p["selection"]["reason"] = (
                f"Skipped: same content as post {kept['key'][1]} ({kept['key'][0]}), which is kept "
                "(trusted account, or higher score)."
            )
            p["selection"]["breakdown"]["duplicate_of"] = list(kept["key"])
            changed[rec["session_id"]] = rec
    for rec in changed.values():
        posts = [p for p in rec["posts"] if organic(p) and p.get("selection")]
        st = [p["selection"]["status"] for p in posts]
        rec["selection"]["selected"] = st.count("SELECTED")
        rec["selection"]["skipped"] = st.count("SKIPPED")
    return list(changed.values())


def select_records(
    cfg: Config, root: Path, recs: list[dict], inputs: dict, *, write: bool = True
) -> list[dict]:
    """Select each of `recs` in place, then lane rule 3 over EVERY kept session
    (a duplicate may sit in an earlier one). Returns the OTHER records rule 3
    changed; the caller writes them with its own."""
    from collect.browser_feeds import detail, pictures, tiers
    from collect.browser_feeds.makers import makers_for
    from collect.browser_feeds.state import session_record_paths

    # The Industry AI tiers: recorded beside the status, read by condition 8 only.
    rules_cfg = tiers.load_rules(cfg.relevance.priority_types, cfg.selection.model_names_file)
    for rec in recs:
        detail.label(rec)
        plat = cfg.platforms[rec["platform"]]
        makers = makers_for(plat)
        tiers.label_record(rec, rules_cfg, cfg.relevance, makers)
        select_session(rec, cfg, inputs, set(makers.accounts), write=write)
        if any(p.get("picture") for p in rec.get("posts", [])):
            # What the pictures' words would change is Round 1's, at these keywords.
            pictures.relabel(rec, round1_terms(inputs), cfg.selection, plat.pictures.min_confidence)
    everything = {r["session_id"]: r for r in recs}
    for path in session_record_paths(root):
        other = json.loads(path.read_text(encoding="utf-8"))
        if other.get("selection") and other["session_id"] not in everything:
            everything[other["session_id"]] = other
    changed = resolve_duplicates(list(everything.values()), cfg.selection)
    own = {r["session_id"] for r in recs}
    return [r for r in changed if r["session_id"] not in own]


def status_of(post: dict) -> str | None:
    """A post's SELECTED / SKIPPED, or None when selection has not labelled it
    (an ad, or a session from before selection that was never `select`ed)."""
    return (post.get("selection") or {}).get("status")


def report_lines(summary: dict | None) -> list[str]:
    if not summary:
        return ["  selection: not run"]
    if "error" in summary:
        return [f"  selection: not run ({summary['error']})"]
    req = summary["requests"]
    mn = summary["model_names"]
    by = ", ".join(f"{k} {v}" for k, v in sorted(summary["by"].items()))
    waiting = (
        "; until then the team's code-only composite decides those posts" if req["waiting"] else ""
    )
    return [
        f"  selection (the YouTube lane's): SELECTED {summary['selected']} of "
        f"{summary['organic']} organic posts, SKIPPED {summary['skipped']}; decided by: {by}",
        f"  Round 3 requests: {req['answered']} answered, {req['waiting']} waiting for a reply"
        + waiting,
        f"  industry posts (SELECTED, the model's own user interest at the industry note's "
        f"bar): {summary.get('industry', '-')} of {summary['organic']}; answers code could not "
        f"read: {summary.get('invalid_answers', '-')}; answers whose status the prompt's own "
        f"rule overrode: {summary.get('disagrees_with_prompt_rule', '-')}",
        f"  Round 1 keywords include {mn['terms']} forms of {mn['names']} registry model names"
        + (f" ({mn['read']})" if mn.get("read") else " (no names file)"),
    ]

"""Community trends: how many AI Watch posts named each AI tool, model or topic,
day by day (public, /ai-community; 2026-12-01, anooj, feat/community-trends).

THE POPULATION. Every kept AI Watch post (judge/industry_ai/view.py `WATCH_ARM`: a
watch list found it, iai-20) - the communities, accounts and lists AI Watch reads.
The old keyword search's posts (its archive) are not in it: they are what our
queries asked for, not what the communities talked about.

THREE KINDS OF ROW, AND NEVER TWO ROWS FOR ONE NAME:
  term    an AI term the labeller matched in the post (`iai_item.ai_terms`), case
          and separators folded by code, plural forms joined by the contract's
          `same_as` (a person's decision, rule 10).
  family  a term that is the START of tracked models' names - "Claude", "GPT-6",
          "Claude Opus", "Llama 3" (#703 review, point 1). Counted as a term, so it
          counts every version, and labelled as a family ("any version") so the row
          never reads as one model. On 2026-12-01, 22 of the 220 listed rows.
  model   a model the board tracks, counted by the board's own whole-name matcher
          (judge/news.py `mentioned_models`) over the post's text. A term whose
          FOLDED spelling is a model's name is not a term row: the term matcher ends
          a name at any non-word character, so "GPT-5" matched inside "GPT-5.6" and
          "Claude Opus 5" inside "Claude Opus 5.5" (measured 2026-12-01); the
          board's matcher does not.

COUNTED AND SHOWN (anooj, 2026-12-01). Every post counts, from every platform
(contract/publication.yaml `totals_include_withheld`), and no figure is split by
platform. A post is SHOWN on a term's page only when it passes the contract's
`show` rule AND the publication rules let a public page carry it
(judge/news_stories.py `pointer`: Reddit / X as official embeds, Instagram and
Bluesky never, others title + link). Both numbers are in the payload and the page
says why they differ (rule 4). The show rule only ever hides a post from view,
never from a count; its hand-checked precision is in the contract (`show.measured`).

ONLY DAYS A RUN COULD COVER (rule 6, #703 review point 2). An observer run's window
reaches back `watch.lookback_days` (contract/industry_ai.yaml), so a day D counts
only when an observer run started after D ended and no later than `lookback_days`
after D began. Any other day - before collection began, or in a gap left by missed
runs - is `null` ("not fully collected"), never 0, and its posts are left out of
every figure. An observer run is one that finished `ok` with watch queries, OR stored
at least one post only watch lists found: the runs of 26-29 Nov 2026 were cut off
at the job's time limit after storing their posts, and read every watch platform
(docs/measurements/community-trends-collection-reach-2026-12-01.md, B).

⚠ A COVERED DAY IS NOT EVERY POST FOR THE BUSIEST SOURCES (#703 review, A). X is
paged over the whole window, and Bluesky, Instagram and single Hacker News authors
returned pages that were not full - everything they posted in the window. But a
subreddit or a Hacker News list is read as its NEWEST PAGE (25 or 30 posts) each
run: at the 1 Dec 2026 08:44 UTC run, 23 of 43 subreddits' full pages, and the Show
HN and Ask HN lists', reached back less than 24 hours (shortest 4.8 h), and those 23
subreddits found 2,921 of the 5,655 kept watch posts of the previous 7 days. For
them a day's count is what one page per run reached - a sample, not every post -
and the page says so in words (rule 7). Reading them deeper is a collection change.

NO MODEL WRITES OR DECIDES ANYTHING HERE (rule 2). Every figure is a count of
posts (rule 3); rows are ordered by that count, and the page says so in words.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from judge import news, publication
from judge.industry_ai.view import WATCH_ARM
from judge.industry_ai.view import _contract as industry_ai_contract
from judge.news_stories import pointer

_REQUIRED = {"window": ("recent_days", "series_days"),
             "terms": ("min_posts", "exclude", "same_as"),
             "show": ("per_term", "hide_domains", "hide_flags", "types", "hide_platforms",
                      "measured")}

#: Characters folded away when two spellings are compared (rule 10: a separator is
#: not part of an identifier). Case is folded too.
_SEPARATORS = re.compile(r"[\s\-_.]+")
_NON_KEY = re.compile(r"[^a-z0-9+]+")
#: As judge/news_stories.py reads a post for its model names.
_MAX_TEXT = 4000
_MAX_MODELS_PER_POST = 20


class TrendsConfigError(ValueError):
    """contract/community_trends.yaml is missing a key or holds a bad value."""


class TermNotFound(LookupError):
    """No row has this key."""


def rules(raw: dict | None = None) -> dict[str, Any]:
    """contract/community_trends.yaml, checked. Every key required; absent raises
    (rule 6, rule 12): a guessed window or show rule would publish something
    nobody decided."""
    if raw is None:
        from judge.config import _read

        raw = _read("community_trends.yaml")
    if not isinstance(raw, dict):
        raise TrendsConfigError("contract/community_trends.yaml is empty or not a mapping.")
    out: dict[str, Any] = {}
    for block, keys in _REQUIRED.items():
        b = raw.get(block)
        if not isinstance(b, dict):
            raise TrendsConfigError(f"contract/community_trends.yaml has no `{block}` block.")
        for k in keys:
            if k not in b or b[k] is None:
                raise TrendsConfigError(f"contract/community_trends.yaml `{block}.{k}` is missing.")
        out[block] = dict(b)
    w, t, s = out["window"], out["terms"], out["show"]
    for block, key in (("window", "recent_days"), ("window", "series_days"),
                       ("terms", "min_posts"), ("show", "per_term")):
        v = out[block][key]
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise TrendsConfigError(
                f"`{block}.{key}` must be a whole number of at least 1, not {v!r}.")
    if w["series_days"] < 2 * w["recent_days"]:
        raise TrendsConfigError("`window.series_days` must cover two recent windows, so a "
                               "change can ever be measured.")
    for block, key in (("terms", "exclude"), ("show", "hide_domains"),
                       ("show", "hide_flags"), ("show", "types"), ("show", "hide_platforms")):
        if not isinstance(out[block][key], list):
            raise TrendsConfigError(f"`{block}.{key}` must be a list (an empty list is a "
                                   "definite answer; a missing one is not).")
    if not isinstance(t["same_as"], dict):
        raise TrendsConfigError("`terms.same_as` must be a mapping of spelling -> name.")
    if not s["types"]:
        raise TrendsConfigError("`show.types` is empty: nothing could ever be shown. "
                               "Say so by removing the page, not by an empty list.")
    m = s["measured"]
    if not (isinstance(m, dict) and all(isinstance(m.get(k), int) and m[k] >= 0
                                        for k in ("checked", "wanted"))
            and str(m.get("date") or "").strip() and str(m.get("record") or "").strip()):
        raise TrendsConfigError("`show.measured` needs `date`, `checked`, `wanted` and `record`: "
                               "the page states the show rule's measured precision from it.")
    t["exclude_keys"] = frozenset(fold(x) for x in t["exclude"])
    t["same_as_keys"] = {fold(a): fold(b) for a, b in t["same_as"].items()}
    return out


def fold(term: str) -> str:
    """A term's identity: case and separators folded, nothing else (rule 10).
    "AI-generated", "AI generated" and "ai_generated" are one; "LLM" and "LLMs"
    are not - that is `same_as`, a person's call."""
    return _SEPARATORS.sub("", (term or "").lower())


def term_id(term: str, r: dict) -> str | None:
    """The folded identity a term counts under, or None for an excluded term."""
    k = fold(term)
    k = r["terms"]["same_as_keys"].get(k, k)
    if not k or k in r["terms"]["exclude_keys"]:
        return None
    return k


def row_key(kind: str, ident: str) -> str:
    """The address of a row: `t-<folded term>` or `m-<canonical id>`, lowercase
    letters, digits, '+' and '-' only. A family is a term row: `t-`."""
    return f"{kind[0]}-" + _NON_KEY.sub("-", ident.lower()).strip("-")


def _industry_ai_settings() -> dict[str, int]:
    """The two contract/industry_ai.yaml settings this page depends on. Absent or not
    a whole number raises (rule 12): a guessed read-back window would call partial
    days whole, and a guessed retention period would put a wrong number on the page."""
    c = industry_ai_contract()
    out = {"lookback_days": (c.get("watch") or {}).get("lookback_days"),
           "text_cleared_after_days": (c.get("retention") or {}).get("clear_text_after_days")}
    for k, v in out.items():
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise TrendsConfigError(f"contract/industry_ai.yaml gives no usable {k} ({v!r}).")
    return out


# ── collection days ──────────────────────────────────────────────────────────

_RUNS_SQL = """
SELECT r.started_at FROM iai_run r
WHERE r.mode = 'harvest' AND (
  (r.status = 'ok' AND r.queries::text LIKE '%%"watch:%%')
  OR EXISTS (SELECT 1 FROM iai_item i
             WHERE i.first_run_id = r.id AND cardinality(i.query_keys) > 0
               AND NOT EXISTS (SELECT 1 FROM unnest(i.query_keys) AS qk
                               WHERE left(qk, 6) <> 'watch:')))
ORDER BY r.started_at
"""


def observer_runs(conn) -> list[datetime]:
    """When each observer run started (UTC). See the module docstring."""
    return [r[0].astimezone(UTC) for r in conn.execute(_RUNS_SQL).fetchall()]


def complete_days(starts: list[datetime], lookback_days: int) -> tuple[set[date], date | None]:
    """(the days fully collected, the day collection began). Collection began the day
    after the first observer run (that run's own read-back is not trusted as whole).
    A day D from then on is whole when some run started in [D's end, D's start +
    lookback_days]: that run read back over all of D."""
    if not starts:
        return set(), None
    began = starts[0].date() + timedelta(days=1)
    look = timedelta(days=lookback_days)
    whole = set()
    d = began
    while d < starts[-1].date():
        lo = datetime.combine(d + timedelta(days=1), time.min, UTC)
        hi = datetime.combine(d, time.min, UTC) + look
        if any(lo <= s <= hi for s in starts):
            whole.add(d)
        d += timedelta(days=1)
    return whole, began


# ── the counting ─────────────────────────────────────────────────────────────

_POSTS_SQL = f"""
SELECT id, platform, external_id, url, title, created_at, ai_terms, flags, domains,
       content_type, text_cleared_at IS NOT NULL,
       left(coalesce(title, '') || ' ' || coalesce(body, '') || ' ' ||
            coalesce(media_text, '') || ' ' || coalesce(ocr_text, ''), {_MAX_TEXT})
FROM iai_item
WHERE verdict = 'kept' AND {WATCH_ARM}
  AND created_at >= %s AND created_at < %s
  AND NOT (platform = ANY(%s))
"""


#: Words of a name, for the family test: anything but a letter or digit separates.
_WORDS = re.compile(r"[^a-z0-9]+")


def _is_family(label: str, folded: str, name_words: list[tuple[str, list[str]]]) -> bool:
    """Whether a term names a FAMILY of tracked models: its words are the leading words
    of a longer model name ("Claude Opus" -> "claude opus 4.1", "GPT-6" -> "gpt 6
    astra"), or a model's folded name goes on from it with a digit ("Qwen" ->
    "qwen3.8 27b"). At a word boundary only (#703 review, D): "Seed" is not a family
    of "Seedance 2.0", nor "Gem" of "Gemini"."""
    words = [w for w in _WORDS.split(label.lower()) if w]
    for n_folded, n_words in name_words:
        if n_folded == folded:
            continue
        if words and len(n_words) > len(words) and n_words[:len(words)] == words:
            return True
        if n_folded.startswith(folded) and n_folded[len(folded):len(folded) + 1].isdigit():
            return True
    return False


def _series_days(last: date, n: int) -> list[date]:
    return [last - timedelta(days=i) for i in range(n - 1, -1, -1)]


def _showable(p: dict, r: dict) -> bool:
    s = r["show"]
    return (p["platform"] not in s["hide_platforms"]
            and p["content_type"] in s["types"]
            and not set(p["domains"]) & set(s["hide_domains"])
            and not set(p["flags"]) & set(s["hide_flags"]))


def _in_turn(posts: list[dict]) -> list[dict]:
    """Platforms take turns, the platform with the newest post first; newest first
    within each. Never ordered by engagement (contract `show.per_term`)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for p in sorted(posts, key=lambda p: (p["at"], p["id"]), reverse=True):
        by[p["platform"]].append(p)
    queues = sorted(by.values(), key=lambda q: (q[0]["at"], q[0]["id"]), reverse=True)
    out: list[dict] = []
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def compute(conn, *, now: datetime | None = None, r: dict | None = None,
            names: dict[str, str] | None = None, labels: dict[str, str] | None = None,
            settings: dict[str, int] | None = None) -> dict[str, Any]:
    """Every row with its counts and the ids of the posts behind it. INTERNAL: it
    holds post titles and ids for `term_view` to pick shown posts from, so it is
    never returned to a caller as it is - `list_view`, `term_view` and
    `model_view` build the public answers from it."""
    r = r or rules()
    settings = settings or _industry_ai_settings()
    now = now or datetime.now(UTC)
    whole, began = complete_days(observer_runs(conn), settings["lookback_days"])
    whole = {d for d in whole if d < now.astimezone(UTC).date()}
    hidden = list(publication.hidden_from_counts())
    if not whole:
        return {"state": "not_collected", "rows": {}, "posts": {}, "settings": settings,
                "hidden_platforms": hidden}
    last = max(whole)
    days = _series_days(last, r["window"]["series_days"])
    lo = datetime.combine(max(days[0], began), time.min, UTC)
    hi = datetime.combine(last + timedelta(days=1), time.min, UTC)

    if names is None or labels is None:
        min_chars = news._contract()["story"]["min_name_chars"]
        names, labels = news.model_names(conn, min_chars=min_chars)
    pattern = news.name_pattern(names) if names else None
    folded_names = {fold(n) for n in names}

    posts: dict[str, dict] = {}
    by_row: dict[str, set[str]] = defaultdict(set)
    spellings: dict[str, Counter] = defaultdict(Counter)
    meta: dict[str, dict] = {}
    without_text = 0
    for (pid, platform, ext, url, title, created, terms, flags, domains, ctype,
         cleared, text) in conn.execute(_POSTS_SQL, (lo, hi, hidden)).fetchall():
        day = created.astimezone(UTC).date()
        if day not in whole:
            continue  # a day not fully collected counts nowhere (rule 6)
        p = {"id": pid, "platform": platform, "external_id": ext, "url": url, "title": title,
             "at": created, "day": day, "flags": list(flags or []),
             "domains": list(domains or []), "content_type": ctype}
        posts[pid] = p
        for t in terms or []:
            if fold(t) in folded_names:
                continue  # a model's name, however spelled: the board's matcher counts it
            k = term_id(t, r)
            if k is None:
                continue
            key = row_key("term", k)
            by_row[key].add(pid)
            spellings[key][t] += 1
        if cleared:
            without_text += 1
            continue
        for cid in news.mentioned_models(text or "", names, _MAX_MODELS_PER_POST, pattern):
            key = row_key("model", cid)
            by_row[key].add(pid)
            meta[key] = {"kind": "model", "model_id": cid, "label": labels.get(cid, cid)}
    news.log_refused(names, "community posts")
    chosen = {row_key("term", fold(b)): b for b in r["terms"]["same_as"].values()}
    name_words = [(fold(n), [w for w in _WORDS.split(n.lower()) if w]) for n in names]
    for key, sp in spellings.items():
        # A joined row is named as the contract names it (a person's choice);
        # otherwise the spelling most posts used, ties broken alphabetically.
        label = chosen.get(key) or sorted(sp.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        family = _is_family(label, key[2:].replace("-", ""), name_words)
        meta[key] = {"kind": "family" if family else "term", "label": label}

    model_ids = sorted({m["model_id"] for m in meta.values() if m["kind"] == "model"})
    in_catalog = {cid for (cid,) in conn.execute(
        "SELECT canonical_id FROM model_catalog WHERE canonical_id = ANY(%s)",
        (model_ids,)).fetchall()} if model_ids else set()

    rows = {}
    for key, ids in by_row.items():
        m = meta[key]
        page = {"model_page": m["model_id"] in in_catalog} if m["kind"] == "model" else {}
        rows[key] = {**m, "key": key, "ids": ids, **page}
    return {"state": "ok", "rows": rows, "posts": posts, "whole": whole, "began": began,
            "last": last, "days": days, "without_text": without_text,
            "hidden_platforms": hidden, "names": names, "settings": settings}


def _counts(row: dict, state: dict, r: dict) -> dict[str, Any]:
    """A row's public figures: its recent count, the window before it when every day
    of that window is whole, and the daily series - None for a day not whole."""
    whole, days = state["whole"], state["days"]
    per_day = Counter(state["posts"][i]["day"] for i in row["ids"])
    n = r["window"]["recent_days"]
    prev_days = days[-2 * n:-n]
    return {
        "recent": sum(per_day[d] for d in days[-n:] if d in whole),
        "previous": (sum(per_day[d] for d in prev_days)
                     if all(d in whole for d in prev_days) else None),
        "series": [{"day": d.isoformat(), "posts": per_day[d] if d in whole else None}
                   for d in days],
    }


def _window(state: dict, r: dict) -> dict[str, Any]:
    n = r["window"]["recent_days"]
    days, whole = state["days"], state["whole"]
    recent = [d for d in days[-n:] if d in whole]
    gaps = [d for d in days if d >= state["began"] and d not in whole]
    return {"days": len(recent), "of_days": n,
            "from": recent[0].isoformat() if recent else None,
            "to": state["last"].isoformat(), "collection_began": state["began"].isoformat(),
            "previous_whole": all(d in whole for d in days[-2 * n:-n]),
            # Days after collection began that are not whole: a missed run's gap.
            "gaps": [d.isoformat() for d in gaps]}


def _public_row(row: dict, c: dict) -> dict[str, Any]:
    out = {"key": row["key"], "kind": row["kind"], "label": row["label"],
           "recent": c["recent"], "previous": c["previous"], "series": c["series"]}
    if row["kind"] == "model":
        out |= {"model_id": row["model_id"], "model_page": row["model_page"]}
    return out


def list_view(state: dict, r: dict | None = None) -> dict[str, Any]:
    """The trends page: every row named at least `terms.min_posts` times in the recent
    window, most posts first. Counts only - no post, text, link or platform."""
    r = r or rules()
    if state["state"] != "ok":
        return {"state": state["state"], "rows": [], "method": _method(r, state)}
    rows, under = [], 0
    for row in state["rows"].values():
        c = _counts(row, state, r)
        if c["recent"] >= r["terms"]["min_posts"]:
            rows.append(_public_row(row, c))
        elif c["recent"] > 0:
            under += 1
    rows.sort(key=lambda x: (-x["recent"], x["label"].lower()))
    recent_ids = _recent_ids(state, r)
    return {
        "state": "ok",
        "window": _window(state, r),
        "posts_counted": len(recent_ids),
        "rows": rows,
        "under_min": under,
        "min_posts": r["terms"]["min_posts"],
        "method": _method(r, state),
    }


def _recent_ids(state: dict, r: dict) -> set[str]:
    n = r["window"]["recent_days"]
    keep = {d for d in state["days"][-n:] if d in state["whole"]}
    return {i for i, p in state["posts"].items() if p["day"] in keep}


def term_view(state: dict, key: str, r: dict | None = None) -> dict[str, Any]:
    """One row's page: its series, how many posts it counted over the series, how
    many may be shown, and up to `show.per_term` of them in their public form."""
    r = r or rules()
    if state["state"] != "ok":
        return {"state": state["state"], "method": _method(r, state)}
    row = state["rows"].get(key)
    if row is None:
        raise TermNotFound(key)
    c = _counts(row, state, r)
    posts = [state["posts"][i] for i in row["ids"]]
    terms = publication.assistants_page_terms()
    may_show = lambda src: not publication.withheld_publicly(src)  # noqa: E731 - as news_stories
    passing = [p for p in posts if _showable(p, r)]
    public = [(p, ptr) for p in passing
              if (ptr := pointer(p, terms, may_show=may_show)) is not None]
    by_id = {p["id"]: ptr for p, ptr in public}
    shown = [by_id[p["id"]] | {"at": p["at"].isoformat()}
             for p in _in_turn([p for p, _ in public])[: r["show"]["per_term"]]]
    return {
        "state": "ok",
        "row": _public_row(row, c),
        "window": _window(state, r),
        "series_from": state["days"][0].isoformat(),
        "counted": len(posts),
        "passed_filters": len(passing),
        "may_show": len(public),
        "shown": shown,
        "method": _method(r, state),
    }


def model_view(state: dict, canonical_id: str, r: dict | None = None) -> dict[str, Any]:
    """The line on a public model page. Three different answers, never one (rule 4):
    the board cannot match this model's name in text at all; it can and no post
    named it; or the counts."""
    r = r or rules()
    if state["state"] != "ok":
        return {"state": state["state"]}
    key = row_key("model", canonical_id)
    row = state["rows"].get(key)
    if row is None:
        has_name = canonical_id in set(state["names"].values())
        return {"state": "not_named" if has_name else "no_name_to_match",
                "window": _window(state, r)}
    return {"state": "ok", "row": _public_row(row, _counts(row, state, r)),
            "window": _window(state, r)}


def _method(r: dict, state: dict) -> dict[str, Any]:
    """What the page says about how it counts, as data the page words (rules 11, 12:
    no figure in the page's own text)."""
    s = state.get("settings") or {}
    m = r["show"]["measured"]
    return {
        "recent_days": r["window"]["recent_days"],
        "series_days": r["window"]["series_days"],
        "min_posts": r["terms"]["min_posts"],
        "shown_per_term": r["show"]["per_term"],
        # Platforms counted but held back from view on quality (contract
        # `show.hide_platforms`); the term panel names them (CommunityTrends.jsx).
        "held_back_platforms": list(r["show"]["hide_platforms"]),
        # The show rule's hand-checked precision, as a dated record (contract
        # `show.measured`); the term panel states it.
        "show_measured": {"date": str(m["date"]), "checked": m["checked"], "wanted": m["wanted"]},
        # Counted for terms, but their words are gone, so they cannot be read for
        # a model's name (docs/industry-ai-agent.md §5, text retention); the page
        # says how many and after how long.
        "posts_without_text": state.get("without_text", 0),
        "text_cleared_after_days": s.get("text_cleared_after_days"),
        "lookback_days": s.get("lookback_days"),
        # True only if publication.yaml stops counting some sources in public totals;
        # the page then says some sources are not counted (rule 4).
        "sources_left_out_of_counts": bool(state.get("hidden_platforms")),
    }

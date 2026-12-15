"""The "AI in industries" page: how much data the Industry AI agent holds.

`industry_ai_view` (the summary) is COUNTS ONLY, BY CONSTRUCTION: nothing it
returns could identify a post - no title, no text, no URL, no author.
`industry_ai_domain_view` (one domain's page, 2026-11-24) is the one that DOES
list posts, as excerpts with their links; see its section below. Every figure is a count over
`iai_item` (rule 3), computed live when the page asks (rule 11), and each comes
with its denominator - items collected and items filtered out by reason - so
"few kept" never reads as "nothing found" (rules 4 and 7).

Reads `iai_item` and `iai_run`, which collect/industry_ai/ writes; never
imports collect/ (tests/test_lane_boundary.py), so the domain names and
definitions are read from contract/industry_ai.yaml directly. For the same reason
"most useful first" orders by the signals the pipeline STORED (`score_signals`,
iai-16) rather than recomputing them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contract" / "industry_ai.yaml"

#: The page's type order, the contract's precedence order.
UNCONFIRMED = "unconfirmed"
#: A kept post the OBSERVER found (a watched community, account or list) that names
#: no industry at all: general AI news and opinion (anooj, 2026-11-20). A different
#: absence from UNCONFIRMED - a keyword query's own domain not confirmed - so the
#: two are counted apart (rule 4). Flagged `general_ai` by the labeller.
GENERAL = "general"
#: THE TWO POPULATIONS. A row's `query_keys` say what found it: `iai:<domain>:...` is
#: a keyword query, `watch:<platform>:<source>` a watch list.
#:   WATCH_ARM    an AI WATCH POST: a watch list found it, whether or not a keyword
#:                query found it too (iai-20, Parvathi 2026-12-15). AI Watch is the
#:                only post pipeline, so every post a watch list found is labelled by
#:                its rules (`rules.is_watched`) and read here. Until iai-20 a post a
#:                keyword query also found kept the keyword agent's labels (#650), and
#:                the 376 of them that named no industry reached AI Watch under those
#:                labels (569 kept found both ways, shared database, 2026-12-15).
#:   KEYWORD_ARM  the OLD KEYWORD SEARCH's posts: found by keyword queries and by no
#:                watch list. The keyword search saves no posts since 2026-12-14
#:                (keywords only find accounts now), so these are an archive: every
#:                reader of `iai_item` uses WATCH_ARM, except the old /ai-in-industries
#:                pages (tests/test_ai_watch_population.py names each reader).
#: The two never overlap, so no post is counted on both pages (rule 7).
_WATCH_FOUND = "EXISTS (SELECT 1 FROM unnest(query_keys) AS qk WHERE left(qk, 6) = 'watch:')"
KEYWORD_ARM = f"(cardinality(query_keys) > 0 AND NOT {_WATCH_FOUND})"
WATCH_ARM = f"({_WATCH_FOUND})"
#: THE BUCKET EXPRESSION is written out IN EACH QUERY below, identically, rather
#: than held in one constant: scripts/audit_columns.py finds a column's reader by
#: reading SQL literals that name the table and the column together (rule 9), and
#: a constant without `FROM iai_item` hid `domains` and `flags` from it (found by
#: tests/test_column_states.py, 2026-11-20). tests/test_industry_ai_observer.py
#: checks the two copies stay identical, so the buckets cannot disagree.


#: The review flags not set by a contract pattern (collect/industry_ai/config.py
#: FLAG_NAMES holds all of them; judge never imports collect). With the contract's
#: `flag_patterns` keys they are every review flag; a test pins the two lists together.
RUN_FLAGS = ("ai_far_from_industry", "reply_fragment", "heavy_poster", "weak_ai_long_post",
             "generic_ai_only", "below_score_bar", "ai_only_in_hashtags", "undated",
             "reply_parent_missing", "cluster_lead", "heavy_poster_community",
             "link_only", "busy_account_day", "made_with_only", "flair_question", "flair_humor",
             "flair_promotion", "flair_showcase", "flair_news")
#: DESCRIPTIVE LABELS, NOT REVIEW FLAGS (iai-17; collect/industry_ai/config.py
#: LABEL_FLAGS, copied since judge never imports collect): what a post is, not a sign
#: of noise, so a watch source's "flagged" count leaves them out.
LABEL_FLAGS = ("voice_first_hand", "voice_second_hand", "cluster_lead", "flair_showcase",
               "flair_news")
#: A kept post below the show bar (iai-15, collect/industry_ai/score.py): counted on
#: the cards, listed under its own tab, left out of the "kept" list and its charts.
BELOW_BAR = "coalesce('below_score_bar' = ANY(flags), false)"
_FLAG_NAME = re.compile(r"^[a-z_]+$")


def review_flags_sql(c: dict) -> str:
    """Every review flag as a SQL text array, for `flags && ...`. The names come from
    the contract and RUN_FLAGS; one that is not a plain snake_case name is refused, not
    quoted, since it is written into the SQL."""
    names = sorted({*(c.get("flag_patterns") or {}), *RUN_FLAGS} - set(LABEL_FLAGS))
    if bad := [n for n in names if not _FLAG_NAME.match(n)]:
        raise ValueError(f"review flag names must be snake_case: {bad}")
    return "ARRAY[" + ", ".join(f"'{n}'" for n in names) + "]::text[]"


def _contract() -> dict:
    # PARSED ONCE PER CHANGE OF THE FILE (2026-12-10): ~0.24 s a parse, and one request
    # read it several times (kind_read.read_contract, keyed on modification time).
    from judge.industry_ai import kind_read

    raw = kind_read.read_contract(CONTRACT)
    if not isinstance(raw, dict) or "domains" not in raw or "type_order" not in raw:
        raise ValueError("contract/industry_ai.yaml needs `domains` and `type_order`")
    return raw


def _count_by(conn, column: str, where: str = f"verdict = 'kept' AND {KEYWORD_ARM}"
              ) -> dict[str, dict[str, int]]:
    """domain -> value -> kept items, with "general" or "unconfirmed" for an empty
    `domains` (the bucket expression; see GENERAL)."""
    out: dict[str, dict[str, int]] = {}
    for domain, value, n in conn.execute(
        "SELECT d, v, count(*) FROM ("
        "  SELECT CASE WHEN cardinality(domains) = 0 AND 'general_ai' = ANY(flags) "
        "THEN ARRAY['general'] WHEN cardinality(domains) = 0 THEN ARRAY['unconfirmed'] "
        f"ELSE domains END AS ds, flags AS fl, {column} AS v FROM iai_item WHERE {where}"
        ") x, unnest(ds) AS d "
        # A post a WATCH LIST filed under this domain by its terms is never in the
        # domain's own figures (anooj, 2026-11-20, (a)); it is on /ai-watch.
        "WHERE NOT ('domain_from_terms:' || d = ANY(fl)) GROUP BY 1, 2"
    ).fetchall():
        if value is not None:
            out.setdefault(domain, {})[str(value)] = int(n)
    return out


#: FILTERED-OUT ROWS ARE DELETED (contract `retention.delete_dropped`, anooj
#: 2026-12-05). Each run records what it deleted in `iai_run.counts.deleted`, as
#: {agent: {"stage:reason": n}} with agent `keyword` or `watch` (collect/industry_ai/
#: store.py ARM_OF_ROW, the same split as KEYWORD_ARM and WATCH_ARM).
_DELETED_RUNS = "status = 'ok' AND counts ? 'deleted'"


def _filtered_storage(conn, arm: str, contract: dict) -> dict[str, Any]:
    """Whether this agent's filtered-out posts are stored, and if not, since when and
    what the latest run deleted. Read by the pages beside every filtered-out figure,
    so a list that holds only the kept stages never reads as nothing filtered out
    (rules 4, 6).

      deleting      the contract deletes them (`retention.delete_dropped`)
      kept_stages   the dropped stages that stay stored
      since         when the first run that deleted any started (None: none has yet,
                    and every filtered-out row is still stored)
      last          the latest such run: when it finished, and what it deleted of
                    THIS agent's posts, by stage and reason"""
    ret = contract["retention"]
    first = conn.execute(f"SELECT min(started_at) FROM iai_run WHERE {_DELETED_RUNS}").fetchone()[0]
    last = conn.execute(
        f"SELECT id, finished_at, counts -> 'deleted' -> %s FROM iai_run WHERE {_DELETED_RUNS} "
        "ORDER BY started_at DESC LIMIT 1", (arm,)
    ).fetchone()
    return {
        "deleting": bool(ret["delete_dropped"]),
        "kept_stages": list(ret["keep_dropped_stages"]),
        "since": first.isoformat() if first else None,
        "last": None if last is None else {
            "finished_at": last[1].isoformat() if last[1] else None,
            # An agent the run deleted nothing of has no key: 0, said as 0.
            "deleted": sum((last[2] or {}).values()),
            "by_reason": [
                {"stage": k.split(":", 1)[0], "reason": k.split(":", 1)[1], "items": int(n)}
                for k, n in sorted((last[2] or {}).items(), key=lambda kv: -kv[1])
            ],
        },
    }


def industry_ai_view(conn) -> dict[str, Any]:
    contract = _contract()
    try:
        total, kept = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE verdict = 'kept') FROM iai_item "
            f"WHERE {KEYWORD_ARM}"
        ).fetchone()
    except Exception as e:  # noqa: BLE001 - an unmigrated database is a state, not a crash
        conn.rollback()
        return {
            "domains": [],
            "reason": f"the Industry AI tables could not be read "
            f"({type(e).__name__}) - run `python -m collect.cli db migrate`",
        }

    by_type = _count_by(conn, "content_type")
    by_platform = _count_by(conn, "platform")
    by_stage = _count_by(conn, "stage_guess")
    # No by-month counts here since 2026-11-24: the summary's cards dropped the month
    # chart (one spike, the harvest window), and the domain page counts its own months.
    # AUTHORS: a person mapped in `watch.people` is ONE author on every platform -
    # their `person:<key>` flag, set by collect/industry_ai/pipeline.py, which counts
    # the same way. Anyone else is one author per (platform, account).
    rows = conn.execute(
        "SELECT d, count(*), count(DISTINCT coalesce(person, platform || ':' || author_id)) "
        "  FILTER (WHERE person IS NOT NULL OR author_id IS NOT NULL), "
        "  coalesce(sum(share_count), 0), "
        "  count(*) FILTER (WHERE created_at IS NULL), "
        # Kept posts below the show bar (iai-15): part of "kept", listed apart.
        "  count(*) FILTER (WHERE 'below_score_bar' = ANY(fl)) FROM ("
        "  SELECT CASE WHEN cardinality(domains) = 0 AND 'general_ai' = ANY(flags) "
        "THEN ARRAY['general'] WHEN cardinality(domains) = 0 THEN ARRAY['unconfirmed'] "
        "ELSE domains END AS ds, flags AS fl, platform, author_id, share_count, created_at, "
        "(SELECT min(f) FROM unnest(flags) AS f WHERE left(f, 7) = 'person:') AS person "
        f"  FROM iai_item WHERE verdict = 'kept' AND {KEYWORD_ARM}"
        ") x, unnest(ds) AS d WHERE NOT ('domain_from_terms:' || d = ANY(fl)) GROUP BY 1"
    ).fetchall()
    stats = {
        d: {"kept": int(n), "authors": int(a), "reach": int(r), "undated": int(u),
            "below_bar": int(b)}
        for d, n, a, r, u, b in rows
    }
    # THE WATCH LISTS' POSTS ARE NOT COUNTED HERE (2026-11-25): a watched post filed
    # under a domain by its words, and General AI, are on /ai-watch (`ai_watch_view`).
    found = {
        d: int(n)
        for d, n in conn.execute(
            "SELECT d, count(*) FROM iai_item, unnest(domain_hints) AS d GROUP BY 1"
        ).fetchall()
    }
    storage = _filtered_storage(conn, "keyword", contract)
    if storage["since"]:
        # "Found by its searches" counted stored rows; once filtered-out rows are
        # deleted it would count only what was kept, and read as everything found.
        # Not shown, and `filtered_storage` says why (rule 6).
        found = {}
    # SAVED BUT NOT YET LABELLED IS NOT "FILTERED OUT" (#663 review, Parvathi). The store
    # inserts every new row as verdict 'dropped', drop_stage 'pending', and labelling
    # overwrites both. A run whose labelling failed leaves its harvest in that state:
    # nothing judged those posts, so they are counted apart, never as a reason our rules
    # dropped something (rules 4 and 6). NOT READABLE IS NOT "FILTERED OUT" EITHER
    # (2026-11-25, iai-5): a picture or video with too few words to judge (drop_stage
    # 'unread') was not read, so it is counted apart too.
    # collected = kept + dropped + pending + unread.
    dropped = [
        {"stage": s, "reason": r, "items": int(n)}
        for s, r, n in conn.execute(
            "SELECT drop_stage, drop_reason, count(*) FROM iai_item WHERE verdict = 'dropped' "
            f"AND drop_stage NOT IN ('pending', 'unread') AND {KEYWORD_ARM} "
            "GROUP BY 1, 2 ORDER BY 3 DESC"
        ).fetchall()
    ]
    pending, unread = conn.execute(
        "SELECT count(*) FILTER (WHERE drop_stage = 'pending'), "
        "count(*) FILTER (WHERE drop_stage = 'unread') FROM iai_item "
        f"WHERE verdict = 'dropped' AND {KEYWORD_ARM}"
    ).fetchone()
    # KEPT ITEMS PER GROUP, "<domain>/<group>" (#644 review, point 3).
    by_group: dict[str, dict[str, int]] = {}
    for g, n in conn.execute(
        "SELECT g, count(*) FROM iai_item, unnest(groups) AS g WHERE verdict = 'kept' "
        f"AND {KEYWORD_ARM} "
        "AND NOT ('domain_from_terms:' || split_part(g, '/', 1) = ANY(flags)) GROUP BY 1"
    ).fetchall():
        d, _, gk = g.partition("/")
        by_group.setdefault(d, {})[gk] = int(n)
    last = conn.execute(
        "SELECT id, mode, status, started_at, finished_at, requests FROM iai_run "
        "ORDER BY started_at DESC LIMIT 1"
    ).fetchone()

    def block(
        key: str,
        name: str,
        definition: str | None,
        kind: str | None = None,
        active: bool | None = None,
        groups: dict | None = None,
    ) -> dict:
        s = stats.get(key, {"kept": 0, "authors": 0, "reach": 0, "undated": 0, "below_bar": 0})
        return {
            "key": key,
            "name": name,
            "definition": definition,
            "kind": kind,
            "active": active,
            # Each group's kept items, in the contract's order (0 when none).
            "groups": [
                {
                    "key": gk,
                    "name": (g or {}).get("name", gk),
                    "kept": by_group.get(key, {}).get(gk, 0),
                }
                for gk, g in (groups or {}).items()
            ],
            # How many items its queries found (before any rule), and how many
            # were kept under it: the denominator beside the count (rule 7).
            "found": found.get(key),
            **s,
            "by_type": by_type.get(key, {}),
            "by_platform": by_platform.get(key, {}),
            "by_stage": by_stage.get(key, {}),
        }

    domains = [
        block(
            k,
            d.get("name", k),
            d.get("definition"),
            d.get("kind"),
            d.get("active"),
            d.get("groups"),
        )
        for k, d in contract["domains"].items()
    ]
    return {
        "domains": domains,
        # Kept, but no finding domain's terms confirmed it: counted here, never
        # in a domain's total (rule 6).
        "unconfirmed": block(UNCONFIRMED, "Domain unconfirmed", None),
        "collected": int(total),
        "kept": int(kept),
        "dropped": dropped,
        # Whether filtered-out posts are still stored (since 2026-12-05 they are
        # deleted): read by web/src/industry-ai/posts.jsx `FilteredNotStored`.
        "filtered_storage": storage,
        # Saved, waiting to be labelled (a run's labelling failed): read by
        # web/src/routes/IndustryAI.jsx, the totals row and its note.
        "pending": int(pending),
        # A picture or video with too few words to judge (iai-5): read by
        # web/src/routes/IndustryAI.jsx, the totals row.
        "unread": int(unread),
        "types": list(contract["type_order"]),
        "pipeline_version": contract.get("pipeline_version"),
        "last_run": None
        if last is None
        else {
            "id": last[0],
            "mode": last[1],
            "status": last[2],
            "started_at": last[3].isoformat() if last[3] else None,
            "finished_at": last[4].isoformat() if last[4] else None,
            "requests": last[5] or {},
        },
    }


# ── THE INFO PAGE (2026-11-24, Parvathi) ─────────────────────────────────────
# What the agent searches for and how it decides, read from the contract as it
# stands: every domain's keywords, ambiguous terms and their context words,
# exclusions and queries; the AI terms; the run and watch settings; the filter
# and type patterns. Nothing here is read from the database and nothing is a
# count of stored items, so it renders before any run has happened. Values are
# passed through as the contract writes them: a number in this payload is a
# setting, never a measurement (rule 3).

#: The contract's pattern lists, in the order the page shows them.
_PATTERN_LISTS = ("spam_patterns", "ad_patterns", "hiring_patterns", "promo_patterns",
                  "teach_patterns")


def _terms_block(b: dict) -> dict[str, Any]:
    """One domain's or group's own terms, ambiguous terms, exclusions and queries."""
    queries = b.get("queries") or {}
    return {
        "terms": list(b.get("domain_terms") or []),
        "ambiguous": [{"term": t, "context": list(ctx or [])}
                      for t, ctx in (b.get("ambiguous_terms") or {}).items()],
        "exclude_phrases": list(b.get("exclude_phrases") or []),
        # platform -> {"search": [...], "subreddits": [...]}; feeds is a plain list.
        "queries": {
            p: ({"search": list(q)} if isinstance(q, list)
                else {k: list(v or []) for k, v in (q or {}).items()})
            for p, q in queries.items()
        },
    }


def industry_ai_info() -> dict[str, Any]:
    c = _contract()
    run = c.get("run") or {}
    watch = c.get("watch") or {}
    domains = []
    for k, d in c["domains"].items():
        domains.append({
            "key": k,
            "name": d.get("name", k),
            "kind": d.get("kind"),
            "active": d.get("active"),
            "definition": d.get("definition"),
            **_terms_block(d),
            "groups": [{"key": gk, "name": (g or {}).get("name", gk),
                        "definition": (g or {}).get("definition"), **_terms_block(g or {})}
                       for gk, g in (d.get("groups") or {}).items()],
        })
    return {
        # `rules_version`, not `pipeline_version` (#668 review): the field-name audit
        # matches names across payloads, and /coverage's own field has no reader.
        "rules_version": c.get("pipeline_version"),
        "run": {
            "enabled": run.get("enabled"),
            "cadence": run.get("cadence"),
            "window_days": run.get("window_days"),
            "max_requests": run.get("max_requests") or {},
            "pages_per_query": run.get("pages_per_query") or {},
            "min_text_chars": run.get("min_text_chars"),
            "context_window_words": run.get("context_window_words"),
            # 2026-11-25: the smaller settings that explain some drops and flags.
            "low_engagement_max": run.get("low_engagement_max"),
            "x_clubbed_min_keywords": run.get("x_clubbed_min_keywords"),
            # iai-7 (2026-11-26 kept-post review): what matching ignores, and the
            # settings of the three flags that are not patterns.
            "match_strip": list(run.get("match_strip") or []),
            "ai_near_industry_words": run.get("ai_near_industry_words"),
            "reply_min_own_words": run.get("reply_min_own_words"),
            "heavy_poster_min_posts": run.get("heavy_poster_min_posts"),
            "busy_account_day_max": run.get("busy_account_day_max"),
            "link_only": run.get("link_only"),
            "long_post_words": run.get("long_post_words"),
            "weak_ai_terms": list(run.get("weak_ai_terms") or []),
            # iai-14: the generic AI words behind `generic_ai_only` (the Info view).
            "generic_ai_terms": list(run.get("generic_ai_terms") or []),
        },
        # The flags set by a pattern (iai-7), each with the platforms it applies on
        # (None: all), for the Info view's patterns list; `unless` (iai-8): the
        # patterns that keep it off a post, empty when it has none.
        "flag_patterns": {
            k: {"platforms": None if (b or {}).get("platforms") == "all"
                else list((b or {}).get("platforms") or []),
                "patterns": list((b or {}).get("patterns") or []),
                "unless": list((b or {}).get("unless") or [])}
            for k, b in (c.get("flag_patterns") or {}).items()
        },
        # TEXT RETENTION (contract `retention:`), shown on the Info view
        # (2026-11-25): when a post's words are emptied, and for which posts.
        "retention": {
            "clear_text_after_days": (c.get("retention") or {}).get("clear_text_after_days"),
            "dropped": (c.get("retention") or {}).get("dropped"),
            # Whether a "not readable" post (#676) is cleared with the dropped ones.
            "unread": (c.get("retention") or {}).get("unread"),
            "kept_domains": list((c.get("retention") or {}).get("kept_domains") or []),
            # Whether filtered-out rows are deleted, and which dropped stages stay
            # (anooj, 2026-12-05). Read by web/src/components/IndustryAIInfo.jsx.
            "delete_dropped": c["retention"]["delete_dropped"],
            "keep_dropped_stages": list(c["retention"]["keep_dropped_stages"]),
        },
        # A domain's page shows each post's text up to this many characters (#665),
        # so the Info view can say so without writing the number (#668 review, 3).
        "excerpt_chars": EXCERPT_CHARS,
        # What each rules version changed (contract `versions:`, #668 review Q2).
        "versions": {str(k): str(v) for k, v in (c.get("versions") or {}).items()},
        "query_suffix": c.get("query_suffix") or {},
        "ai_terms": list(c.get("ai_terms") or []),
        "global_exclude_phrases": list(c.get("global_exclude_phrases") or []),
        "patterns": {k: list(c.get(k) or []) for k in _PATTERN_LISTS},
        "type_patterns": {t: list(v or []) for t, v in (c.get("type_patterns") or {}).items()},
        "stage_patterns": {s: list(v or []) for s, v in (c.get("stage_patterns") or {}).items()},
        "types": list(c["type_order"]),
        "watch": {
            "enabled": watch.get("enabled"),
            "lookback_days": watch.get("lookback_days"),
            "max_age_days": watch.get("max_age_days"),
            "max_requests": watch.get("max_requests") or {},
            "sources": {
                **{p: watch[p] for p in ("reddit", "x", "bluesky", "hackernews") if p in watch},
                # INSTAGRAM (#667): `[handle, "id"]` pairs; the handle only, as the
                # Bluesky DID is left out of `people` - the id is for the code.
                **({"instagram": [e[0] if isinstance(e, (list, tuple)) else e
                                  for e in watch["instagram"]]}
                   if watch.get("instagram") else {}),
            },
            # ONE PERSON, SEVERAL HANDLES (`watch.people`, #653): who is counted as
            # one author across platforms. Handles only; the Bluesky DID is an id the
            # code matches on, not something a reader needs.
            "people": [
                {"key": k, "handles": {p: h for p, h in (hs or {}).items() if p != "bluesky_did"}}
                for k, hs in (watch.get("people") or {}).items()
            ],
            "cross_post_hours": watch.get("cross_post_hours"),
            "x_pages": watch.get("x_pages"),
            "x_club_max": watch.get("x_club_max"),
            "x_suffix": watch.get("x_suffix"),
        },
        "domains": domains,
        "kind_read": _kind_read_info(),
    }


#: What the Info view writes in place of a post when it shows the prompt.
KIND_READ_EXAMPLE_STATE = "<the post's title and body, then the text that came with its media>"


def _kind_read_info() -> dict[str, Any]:
    """STAGE 7 (iai-17, shadow) for the Info view: its settings, and THE PROMPT -
    the request body exactly as `kind_read.request_body` builds it, with a
    placeholder where the post goes. Contract only; no key, no post."""
    from judge.industry_ai import kind_read

    # A BAD `kind_read` BLOCK takes down only this card, never the whole Info view
    # (review 2026-12-11): the reason is shown in its place.
    try:
        block = kind_read.load()
    except kind_read.KindReadConfigError as e:
        return {"error": str(e)}
    return {
        "enabled": block["enabled"],
        "affects_labels": block["affects_labels"],
        "model": block["model"],
        "endpoint": block["endpoint"],
        "daily_budget_usd": block["daily_budget_usd"],
        "max_per_run": block["max_per_run"],
        "max_chars": block["max_chars"],
        # WHEN A RUN STOPS ASKING, AND HOW LONG AN UNANSWERED POST IS ASKED AGAIN
        # (2026-12-10). Read by IndustryAIInfo.jsx's Settings.
        "stop_after_failures": block["stop_after_failures"],
        "max_minutes": block["max_minutes"],
        "retry_days": block["retry_days"],
        # THE HIDE RULE (2026-12-09), written down and only LISTING: AI Watch's "Jev
        # says" filter shows what it would hide; no page leaves a post out on it.
        "hide": {"kinds": list(block["hide"]["kinds"]),
                 "min_confidence": block["hide"]["min_confidence"]},
        # The kinds are in the request itself (`questions.kind.criteria`), as sent.
        "request": kind_read.request_body(block, KIND_READ_EXAMPLE_STATE),
    }


#: Runs listed in the Info view's stage 7 run log, newest first.
KIND_RUNS = 15
#: Code's type -> the kind that means the same, for "same as code's type".
_CODE_TYPE_KIND = {"discussion": "opinion"}


def kind_read_runs(conn) -> dict[str, Any]:
    """STAGE 7's run log and totals, for the Info view (iai-17, 2026-12-09): each
    observer run's summary (`iai_run.counts.kind_read`, written by
    scripts/run_industry_ai.py), what `iai_kind_read` holds by state and by kind,
    how often the model's kind is code's type, and its spend from `spend_ledger`.
    Counts only - no post. `reason` says why there is nothing (rule 4)."""
    runs = [
        {"run_id": r[0], "started_at": r[1].isoformat() if r[1] else None, "run_status": r[2],
         **(r[3] or {}),
         # Only an exception's TYPE is shown: a run stored before 2026-12-11 kept its
         # text, which can carry a database host or a failing row (`_run_detail`).
         **({"error": str((r[3] or {}).get("error")).split(":", 1)[0][:80]}
            if (r[3] or {}).get("error") else {})}
        for r in conn.execute(
            "SELECT id, started_at, status, counts -> 'kind_read' FROM iai_run "
            "WHERE counts ? 'kind_read' ORDER BY started_at DESC LIMIT %s", (KIND_RUNS,)
        ).fetchall()
    ]
    if conn.execute("SELECT to_regclass('iai_kind_read')").fetchone()[0] is None:
        return {"runs": runs, "by_state": {}, "by_kind": {}, "same_as_code": None,
                "answered": 0, "would_hide": None, "kept_answered": None, "spend": None,
                "reason": "The table for its answers is not set up here yet "
                          "(migration 20261209T1300_iai_kind_read.sql)."}
    by_state = dict(conn.execute(
        "SELECT state, count(*) FROM iai_kind_read GROUP BY state ORDER BY 2 DESC").fetchall())
    pairs = conn.execute(
        "SELECT kind, code_type, count(*) FROM iai_kind_read WHERE state = 'answered' "
        "GROUP BY kind, code_type").fetchall()
    by_kind: dict[str, int] = {}
    same = 0
    for kind, code_type, n in pairs:
        by_kind[kind] = by_kind.get(kind, 0) + n
        if code_type and _CODE_TYPE_KIND.get(code_type, code_type) == kind:
            same += n
    answered = sum(by_kind.values())
    from judge.industry_ai import kind_read

    # A BAD `kind_read` BLOCK breaks only this log's hide count, never the page (#747
    # review, point 5): its reason is said instead.
    try:
        block = kind_read.load()
    except kind_read.KindReadConfigError as e:
        block, block_error = None, str(e)
    else:
        block_error = None
    would_hide = kept_answered = None
    if block is not None:
        hide_sql, hide_params = kind_read.would_hide_sql(block, "iai_item.id")
        # THE DENOMINATOR BESIDE IT (#747 review, point 7, rule 7): the kept AI Watch
        # posts that have an answer - `answered` also counts posts no longer kept.
        would_hide, kept_answered = conn.execute(
            f"SELECT count(*) FILTER (WHERE {hide_sql}), count(*) FROM iai_item "
            f"WHERE verdict = 'kept' AND {WATCH_ARM} AND EXISTS (SELECT 1 FROM "
            "iai_kind_read a WHERE a.item_id = iai_item.id AND a.state = 'answered')",
            hide_params
        ).fetchone()
    calls, usd, tokens, unpriced = conn.execute(
        "SELECT count(*), coalesce(sum(usd), 0), sum(input_tokens), "
        "count(*) FILTER (WHERE unpriced) FROM spend_ledger WHERE stage = 'iai_kind'"
    ).fetchone()
    return {
        "runs": runs,
        "by_state": by_state,
        "by_kind": dict(sorted(by_kind.items(), key=lambda kv: -kv[1])),
        "answered": answered,
        # Of the answered posts, how many got the kind code's own type names - the
        # same denominator as `answered` (rule 7). None when nothing is answered.
        "same_as_code": same if answered else None,
        # Kept posts the hide rule names (`kind_read.hide`), out of `kept_answered`
        # (kept AI Watch posts with an answer): what it WOULD hide if it were in force.
        # It hides nothing today.
        "would_hide": None if would_hide is None else int(would_hide),
        "kept_answered": None if kept_answered is None else int(kept_answered),
        # Every recorded call, from every machine (spend_ledger), not only the runs
        # listed: the pool cross-check and test calls are in it too.
        "spend": {"calls": calls, "usd": float(usd), "input_tokens": tokens,
                  "unpriced_calls": unpriced},
        "reason": (f"The contract's kind_read block could not be read: {block_error}"
                   if block_error else None if runs or by_state else "No run has asked yet."),
    }


# ── Admin -> Board & content -> AI in industries (2026-11-25, Parvathi) ────────
# The state of the Industry AI data, for the team: which rules the stored labels
# were made with against the contract's, the last runs and their requests
# against the caps, posts saved but not labelled, and text retention. Counts and
# settings only - no post text, link or author. The on/off switch for scheduled
# runs (INDUSTRY_AI_ENABLED) is not read here: Admin -> Scheduler reads it.

#: Runs listed, newest first.
ADMIN_RUNS = 5


def _run_detail(status: str, detail: str | None) -> str | None:
    """An ok run's detail is the script's own summary ("N new item(s); ...").
    An error's detail can carry anything the failure printed - a host name, a
    path - so only what the script itself wrote (what was saved) and the
    exception's type name are sent; the rest stays in the run log."""
    if not detail:
        return None
    if status == "ok":
        return detail
    m = _RUN_ERROR.match(detail)
    if m:
        return f"{m.group(1)} {m.group(2)}" if m.group(1) else m.group(2)
    return "error (the run log has the details)"


#: scripts/run_industry_ai.py's error detail: an optional "what was saved." then
#: "<ExceptionType>: <message>".
_RUN_ERROR = re.compile(
    r"^((?:\d+ new item\(s\) SAVED before the error;[^.]*?(?:\([^)]*\))?\.|nothing saved\.)?)\s*"
    r"([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning)):"
)


def _requests_by_agent(total: dict, queries: list) -> dict[str, dict[str, int]]:
    """A run's requests per platform, split: the observer's are its queries with
    domain "watch" (collect/industry_ai/harvest.py); the keyword agent's are the
    rest of the run's total, so the two always add up to what the run spent."""
    watch: dict[str, int] = {}
    for q in queries:
        if isinstance(q, dict) and q.get("domain") == "watch":
            p = q.get("platform")
            watch[p] = watch.get(p, 0) + int(q.get("requests") or 0)
    # Not clamped at 0 (#668 review): watch queries summing past the run's total
    # would be an inconsistency, and a negative figure shows it where 0 would hide it.
    keyword = {p: int(n or 0) - watch.get(p, 0) for p, n in total.items()}
    return {"requests_keyword": {p: n for p, n in keyword.items() if n},
            "requests_watch": {p: n for p, n in watch.items() if n}}


def _admin_run(r) -> dict[str, Any]:
    return {
        "started_at": r[0].isoformat(), "finished_at": r[1].isoformat() if r[1] else None,
        "mode": r[2], "status": r[3], "rules_version": r[4],
        # REQUESTS BY AGENT (#668 review, point 6, rule 7): `iai_run.requests` is the
        # run's total per platform, keyword and watch together, while each agent has
        # its own cap. Each figure is shown against its own cap.
        **_requests_by_agent(r[5] or {}, r[7] or []),
        "detail": _run_detail(r[3], r[6]),
    }


def industry_ai_admin(conn) -> dict[str, Any]:
    c = _contract()
    run = c.get("run") or {}
    watch = c.get("watch") or {}
    ret = c.get("retention") or {}
    out: dict[str, Any] = {
        # `rules_version`, not `pipeline_version` (#668 review): the field-name audit
        # matches names across payloads, and this one is read here only.
        "rules_version": c.get("pipeline_version"),
        "harvest_enabled": run.get("enabled"),
        "watch_enabled": watch.get("enabled"),
        "caps": run.get("max_requests") or {},
        "watch_caps": watch.get("max_requests") or {},
        "retention": {
            "clear_text_after_days": ret.get("clear_text_after_days"),
            "dropped": ret.get("dropped"),
            "unread": ret.get("unread"),
            "kept_domains": list(ret.get("kept_domains") or []),
        },
    }
    try:
        total, kept, pending, cleared = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE verdict = 'kept'), "
            "count(*) FILTER (WHERE drop_stage = 'pending'), "
            "count(*) FILTER (WHERE text_cleared_at IS NOT NULL) FROM iai_item"
        ).fetchone()
        # EACH AGENT'S OWN POSTS (2026-11-25): Admin shows AI in industries and AI Watch
        # as two sections, each with the population its page counts (KEYWORD_ARM /
        # WATCH_ARM); `items` above stays the table's total, both together.
        # `unread` (#676 review, point 3): posts whose content is a picture or video
        # with too few words to judge, counted apart as the two pages count them.
        arms = {
            arm: {"stored": int(s), "kept": int(k), "pending": int(p), "unread": int(u)}
            for arm, (s, k, p, u) in (
                (arm, conn.execute(
                    "SELECT count(*), count(*) FILTER (WHERE verdict = 'kept'), "
                    "count(*) FILTER (WHERE drop_stage = 'pending'), "
                    f"count(*) FILTER (WHERE drop_stage = 'unread') FROM iai_item WHERE {where}"
                ).fetchone())
                for arm, where in (("keyword", KEYWORD_ARM), ("watch", WATCH_ARM))
            )
        }
        versions = {
            v: int(n) for v, n in conn.execute(
                "SELECT pipeline_version, count(*) FROM iai_item "
                "WHERE drop_stage IS DISTINCT FROM 'pending' GROUP BY 1 ORDER BY 1"
            ).fetchall()
        }
        due = None
        if ret.get("clear_text_after_days") is not None:
            # The same rows collect/industry_ai/store.py clear_text would empty now:
            # its RETENTION_DUE, copied because judge/ never imports collect/
            # (tests/test_lane_boundary.py). tests/test_industry_ai_media.py holds the
            # two to the same rows.
            (due,) = conn.execute(
                "SELECT count(*) FROM iai_item WHERE text_cleared_at IS NULL "
                "AND first_seen_at < now() - make_interval(days => %(d)s) "
                "AND ((%(dropped)s AND verdict = 'dropped' "
                "      AND (drop_stage IS DISTINCT FROM 'unread' OR %(unread)s)) "
                "     OR (verdict = 'kept' AND domains && %(kept)s::text[]))",
                {"d": int(ret["clear_text_after_days"]), "dropped": bool(ret.get("dropped")),
                 "unread": bool(ret.get("unread")),
                 "kept": list(ret.get("kept_domains") or [])},
            ).fetchone()
        runs = conn.execute(
            "SELECT started_at, finished_at, mode, status, pipeline_version, requests, detail, "
            "queries "
            "FROM iai_run ORDER BY started_at DESC LIMIT %s", (ADMIN_RUNS,)
        ).fetchall()
        # Admin -> AI Watch lists the observer's runs only (#673 review, point 1).
        watch_runs = conn.execute(
            "SELECT started_at, finished_at, mode, status, pipeline_version, requests, detail, "
            f"queries FROM iai_run WHERE {WATCH_RUN} ORDER BY started_at DESC LIMIT %s",
            (ADMIN_RUNS,),
        ).fetchall()
    except Exception as e:  # noqa: BLE001 - an unmigrated database is a state, not a crash
        conn.rollback()
        out["unreadable"] = (f"the Industry AI tables could not be read ({type(e).__name__}) "
                             "- run `python -m collect.cli db migrate`")
        return out
    out.update(
        items={"stored": int(total), "kept": int(kept), "pending": int(pending),
               "text_cleared": int(cleared), "text_due": None if due is None else int(due)},
        arms=arms,
        # Labelled rows by the rules version that labelled them; `pending` rows
        # carry none yet and are counted apart.
        versions=versions,
        runs=[_admin_run(r) for r in runs],
        watch_runs=[_admin_run(r) for r in watch_runs],
    )
    return out
# ── ONE DOMAIN, IN DETAIL (2026-11-24, Parvathi) ──────────────────────────────
#
# The page a domain card opens (/ai-in-industries/<key>): the same counts as the
# card, every breakdown the stored labels allow, and the posts themselves - each
# post's text UP TO ITS FIRST `EXCERPT_CHARS` CHARACTERS, with its link, author id,
# date, engagement and every label the rules gave it. MOST POSTS ARE SHORTER, SO
# ARE SHOWN WHOLE (#665 review: on 2026-11-25, 5,476 of the 7,693 stored posts with
# text were 600 characters or fewer - every Bluesky and dev.to post, most X posts).
# SIGNED-IN ONLY, like the summary (judge/gate.py), and unlike the summary it does
# carry post text: the summary above stays counts-only.
#
# WHAT A ROW IS - post, comment, issue, article - is not a stored column. It is
# read from the platform's own id and link, exactly, where they say it:
#   reddit      t3_ = post, t1_ = comment
#   github      /issues/ = issue, /pull/ = pull request, /discussions/ = discussion
#   hackernews  a title = story; no title = a comment (a watched author's),
#               unless retention cleared the text: then "unknown" (rule 6)
#   devto, feeds  article
#   x, bluesky  post: a reply is NOT told apart from a post (nothing stored says)
#   instagram   post: an account's own feed, read by the observer only

EXCERPT_CHARS = 600
PAGE_MAX = 100
#: Two tabs since 2026-11-25: the watch lists' posts filed here by their words
#: (`from_watch`) moved to /ai-watch with the rest of the observer's posts. Since
#: iai-15 `kept` lists the kept posts at or above the show bar; those below it are
#: counted (`below_bar` in the payload) and not listed - their tab was removed on
#: 2026-12-07 (anooj). `_scope_where` still knows "below_bar", for that count only.
SCOPES = ("kept", "dropped")
SORTS = ("newest", "oldest", "engaged", "first_seen")
#: AI Watch's lists add `in_turn` and open on it (2026-11-27, the AI Watch review,
#: item 8): sources take turns, so a busy community cannot fill the first screens.
WATCH_SORTS = ("in_turn", *SORTS)
#: A domain page's Kept tab adds `useful`, "most useful first" (anooj, 2026-12-07;
#: `_USEFUL_ORDER`). Not on Dropped, whose posts the bar never scored, nor on AI Watch,
#: whose posts the blind pool that measured it held only in part.
DOMAIN_SORTS = (*SORTS, "useful")

#: The row kind, from the platform's own id and link (see above).
_KIND = (
    "CASE platform "
    "WHEN 'reddit' THEN CASE WHEN left(external_id, 3) = 't1_' THEN 'comment' "
    "  WHEN left(external_id, 3) = 't3_' THEN 'post' ELSE 'unknown' END "
    "WHEN 'github' THEN CASE WHEN url LIKE '%%/pull/%%' THEN 'pull_request' "
    "  WHEN url LIKE '%%/discussions/%%' THEN 'discussion' "
    "  WHEN url LIKE '%%/issues/%%' THEN 'issue' ELSE 'unknown' END "
    "WHEN 'hackernews' THEN CASE WHEN coalesce(title, '') <> '' THEN 'story' "
    "  WHEN text_cleared_at IS NOT NULL THEN 'unknown' ELSE 'comment' END "
    "WHEN 'devto' THEN 'article' WHEN 'feeds' THEN 'article' "
    "WHEN 'x' THEN 'post' WHEN 'bluesky' THEN 'post' WHEN 'instagram' THEN 'post' "
    "ELSE 'unknown' END"
)
#: Engagement summed into one number to SORT by, and never shown (rule 3, first
#: exception): the page says in words that "most engaged" orders by the
#: platform's own counts added together.
_ENGAGED = (
    "(SELECT coalesce(sum(v::numeric), 0) FROM jsonb_each_text(engagement) AS e(k, v) "
    "WHERE k <> 'upvote_ratio' AND v ~ '^[0-9]+$')"
)


class DomainNotFound(LookupError):
    pass


class BadFilter(ValueError):
    pass


def _scope_where(key: str, scope: str) -> tuple[str, dict]:
    """The rows a domain page lists, by the same rules the summary counts with.
    The keyword agent's posts only: General AI is on /ai-watch."""
    # THE SHOW BAR (iai-15): `kept` lists the kept posts at or above the bar and
    # `below_bar` the rest; together they are the card's "posts kept".
    bar = {"kept": f"NOT {BELOW_BAR}", "below_bar": BELOW_BAR}
    if key == UNCONFIRMED:
        if scope not in bar:
            raise BadFilter(f"'{key}' holds kept items only")
        return (
            "verdict = 'kept' AND cardinality(domains) = 0 AND NOT ('general_ai' = ANY(flags)) "
            f"AND {KEYWORD_ARM} AND {bar[scope]}",
            {},
        )
    # `@>`, NEVER `= ANY(...)`, ON domains AND domain_hints (2026-12-08). The two
    # mean the same here, but only `@>` can use the GIN index on each array, and
    # every count and list on a domain page goes through this WHERE: written as
    # `%(d)s = ANY(domains)`, each of the page's ~15 queries read all of iai_item
    # (235 MB heap), which pg_stat_statements showed as the shared database's
    # heaviest reads (39 calls each of a dozen of them in 58 min, 2026-12-08,
    # ~1.17M blocks per query). EXPLAIN with `@>` on 'finance': a bitmap scan of
    # iai_item_domains_idx (~4,300 rows), not a sequential scan.
    if scope in bar:
        return (
            "verdict = 'kept' AND domains @> ARRAY[%(d)s]::text[] "
            f"AND NOT ('domain_from_terms:' || %(d)s = ANY(flags)) AND {bar[scope]}",
            {"d": key},
        )
    # NOT A POST WAITING FOR ITS LABELS (#665 review, point 2): since #663 a post
    # saved before a labelling failure is stored as verdict 'dropped', drop_stage
    # 'pending'. It was never filtered out, so it is never counted or listed here; nor
    # is a post not readable (drop_stage 'unread', iai-5), which was never read.
    return (
        "verdict = 'dropped' AND drop_stage NOT IN ('pending', 'unread') "
        "AND domain_hints @> ARRAY[%(d)s]::text[]",
        {"d": key},
    )


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


#: The orders a list of posts can take (SORTS).
_ORDER = {
    "newest": "created_at DESC NULLS LAST, id",
    "oldest": "created_at ASC NULLS LAST, id",
    "engaged": f"{_ENGAGED} DESC, created_at DESC NULLS LAST, id",
    "first_seen": "first_seen_at DESC, id",
}
#: MOST USEFUL FIRST (anooj, 2026-12-07; DOMAIN_SORTS, the Kept tab only). The points of
#: the signals a post recorded when labelled (`score_signals`, iai-16), summed from
#: `%(useful_points)s` (`_useful_points`: the contract's score.points and
#: score.order_points) INSIDE the ORDER BY and selected nowhere: rule 3's first
#: exception, the page says in words what it rewards. Newest first among equals. A post
#: with no signals recorded (labelled before iai-16) cannot be placed, so it comes after
#: every post that can, newest first, and the page says how many (rule 6) - never
#: ranked as if it had scored nothing.
_USEFUL_ORDER = (
    "(score_signals IS NULL), "
    "(SELECT coalesce(sum(p.v::int), 0) FROM unnest(score_signals) AS s(name) "
    "JOIN jsonb_each_text(%(useful_points)s::jsonb) AS p(k, v) ON p.k = s.name) DESC, "
    "created_at DESC NULLS LAST, id"
)


def _in_turn(w: str) -> tuple[str, str]:
    """SOURCES IN TURN, in SQL (`judge` cannot import collect/industry_ai/ocr.py
    `in_turn`, whose order this is, with the watch source in place of the account):
    platforms in turn; within a platform, sources in turn, the source with the newest
    post first; each source's newest post first. Round i takes every source's i-th
    newest post, so a community with 60 posts and one with 3 alternate until the
    second runs out. Ties break on the source key and the post id, so a page boundary
    is stable. Returns (the `WITH` prefix, the join for the main SELECT).

    A post's SOURCE: an X post's account, read from its link as the Sources tab reads it
    (X watch queries club accounts); anyone else's first watch list
    (`watch:reddit:r/ClaudeAI`), else its author, else the post itself."""
    source = (
        f"CASE WHEN platform = 'x' THEN coalesce({_X_HANDLE_SQL}, author_id, id) "
        "ELSE coalesce((SELECT min(k) FROM unnest(query_keys) AS k "
        "WHERE left(k, 6) = 'watch:'), author_id, id) END"
    )
    prefix = (
        "WITH turn_src AS ("
        f"  SELECT id AS t_id, platform AS t_platform, ({source}) AS t_src, "
        f"  created_at AS t_at FROM iai_item WHERE {w}), "
        "turn_rank AS ("
        "  SELECT t_id, t_platform, t_src, "
        "  row_number() OVER (PARTITION BY t_platform, t_src "
        "    ORDER BY t_at DESC NULLS LAST, t_id) AS t_i, "
        "  max(t_at) OVER (PARTITION BY t_platform, t_src) AS t_newest FROM turn_src), "
        "turn AS ("
        "  SELECT t_id, t_platform, row_number() OVER (PARTITION BY t_platform "
        "    ORDER BY t_i, t_newest DESC NULLS LAST, t_src) AS t_k FROM turn_rank) "
    )
    return prefix, "JOIN turn ON turn.t_id = iai_item.id"


def _useful_points(contract: dict) -> str:
    """The points "most useful first" sums, as JSON for `_USEFUL_ORDER`: the show bar's
    `score.points` less `score.order_leaves_out` (Bluesky's -1 until the platform points
    are re-fitted, #726 review), and the order's `score.order_points`
    (contract/industry_ai.yaml). All three are required there and checked by
    collect/industry_ai/config.py `_score`, which every run and the suite load; it also
    refuses a name in both mappings. A missing block raises here too (rule 12)."""
    score = contract["score"]
    left_out = set(score["order_leaves_out"])
    bar = {k: v for k, v in score["points"].items() if k not in left_out}
    return json.dumps({**bar, **score["order_points"]})


def _items(conn, w: str, params: dict, *, sort: str, offset: int, limit: int,
           key: str | None) -> list[dict[str, Any]]:
    """A page of posts, each as both pages list it. `key` is the domain whose matched
    words and groups are shown; None (the AI Watch page) shows a post's groups under
    every domain it names and no matched words."""
    # ONE STRING LITERAL from SELECT to FROM iai_item (adjacent pieces only, no `+`):
    # scripts/audit_columns.py finds each column's reader by reading it whole (rule 9).
    terms = "matched_terms -> %(d)s -> 'terms'" if key else "NULL::jsonb"
    if sort == "in_turn":
        prefix, join = _in_turn(w)
        order = "turn.t_k, turn.t_platform"
    elif sort == "useful":
        prefix, join, order = "", "", _USEFUL_ORDER
    else:
        prefix, join, order = "", "", _ORDER[sort]
    rows = conn.execute(
        f"{prefix}SELECT id, platform, ({_KIND}), url, title, "
        f"left(coalesce(body, ''), {EXCERPT_CHARS + 1}), created_at, author_id, lang, "
        "engagement, link, canonical_url, share_count, content_type, matched_pattern, "
        f"stage_guess, flags, domains, groups, {terms}, "
        "ai_terms, query_keys, domain_hints, verdict, drop_stage, drop_reason, "
        "first_seen_at, text_cleared_at, canonical_of, media_text_from "
        f"FROM iai_item {join} WHERE {w} ORDER BY {order} OFFSET %(off)s LIMIT %(lim)s",
        {**params, **({"d": key} if key else {}), "off": offset, "lim": limit},
    ).fetchall()

    def iso(t):
        return t.isoformat() if t else None

    items = []
    for r in rows:
        body = r[5] or ""
        items.append(
            {
                "id": r[0],
                "platform": r[1],
                "kind": r[2],
                "url": r[3],
                "title": r[4] or "",
                "excerpt": body[:EXCERPT_CHARS],
                "excerpt_cut": len(body) > EXCERPT_CHARS,
                "created_at": iso(r[6]),
                "author_id": r[7],
                "lang": r[8],
                "engagement": {k: v for k, v in (r[9] or {}).items() if v is not None},
                "link": r[10],
                "canonical_url": r[11],
                "share_count": r[12] or 0,
                "content_type": r[13],
                "matched_pattern": r[14],
                "stage": r[15],
                "flags": list(r[16] or []),
                "domains": list(r[17] or []),
                "groups": [g.partition("/")[2] for g in (r[18] or [])
                           if key is None or g.startswith(f"{key}/")],
                "terms": list(r[19] or []),
                "ai_terms": list(r[20] or []),
                "queries": list(r[21] or []),
                "domain_hints": list(r[22] or []),
                "verdict": r[23],
                "drop_stage": r[24],
                "drop_reason": r[25],
                "first_seen_at": iso(r[26]),
                "text_cleared_at": iso(r[27]),
                "duplicate_of": r[28],
                # WHICH TEXT THAT CAME WITH THE MEDIA was matched (#679 step 1): the
                # post card says so on a post flagged `terms_from_media_text`, whose
                # own words may show no AI term (#680 review, point 2). Read by
                # web/src/industry-ai/posts.jsx `MatchedInMedia`. [] = none recorded.
                "media_text_from": list(r[29] or []),
            }
        )
    return items


def industry_ai_domain_view(
    conn,
    key: str,
    *,
    scope: str = "kept",
    filters: dict | None = None,
    sort: str = "newest",
    offset: int = 0,
    limit: int = 25,
) -> dict[str, Any]:
    """One domain's page: its counts, every breakdown, and a page of its posts."""
    contract = _contract()
    domains = contract["domains"]
    if key not in domains and key != UNCONFIRMED:
        raise DomainNotFound(key)
    if scope not in SCOPES:
        raise BadFilter(f"scope must be one of {', '.join(SCOPES)}")
    if sort not in DOMAIN_SORTS:
        raise BadFilter(f"sort must be one of {', '.join(DOMAIN_SORTS)}")
    if sort == "useful" and scope != "kept":
        raise BadFilter("sort 'useful' orders the Kept tab only")
    if offset < 0 or not 1 <= limit <= PAGE_MAX:
        raise BadFilter(f"offset must be 0 or more, and limit 1 to {PAGE_MAX}")
    d = domains.get(key) or {}
    f = {k: str(v) for k, v in (filters or {}).items() if v not in (None, "")}

    where, params = _scope_where(key, scope)
    params = {**params, "d": key}
    clauses = [where]
    for name, column in (
        ("type", "content_type"),
        ("platform", "platform"),
        ("stage", "stage_guess"),
        ("reason", "drop_reason"),
    ):
        if name in f:
            clauses.append(f"{column} = %({name})s")
            params[name] = f[name]
    if "kind" in f:
        clauses.append(f"({_KIND}) = %(kind)s")
        params["kind"] = f["kind"]
    if "flag" in f:
        clauses.append("%(flag)s = ANY(flags)")
        params["flag"] = f["flag"]
    if "group" in f:
        clauses.append("%(group)s = ANY(groups)")
        params["group"] = f"{key}/{f['group']}"
    if "term" in f:
        clauses.append("matched_terms -> %(d)s -> 'terms' ? %(term)s")
        params["term"] = f["term"]
    if "ai_term" in f:
        clauses.append("%(ai_term)s = ANY(ai_terms)")
        params["ai_term"] = f["ai_term"]
    if "query" in f:
        clauses.append("%(query)s = ANY(query_keys)")
        params["query"] = f["query"]
    if "month" in f:
        clauses.append("to_char(created_at, 'YYYY-MM') = %(month)s")
        params["month"] = f["month"]
    if "q" in f:
        clauses.append("(coalesce(title, '') || ' ' || coalesce(body, '')) ILIKE %(q)s")
        params["q"] = _like(f["q"])
    w = " AND ".join(f"({c})" for c in clauses)

    def facet(expr: str = "", *, unnest: str | None = None, top: int | None = None) -> list:
        if unnest:
            sql = (
                f"SELECT v, count(*) FROM iai_item, unnest({unnest}) AS v WHERE {w} "
                "GROUP BY 1 ORDER BY 2 DESC, 1"
            )
        else:
            sql = f"SELECT {expr}, count(*) FROM iai_item WHERE {w} GROUP BY 1 ORDER BY 2 DESC, 1"
        if top:
            sql += f" LIMIT {int(top)}"
        return [
            {"value": None if v is None else str(v), "items": int(n)}
            for v, n in conn.execute(sql, params).fetchall()
        ]

    head = conn.execute(
        "SELECT count(*), count(DISTINCT platform || ':' || author_id) "
        "FILTER (WHERE author_id IS NOT NULL), "
        "count(*) FILTER (WHERE created_at IS NULL), "
        "count(*) FILTER (WHERE link IS NOT NULL), "
        "count(*) FILTER (WHERE text_cleared_at IS NOT NULL), "
        f"min(created_at), max(created_at) FROM iai_item WHERE {w}",
        params,
    ).fetchone()

    all_flags = facet(unnest="flags")
    flags = [x for x in all_flags if not x["value"].startswith("person:")]
    people = sum(x["items"] for x in all_flags if x["value"].startswith("person:"))
    terms = [
        {"value": t, "items": int(n)}
        for t, n in conn.execute(
            "SELECT t, count(*) FROM iai_item, jsonb_array_elements_text("
            "coalesce(matched_terms -> %(d)s -> 'terms', '[]'::jsonb)) AS t "
            f"WHERE {w} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 30",
            params,
        ).fetchall()
    ]
    groups = [
        {"value": g.partition("/")[2], "items": int(n)}
        for g, n in conn.execute(
            f"SELECT g, count(*) FROM iai_item, unnest(groups) AS g WHERE {w} "
            "AND split_part(g, '/', 1) = %(d)s GROUP BY 1 ORDER BY 2 DESC",
            params,
        ).fetchall()
    ]
    engagement = {
        k: int(n)
        for k, n in conn.execute(
            "SELECT k, sum(v::numeric) FROM iai_item, jsonb_each_text(engagement) AS e(k, v) "
            f"WHERE {w} AND k <> 'upvote_ratio' AND v ~ '^[0-9]+$' GROUP BY 1 ORDER BY 2 DESC",
            params,
        ).fetchall()
    }

    # Every scope's size, unfiltered, so each tab carries its denominator (rule 7).
    sizes: dict[str, int] = {}
    for s in SCOPES:
        try:
            sw, sp = _scope_where(key, s)
        except BadFilter:
            continue
        sizes[s] = int(
            conn.execute(f"SELECT count(*) FROM iai_item WHERE {sw}", {**sp, "d": key}).fetchone()[
                0
            ]
        )
    # KEPT POSTS BELOW THE SHOW BAR: counted, never listed (anooj, 2026-12-07: no tab
    # for them). The rows stay stored and counted on the cards; the Kept tab's note
    # says how many are not listed (rule 4). Read by IndustryAIDomain.jsx.
    bw, bp = _scope_where(key, "below_bar")
    below_bar = int(
        conn.execute(f"SELECT count(*) FROM iai_item WHERE {bw}", {**bp, "d": key}).fetchone()[0]
    )
    found = None
    if key in domains:
        found = int(
            conn.execute(
                "SELECT count(*) FROM iai_item WHERE domain_hints @> ARRAY[%(d)s]::text[]",
                {"d": key},
            ).fetchone()[0]
        )
    storage = _filtered_storage(conn, "keyword", contract)
    if storage["since"]:
        found = None  # stored rows only, once filtered-out rows are deleted (rule 6)

    if sort == "useful":
        params = {**params, "useful_points": _useful_points(contract)}
    items = _items(conn, w, params, sort=sort, offset=offset, limit=limit, key=key)
    # POSTS "MOST USEFUL FIRST" CANNOT PLACE (rule 6): matching posts with no signals
    # recorded, labelled before iai-16. They come last on that order; the Kept tab's
    # note says how many. Read by IndustryAIDomain.jsx, only under that order, so it is
    # counted only there (#726 review: one query less on every other load); None under
    # any other order means not counted, never zero.
    unplaced = None
    if sort == "useful":
        unplaced = int(conn.execute(
            f"SELECT count(*) FROM iai_item WHERE {w} AND score_signals IS NULL", params
        ).fetchone()[0])

    def iso(t):
        return t.isoformat() if t else None

    bucket_names = {UNCONFIRMED: "Domain unconfirmed"}
    return {
        "name": d.get("name") or bucket_names.get(key, key),
        "definition": d.get("definition"),
        "kind": d.get("kind"),
        "active": d.get("active"),
        "group_names": {gk: (g or {}).get("name", gk) for gk, g in (d.get("groups") or {}).items()},
        "domain_terms": list(d.get("domain_terms") or []),
        "found": found,
        # Read by web/src/industry-ai/posts.jsx `FilteredNotStored` (2026-12-05).
        "filtered_storage": storage,
        "scopes": sizes,
        "below_bar": below_bar,
        "unplaced": unplaced,
        "matching": int(head[0]),
        "authors": int(head[1]),
        "undated": int(head[2]),
        "with_link": int(head[3]),
        "text_cleared": int(head[4]),
        "first_posted": iso(head[5]),
        "last_posted": iso(head[6]),
        "mapped_people_items": people,
        "engagement": engagement,
        "facets": {
            "type": facet("content_type"),
            "kind": facet(_KIND),
            "platform": facet("platform"),
            "stage": facet("stage_guess"),
            "reason": facet("drop_reason") if scope == "dropped" else [],
            "month": sorted(
                facet("to_char(created_at, 'YYYY-MM')"), key=lambda x: x["value"] or ""
            ),
            "flag": flags,
            "term": terms,
            "ai_term": facet(unnest="ai_terms", top=30),
            "group": groups,
            "query": facet(unnest="query_keys", top=25),
        },
        "excerpt_chars": EXCERPT_CHARS,
        "items": items,
        # The contract's pipeline_version, named apart from /coverage's unread
        # `pipeline_version` field (contract/api_fields.yaml declares by name).
        "rules_version": contract.get("pipeline_version"),
    }


# ── AI WATCH'S PAGE (2026-11-25, Parvathi; anooj's proposal on #667)
#
# /ai-watch, signed in. Every post a watch list found (WATCH_ARM, iai-20): the newest
# posts of the watched communities, accounts and lists, which mostly name no industry
# (686 of 849 watch-only kept posts on 2026-11-25, two runs, anooj's count on #667).
# /ai-in-industries counts the old keyword search's archive only, so no post is on both.
#
#   ai_watch_view    counts: totals, by type and platform, every watched source's
#                    yield, mapped people, the industries watched posts name, drops
#   ai_watch_posts   a page of KEPT posts in one of WATCH_SCOPES, with its filters
#
# A SOURCE'S YIELD COUNTS EVERY POST THAT SOURCE FOUND, so the figure is the source's
# own and is never added to the page's totals.
# X watch queries club several accounts each, so an X account's yield is read from the
# handle in each post's link (`/<handle>/status/`), the way `rules.handle_of` reads it.

#: The AI Watch page's post lists. KEPT POSTS ONLY (Parvathi, 2026-12-15): the signed-in
#: page does not list dropped or not-readable posts; it counts them (`ai_watch_view`).
WATCH_SCOPES = ("general", "mentions", "kept")
#: Flags that carry a value after a colon (`domain_from_terms:finance`, `person:...`,
#: `cluster_of:<id>`): the Industry and Person filters read the first two, and the
#: third names one post, so none is offered as a flag of its own.
_VALUED_FLAG = "position(':' in fl) > 0"
#: How many values the long facets (industry words, AI terms) offer, most used first.
WATCH_FACET_TOP = 40
#: How many runs the "Found in run" filter offers, newest first.
WATCH_RUNS_OFFERED = 12
#: AI Watch's "Jev says" filter value for the posts `kind_read.hide` names (shadow).
JEV_WOULD_HIDE = "would_hide"
#: `/i/status/` is X's anonymous form and names nobody (`rules.handle_of`; #673
#: review, point 6), so it is NULL - "no account in the link" - never an account "i".
_X_HANDLE_SQL = (
    r"nullif(lower(substring(url from "
    r"'^https://(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/')), 'i')"
)
#: A run that read at least one watch list (the observer's), from its own queries
#: (#673 review, point 1): since #670 the keyword run, a relabel or a keyword-only
#: run by hand is often the newest, and must not date the observer.
WATCH_RUN = ("EXISTS (SELECT 1 FROM jsonb_array_elements(coalesce(queries, '[]'::jsonb)) "
             "AS wq WHERE wq->>'domain' = 'watch')")
_DOMAIN_FLAG = "domain_from_terms:"


def _watch_scope(scope: str) -> str:
    if scope == "general":
        return f"verdict = 'kept' AND 'general_ai' = ANY(flags) AND {WATCH_ARM}"
    if scope == "mentions":
        return f"verdict = 'kept' AND cardinality(domains) > 0 AND {WATCH_ARM}"
    if scope == "kept":
        return f"verdict = 'kept' AND {WATCH_ARM}"
    raise BadFilter(f"scope must be one of {', '.join(WATCH_SCOPES)}")


def _watched_sources(watch: dict) -> list[dict[str, Any]]:
    """Every source the contract lists today, as the query key the harvest records
    (collect/industry_ai/config.py `watch_queries`), in the contract's order. X is
    listed per account; its posts are matched by handle, not by key."""
    out: list[dict[str, Any]] = []
    for s in watch.get("reddit") or []:
        out.append({"platform": "reddit", "source": f"r/{s}", "key": f"watch:reddit:r/{s}"})
    for h in watch.get("x") or []:
        out.append({"platform": "x", "source": f"@{h}", "account": str(h).lower()})
    for h in watch.get("bluesky") or []:
        out.append({"platform": "bluesky", "source": h, "key": f"watch:bluesky:from:{h}"})
    hn = watch.get("hackernews") or {}
    for t in hn.get("lists") or []:
        out.append({"platform": "hackernews", "source": t,
                    "key": f"watch:hackernews:hn:list:{t}"})
    for a in hn.get("authors") or []:
        out.append({"platform": "hackernews", "source": f"by {a}",
                    "key": f"watch:hackernews:hn:author:{a}"})
    for e in watch.get("instagram") or []:
        h = e[0] if isinstance(e, (list, tuple)) else e
        out.append({"platform": "instagram", "source": f"@{h}",
                    "key": f"watch:instagram:ig:{h}"})
    return out


def ai_watch_view(conn) -> dict[str, Any]:
    c = _contract()
    watch = c.get("watch") or {}
    try:
        # collected = kept + filtered + pending + unread (iai-5: a picture or video with
        # too few words to judge is not readable, counted apart from filtered out).
        total, kept, filtered, pending, unread = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE verdict = 'kept'), "
            "count(*) FILTER (WHERE verdict = 'dropped' "
            "AND drop_stage NOT IN ('pending', 'unread')), "
            "count(*) FILTER (WHERE drop_stage = 'pending'), "
            f"count(*) FILTER (WHERE drop_stage = 'unread') FROM iai_item WHERE {WATCH_ARM}"
        ).fetchone()
    except Exception as e:  # noqa: BLE001 - an unmigrated database is a state, not a crash
        conn.rollback()
        return {"reason": f"the Industry AI tables could not be read ({type(e).__name__}) "
                          "- run `python -m collect.cli db migrate`"}

    def counts(sql: str) -> dict[str, int]:
        return {str(k): int(n) for k, n in conn.execute(sql).fetchall() if k is not None}

    kept_w = f"verdict = 'kept' AND {WATCH_ARM}"
    # AUTHORS as the summary counts them: a mapped person (`person:<key>`) is one
    # author on every platform; anyone else is one per (platform, account).
    general, mentions_n, authors = conn.execute(
        "SELECT count(*) FILTER (WHERE 'general_ai' = ANY(flags)), "
        "count(*) FILTER (WHERE cardinality(domains) > 0), "
        "count(DISTINCT coalesce(person, platform || ':' || author_id)) "
        "  FILTER (WHERE person IS NOT NULL OR author_id IS NOT NULL) FROM ("
        "  SELECT flags, domains, platform, author_id, "
        "  (SELECT min(f) FROM unnest(flags) AS f WHERE left(f, 7) = 'person:') AS person "
        f"  FROM iai_item WHERE {kept_w}) x"
    ).fetchone()
    by_type = counts(f"SELECT content_type, count(*) FROM iai_item WHERE {kept_w} GROUP BY 1")
    by_platform = counts(f"SELECT platform, count(*) FROM iai_item WHERE {kept_w} GROUP BY 1")
    general_by_type = counts(
        "SELECT content_type, count(*) FROM iai_item "
        "WHERE verdict = 'kept' AND 'general_ai' = ANY(flags) GROUP BY 1")
    mentioned = counts(
        f"SELECT substr(f, {len(_DOMAIN_FLAG) + 1}), count(*) FROM iai_item, unnest(flags) AS f "
        f"WHERE {kept_w} AND left(f, {len(_DOMAIN_FLAG)}) = '{_DOMAIN_FLAG}' GROUP BY 1")
    dropped = [
        {"reason": r, "items": int(n)}
        for r, n in conn.execute(
            "SELECT drop_reason, count(*) FROM iai_item WHERE verdict = 'dropped' "
            f"AND drop_stage NOT IN ('pending', 'unread') AND {WATCH_ARM} "
            "GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall()
    ]
    # WHICH PATTERN DROPPED THEM (iai-20, #760 review point 2): a drop on a contract
    # pattern list records its pattern (`matched_pattern`, rules.drop_pattern). AI Watch
    # lists no dropped post, so the patterns are COUNTED here, by reason and pattern,
    # and a wrong pattern shows as its count. A drop labelled before iai-20 has none
    # and is not counted here; its reason is in `dropped` above.
    dropped_by_pattern = [
        {"reason": r, "pattern": pat, "items": int(n)}
        for r, pat, n in conn.execute(
            "SELECT drop_reason, matched_pattern, count(*) FROM iai_item "
            "WHERE verdict = 'dropped' AND drop_stage = 'filter' "
            f"AND matched_pattern IS NOT NULL AND {WATCH_ARM} "
            "GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2"
        ).fetchall()
    ]
    # NOT READABLE PICTURES, by what reading their picture's text did (#679 step 3,
    # shadow mode): `not_tried` is a NULL ocr_status said as itself, never folded into
    # "no text" (rule 4); `would_pass` is how many carry picture_text_would_pass.
    unread_pictures = counts(
        "SELECT coalesce(ocr_status, 'not_tried'), count(*) FROM iai_item "
        "WHERE verdict = 'dropped' AND drop_stage = 'unread' "
        f"AND media_kind IN ('image', 'gallery') AND {WATCH_ARM} GROUP BY 1")
    (picture_would_pass,) = conn.execute(
        "SELECT count(*) FROM iai_item WHERE verdict = 'dropped' AND drop_stage = 'unread' "
        f"AND 'picture_text_would_pass' = ANY(flags) AND {WATCH_ARM}").fetchone()
    # NOT READABLE, by what the media was (`media_kind`): which kind of content the
    # observer is missing most.
    unread_by_media = counts(
        "SELECT media_kind, count(*) FROM iai_item WHERE verdict = 'dropped' "
        f"AND drop_stage = 'unread' AND {WATCH_ARM} GROUP BY 1")

    # EVERY SOURCE'S YIELD: what it found (kept or not), what was kept and filtered
    # out, and its newest post. `waiting` (saved, not yet labelled, #663) so found =
    # kept + filtered + waiting (#673 review, point 5). Since iai-20 every post a watch
    # list found is an AI Watch post, so no source's kept post is listed elsewhere and
    # the old "also by keyword" counts are gone.
    review = review_flags_sql(c)
    tally = (
        "count(*), count(*) FILTER (WHERE verdict = 'kept'), "
        "count(*) FILTER (WHERE verdict = 'dropped' AND drop_stage NOT IN ('pending', 'unread')), "
        "max(created_at), "
        "count(*) FILTER (WHERE drop_stage = 'pending'), "
        # Not readable (iai-5), so found = kept + filtered + waiting + unread.
        "count(*) FILTER (WHERE drop_stage = 'unread'), "
        # KEPT POSTS CARRYING A REVIEW FLAG (2026-11-27, AI Watch review, item 8): which
        # busy sources are also noisy. Each flag's count is in `flag_by_key` /
        # `flag_by_account` below.
        f"count(*) FILTER (WHERE verdict = 'kept' AND flags && {review})"
    )
    # WITH THE DELETED ONES (#720 review, point 5, 2026-12-07): once filtered-out rows
    # are deleted (`retention.delete_dropped`), a source's found and filtered would
    # count only what is still stored, and these yields decide which sources are
    # pruned. So a deleted post counts here from its `iai_dropped` row (no text, no
    # flags), unless a search found it again and it is stored again.
    rows = (
        "(SELECT platform, url, query_keys, created_at, verdict, drop_stage, flags "
        "FROM iai_item UNION ALL "
        "SELECT d.platform, d.url, d.query_keys, d.created_at, 'dropped', d.drop_stage, "
        "'{}'::text[] FROM iai_dropped d "
        "WHERE NOT EXISTS (SELECT 1 FROM iai_item i WHERE i.id = d.id)) AS found_rows"
    )
    by_key = {
        r[0]: r[1:]
        for r in conn.execute(
            f"SELECT qk_w, {tally} FROM {rows}, unnest(query_keys) AS qk_w "
            "WHERE left(qk_w, 6) = 'watch:' AND left(qk_w, 8) <> 'watch:x:' GROUP BY 1"
        ).fetchall()
    }
    by_account = {
        r[0]: r[1:]
        for r in conn.execute(
            f"SELECT {_X_HANDLE_SQL}, {tally} FROM {rows} WHERE platform = 'x' "
            "AND EXISTS (SELECT 1 FROM unnest(query_keys) AS k WHERE left(k, 8) = 'watch:x:') "
            "GROUP BY 1"
        ).fetchall()
    }

    # EACH REVIEW FLAG'S COUNT among a source's kept posts, by key and by X account
    # (the Sources tab's "Flagged" cell says which flags make up its number).
    flag_by_key: dict[str, dict[str, int]] = {}
    for k, f, n in conn.execute(
        "SELECT qk_w, f, count(*) FROM iai_item, unnest(query_keys) AS qk_w, unnest(flags) AS f "
        f"WHERE verdict = 'kept' AND f = ANY({review}) "
        "AND left(qk_w, 6) = 'watch:' AND left(qk_w, 8) <> 'watch:x:' GROUP BY 1, 2"
    ).fetchall():
        flag_by_key.setdefault(k, {})[f] = int(n)
    flag_by_account: dict[str, dict[str, int]] = {}
    for h, f, n in conn.execute(
        f"SELECT {_X_HANDLE_SQL}, f, count(*) FROM iai_item, unnest(flags) AS f "
        f"WHERE platform = 'x' AND verdict = 'kept' AND f = ANY({review}) "
        "AND EXISTS (SELECT 1 FROM unnest(query_keys) AS k WHERE left(k, 8) = 'watch:x:') "
        "GROUP BY 1, 2"
    ).fetchall():
        flag_by_account.setdefault(h, {})[f] = int(n)

    def yield_of(row, flags: dict[str, int] | None) -> dict[str, Any]:
        if row is None:
            return {"found": 0, "kept": 0, "filtered": 0, "waiting": 0, "unread": 0,
                    "newest": None, "flagged": 0, "flags": {}}
        f, k, d, newest, p, u, fl = row
        return {"found": int(f), "kept": int(k), "filtered": int(d), "waiting": int(p),
                "unread": int(u), "newest": newest.isoformat() if newest else None,
                "flagged": int(fl), "flags": dict(sorted((flags or {}).items()))}

    sources = []
    for s in _watched_sources(watch):
        if "account" in s:
            row, fl = by_account.pop(s["account"], None), flag_by_account.get(s["account"])
        else:
            row, fl = by_key.pop(s["key"], None), flag_by_key.get(s["key"])
        sources.append({**s, "listed": True, **yield_of(row, fl)})
    # Posts from a source the contract no longer lists: still counted, and named (rule 4).
    for k, row in sorted(by_key.items()):
        _, platform, q = k.split(":", 2)
        # Named as a listed source is (`_watched_sources`): "from:a" -> "a", "ig:a" -> "@a".
        source = (q.removeprefix("from:").removeprefix("hn:list:")
                  .replace("hn:author:", "by ", 1).replace("ig:", "@", 1))
        sources.append({"platform": platform, "source": source, "key": k, "listed": False,
                        **yield_of(row, flag_by_key.get(k))})
    for h, row in sorted(by_account.items(), key=lambda x: x[0] or ""):
        sources.append({"platform": "x", "source": f"@{h}" if h else "no account in the link",
                        "account": h, "listed": False, **yield_of(row, flag_by_account.get(h))})

    # ONE PERSON, SEVERAL HANDLES (`watch.people`): their kept posts here, by platform.
    person_rows: dict[str, dict[str, int]] = {}
    for key, platform, n in conn.execute(
        "SELECT substr(f, 8), platform, count(*) FROM iai_item, unnest(flags) AS f "
        f"WHERE {kept_w} AND left(f, 7) = 'person:' GROUP BY 1, 2"
    ).fetchall():
        person_rows.setdefault(key, {})[platform] = int(n)
    people = [
        {"key": k, "handles": {p: h for p, h in (hs or {}).items() if p != "bluesky_did"},
         "kept": sum(person_rows.get(k, {}).values()), "by_platform": person_rows.get(k, {})}
        for k, hs in (watch.get("people") or {}).items()
    ]

    last = conn.execute(
        "SELECT mode, status, started_at, finished_at FROM iai_run "
        f"WHERE {WATCH_RUN} ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    return {
        "enabled": watch.get("enabled"),
        "collected": int(total),
        "kept": int(kept),
        "filtered": int(filtered),
        "pending": int(pending),
        # Not readable (iai-5): a picture or video with too few words to judge, and the
        # media kinds those were. Read by web/src/routes/AIWatch.jsx.
        "unread": int(unread),
        "unread_by_media": unread_by_media,
        # The not-readable pictures by what reading their text did, and how many it
        # would have let through (shadow mode, #679 step 3). Read by AIWatch.jsx.
        "unread_pictures_by_read": unread_pictures,
        "unread_pictures_would_pass": int(picture_would_pass),
        "general": int(general),
        "mentions": int(mentions_n),
        "authors": int(authors),
        "by_type": by_type,
        "general_by_type": general_by_type,
        "by_platform": by_platform,
        "dropped": dropped,
        # Read by web/src/routes/AIWatch.jsx, "What was not kept" (#760 review).
        "dropped_by_pattern": dropped_by_pattern,
        # Read by web/src/industry-ai/posts.jsx `FilteredNotStored` (2026-12-05).
        "filtered_storage": _filtered_storage(conn, "watch", c),
        # The industries watched posts name, each a count of kept posts; a post naming
        # two is counted under both, so these do not add up to `mentions`.
        "mentioned": [
            {"key": k, "name": (c["domains"].get(k) or {}).get("name", k), "items": n}
            for k, n in sorted(mentioned.items(), key=lambda x: -x[1])
        ],
        "sources": sources,
        "people": people,
        "last_run": None if last is None else {
            "mode": last[0], "status": last[1],
            "started_at": last[2].isoformat() if last[2] else None,
            "finished_at": last[3].isoformat() if last[3] else None,
        },
    }


def ai_watch_posts(
    conn,
    *,
    scope: str = "general",
    filters: dict | None = None,
    sort: str = "in_turn",
    offset: int = 0,
    limit: int = 25,
) -> dict[str, Any]:
    """A page of the observer's posts in one scope, with each filter's values. Opens
    on `in_turn` (sources take turns); the other sorts are the domain pages'."""
    if scope not in WATCH_SCOPES:
        raise BadFilter(f"scope must be one of {', '.join(WATCH_SCOPES)}")
    if sort not in WATCH_SORTS:
        raise BadFilter(f"sort must be one of {', '.join(WATCH_SORTS)}")
    if offset < 0 or not 1 <= limit <= PAGE_MAX:
        raise BadFilter(f"offset must be 0 or more, and limit 1 to {PAGE_MAX}")
    f = {k: str(v) for k, v in (filters or {}).items() if v not in (None, "")}
    clauses, params = [_watch_scope(scope)], {}
    for name, column in (("type", "content_type"), ("platform", "platform"),
                         ("stage", "stage_guess"), ("run", "first_run_id")):
        if name in f:
            clauses.append(f"{column} = %({name})s")
            params[name] = f[name]
    if "kind" in f:
        clauses.append(f"({_KIND}) = %(kind)s")
        params["kind"] = f["kind"]
    # THE FILTERS THE INDUSTRY PAGES HAD AND AI WATCH LACKED (Parvathi, 2026-12-15): a
    # flag, a sub-group, an industry word and an AI term, so a flag or a filing can be
    # checked by hand; and "found in run", so one run's new posts can be read apart.
    if "flag" in f:
        clauses.append("%(flag)s = ANY(flags)")
        params["flag"] = f["flag"]
    if "group" in f:
        clauses.append("%(group)s = ANY(groups)")
        params["group"] = f["group"]
    if "term" in f:
        clauses.append("EXISTS (SELECT 1 FROM jsonb_each(coalesce(matched_terms, '{}'::jsonb)) "
                       "AS mt(d, v) WHERE mt.d <> '_ai_terms' AND mt.v -> 'terms' ? %(term)s)")
        params["term"] = f["term"]
    if "ai_term" in f:
        clauses.append("%(ai_term)s = ANY(ai_terms)")
        params["ai_term"] = f["ai_term"]
    if "domain" in f:
        clauses.append("%(domain)s = ANY(flags)")
        params["domain"] = _DOMAIN_FLAG + f["domain"]
    if "source" in f:
        clauses.append("%(source)s = ANY(query_keys)")
        params["source"] = f["source"]
    if "account" in f:
        clauses.append(f"platform = 'x' AND {_X_HANDLE_SQL} = lower(%(account)s)")
        params["account"] = f["account"]
    if "person" in f:
        clauses.append("%(person)s = ANY(flags)")
        params["person"] = "person:" + f["person"]
    if "q" in f:
        clauses.append("(coalesce(title, '') || ' ' || coalesce(body, '')) ILIKE %(q)s")
        params["q"] = _like(f["q"])
    # "JEV SAYS" (2026-12-09, stage 7's shadow week): Jev's answered kind, or
    # `would_hide` - the posts `kind_read.hide` names. It only LISTS them, for the hand
    # check; no list leaves a post out on Jev's answer.
    has_reads = conn.execute("SELECT to_regclass('iai_kind_read')").fetchone()[0] is not None
    if "jev" in f:
        if not has_reads:
            raise BadFilter("Jev's answers are not stored on this database yet")
        from judge.industry_ai import kind_read

        # A bad `kind_read` block refuses this filter with its reason, like a bad
        # value (#747 re-review): never a server error.
        try:
            block = kind_read.load()
        except kind_read.KindReadConfigError as e:
            raise BadFilter(f"the Jev filter cannot be read: {e}") from None
        if f["jev"] == JEV_WOULD_HIDE:
            sql, extra = kind_read.would_hide_sql(block, "iai_item.id")
            clauses.append(sql)
            params.update(extra)
        elif f["jev"] in block["kinds"]:
            clauses.append("EXISTS (SELECT 1 FROM iai_kind_read k WHERE k.item_id = iai_item.id "
                           "AND k.state = 'answered' AND k.kind = %(jev)s)")
            params["jev"] = f["jev"]
        else:
            raise BadFilter(f"jev must be one of {', '.join([*block['kinds'], JEV_WOULD_HIDE])}")
    w = " AND ".join(f"({c})" for c in clauses)

    def jev_facet() -> list:
        if not has_reads:
            return []
        from judge.industry_ai import kind_read

        # A bad `kind_read` block leaves the facet out; the post list still loads (#747
        # review, point 5).
        try:
            block = kind_read.load()
        except kind_read.KindReadConfigError:
            return []
        rows = [{"value": k, "items": int(c)} for k, c in conn.execute(
            "SELECT k.kind, count(*) FROM iai_item JOIN iai_kind_read k "
            f"ON k.item_id = iai_item.id WHERE {w} AND k.state = 'answered' "
            "GROUP BY 1 ORDER BY 2 DESC, 1", params).fetchall()]
        sql, extra = kind_read.would_hide_sql(block, "iai_item.id")
        (hidden,) = conn.execute(f"SELECT count(*) FROM iai_item WHERE {w} AND {sql}",
                                 {**params, **extra}).fetchone()
        return [{"value": JEV_WOULD_HIDE, "items": int(hidden)}, *rows] if hidden else rows

    def facet(expr: str, frm: str = "", where: str = "", top: int | None = None,
              order: str = "2 DESC, 1") -> list:
        limit = f" LIMIT {int(top)}" if top else ""
        return [{"value": None if v is None else str(v), "items": int(n)}
                for v, n in conn.execute(
                    f"SELECT {expr}, count(*) FROM iai_item{frm} WHERE {w}{where} "
                    f"GROUP BY 1 ORDER BY {order}{limit}", params).fetchall()]

    (matching,) = conn.execute(f"SELECT count(*) FROM iai_item WHERE {w}", params).fetchone()
    # Each scope's unfiltered size is in `ai_watch_view` (the page's tab counts).
    contract = _contract()
    return {
        "matching": int(matching),
        "facets": {
            "type": facet("content_type"),
            "platform": facet("platform"),
            "kind": facet(_KIND),
            "stage": [x for x in facet("stage_guess") if x["value"]],
            "flag": facet("fl", ", unnest(flags) AS fl", f" AND NOT {_VALUED_FLAG}"),
            "group": facet("g", ", unnest(groups) AS g"),
            "term": facet("t", ", jsonb_each(coalesce(matched_terms, '{}'::jsonb)) AS mt(d, v), "
                          "jsonb_array_elements_text(coalesce(mt.v -> 'terms', '[]'::jsonb)) AS t",
                          " AND mt.d <> '_ai_terms'", top=WATCH_FACET_TOP),
            "ai_term": facet("a", ", unnest(ai_terms) AS a", top=WATCH_FACET_TOP),
            # Run ids start with their UTC start time, so the newest sort first.
            "run": facet("first_run_id", top=WATCH_RUNS_OFFERED, order="1 DESC"),
            "jev": jev_facet(),
            "domain": [
                {"value": v, "items": int(n)}
                for v, n in conn.execute(
                    f"SELECT substr(fl, {len(_DOMAIN_FLAG) + 1}), count(*) FROM iai_item, "
                    f"unnest(flags) AS fl WHERE {w} AND left(fl, {len(_DOMAIN_FLAG)}) = "
                    f"'{_DOMAIN_FLAG}' GROUP BY 1 ORDER BY 2 DESC, 1", params,
                ).fetchall()
            ],
        },
        "domain_names": {k: (d or {}).get("name", k) for k, d in contract["domains"].items()},
        # "<domain>/<group>" -> its name, as `groups` stores it (the Group filter and
        # each post's details read it).
        "group_names": {f"{k}/{gk}": (g or {}).get("name", gk)
                        for k, d in contract["domains"].items()
                        for gk, g in ((d or {}).get("groups") or {}).items()},
        "excerpt_chars": EXCERPT_CHARS,
        "items": _items(conn, w, params, sort=sort, offset=offset, limit=limit, key=None),
        "rules_version": contract.get("pipeline_version"),
    }

#!/usr/bin/env python3
"""Document-level synthesis: long-form essays written from full source threads.

Writes three essays and a hub into ``sample_blogs/``.

PIPELINE
--------
1. SELECT (read-only, STAGING_DATABASE_URL from ``.env``). For each post, rank
   the thread contexts behind verified, non-declined ``board_entry`` rows for
   the post's subject — by how many target models a thread covers, then how
   many distinct themes, then how many entries — and keep the first
   ``MAX_DOCS`` whose full text resolves in the local object store. A thread
   whose payload is not on this machine is SKIPPED AND NAMED in the run record,
   never replaced by an empty string.
2. SYNTHESISE. The full texts go to ``GEN_MODEL`` on OpenRouter in one call,
   with a forced ``publish_essay`` tool, so the reply is structured data and
   never free HTML.
3. CHECK, in code (rule 1: the proposer and the checker are different things):
   * every «fragment» and pull quote is an exact substring of the text the
     model was shown (whitespace collapsed, typographic quotes folded — nothing
     else);
   * any other quotation-marked span of three or more words is refused;
   * every number in the prose appears in the source text or the fact sheet;
   * no telemetry, no counting of people or reports, no reference to "the
     sources", no score out of 10 or 100.
   A failing draft goes back to the model with the violations, at most
   ``MAX_REPAIRS`` times. Still failing = the build stops (rule 12).
4. RENDER. HTML, the price table and every structural element are built here
   from the checked fields; the model never writes markup.

Every response — passing or not — is saved under ``_blog_synthesis/`` (the
model is nondeterministic and an unsaved draw is gone). ``--reuse`` re-renders
the latest passing draw without calling anything.

⚠ RULE 2. This script calls a language model outside ``judge/extract/`` and
``judge/ask/``, and the model writes prose about model capability. That is a
local experimental draft, not a pipeline stage, and it cannot reach a public
page without that being agreed in ``contract/`` first. Pages carry ``noindex``.
Never touches git.
"""

from __future__ import annotations

import argparse
import copy
import html
import json
import math
import os
import re
import sys
import unicodedata
import weakref
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import psycopg
import yaml
from psycopg.rows import dict_row, tuple_row

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from collect.rawstore import RawStore  # noqa: E402
from collect.rawstore_reader import RawStoreReader  # noqa: E402
from judge import kite_pulse_mix as kpm  # noqa: E402
from judge import writer_habits as wh  # noqa: E402
from judge.publication import (  # noqa: E402
    derived_posts_embed_only,
    derived_posts_may_draw_on_withheld,
    withheld_sources,
)

OUT = ROOT / "sample_blogs"
RUNS = ROOT / "_blog_synthesis"
TODAY = date.today()
ORG = "Model Information Board"

#: The generation models this script may call, and for each the names
#: OpenRouter may report as having served it, EXACTLY. A prefix test would also
#: pass `-0731` and `-vision-exp`, which are different models. Not read from the
#: environment: the model is chosen with --model, from this table only.
#:
#: deepseek: the dated form is what OpenRouter's generation record showed on
#:   2026-10-01; the bare slug is what the stream's `model` field carried.
#: gemini-2.5-flash-lite: compared on one post 2026-10-01 and retired the same
#:   day (no pass; best draft 3 violations). Its records stay in _blog_synthesis/.
#: gpt-6-luna: the generator since 2026-10-01, after a one-post comparison
#:   (reasoning post: passed in 2 calls; Flash and Gemini did not pass). Served
#:   name observed as `openai/gpt-6-luna` on every call that day.
#: gemma-3-27b-it: ON TRIAL from 2026-10-13 (team ask, testing purpose), for
#:   posts 2 and 3 of that day's batch. OpenRouter lists tools, tool_choice and
#:   temperature for it, 131,072 context, max completion 117,964 (read
#:   2026-10-13). The served name is the bare slug until a call shows otherwise.
GEN_MODELS = {
    "deepseek/deepseek-v4-flash": {"deepseek/deepseek-v4-flash", "deepseek/deepseek-v4-flash-20260423"},
    "openai/gpt-6-luna": {"openai/gpt-6-luna"},
    "google/gemma-3-27b-it": {"google/gemma-3-27b-it"},
    # ON TRIAL 2026-10-13 for post 3 of that batch (team ask). OpenRouter: tools,
    # tool_choice, temperature; 262,144 context; the paid route, not `:free`.
    "google/gemma-4-26b-a4b-it": {"google/gemma-4-26b-a4b-it"},
}
GEN_MODEL = "openai/gpt-6-luna"
#: Models that do not accept `temperature` (OpenRouter's supported_parameters,
#: read 2026-10-01). Sent to them it is either refused or silently dropped, and
#: neither should be how we find out - the Claude 5 sampling break is the same
#: shape. So the request omits it rather than relying on the router.
NO_TEMPERATURE = {"openai/gpt-6-luna"}
TEMPERATURE = 0.4
MAX_DOCS = 10
#: Per-document ceiling. The largest thread measured while writing this was
#: 18,177 characters (2026-10-01), so this truncates nothing seen so far; a
#: truncation is recorded in the run file when it happens.
MAX_DOC_CHARS = 24_000
MAX_REPAIRS = 5
MIN_WORDS = 1_800

OPUS, SONNET = "anthropic/claude-opus-5", "anthropic/claude-sonnet-5"

POSTS = [
    {
        "key": "opus",
        "file": "anthropic-claude-opus-5-report.html",
        "kicker": "Model deep dive",
        "subject": [OPUS],
        "where": "mv.canonical_id = ANY(%(subject)s)",
        "facts": [OPUS, SONNET, "anthropic/claude-opus-4.8"],
        "tags": ["Claude Opus 5", "Agents", "Migration", "Cost"],
        "brief": (
            "SUBJECT: Claude Opus 5 in production.\n"
            "ANGLE: what it is actually like to build on Opus 5 — the integration and migration "
            "breakages, how it behaves as an agent and orchestrator, where its judgement earns its "
            "price and where it does not, and what the economics mean for architecture.\n"
            "SCENARIO MATRIX: title it along the lines of 'Where Opus 5 fits'. Each row is a "
            "production scenario, the behavioural trade-off Opus 5 shows there, the mitigation, and "
            "the route (which model or configuration to use).\n"
            "DECISION TREE: the question an architect asks before routing a task to Opus 5; each "
            "branch is a condition and the resulting choice."
        ),
    },
    {
        "key": "compare",
        "file": "anthropic-claude-sonnet-5-vs-anthropic-claude-opus-5.html",
        "kicker": "Routing guide",
        "subject": [SONNET, OPUS],
        "where": "mv.canonical_id = ANY(%(subject)s)",
        "facts": [SONNET, OPUS, "anthropic/claude-haiku-4.5"],
        "tags": ["Claude Sonnet 5", "Claude Opus 5", "Routing", "Cost"],
        "brief": (
            "SUBJECT: Claude Sonnet 5 versus Claude Opus 5 — a routing guide.\n"
            "ANGLE: when the cheaper tier is the right engineering choice, where it fails and why, "
            "what the two share (so switching does not fix it), and how to build a router with "
            "escalation between them.\n"
            "SCENARIO MATRIX: title it 'When to use Sonnet 5 vs Opus 5'. Each row is a production "
            "scenario, the behavioural trade-off between the two, the mitigation, and the route "
            "('Sonnet 5', 'Opus 5', or a conditional route).\n"
            "DECISION TREE: the routing decision for an incoming task; each branch is a condition "
            "and the model it routes to."
        ),
    },
    {
        "key": "reasoning",
        "file": "capability-reasoning.html",
        "kicker": "Capability analysis",
        "subject": None,
        "where": ("be.section = 'capability' AND "
                  "coalesce(nullif(be.ruling_target,''), be.slug) = 'reasoning'"),
        "facts": [],
        "tags": ["Reasoning", "Effort settings", "Latency", "Cost"],
        "brief": (
            "SUBJECT: reasoning in production across current models.\n"
            "ANGLE: how reasoning depth and effort settings behave in real systems — where more "
            "thinking helps, where it hurts, what it costs in latency and tokens, and how to set an "
            "effort policy.\n"
            "SCENARIO MATRIX: title it along the lines of 'Choosing a reasoning budget'. Each row is "
            "a production scenario, the behavioural trade-off of more or less reasoning there, the "
            "mitigation, and the route (model and/or effort level).\n"
            "DECISION TREE: how to choose an effort level for a task; each branch is a condition and "
            "the resulting setting."
        ),
    },
]


class BuildError(RuntimeError):
    pass


class ProviderTransient(BuildError):
    """The router or an upstream having a bad minute - 429, 5xx, a dropped
    stream. Retried with the SAME request; never counted as a repair round.
    Measured 2026-10-01: Azure returned 504 'Upstream idle timeout exceeded'
    mid-stream and, before this existed, failed a whole post."""


class CallFailed(BuildError):
    """A call that was ANSWERED and is still unusable - truncated at max_tokens,
    no tool call, the wrong model served, or abandoned at the deadline. It was
    paid for, so it carries what the response said (`got`: served, provider,
    usage, generation_id) for the spend ledger. Measured 2026-10-13: three
    Gemma 4 calls failed this way and none reached the ledger."""

    def __init__(self, message: str, got: dict):
        super().__init__(message)
        self.got = got


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


#: How a post names each platform (re-reviewed 2026-10-13: posts name their
#: sources). `document.source` -> words a reader knows.
PLATFORM = {"reddit": "Reddit", "x": "X", "devto": "dev.to", "github": "GitHub", "hackernews": "Hacker News",
            "blog": "an engineering blog", "huggingface": "Hugging Face", "arxiv": "arXiv", "medium": "Medium",
            # The Google AI Developers Forum (#568): quoted with the platform credited
            # and the topic linked, like Hacker News (contract/sources.yaml ruling).
            "forum": "a developer forum",
            # A provider's own cookbook file or SDK release note (Guides, 2026-10-30).
            "official": "Official source"}


#: How a sentence NAMES an embedded platform - which is what credits that
#: platform's poster without «», since the embed shows their words. "Reddit" is
#: never an ordinary word, so any mention counts; "X" is a letter, a variable
#: and a multiplier, so only "on X" or "X post / thread / user ..." does. A
#: platform not listed gets the narrow form, which refuses rather than waves
#: through (rule 12). Measured 2026-10-13: "a Reddit post calls" and "Astra's
#: Reddit reports" named the platform and still failed the narrow form.
PLATFORM_MENTION = {
    "reddit": re.compile(r"\bReddit\b", re.I),
    "x": re.compile(r"\b(?:on|from|in) X\b|\bX(?:'s|’s)? (?:posts?|posters?|threads?|users?|repl(?:y|ies)|accounts?)\b"),
}


def names_platform(sentence: str, platform: str) -> bool:
    """Does `sentence` name `platform` (its lower-case public name)?"""
    pat = PLATFORM_MENTION.get(platform) or re.compile(rf"\b(?:on|from|in) {re.escape(platform)}\b", re.I)
    return bool(pat.search(sentence))


def platform_name(source: str | None) -> str:
    """The platform as a reader knows it. An unknown source raises: a post must
    never credit a platform it cannot name (rule 12)."""
    if source not in PLATFORM:
        raise BuildError(f"no public name for source {source!r}; add it to PLATFORM")
    return PLATFORM[source]


def credit_of(source: str, url: str) -> dict:
    """Who and what a quote is credited to, from its URL alone - the schema keeps
    no author name in plain text. `who` may be empty; `what` never is."""
    from urllib.parse import urlparse
    u = urlparse(url or "")
    parts = [p for p in u.path.split("/") if p]
    who, what = "", ""
    if source == "devto" and len(parts) >= 2:
        who = parts[0]
        what = re.sub(r"-[a-z0-9]{3,6}$", "", parts[1]).replace("-", " ")
    elif source == "github" and len(parts) >= 4:
        who, what = f"{parts[0]}/{parts[1]}", f"{parts[2].rstrip('s')} #{parts[3]}"
    elif source == "hackernews":
        what = "discussion"
    elif source == "official" and u.netloc.removeprefix("www.") != "github.com":
        # A VENDOR'S OWN DOCS PAGE (2026-12-22): the site is who published it.
        # The repo rule below read "docs/en" off code.claude.com/docs/en/costs.
        who, what = u.netloc.removeprefix("www."), (parts[-1].replace("-", " ") if parts else u.netloc)
    elif source == "official" and len(parts) >= 2:
        who, what = f"{parts[0]}/{parts[1]}", parts[-1]
    elif source == "huggingface" and parts:
        what = " ".join(parts[:3])
    else:
        who, what = u.netloc.removeprefix("www."), (parts[-1].replace("-", " ") if parts else u.netloc)
    what = (what or u.netloc or "post").strip()
    return {"platform": platform_name(source), "who": who, "what": what[:1].upper() + what[1:], "url": url}


def clean(name: str) -> str:
    return name.split(": ", 1)[1] if ": " in (name or "") else (name or "")


#: Every setting this script reads. A launcher's environment supplies these
#: whether or not a `.env` file sits beside the script.
_SETTINGS = ("OPENROUTER_API_KEY", "OPENROUTER_BASE_URL", "USER_AGENT", "RAW_STORE_PATH",
             "BLOG_POSTS_DIR", "DATABASE_URL", "STAGING_DATABASE_URL", "BLOG_DRAFTS_DATABASE_URL")


def env() -> dict[str, str]:
    vals = {}
    # THE FILE IS OPTIONAL (2026-10-15). A git worktree has no `.env` of its
    # own - the backend's launcher loads the main checkout's into the process
    # environment - and reading it unconditionally made every run started from
    # a worktree's Admin -> Blogs die on FileNotFoundError before doing anything.
    # A setting missing from BOTH still fails loudly where it is needed
    # ("OPENROUTER_API_KEY is unset", "no ... DATABASE_URL"), so this is not a
    # fallback that can succeed on a wrong input (rule 12).
    path = ROOT / ".env"
    for raw in path.read_text(encoding="utf-8").splitlines() if path.exists() else ():
        line = raw.lstrip("﻿").strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    # THE PROCESS ENVIRONMENT WINS, as it does for `collect.config` (dotenv
    # never overrides a set variable). Until 2026-10-05 this read the file
    # only, so a launcher that pointed RAW_STORE_PATH at the shared store was
    # ignored and a worktree's `.env` (`./raw_store`, relative) opened an
    # almost-empty local store: the planner resolved nothing and planned
    # 0 posts with no error - the Blogs page button included.
    vals.update({k: os.environ[k] for k in vals if k in os.environ})
    for k in _SETTINGS:
        if k in os.environ:
            vals[k] = os.environ[k]
    return vals


# ── 1 · selection (read-only) ────────────────────────────────────────────────

def _public_thread_sql(thread_col: str) -> str:
    """A SQL condition on `thread_col`: may a draft draw on this thread?

    DECIDED BY `contract/publication.yaml` `derived_posts.may_draw_on_withheld`.
    True (anooj, 2026-10-05): derived posts may be written from Reddit, X and
    arXiv threads like any other, so this returns `TRUE` and selects nothing
    out. A draft still carries no link, handle or platform name - the export and
    banned-phrase checks refuse those whatever this says.

    False: a thread with ANY member from a withheld source - or of unknown
    source - is excluded whole, because its replies are the same platform's
    material as its post. Applies whatever PUBLICATION_VIEW says, because blogs
    are public by design. The sources are then embedded as literals, so each
    must be a plain identifier; anything else raises rather than reaching SQL.
    """
    if derived_posts_may_draw_on_withheld():
        return "TRUE"
    names = withheld_sources()
    for n in names:
        if not re.fullmatch(r"[a-z0-9_-]+", n):
            raise BuildError(f"contract/publication.yaml: {n!r} is not a plain source id")
    listed = ", ".join(f"'{n}'" for n in names)
    return (f"NOT EXISTS (SELECT 1 FROM thread_context ptc "
            f"JOIN document pd ON pd.id = ANY(ptc.member_document_ids) "
            f"WHERE ptc.id = {thread_col} AND (pd.source IS NULL OR pd.source IN ({listed})))")


#: EVERY BOARD ENTRY -> ITS THREAD, through the entry's OWN document.
#:
#: The generator used to go board_entry -> claim -> thread_context. But
#: `board_entry.claim_id` is nullable by design (judge/pipeline.py: "A CLAIM
#: FAILING MUST NOT COST THE BOARD"), and e5.5 claims are mostly refused, so
#: that join saw almost none of the current evidence. Measured on the local
#: backup, 2026-10-13: all 525 X entries, 1,215 of 1,244 e5.5 Reddit entries and
#: 1,516 of 1,761 e5.5 dev.to entries had no claim_id - a post on a model read
#: as if nobody on X had discussed it (rule 4: an absence we caused). A root can
#: have more than one thread_context (7,521 rows over 6,937 roots); the newest
#: assembly is used.
ENTRY_THREAD = """
  JOIN document d ON d.id = be.document_id
  JOIN LATERAL (SELECT t.id, t.flattened_text_ref FROM thread_context t
                 WHERE t.thread_root_id = coalesce(d.thread_root_id, d.id)
                 ORDER BY t.assembled_at DESC NULLS LAST, t.id LIMIT 1) tc ON TRUE"""

SELECT_THREADS = """
SELECT tc.id, tc.flattened_text_ref, max(d.source) AS source,
       count(DISTINCT be.model_version_id) AS models,
       count(DISTINCT coalesce(nullif(be.ruling_target,''), be.slug)) AS themes,
       count(DISTINCT be.id) AS entries,
       count(DISTINCT be.id) FILTER (WHERE be.polarity = 'negative') AS negatives,
       count(DISTINCT be.id) FILTER (WHERE be.polarity = 'positive') AS positives,
       max(d.created_at) AS newest
  FROM board_entry be""" + ENTRY_THREAD + """
  JOIN model_version mv ON mv.id = be.model_version_id
 WHERE be.quote_verified AND coalesce(be.ruling,'') <> 'declined' AND {where}
   AND {public}
 GROUP BY tc.id, tc.flattened_text_ref
 ORDER BY models DESC, entries DESC, themes DESC, newest DESC NULLS LAST, tc.id
 LIMIT 500"""

FACT_MODELS = """
SELECT mv.canonical_id
  FROM board_entry be""" + ENTRY_THREAD + """
  JOIN model_version mv ON mv.id = be.model_version_id
 WHERE tc.id = ANY(%s) AND be.quote_verified
   AND coalesce(be.ruling,'') <> 'declined'
 GROUP BY mv.canonical_id ORDER BY count(*) DESC, mv.canonical_id LIMIT 8"""


def _selection_cfg() -> dict:
    sel = load_formats()["planner"].get("doc_selection")
    if not sel:
        raise BuildError("blog_formats.yaml planner.doc_selection is missing")
    return sel


def rank_threads(rows: list[dict], sel: dict) -> tuple[list[dict], dict]:
    """Candidate threads in relevance order, and what was set aside.

    RELEVANCE, NOT BREADTH (2026-10-13). The order used to put a thread's
    count of distinct THEMES ahead of its count of entries about the subject,
    so two Hacker News threads with 2 entries each - passing mentions - beat
    single-model articles with 8 to 14. Now: threads naming more of the
    subject's models first (both, for a head-to-head), then the most entries
    about the subject, then themes, then the most recent. A thread with fewer
    than `min_entries` is a passing mention and is set aside - unless that
    leaves fewer than `min_threads`, which relaxes the floor and says so.
    """
    floor = int(sel["min_entries"])
    strong = [r for r in rows if r["entries"] >= floor]
    relaxed = len(strong) < int(sel["min_threads"])
    pool = rows if relaxed else strong

    def key(r):
        newest = r.get("newest")
        return (-r["models"], -r["entries"], -r["themes"],
                -(newest.timestamp() if newest else 0), r["id"])

    return sorted(pool, key=key), {"candidates": len(rows), "passing_mentions_set_aside":
                                   0 if relaxed else len(rows) - len(strong),
                                   "min_entries": floor, "floor_relaxed": relaxed}


def select_documents(cur, post, reader) -> tuple[list[dict], list[dict]]:
    sel = _selection_cfg()
    cur.execute(SELECT_THREADS.format(where=post["where"],
                                      public=_public_thread_sql("tc.id")),
                {"subject": post.get("subject"), **post.get("params", {})})
    ranked, summary = rank_threads(cur.fetchall(), sel)
    # FRESH THREADS FIRST (2026-10-30), the board's twin of topic_docs' rule:
    # a thread an existing post already used goes to the back, so a second post
    # on a model in another format is not the first one retold. A weight, not a
    # gate (rule 8): used threads still fill the post when nothing fresh is
    # left. Set only by the planner, so --reuse and --recheck select exactly
    # what their saved draws were written from.
    used = post.get("_used_any")
    if used:
        ranked = sorted(ranked, key=lambda r: r["id"] in used)  # stable: rank order kept within each group
    # AN EMBED-ONLY SOURCE WITH NO EMBED IS NEVER CHOSEN (2026-10-30). Bluesky is
    # embed-only while it is held (contract/publication.yaml), and there is no
    # Bluesky embed, so "a post cannot carry Bluesky at all". Chosen anyway, it
    # took a slot and then stopped the whole run in write_pack ("no public name
    # for source 'bluesky'"); left out here, the next thread takes the slot.
    embed_only_now = set(post.get("embed_only") or ())
    held, kept = [], []
    for r in ranked:
        (held if r["source"] in embed_only_now and r["source"] not in EMBEDDABLE else kept).append(r)
    ranked = kept
    per_post, need_neg = int(sel["per_post"]), int(sel["disagreement_threads"])
    # PLATFORM DIVERSITY (2026-10-13, team ask: "posts should hold data from
    # every platform if possible"). At most `max_per_source` threads from one
    # platform, and at most `embed_max` from the embed-only platforms together
    # (a post can embed only that many). A thread over a cap waits as a spare
    # and fills a slot only if the other platforms run out.
    cap_src, cap_embed = int(sel["max_per_source"]), int(sel["embed_max"])
    embed_only = set(post.get("embed_only") or ())
    chosen, skipped, spare_neg, spare_cap = [], [], [], []

    def take(r):
        got = reader.resolve(r["flattened_text_ref"])
        if not got.text:
            skipped.append({"thread_context_id": r["id"], "outcome": str(got.outcome)})
            return None
        text = got.text
        return {"thread_context_id": r["id"], "source": r["source"], "chars": len(text),
                "truncated": len(text) > MAX_DOC_CHARS, "text": text[:MAX_DOC_CHARS],
                "why": {k: r[k] for k in ("models", "entries", "themes", "negatives", "positives")}}

    def over_cap(r) -> bool:
        if sum(d["source"] == r["source"] for d in chosen) >= cap_src:
            return True
        return r["source"] in embed_only and sum(d["source"] in embed_only for d in chosen) >= cap_embed

    for r in ranked:
        if len(chosen) == per_post:
            if r["negatives"] and not over_cap(r):
                spare_neg.append(r)
            continue
        if over_cap(r):
            spare_cap.append(r)
            continue
        if (d := take(r)):
            chosen.append(d)
    for r in spare_cap:
        if len(chosen) == per_post:
            break
        embed_full = r["source"] in embed_only and sum(d["source"] in embed_only for d in chosen) >= cap_embed
        if not embed_full and (d := take(r)):
            chosen.append(d)
    # BOTH SIDES. Disagreement needs a thread where somebody reported a
    # problem; if too few chosen threads carry one, the lowest-ranked chosen
    # thread with none gives way to the best-ranked spare that has one.
    have = sum(1 for d in chosen if d["why"]["negatives"])
    for r in spare_neg:
        if have >= need_neg:
            break
        drop = next((k for k in range(len(chosen) - 1, -1, -1) if not chosen[k]["why"]["negatives"]), None)
        if drop is None or not (d := take(r)):
            continue
        chosen[drop] = d
        have += 1
    # EACH THREAD'S OWN ADDRESS: the root post a quote is credited to, or the
    # post an embed shows. A thread with no URL cannot be credited or embedded.
    cur.execute("""SELECT tc.id, d.source, d.url, d.created_at, d.text_ref FROM thread_context tc
                     JOIN document d ON d.id = tc.thread_root_id WHERE tc.id = ANY(%s)""",
                ([d["thread_context_id"] for d in chosen],))
    roots = {r["id"]: r for r in cur.fetchall()}
    for d in chosen:
        r = roots.get(d["thread_context_id"]) or {}
        d["url"], d["posted"] = r.get("url"), r.get("created_at")
        d["source"] = r.get("source") or d["source"]
        if d["source"] in embed_only:
            d["url"] = embed_url(d["source"], d["url"], r.get("text_ref"), reader)
    # A THREAD THAT CANNOT BE EMBEDDED IS NOT CHOSEN (2026-10-13). Its words may
    # not be quoted, so without an embed it could only be described with nothing
    # beside it; the first embed-mode build stopped on a `v.redd.it` video URL.
    for d in [d for d in chosen if d["source"] in embed_only and not d["url"]]:
        chosen.remove(d)
        skipped.append({"thread_context_id": d["thread_context_id"], "outcome": "no post address to embed"})
    if len(chosen) < 5:
        raise BuildError(f"{post['key']}: only {len(chosen)} documents resolved locally; "
                         f"skipped {len(skipped)}. Refusing to synthesise from so little.")
    skipped += [{"thread_context_id": r["id"], "outcome": f"{r['source']}: embed-only and no embed exists"}
                for r in held]
    post["_selection"] = summary | {"chosen": len(chosen), "with_negatives": have}
    return chosen, skipped

#: The platforms embed_url can build an official embed for.
EMBEDDABLE = frozenset({"reddit", "x"})
REDDIT_POST = re.compile(r"^https://www\.reddit\.com/r/\w+/comments/\w+")
X_POST = re.compile(r"^https://(x|twitter)\.com/\w+/status/\d+")


def embed_url(source: str, url: str | None, raw_ref: str | None, reader) -> str | None:
    """The address of the POST itself, which is what an official embed needs.

    `document.url` for a Reddit link post is the LINKED CONTENT - a v.redd.it
    video, an image, an article - not the thread (834 of 1,825 Reddit thread
    roots on the local backup, 2026-10-13; `reddit_comments.permalink_of` says
    the same). The raw payload's `permalink` is the thread path on every post.
    None when no post address can be found: never a guess (rule 12).
    """
    if source == "x":
        return url if url and X_POST.match(url) else None
    if source == "reddit":
        if url and REDDIT_POST.match(url):
            return url
        if not raw_ref:
            return None
        got = reader.resolve(raw_ref)
        try:
            path = (json.loads(got.text) or {}).get("permalink") if got.text else None
        except (json.JSONDecodeError, AttributeError):
            path = None
        full = f"https://www.reddit.com{path}" if isinstance(path, str) else None
        return full if full and REDDIT_POST.match(full) else None
    return url


def agreement_map(cur, post, docs) -> str:
    """Where engineers agree and where they split, per theme and model, from our
    own board entries for the chosen threads. Counts DISTINCT discussions by
    polarity. For the writer's planning only: prose never counts people."""
    ids = [d["thread_context_id"] for d in docs]
    cur.execute(
        "SELECT coalesce(nullif(be.ruling_target,''), be.slug) AS theme, max(be.name) AS name, "
        "       mv.display_name AS model, be.polarity, count(DISTINCT be.document_id) AS n "
        "  FROM board_entry be" + ENTRY_THREAD +
        "  JOIN model_version mv ON mv.id = be.model_version_id "
        " WHERE tc.id = ANY(%(ids)s) AND be.quote_verified "
        "   AND coalesce(be.ruling,'') <> 'declined' AND " + post["where"] + " "
        " GROUP BY 1, 3, 4", {"ids": ids, "subject": post.get("subject"), **post.get("params", {})})
    themes: dict[str, dict] = {}
    for r in cur.fetchall():
        t = themes.setdefault(r["theme"], {"name": r["name"], "models": {}, "total": 0})
        m = t["models"].setdefault(clean(r["model"]), {"positive": 0, "negative": 0, "neutral": 0})
        m[r["polarity"] if r["polarity"] in m else "neutral"] += r["n"]
        t["total"] += r["n"]
    lines = []
    for _theme, t in sorted(themes.items(), key=lambda kv: -kv[1]["total"])[:8]:
        if t["total"] < 2:
            continue
        # NEUTRAL IS ITS OWN STATE (2026-10-13): a theme with only neutral
        # reports read "AGREE - 0 positive, 0 negative", a missing signal shown
        # as a definite one (rule 6).
        signs = {(m["positive"] > 0, m["negative"] > 0) for m in t["models"].values()}
        polar = signs - {(False, False)}
        if not polar:
            label = "NEUTRAL"
        elif any(p and n for p, n in polar) or {(True, False), (False, True)} <= polar:
            label = "SPLIT"
        else:
            label = "AGREE"
        parts = "; ".join(f"{name}: {m['positive']} positive, {m['negative']} negative, "
                          f"{m['neutral']} neutral" for name, m in t["models"].items())
        lines.append(f"- {t['name']} - {label} - {parts}")
    return "\n".join(lines)


RETIRED_MODELS_FILE = ROOT / "contract" / "retired_models.yaml"
RETIRED_KEYS = ("canonical_id", "retired_on", "now", "source", "checked_on")


def retired_models() -> dict[str, dict]:
    """canonical_id -> entry of contract/retired_models.yaml: models a vendor has
    shut down that the catalogue feed still lists. A lacking field raises."""
    raw = yaml.safe_load(RETIRED_MODELS_FILE.read_text(encoding="utf-8")) or {}
    if not isinstance(raw.get("retired"), list):
        raise BuildError("contract/retired_models.yaml: `retired:` must be a list")
    out = {}
    for e in raw["retired"]:
        lacking = [k for k in RETIRED_KEYS if not (e or {}).get(k)]
        if lacking:
            raise BuildError(f"contract/retired_models.yaml: an entry lacks {lacking}: {e!r}")
        if not all(isinstance(e[k], date) for k in ("retired_on", "checked_on")):
            raise BuildError(f"contract/retired_models.yaml: {e['canonical_id']}: dates must be YYYY-MM-DD")
        if e["canonical_id"] in out:
            raise BuildError(f"contract/retired_models.yaml lists {e['canonical_id']} twice")
        out[e["canonical_id"]] = e
    return out


def without_retired(rows, keep=(), today: date | None = None) -> list[dict]:
    """Fact rows without the models a reader can no longer call, each one named
    as it is dropped. A model in `keep` (what the post is about) stays, carrying
    `retired`, which the fact sheet and the price table both print.

    Two dates, and they say different things: the vendor's shutdown
    (contract/retired_models.yaml), and `retirement_date`, the day OpenRouter's
    listing ended - an open model can still be served elsewhere after that.
    """
    today = today or datetime.now(UTC).date()
    vendor = retired_models()
    out = []
    for row in rows:
        f = dict(row)
        listed_until = f.pop("retirement_date", None)
        v = vendor.get(f["canonical_id"])
        if not f.get("retired"):
            if v and v["retired_on"] <= today:
                f["retired"] = {"label": f"shut down {v['retired_on'].isoformat()}", "now": v["now"]}
            elif listed_until and listed_until <= today:
                f["retired"] = {"label": f"off OpenRouter since {listed_until.isoformat()}", "now": ""}
        if f.get("retired") and f["canonical_id"] not in keep:
            print(f"  left out of the facts: {f['canonical_id']} ({f['retired']['label']})", flush=True)
            continue
        out.append(f)
    return out


def fact_name(f) -> str:
    """A model's name as a price table prints it: a retired one says so."""
    name = clean(f["display_name"])
    return f"{name} ({f['retired']['label']})" if f.get("retired") else name


def fact_sheet(cur, post, docs) -> list[dict]:
    cur.execute(FACT_MODELS, ([d["thread_context_id"] for d in docs],))
    ids = list(dict.fromkeys(post["facts"] + [r["canonical_id"] for r in cur.fetchall()]))
    cur.execute("""SELECT canonical_id, display_name, price_in, price_out, price_cached_read,
                          advertised_context, retirement_date
                     FROM model_version WHERE canonical_id = ANY(%s)""", (ids,))
    rows = {r["canonical_id"]: r for r in cur.fetchall()}
    return without_retired([rows[i] for i in ids if i in rows], keep=post["facts"])


def money(v) -> str | None:
    """A registry price as published, never rounded into a different figure.

    Was `f"${v:,.2f}"`, which turned DeepSeek V4 Flash's $0.042 into "$0.04"
    and its $0.0084 cached-input rate into "$0.01" - 19% high (2026-10-05).
    The fact sheet the model reads uses this too, so the rounding reached the
    prose. Sub-dollar prices keep up to four decimals; at least two always.
    """
    if v is None:
        return None
    x = float(v)
    if x >= 1 or x == 0:
        return f"${x:,.2f}"
    s = f"{x:.4f}".rstrip("0")
    if len(s.split(".")[1]) < 2:
        s = f"{x:.2f}"
    return "$" + s


def fact_lines(facts) -> str:
    out = []
    for f in facts:
        cached = money(f["price_cached_read"]) or "not published"
        ctx = f"{f['advertised_context']:,}" if f["advertised_context"] else "not published"
        line = (f"- {clean(f['display_name'])}: input {money(f['price_in']) or 'not published'} "
                f"and output {money(f['price_out']) or 'not published'} per million tokens; "
                f"cached input {cached}; advertised context {ctx} tokens.")
        # A GUIDE'S FACT SHEET (2026-10-30) also carries the output limit and the
        # feature flags, when the row was read with them. An unpublished flag is
        # "not published", never "no" (rule 6).
        if "max_output_tokens" in f:
            mo = f"{f['max_output_tokens']:,}" if f["max_output_tokens"] else "not published"
            flags = {"tool calling": "supports_tools", "structured output": "supports_structured_output",
                     "image input": "supports_vision", "prompt caching": "supports_caching",
                     "batch": "supports_batch"}
            feats = "; ".join(f"{k} {({True: 'yes', False: 'no'}).get(f.get(c), 'not published')}"
                              for k, c in flags.items())
            line = line[:-1] + f"; max output {mo} tokens; {feats}."
        if f.get("retired"):
            line += f" RETIRED: {f['retired']['label']}. {f['retired']['now']}".rstrip()
        out.append(line)
    return "\n".join(out)


# ── 2 · synthesis ────────────────────────────────────────────────────────────

SYSTEM = """You are a technical blogger writing for engineers who run language models in production. You write for the Model Information Board team, as "we", and you talk to the reader as "you".

You are given full engineering discussions — issue threads, forum threads, blog posts — written by practitioners. Read every one of them completely before writing. Work out the architecture each writer was building, what they tried, what broke, why it broke, what they changed, and what they concluded. Then synthesise that into one authoritative analysis of how things actually behave, and what an architect should do about it.

VOICE
- Write like a good tech blogger, not a report generator: conversational, confident and specific, with a point of view. Short sentences: most under 15 words; STRUCTURE below gives the hard limit. One idea per sentence. Concrete nouns and verbs. Open sections with a hook - a concrete moment, the question the reader is asking, or a claim you are about to test. No throat-clearing ("It is worth noting", "In practice", "Ultimately", "When it comes to"), and never restate the heading. No bullet points inside paragraphs.
- Take positions. Say where you agree with what engineers report and where you do not, and why: "We agree with the engineer who wrote «...», but only for ...", or "We are not convinced by «...»: the failures point the other way." Every disagreement gives its reason from the evidence. Disagree with claims, never mock people.
- Make every paragraph lively. Open many of them on a concrete moment - what a team ran, what broke, what they changed - rather than on a general claim. Let sentence length vary with what each sentence says; never end a paragraph on two short punchline sentences. Never announce a turn ("Here's the catch", "Then came the reversal", "The premise failed"): state the result. Never ask a question and then answer it: start with the answer. Never coin a name for a pattern ("we call this the X gap"): describe it. Use active verbs and named actors (the model, the team, the harness). Prefer a fresh, exact word over the stock one; do not lean on "rather", "while" or "whether".
- Do not recite list prices in prose: the page shows them in a rate card. Mention a price only where the argument turns on it, once.
- Never refer to your inputs as a set. Do not write "according to the sources", "the documents", "the threads", "the posts", "the material", or anything that reveals a reading list. Reading ONE engineer's work is different - see RETRACING. You may refer to practitioners generically ("teams migrating from earlier Claude models", "one engineer running a document pipeline").
- Never count people, reports, posts, threads or quotes ("72 developers", "a dozen reports", "most users"). No scores or ratings out of 10 or 100. No sentiment percentages.

ENGINEERS AGREE AND DISAGREE
- Use the WHERE ENGINEERS AGREE AND SPLIT map in the brief. Give at least one section to a SPLIT: set engineers' «words» from different discussions against each other, say which side the evidence favours, and where we stand. Where they AGREE, say so and whether we agree too. Quote engineers from at least 3 different discussions across the post.

RETRACING AN ENGINEER'S TEST OR OPINION - our first-hand voice
- Pick at least one concrete test, experiment, migration or strong opinion an engineer reported, and walk the reader through it in our voice: "We went through one engineer's arena test...", "We retraced how a team moved their pipeline...", "We read one developer's complaint about...". Paraphrase the steps in your own words; never copy their text beyond a short «quote».
- The test and its result BELONG TO THE ENGINEER. Every paragraph that retraces their work quotes them - their «exact words» - so the reader sees whose test it was. Then give our take: do we agree with their reading of it, or not, and why.
- Never write that we ran, tested, measured or got a result ourselves unless a WHAT WE TRIED note says so. "We went through their test" is true; "we ran the test" is not.

SOURCES AND PLATFORMS - a post names where its evidence was posted
- Each discussion's header says where it was posted. Name the platform where it helps the reader: "a developer on Reddit", "one engineer on X", "a dev.to write-up", "a GitHub issue", "a Hacker News thread".
- Discussions marked EMBED ONLY are NEVER quoted - not in «», not as a pull quote. Say what the poster reported in your own words, name the platform, and list the discussion in `embeds` with the section that discusses it: the reader sees the original post, with its author, right there. You may come back to an embedded post in other sections, always in your own words.
- An embedded post IS that engineer's own words on the page. A sentence crediting them, or a paragraph retracing their test, needs no «» when their post is embedded in the essay.
- Every other discussion is quoted exactly in «», as before; the page credits each quote with its platform and a link.
- Never write a username, handle, subreddit name or URL, and never mention these rules - just describe the post.

FIRST PERSON
- Opinions in the first person are welcome: "we think", "we would", "we disagree". Write "in our view" at most once in a post.
- First-person EXPERIENCE - "we tried", "we ran", "we tested", "we measured", "we switched", "we saw" - is allowed ONLY to retell a WHAT WE TRIED note in the brief, and the sentence must carry a figure or the wording of that note. Retell a note in plain words, never inside «». Then set an engineer's words beside it: "An engineer running a document pipeline saw the same thing: «...»." If the brief has no WHAT WE TRIED notes, write no first-person experience at all. Never invent something we did.

SEARCH - write to be found and to answer
- The brief names a PRIMARY KEYWORD. Use it in the description, list it first in `keywords`, and ask it in one FAQ question; a question keyword that starts "what is", "what are", "how does" or "how do" is asked in full as the first FAQ question. Do not put the keyword phrase in the tldr or the opening: write those for the reader, never "For anyone asking ..." (refused). The TITLE must name the subject (the model or models, or the topic) but need not contain the keyword phrase.
- TITLES: write a title only this post could have - its sharpest finding, a concrete number or condition from the discussions, or the question this post answers. Never "<Model> review: ...", never "Route/Choose by Workload", never an "X, Not Y" contrast. The brief lists TITLES ALREADY USED: yours must not echo their wording or their shape. Use the SECONDARY KEYWORDS where they genuinely fit. Never stuff keywords.
- The tldr is a direct answer a searcher would want quoted.
- The `faq` answers 1 to 3 questions people actually type into Google about this subject, phrased as they would type them; at least one names the subject (the model or the topic). Leave out a question whose answer only repeats the post. The FAQ is one block at the end, written only in `faq` - never also as a section, and the rest of the post is not written as questions and answers. Each answer opens with a one-sentence direct answer, then 1 to 3 sentences of support: 40 to 90 words in all, held to the same grounding rules as the essay.
- If the brief lists TRENDING IN RECENT REPORTS, mention the ones that genuinely belong in this post; skip the rest.

GROUNDING — checked by code; a violation rejects the essay
- Verbatim fragments: when you quote a practitioner, wrap their exact words in «guillemets». The text inside «» must be copied character for character from one discussion — a fragment of a sentence is fine, 4 to 30 words. Use no other quotation marks around any phrase of three or more words.
- Numbers: every number in prose (prices, percentages, token counts, latencies, benchmark results, versions) must appear in the discussions, in the FACT SHEET or in a WHAT WE TRIED note. Do not compute, estimate or round new figures.
- Write every figure above ten in digits, never in words, and do not compute ratios or multiples ("five times", "tripling") - state the figures a discussion gives.
- Any sentence that credits practitioners ("one team found", "engineers report", "a postmortem showed") must contain a «verbatim» fragment of what they said. If you cannot quote it, do not attribute it. The ONE exception is an EMBED ONLY post: never quote it - name its platform in the sentence instead ("a Reddit poster reported ...", "one engineer on X found ..."), and that credits them.
- Do not attribute intent or strategy to any vendor, and do not state what an API can or cannot do unless a discussion says so.
- Do not invent behaviour, API parameters, benchmarks, anecdotes or prices the discussions do not contain. Where a failure is recorded but its cause is not, say the cause is not established and present your explanation as analysis.
- Code examples are illustrative patterns implementing a mitigation the discussions motivate. They must not present invented parameters as a vendor's official API.

STRUCTURE (call publish_essay exactly once)
- 5 to 7 thematic sections with specific, architectural headings (for example "The API contract migration trap", "The economics of prefix caching"). Each section has 3 to 5 substantial paragraphs. Total length 1,800 to 2,800 words.
- At most one pull quote per section, verbatim as above.
- 1 to 3 code or configuration examples, attached to the section they belong to.
- One scenario matrix (5 to 8 rows) and one decision tree (3 to 5 branches), as the brief describes.
- A `faq` of 1 to 3 questions, as SEARCH describes."""

#: THE PROMPT FOR A TOPIC POST (2026-10-16): a concept in AI - RAG, agents,
#: reasoning models - written from the posts the blog's own harvest found on it,
#: for a reader who searched the concept. The grounding rules are SYSTEM's,
#: word for word where they apply; what changes is the reader (anyone learning
#: the topic, not only an engineer choosing a model) and the material (a few
#: writers' posts, not practitioners' threads). system_for() replaces the
#: STRUCTURE section, as it does for SYSTEM.
TOPIC_SYSTEM = """You are a technical blogger writing for people learning about AI - engineers, builders and curious readers who searched for this topic. You write for the Model Information Board team, as "we", and you talk to the reader as "you".

You are given one or more SOURCES: recent posts by writers working on this topic. Read every one completely before writing. Work out what each writer explains, claims, built or measured, and where they agree or part ways. Then teach the topic: what it is, how it works, why it matters now, and what is still unsettled - with the sources as your evidence.

TECHNICAL DEPTH (team ask, 2026-10-16: the first topic posts read too general)
- Your reader builds things. Explain the MECHANISM, not just the idea: what goes in, what is computed, what comes out, what it costs, and exactly where it breaks. Name the real moving parts - the objective being optimised, the data that flows, the component that does the work.
- Use the field's own terms (logits, KV cache, reward model, attention head, rollout, calibration error) and define each one in a clause the first time. A short formula in `backticks`, a few lines of pseudo-code, or a code example is welcome wherever it makes a mechanism concrete.
- Prefer one worked example followed all the way through over three examples touched once.
- Never pad with history or hype. If a paragraph would fit any post on any topic, cut it.

VOICE - live and human (team ask, 2026-10-16)
- Write the way a sharp engineer talks to a colleague they respect: warm, direct, a little opinionated, never stiff. Contractions are fine. Do not ask a question and then answer it: start with the answer. A short aside in parentheses is fine. Light humour is welcome when it lands; never force it.
- Every post should sound like it was written by someone who finds this genuinely interesting. Let the surprising result in the source carry the surprise: state it plainly, never announce it ("Here's the catch", "Then came the reversal"). Never coin a name for a pattern ("we call this the X gap"): describe it.
- Short sentences: most under 15 words; STRUCTURE below gives the hard limit. One idea per sentence. Give a concrete example before an abstraction. No throat-clearing ("It is worth noting", "In practice", "Ultimately", "When it comes to"), no corporate filler ("leverage", "robust solution", "game-changer"), and never restate the heading. No bullet points inside paragraphs.
- Do not open two posts the same way. Vary the opening move: a concrete failure, a surprising number from a source, a question, a tiny scene.
- Take positions. Say where you agree with a writer and where you do not, and why: "We agree with the writer who put it as «...», but only for ...". Disagree with claims, never mock people.
- Let sentence length vary with what each sentence says; never end a paragraph on two short punchline sentences. Prefer a fresh, exact word over the stock one; do not lean on "rather", "while" or "whether".
- Never refer to your inputs as a set. Do not write "according to the sources", "the documents", "the posts I was given", or anything that reveals a reading list. You may name a writer's site, as the page credits it ("a post on simonwillison.net", "one engineering blog").
- Never count people, posts or quotes ("a dozen writers", "most researchers"). No scores or ratings out of 10 or 100.

EXPLAINING A CONCEPT
- You may explain what a term generally means, and how the technique works in outline, in your own words - that is teaching, not a claim. Anything about what a particular system, team, paper or product did, found or measured must come from a source and be quoted in «».
- Never invent a study, an experiment, a product feature, a benchmark or a person. If the sources do not say how well something works, do not say it either; say what is not yet known.

RETRACING A WRITER'S WORK - our first-hand voice
- Walk the reader through at least one thing a writer built, tried or argued, in our voice: "We went through one writer's ...", "We retraced how ...". Paraphrase the steps in your own words; the paragraph quotes the writer's «exact words» so it is clear whose work it was. Then give our take.
- Never write that we ran, tested or measured something ourselves unless a WHAT WE TRIED note says so.

FIRST PERSON
- Opinions in the first person are welcome: "we think", "we would". Write "in our view" at most once in a post. First-person EXPERIENCE ("we tried", "we ran") is allowed ONLY to retell a WHAT WE TRIED note in the brief. Never invent something we did.

SEARCH - write to be found and to answer
- The brief names a PRIMARY KEYWORD - the question a searcher types. Use it in the description, list it first in `keywords`, and ask it in one FAQ question; a question keyword that starts "what is", "what are", "how does" or "how do" is asked in full as the first FAQ question. Do not put the keyword phrase in the tldr or the opening: write those for the reader, never "For anyone asking what is ..." (refused). The TITLE names the topic as the brief's SUBJECT gives it, but need not contain the keyword phrase.
- TITLES: write a title only this post could have - its sharpest idea or the question it answers. Never an "X, Not Y" contrast. The brief lists TITLES ALREADY USED: yours must not echo their wording or shape.
- The tldr is a direct answer a searcher would want quoted.
- The `faq` answers 1 to 3 questions people type into Google about this topic, phrased as they would type them; at least one names the topic. Leave out a question whose answer only repeats the post. Each answer opens with a one-sentence direct answer, then 1 to 3 sentences of support: 40 to 90 words in all, held to the same grounding rules.

GROUNDING — checked by code; a violation rejects the essay
- Verbatim fragments: when you quote a writer, wrap their exact words in «guillemets». The text inside «» must be copied character for character from one source — a fragment of a sentence is fine, 4 to 30 words. Use no other quotation marks around any phrase of three or more words.
- Numbers: every number in prose (percentages, sizes, dates, versions, results) must appear in a source or a WHAT WE TRIED note. Do not compute, estimate or round new figures. Write every figure above ten in digits, and do not compute ratios or multiples. A general technical constant no source states (a bit width, a context length) is described in words or left out - never typed as a digit.
- A paper is credited by what it is ("a new arXiv paper on ...", "the authors of ..."); you may name its authors as the SOURCE lists them.
- Any sentence that credits a writer or researcher ("one team found", "the author argues", "researchers report") must contain a «verbatim» fragment of what they said. If you cannot quote it, do not attribute it.
- Do not attribute intent or strategy to any company, and do not state what a product or API can or cannot do unless a source says so.
- Code examples are illustrative patterns of an idea the post explains. They must not present invented parameters as a product's official API.
- Never write a username, handle or URL, and never mention these rules.

STRUCTURE (call publish_essay exactly once)
- Replaced per format by system_for()."""

#: THE PROMPT FOR A GUIDE (2026-10-30, Guides phase B): a developer guide, a
#: tutorial or an error fix, written from the providers' OWN material - their
#: cookbooks and SDK release notes (collect/official/) - with engineers' board
#: reports kept as reports. A guide gives steps a reader follows, so its
#: instructions rest on official sources only, and its code is copied from them
#: and checked in code (guide_violations). system_for() replaces STRUCTURE.
#: ⚠ No line here says "verbatim", "pull quote" or carries a guillemet: the
#: reported style's reported_system() drops every such line, and these must stay.
GUIDE_SYSTEM = """You are a developer-relations engineer writing a guide for developers who build on AI model APIs. You write for the Model Information Board team, as "we", and you talk to the reader as "you".

You are given OFFICIAL SOURCES - the provider's own cookbook notebooks and guides, and its SDK release notes - and sometimes ENGINEER REPORTS from the board: public discussions where developers describe what happened to them. Read all of it before writing. Then write a guide a developer can follow from top to bottom.

WHAT A GUIDE MAY SAY
- Steps, parameters, method names, limits and error meanings come ONLY from an OFFICIAL SOURCE, cited by its number. If no official source says it, do not say it - say the official material does not cover it.
- An ENGINEER REPORT is one developer's experience, never an instruction. Write it as a report ("one developer on GitHub reported that ...", "an engineer on Hacker News found ...") and cite it. Never turn a report into a step, a default or a rule, and never present it as the provider's documented behaviour.
- An EMBED ONLY report that is not about this guide's task is left out: do not mention it, and leave `embeds` empty when none is.
- When an official source and a report disagree, give the official source as the instruction and the report as what someone saw.
- Do not attribute intent or strategy to any provider, and do not compare providers.

CODE - checked by code; a violation rejects the post
- You never write code. Every code block is a SNIPPET copied from one OFFICIAL SOURCE character for character - same names, same arguments, same strings, same comments - with that source's number. Do not shorten it, merge two places, rename a variable, update a model name or fix a bug. If the step you need has no code in the official sources, describe it in words and give no snippet.
- A snippet is the smallest piece that does its step. Never copy a whole notebook: a post may carry at most part of any one source's code.
- In prose, `backticks` mark names and values exactly as an official source writes them (`stream=True`, `max_tokens`). A backticked name no official source contains is refused.
- The same step in two languages is ONE snippet with two variants, each copied from an official source.

VIDEOS
- VIDEO REFERENCES are recorded conference talks, listed with their own title and description. You may point the reader to a talk by its id in `videos`, and describe it only with what its own title and description say. Never claim what the speaker said, showed or concluded beyond that.

VOICE
- Clear, direct and practical: short sentences, one action per sentence, the reason after the action. Most sentences under 15 words; STRUCTURE below gives the hard limit.
- No throat-clearing, no hype, no marketing words. Never restate the heading.
- Never refer to your inputs as a set ("the sources", "the documents", "the notebooks I was given"). Name an official source by what it is ("OpenAI's cookbook notebook on streaming", "the Python SDK's release notes for 2.3.0").
- Never count people, reports or posts. No scores or ratings.

FIGURES AND NUMBERS
- Every number (versions, limits, prices, status codes, token counts) must appear in an official source, an engineer report or the FACT SHEET. Do not compute, estimate or round. Prices and limits of models come only from the FACT SHEET.

SEARCH - write to be found and to answer
- The brief names a PRIMARY KEYWORD. Use it in the description, list it first in `keywords`, and ask it in one FAQ question; a question keyword that starts "what is", "what are", "how does" or "how do" is asked in full as the first FAQ question. Do not put the keyword phrase in the tldr or the opening: write those for the reader, never "For anyone asking ..." (refused). The TITLE must name the API as the brief's SUBJECT gives it.
- The tldr is a direct answer a searcher would want quoted.
- The `faq` answers 1 to 3 questions developers type into a search box about this task or error, phrased as they would type them; at least one names the API. Leave out a question whose answer only repeats the guide. Each answer opens with a one-sentence direct answer, then 1 to 3 sentences of support: 40 to 90 words in all, held to the same rules as the guide.

STRUCTURE (call publish_essay exactly once)
- Replaced per format by system_for()."""

#: The format subjects the board planner plans (`plan_posts`), and the ones the
#: guide planner plans (`run_guide_pack`, 2026-10-30). Topic formats
#: (`concept`) are planned by `--topic-pack`.
BOARD_SUBJECTS = ("model", "pair", "topic")
GUIDE_SUBJECTS = ("provider-task", "notebook", "provider-error")

#: A section's copied code steps (guide formats only). `source` is the SOURCE
#: number of the OFFICIAL source the code is copied from.
SNIPPETS_SCHEMA = {
    "type": "array",
    "description": "0 to 2 copied code steps for this section. Each is copied from one OFFICIAL SOURCE, never written.",
    "items": {"type": "object", "required": ["label", "variants"], "properties": {
        "label": {"type": "string", "description": "What this step's code does, in a few words."},
        "variants": {"type": "array", "description": "One per language: two or more only when an official source "
                                                     "gives the same step in another language.",
                     "items": {"type": "object", "required": ["language", "code", "source"], "properties": {
                         "language": {"type": "string", "description": "python, typescript, bash ..."},
                         "code": {"type": "string", "description": "Copied character for character from the source."},
                         "source": {"type": "integer", "description": "The OFFICIAL SOURCE number it is copied from."}}}}}},
}

#: Talks the writer points to, by the pack's id only.
VIDEOS_SCHEMA = {
    "type": "array",
    "description": "0 or more talks from VIDEO REFERENCES, by id; the page shows each as a title card.",
    "items": {"type": "object", "required": ["video", "section"], "properties": {
        "video": {"type": "string", "description": "A VIDEO REFERENCES id: V1, V2 ..."},
        "section": {"type": "integer", "description": "0-based index of the section it belongs after."}}},
}


TOOL = {
    "type": "function",
    "function": {
        "name": "publish_essay",
        "description": "Publish the finished essay as structured fields.",
        "parameters": {
            "type": "object",
            "required": ["title", "dek", "description", "keywords", "tldr", "sections",
                         "scenario_matrix", "decision_tree", "faq", "embeds"],
            "properties": {
                "title": {"type": "string", "description": "Headline, at most 80 characters."},
                "dek": {"type": "string", "description": "One or two sentences under the headline."},
                "description": {"type": "string", "description": "Meta description, at most 160 characters."},
                "keywords": {"type": "array", "items": {"type": "string"},
                             "description": "4 to 8 SEO keywords, the brief's PRIMARY KEYWORD first."},
                "tldr": {"type": "string", "description": "One line, at most 40 words: the single thing a reader should leave with."},
                "sections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["heading", "paragraphs"],
                        "properties": {
                            "heading": {"type": "string"},
                            "paragraphs": {"type": "array", "items": {"type": "string"},
                                           "description": "Plain text. `backticks` for code, **bold** sparingly, «…» for verbatim fragments."},
                            "pull_quote": {"type": "string", "description": "Optional. One verbatim passage, copied exactly."},
                            "code": {
                                "type": "object",
                                "required": ["label", "language", "source"],
                                "properties": {"label": {"type": "string"}, "language": {"type": "string"},
                                               "source": {"type": "string"}},
                            },
                        },
                    },
                },
                "scenario_matrix": {
                    "type": "object",
                    "required": ["title", "rows"],
                    "properties": {
                        "title": {"type": "string"},
                        "rows": {"type": "array", "items": {
                            "type": "object",
                            "required": ["scenario", "tradeoff", "mitigation", "route"],
                            "properties": {"scenario": {"type": "string"}, "tradeoff": {"type": "string"},
                                           "mitigation": {"type": "string"}, "route": {"type": "string"}}}},
                    },
                },
                "decision_tree": {
                    "type": "object",
                    "required": ["question", "branches"],
                    "properties": {
                        "question": {"type": "string"},
                        "branches": {"type": "array", "items": {
                            "type": "object",
                            "required": ["condition", "outcome", "route"],
                            "properties": {"condition": {"type": "string"}, "outcome": {"type": "string"},
                                           "route": {"type": "string"}}}},
                    },
                },
                "decisions": {"type": "array", "items": {"type": "string"},
                              "description": "Optional: up to 5 short sidebar lines, the decisions this essay "
                                             "supports. Leave it out when the post supports no decision."},
                "visuals": {
                    "type": "array",
                    "description": "2 to 5 tables, charts or diagrams for the WHOLE post - not one per section. Only the sections that cannot do without one.",
                    "items": {
                        "type": "object",
                        "required": ["section", "kind", "caption"],
                        "properties": {
                            "section": {"type": "integer", "description": "Index of the section it belongs to (0-based); one visual per section at most."},
                                    "kind": {"type": "string", "enum": ["table", "chart", "diagram"]},
                                    "caption": {"type": "string", "description": "What it shows, one sentence; a chart names its unit."},
                                    "columns": {"type": "array", "items": {"type": "string"}, "description": "table: 2 to 6 column headings."},
                                    "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}},
                                             "description": "table: 2 to 12 rows, one cell per column."},
                                    "unit": {"type": "string", "description": "chart: the unit every bar shares, e.g. 'USD per 1M input tokens'."},
                                    "bars": {"type": "array", "description": "chart: 2 to 10 bars on one scale.",
                                             "items": {"type": "object", "required": ["label", "value"],
                                                       "properties": {"label": {"type": "string"}, "value": {"type": "number"}}}},
                                    "steps": {"type": "array", "items": {"type": "string"},
                                              "description": "diagram: 3 to 8 steps of a flow or sequence, each at most 12 words."},
                                },
                            }
                },
                "illustrations": {
                    "type": "array",
                    "description": "Exactly 4 AI-generated pictures, drawn together and cut apart. The FIRST opens the article (section 0) and pictures the post's central situation; the other three each picture one section's situation, in three different sections.",
                    "items": {"type": "object", "required": ["section", "scene", "alt", "caption"],
                              "properties": {
                                  "section": {"type": "integer", "description": "Index of the section it illustrates (0-based)."},
                                  "scene": {"type": "string", "description": "What the picture shows, 15 to 80 words: a concrete scene or visual metaphor. No text, numbers, logos, brands, product names, real people, screenshots or charts - and do not list these exclusions in the scene; the picture style already forbids them."},
                                  "alt": {"type": "string", "description": "Alt text, at most 125 characters, describing the picture."},
                                  "caption": {"type": "string", "description": "One short sentence tying the picture to the section."}}}},
                "embeds": {"type": "array",
                           "description": "The EMBED ONLY discussions shown as the original post, 1 to 4 when any exist, else empty.",
                           "items": {"type": "object", "required": ["discussion", "section", "caption"], "properties": {
                               "discussion": {"type": "integer", "description": "The DISCUSSION number from its header (1-based); must be marked EMBED ONLY."},
                               "section": {"type": "integer", "description": "Index (0-based) of the section that discusses this post."},
                               "caption": {"type": "string", "description": "One sentence in your own words: what this post reports and why it is here. No «quotes», no names."}}}},
                "faq": {"type": "array", "description": "1 to 3 questions people type into Google about this subject, each answered directly.",
                        "items": {"type": "object", "required": ["question", "answer"],
                                  "properties": {"question": {"type": "string", "description": "As a searcher would type it, ending with '?'."},
                                                 "answer": {"type": "string", "description": "40 to 90 words: a one-sentence direct answer, then support."}}}},
            },
        },
    },
}


def user_message(post, docs, facts) -> str:
    parts = [post["brief"], "", "FACT SHEET (registry list prices, as last polled from OpenRouter):",
             fact_lines(facts) or "- none", "", "DISCUSSIONS:"]
    embed_only = set(post.get("embed_only") or ())
    for i, d in enumerate(docs, 1):
        # WHERE IT WAS POSTED (re-reviewed 2026-10-13): a post names its
        # sources, and an embed-only platform is never quoted - so the writer
        # must know which is which before it writes a word.
        how = ("EMBED ONLY - never quote; describe it and list it in `embeds`" if d["source"] in embed_only
               else REPORTED_HOW if newsroom_style() == "reported" else "quote exactly in «»; the page credits it")
        parts += [f"\n<<<DISCUSSION {i} - posted on {platform_name(d['source'])} - {how}>>>", d["text"],
                  f"<<<END DISCUSSION {i}>>>"]
    parts.append("\nWrite the essay now by calling publish_essay.")
    return "\n".join(parts)


#: Wall-clock ceiling for one call. STREAMED, because a buffered OpenRouter
#: response sends keep-alive whitespace while it waits, which resets httpx's
#: read timeout - so a stalled call never times out. That happened to the first
#: run of this script (14 minutes, no answer, 2026-10-01) and is the same defect
#: `judge/extract/client.py` documents and fixes the same way.
#:
#: Raised to 1200 after the second run: OpenRouter routed Flash to a provider
#: generating ~20 tokens/s, and the call spent all 600s on 12,172 reasoning
#: tokens without writing a word (gen-1790831572-i5PfBK6kf3xuXT5sTLzO, $0.0010).
CALL_DEADLINE_S = 1200
MAX_OUTPUT_TOKENS = 24_000
#: The essay is the output; the reading is in the prompt. Low effort keeps the
#: reasoning phase from eating the deadline. Same model either way.
REASONING = {"effort": "low"}
#: Fastest provider serving the SAME model. The served-model check below still
#: refuses anything that is not GEN_MODEL.
PROVIDER = {"sort": "throughput"}


def call_model(key: str, base: str, messages: list[dict], tool: dict | None = None) -> dict:
    tool = tool or TOOL
    import time

    deadline = time.monotonic() + CALL_DEADLINE_S
    args, content, reasoning_chars = [], [], 0
    call_id = name = finish = served = provider = usage = None
    gen_id = None
    last_beat = 0
    with httpx.stream(
        "POST", f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": GEN_MODEL, "messages": messages, "tools": [tool],
              "tool_choice": {"type": "function", "function": {"name": "publish_essay"}},
              "max_tokens": MAX_OUTPUT_TOKENS, "stream": True,
              "stream_options": {"include_usage": True}, "usage": {"include": True},
              "reasoning": REASONING, "provider": PROVIDER,
              **({} if GEN_MODEL in NO_TEMPERATURE else {"temperature": TEMPERATURE})},
        timeout=httpx.Timeout(120.0, connect=10.0),
    ) as r:
        gen_id = r.headers.get("X-Generation-Id")
        if r.status_code != 200:
            r.read()
            err = ProviderTransient if r.status_code == 429 or r.status_code >= 500 else BuildError
            raise err(f"OpenRouter HTTP {r.status_code}: {r.text[:300]!r}")
        for line in r.iter_lines():
            if time.monotonic() > deadline:
                # Abandoned, not unanswered: the provider may still bill it, and
                # no usage has arrived yet - so the row is recorded UNPRICED.
                raise CallFailed(f"no complete answer within {CALL_DEADLINE_S}s "
                                 f"(generation {gen_id}); abandoned",
                                 {"served": served, "provider": provider, "usage": usage,
                                  "generation_id": gen_id})
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            chunk = json.loads(line[6:])
            if "error" in chunk:
                code = (chunk["error"] or {}).get("code") if isinstance(chunk["error"], dict) else None
                err = ProviderTransient if isinstance(code, int) and (code == 429 or code >= 500) else BuildError
                raise err(f"provider error mid-stream: {str(chunk['error'])[:300]}")
            gen_id = chunk.get("id") or gen_id
            served = chunk.get("model") or served
            provider = chunk.get("provider") or provider
            usage = chunk.get("usage") or usage
            for ch in chunk.get("choices") or []:
                d = ch.get("delta") or {}
                reasoning_chars += len(d.get("reasoning") or "")
                content.append(d.get("content") or "")
                for tc in d.get("tool_calls") or []:
                    call_id = tc.get("id") or call_id
                    fn = tc.get("function") or {}
                    name = fn.get("name") or name
                    args.append(fn.get("arguments") or "")
                finish = ch.get("finish_reason") or finish
            got = sum(map(len, args))
            # Reasoning counts as progress too: a long think is not a stall,
            # and the first run could not tell them apart.
            if got + reasoning_chars - last_beat >= 6000:
                last_beat = got + reasoning_chars
                print(f"    … {got:,} chars of essay, {reasoning_chars:,} chars of reasoning "
                      f"({provider or 'provider not yet named'})", flush=True)
    # The instruction was "call DeepSeek V4 Flash". A response from anything
    # else is refused rather than rendered.
    answered = {"served": served, "provider": provider, "usage": usage, "generation_id": gen_id}
    if served not in GEN_MODELS[GEN_MODEL]:
        raise CallFailed(f"asked for {GEN_MODEL}, OpenRouter served {served!r}; refusing the draw", answered)
    if finish == "length":
        raise CallFailed("generation stopped at max_tokens; the essay is truncated", answered)
    if not args:
        raise CallFailed(f"no tool call (finish_reason={finish!r})", answered)
    call = {"id": call_id or "call_0", "type": "function",
            "function": {"name": name or "publish_essay", "arguments": "".join(args)}}
    return {"message": {"role": "assistant", "content": "".join(content)}, "call": call,
            "served": served, "provider": provider, "usage": usage, "generation_id": gen_id}


# ── 3 · checks (code, never a model) ─────────────────────────────────────────

_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                       "–": "-", "—": "-", " ": " "})


def norm(s: str) -> str:
    # `**` and `__` are Markdown emphasis, not words. Measured 2026-10-01: a
    # migration guide failed six rounds quoting "all of the tokens ..." exactly,
    # because the source reads "**all** of the tokens ...". Folded on BOTH sides,
    # like whitespace and typographic quotes; a single `*` stays significant.
    s = s.replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s).translate(_FOLD)).strip()


GUILLEMET = re.compile(r"«([^»]+)»")
OTHER_QUOTE = re.compile(r"[\"“]([^\"“”]+)[\"”]")
NUMBER = re.compile(r"(?<![\w.$])\$?\d+(?:[.,]\d+)*%?")
BANNED = [
    # NARROWED 2026-10-01. The bare phrase failed a correct sentence six rounds
    # running ("handled according to the system's data policy"), and a check
    # that refuses correct text cannot be satisfied - the model had nothing to
    # fix. It now fires only when the object is an input or a reporter.
    (r"\baccording to (the |these |those |our |some |many |most )?(sources?|documents?|threads?|"
     r"discussions?|posts|reports?|material|data|practitioners|engineers|developers|users|teams|"
     r"commenters|benchmarks?)\b", "refers to its inputs ('according to …')"),
    # "(?! of)" added 2026-10-01: "obscure the source of failure" failed five
    # rounds running. An input is referred to as a thing, not "the source of X".
    # "THE POST" IS LEGAL (2026-10-13): it is how prose names one embedded post,
    # and "this post" names our own article. Plural "the posts" still reads as a
    # reading list. Six embed-mode runs failed on the singular.
    (r"\b(the|these|those|our) (sources?|documents?|threads?|discussions?|posts|material|excerpts?)\b"
     r"|\bthis (source|document|thread|discussion|material|excerpt)s?\b"
     r"(?! of\b)", "refers to its inputs"),
    # "WE READ" IS ALLOWED NOW, as retracing (2026-10-13): see RETRACE and
    # retrace_violations. What stays refused is naming the reading list itself
    # ("the threads", "the sources" - the two rules above) and counting it.
    # Found 2026-10-01 in the first GPT-6 Luna pass: "though the fact sheet
    # gives list rates" - the prompt's own section name, leaked into prose.
    # NOT "the prompt" or "the brief": in an essay about models those mean a
    # user's request, and the rule failed a correct sentence five rounds running
    # ("even when the prompt and model remain fixed", 2026-10-01).
    (r"\b(fact sheet|price sheet|supplied (sheet|list|data|figures|material|context|facts|prices)|"
     r"provided (text|context|material|sheet|facts)|(values|prices|figures|facts) provided here)\b",
     "refers to its inputs"),
    # Found 2026-10-01 in the first planned posts: "the registry list prices
    # supplied for Sonnet 5", "the supplied examples do not provide ...", "no hit
    # rate or cache semantics are supplied". Narrow on purpose: "users supplied
    # non-default settings" and "how much context is supplied" are ordinary
    # engineering prose and stay legal.
    (r"\bthe supplied \w+|\b(prices|figures|examples|values|rates|numbers|data) supplied\b"
     r"|\b(are|were) supplied\s*[.;,]", "refers to its inputs ('supplied')"),
    (r"\b(\d+|several|dozens of|a dozen|hundreds of|many|most|few) "
     r"(developers|engineers|users|people|reports|quotes|posts|threads|respondents|teams|discussions|"
     r"articles|comments)\b",
     "counts people or reports"),
    (r"\b(corpus|dataset|polarity|sentiment|telemetry|board entr)", "internal telemetry vocabulary"),
    (r"\b\d+(\.\d+)?\s*(/|out of)\s*(10|100)\b", "a score out of 10 or 100"),
    (r"\bdiscussion \d+\b", "names a discussion by number"),
    # PLATFORM NAMES ARE ALLOWED IN POSTS (re-reviewed 2026-10-13, approved by
    # the MD; contract/publication.yaml `derived_posts.embed_only`). What stays
    # refused is what the embed and the source list show instead: handles,
    # subreddits and links.
    (r"\bu/\w+|\br/\w+|(?<![\w.])@\w{2,}|https?://|\bx\.com/|\breddit\.com/",
     "writes a handle, subreddit or link - the embed and the source list show those"),
    # The writer narrating the page's own rules (embed-mode trial, 2026-10-13:
    # "We cannot quote that embed-only discussion").
    (r"\bembed[- ]only\b|\b(cannot|can't|not allowed to|not permitted to) quote\b",
     "talks about the page's quoting rules - just describe the post and name the platform"),
    # FIGURES IN WORDS BYPASS THE NUMBER CHECK. The first passing Opus draft
    # (2026-10-01) wrote "eleven percent", "forty-three percent" and "tripling
    # the effective cost" - the last one invented. Digits only, so every figure
    # is checkable; one to ten stay legal as ordinary prose.
    (r"\b(eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|"
     r"forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)\b", "a figure written in words - use digits"),
    (r"\b(one|two|three|four|five|six|seven|eight|nine|ten)[- ](percent|times)\b",
     "a figure written in words - use digits"),
    (r"\b(doubl|tripl|quadrupl)(e|es|ed|ing)\b|\b\d+(\.\d+)?\s*[x×](?![\w])",
     "a ratio or multiple - state the figures the discussion gives instead of computing one"),
    # NARROWED 2026-10-01: the bare adverb failed "deliberately" used of the
    # reader's own design choices. Intent is only a defect when a vendor holds it.
    (r"\b(anthropic|openai|deepseek|google|moonshot|alibaba|qwen)\b[^.]{0,60}\b(consciously|deliberately|"
     r"intentionally|on purpose)\b|\b(anthropic|openai|deepseek|google) (intended|decided|chose|wanted|"
     r"appears to have (made|chosen|decided))\b", "attributes intent to a vendor"),
]

#: A sentence that credits practitioners must carry their words. The first Opus
#: draft invented "one team's postmortem found that a single refused request
#: could burn through multiple retries ... tripling the effective cost"; under
#: this rule that sentence needs a «verbatim» fragment, and there is none.
ATTRIBUTION = re.compile(
    r"\b(one|another|some|several) (engineer|team|user|developer|practitioner|partner|builder)s?\b"
    r"|\b(practitioners|users|teams|engineers|developers|builders) (report|reported|describe|described|"
    r"found|note|noted|say|said|observe|observed|complain|complained|put it)\b|\bpostmortem\b"
    # Added 2026-10-01: the first Luna compare draft wrote "A practitioner
    # described using Opus at high effort ..." and "Another used Opus to plan
    # ..." with no quote. "a team" alone stays out (it failed "the change a
    # team can make"), so the singular forms need a reporting verb nearby.
    r"|\b(a|an|another) (practitioner|engineer|developer|builder|commenter)\b[^.]{0,50}"
    r"\b(described|reported|found|noted|said|wrote|observed|complained|used|recommended)\b"
    r"|\bAnother (used|described|reported|found|noted|said|wrote|recommended)\b", re.I)
_QMARK = "\u2063Q\u2063"


def prose_fields(essay: dict):
    """(path, text) for every field a reader sees as prose. Code is excluded."""
    for k in ("title", "dek", "description", "tldr"):
        yield k, essay.get(k, "")
    for i, kw in enumerate(essay.get("keywords", [])):
        yield f"keywords[{i}]", kw
    for i, s in enumerate(essay.get("sections", [])):
        yield f"sections[{i}].heading", s.get("heading", "")
        for j, p in enumerate(s.get("paragraphs", [])):
            yield f"sections[{i}].paragraphs[{j}]", p
        if has_code(s):
            yield f"sections[{i}].code.label", s["code"].get("label", "")
        # A GUIDE'S COPIED CODE IS NOT PROSE; ITS LABEL IS (2026-10-30).
        for j, sn in enumerate(s.get("snippets") or []):
            yield f"sections[{i}].snippets[{j}].label", (sn or {}).get("label", "") if isinstance(sn, dict) else ""
    m = essay.get("scenario_matrix", {})
    yield "scenario_matrix.title", m.get("title", "")
    for i, r in enumerate(m.get("rows", [])):
        for k in ("scenario", "tradeoff", "mitigation", "route"):
            yield f"scenario_matrix.rows[{i}].{k}", r.get(k, "")
    t = essay.get("decision_tree", {})
    yield "decision_tree.question", t.get("question", "")
    for i, b in enumerate(t.get("branches", [])):
        for k in ("condition", "outcome", "route"):
            yield f"decision_tree.branches[{i}].{k}", b.get(k, "")
    for i, d in enumerate(essay.get("decisions", [])):
        yield f"decisions[{i}]", d
    for i, vis in enumerate(essay.get("visuals") or []):
        vis = vis or {}
        yield f"visuals[{i}].caption", vis.get("caption", "")
        for c, col in enumerate(vis.get("columns") or []):
            yield f"visuals[{i}].columns[{c}]", col
        for r, row in enumerate(vis.get("rows") or []):
            for c, cell in enumerate(row or []):
                yield f"visuals[{i}].rows[{r}][{c}]", cell
        for b, bar in enumerate(vis.get("bars") or []):
            yield f"visuals[{i}].bars[{b}].label", (bar or {}).get("label", "")
        for st, step in enumerate(vis.get("steps") or []):
            yield f"visuals[{i}].steps[{st}]", step
    for i, il in enumerate(essay.get("illustrations") or []):
        yield f"illustrations[{i}].caption", (il or {}).get("caption", "")
        yield f"illustrations[{i}].alt", (il or {}).get("alt", "")
    for i, fg in enumerate(essay.get("figures") or []):
        fg = fg if isinstance(fg, dict) else {}
        yield f"figures[{i}].caption", fg.get("caption", "")
        yield f"figures[{i}].alt", fg.get("alt", "")
        # THE WORDS DRAWN IN THE FIGURE are checked like any sentence: a number
        # in a label must be in a source, exactly as in a paragraph.
        yield f"figures[{i}].svg", fg.get("_words", "")
    for i, qa in enumerate(essay.get("faq") or []):
        yield f"faq[{i}].question", (qa or {}).get("question", "")
        yield f"faq[{i}].answer", (qa or {}).get("answer", "")
    for key, sp in SPECIALS.items():
        for i, it in enumerate(essay.get(key) or []):
            for f in sp["prose"]:
                val = (it or {}).get(f, "")
                if isinstance(val, list):  # a quiz's options: each one is prose
                    for k, x in enumerate(val):
                        yield f"{key}[{i}].{f}[{k}]", str(x)
                else:
                    yield f"{key}[{i}].{f}", val


def has_code(section: dict) -> bool:
    """A section carries an example only if the example has code in it.

    Measured 2026-10-01: GPT-6 Luna fills the optional `code` field with an
    empty object on most sections, and three pages shipped 5 empty
    "Illustrative" boxes each. An empty object is the model saying "no example
    here"; the requirement that SOME section has a real one is still checked.
    """
    # A MALFORMED CODE FIELD IS NOT CODE (2026-10-13): Gemma 4 26B sent a list
    # here and the check crashed, ending the run on its first draft. The shape
    # is refused as a violation in check() so the model is asked to repair it.
    code = section.get("code")
    return isinstance(code, dict) and bool(str(code.get("source") or "").strip())


def words_in(essay: dict) -> int:
    return sum(len(GUILLEMET.sub(r"\1", p).split())
               for s in essay.get("sections", []) for p in s.get("paragraphs", []))


#: The three original posts' structure. A planned post carries its format's.
LEGACY_RULES = {"sections": (5, 7), "matrix": True, "tree": True, "code": (1, 99), "words": (MIN_WORDS, 2800),
                "voices": 3, "retrace": 1}


# ── the reported style (2026-10-20, anooj) ──────────────────────────────────
#
# A post is REPORTED: the writer tells what sources found in their own words,
# cites each with a reference number like [3], and lists the references at the
# end. A source's own words appear only as ONE WHOLE SENTENCE in a highlight
# box (never a fragment), and Reddit and X only as their own embeds. The rules
# and their thresholds are blog_rules.yaml; the checks below read them there.

NEWSROOM_FILE = ROOT / "blog_rules.yaml"
#: A reference marker: [3], or [2, 5] for two sources. NEVER RIGHT AFTER A
#: WORD, `]` OR `)`: `choices[0]` and `x[1][2]` are indexes in a backticked
#: name, and reading them as marks refused a guide and would have renumbered
#: the code at export (2026-10-30). 0 of 249 essays had a prose mark glued to
#: a word that day.
REF = re.compile(r"(?<![\w\])])\[(\d+(?:\s*,\s*\d+)*)\]")
#: What may follow a paragraph's one reference mark: its closing punctuation.
END_OF_UNIT = re.compile(r"[.!?:;)\"'”’]*\s*$")
#: The limits blog_rules.yaml must state; none is defaulted (rule 12).
NEWSROOM_LIMITS = ("sentence_average_words", "sentence_max_words", "whether_max_per_post",
                   "paragraph_max_sentences", "copied_run_words", "highlight_min_words",
                   "highlight_max_words", "highlights_max_per_post")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.\-/+%$]*")


def newsroom() -> dict:
    """blog_rules.yaml, checked: a missing limit raises rather than defaults."""
    if not NEWSROOM_FILE.exists():
        raise BuildError(f"{NEWSROOM_FILE.name} is missing: the newsroom rules are the writer's brief")
    cfg = yaml.safe_load(NEWSROOM_FILE.read_text(encoding="utf-8")) or {}
    limits = cfg.get("limits") or {}
    missing = [k for k in NEWSROOM_LIMITS if not isinstance(limits.get(k), int)]
    if missing:
        raise BuildError(f"{NEWSROOM_FILE.name}: limits missing or not a whole number: {', '.join(missing)}")
    return cfg


def newsroom_style() -> str:
    return str(newsroom().get("style") or "quoted")


def newsroom_rules_text(cfg: dict | None = None) -> str:
    """The rules as the writer reads them, thresholds filled in."""
    cfg = cfg or newsroom()
    lim = cfg["limits"]
    out = ["NEWSROOM RULES - every post follows these; the code-checked ones are checked when the post is "
           "ingested, and a post that breaks one is refused."]
    for sec in cfg.get("sections") or []:
        out.append(f"\n{sec['name'].upper()}")
        for r in sec.get("rules") or []:
            detail = " ".join(str(r.get("detail") or "").split()).format(**lim)
            out.append(f"- {r['rule']} {detail}")
    return "\n".join(out)


REPORTED_HOW = ("cite it as [n] in your own words; one whole sentence from it may go in `highlights`")
REPORTED_WRITING = """HOW TO WRITE THIS POST (the reported style):
- Write every sentence in your own words. Never put a fragment of a source's sentence in «» or quotation marks.
- Cite once per paragraph: end each paragraph that reports something with ONE mark listing every source it drew on, before the final full stop: "... moved batch jobs off it after the price change [2]." Two sources: [2, 5]. No marks inside the paragraph. The number is the DISCUSSION or SOURCE number below.
- A Reddit or X discussion (EMBED ONLY) is never cited with a number and never quoted: describe it in your own words, name the platform in the sentence ("a Reddit poster reported ..."), and list it in `embeds`.
- When a source's exact words matter, put ONE WHOLE SENTENCE from it in `highlights`: {"section": <0-based section index>, "discussion": <number>, "text": "<the sentence, copied exactly, start to full stop>"}. Not from an EMBED ONLY discussion.
- Leave `pull_quote` out; highlights replace it."""


def reported_system(system: str) -> str:
    """A system prompt with its quoting instructions replaced by the newsroom rules.

    The quoted style's bullets that ask for «verbatim» fragments, pull quotes or
    a number of quoted voices are dropped - left in, they contradict the rules
    below them line by line."""
    keep = [ln for ln in system.splitlines()
            if "«" not in ln and "pull quote" not in ln.lower() and "verbatim" not in ln.lower()]
    return "\n".join(keep).rstrip() + "\n\n" + REPORTED_WRITING + "\n\n" + newsroom_rules_text()


def reported_schema(params: dict) -> dict:
    """The output schema for the reported style: `highlights` in, `pull_quote` out."""
    p = json.loads(json.dumps(params))
    sec = p["properties"]["sections"]["items"]["properties"]
    sec.pop("pull_quote", None)
    sec["paragraphs"]["description"] = ("Plain text in your own words. `backticks` for code, **bold** sparingly, "
                                        "one [n] or [n, m] at the END of each paragraph that reports, listing every source "
                                        "it used (n = discussion or source number). No marks mid-paragraph. No «».")
    p["properties"]["highlights"] = {
        "type": "array", "description": "0 to 2 whole sentences, each copied exactly from one source.",
        "items": {"type": "object", "required": ["section", "discussion", "text"],
                  "properties": {"section": {"type": "integer", "description": "0-based section index"},
                                 "discussion": {"type": "integer", "description": "the source's number"},
                                 "text": {"type": "string", "description": "one whole sentence, word for word"}}}}
    return p


def _sentences(text: str) -> list[str]:
    """Sentences of prose: references and code removed; "5.5" and "e.g." do not end one."""
    t = REF.sub("", re.sub(r"`[^`]*`", "x", text))
    t = re.sub(r"\b(e\.g|i\.e|vs|etc|approx)\.", r"\1", t, flags=re.I)
    return [s.strip() for s in re.split(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(]?[A-Z0-9])", t) if s.strip()]


def _words(s: str) -> list[str]:
    return _WORD.findall(s)


def _shingles(text: str, n: int) -> set[tuple[str, ...]]:
    w = [x.lower().strip(".,;:!?'\"()") for x in _words(text)]
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def _whole_sentence_in(text: str, doc: str) -> bool:
    """Is `text` one whole sentence of `doc`, word for word: it starts where a
    sentence of the source starts and ends where that sentence ends?"""
    t = norm(text)
    if not t or not re.search(r"[.!?][\"'”’)]?$", t) or not (t[0].isupper() or t[0].isdigit()):
        return False
    # Two readings of the source. `norm` folds every newline into a space, so in
    # the flat one a sentence opening a line under a title with no full stop
    # (an abstract under its heading) has a title word before it, and it was
    # refused - measured 2026-10-20 on the computer-use pack's source 1. The
    # per-line reading keeps the line starts; the flat one finds a sentence
    # that wraps across lines.
    flat = norm(doc)
    lines = "\n".join(norm(line) for line in doc.splitlines())
    for d in (flat, lines):
        start = 0
        while (i := d.find(t, start)) >= 0:
            before = d[:i].rstrip(" ")
            if not before or before[-1] in ".!?:\n\"'”’)":
                return True
            start = i + 1
    return False


def reported_violations(essay: dict, doc_texts: list[str], doc_sources: list[str],
                        embed_only: tuple[str, ...], facts_text: str = "", need_refs: int = 1,
                        cfg: dict | None = None) -> list[str]:
    """Every code-checked newsroom rule a reported post must pass (blog_rules.yaml)."""
    lim = (cfg or newsroom())["limits"]
    v: list[str] = []
    n_docs = len(doc_texts)
    embedded = {i + 1 for i, s in enumerate(doc_sources) if s in embed_only}
    embed_platforms = {platform_name(doc_sources[e["discussion"] - 1]).lower()
                       for e in essay.get("embeds") or [] if isinstance(e, dict)
                       and isinstance(e.get("discussion"), int) and 1 <= e["discussion"] <= n_docs}
    run = lim["copied_run_words"]
    copied = set()
    for t in doc_texts:
        copied |= _shingles(t, run)
    cited: set[int] = set()
    all_prose = []
    for path, text in prose_fields(essay):
        if not text:
            continue
        all_prose.append(text)
        for frag in GUILLEMET.findall(text):
            v.append(f"own-words: {path}: «{frag[:70]}» is a partial quote - report it in your own words, "
                     "or give the whole sentence as a highlight")
        marks = list(REF.finditer(text))
        # CITE ONCE, AT THE END (2026-10-20): a number after every sentence
        # read as clutter on the page, so a paragraph carries one mark, last,
        # listing every source it drew on.
        if len(marks) > 1 or (marks and not END_OF_UNIT.match(text[marks[-1].end():])):
            v.append(f"cite-once-per-paragraph: {path}: {len(marks)} reference mark(s)"
                     f"{'' if len(marks) > 1 else ' not at the end'} - give ONE mark at the end "
                     "of the paragraph listing every source it used, like [2] or [2, 5]")
        for m in marks:
            for n in (int(x) for x in m.group(1).split(",")):
                if not 1 <= n <= n_docs:
                    v.append(f"reference-every-claim: {path}: [{n}] is not a source number (1 to {n_docs})")
                elif n in embedded:
                    v.append(f"reddit-x-embedded: {path}: [{n}] cites a {platform_name(doc_sources[n - 1])} "
                             "post - those are embedded, never cited; name the platform in the sentence instead")
                else:
                    cited.add(n)
        hit = _shingles(text, run) & copied
        if hit:
            v.append(f"no-copied-runs: {path}: {run}+ words copied from a source: "
                     f"«{' '.join(next(iter(hit)))}» - rewrite it in your own words")
        # The paragraph's one mark covers every claim in it; a paragraph that
        # credits a source and carries no mark at all is the violation.
        for sent in re.split(r"(?<=[.!?])\s+", text) if not marks else ():
            m = ATTRIBUTION.search(sent)
            if m and not any(names_platform(sent, p) for p in embed_platforms):
                v.append(f"reference-every-claim: {path}: credits a source ({m.group(0)!r}) without a "
                         f"reference number: {sent[:110]!r}")
    for i, s in enumerate(essay.get("sections") or []):
        if s.get("pull_quote"):
            v.append(f"whole-sentence-highlights: sections[{i}].pull_quote: pull quotes are gone - give a "
                     "whole sentence in `highlights` instead")
        paras = s.get("paragraphs") or []
        if paras and not any(REF.search(p) for p in paras) and not any(
                isinstance(e, dict) and e.get("section") == i for e in essay.get("embeds") or []):
            v.append(f"reference-every-claim: sections[{i}] cites no source - every section reports something")
        for j, p in enumerate(paras):
            if not REF.search(p):
                for num in NUMBER.findall(REF.sub("", p)):
                    bare = num.strip("$%").replace(",", "")
                    in_docs = any(re.search(rf"(?<![\d.]){re.escape(bare)}(?![\d])", t) for t in doc_texts)
                    in_facts = re.search(rf"(?<![\d.]){re.escape(bare)}(?![\d])", facts_text)
                    if in_docs and not in_facts and len(bare.strip(".")) > 1:
                        v.append(f"reference-every-claim: sections[{i}].paragraphs[{j}]: the figure {num} "
                                 "comes from a source - cite it")
                        break
            if len(_sentences(p)) > lim["paragraph_max_sentences"]:
                v.append(f"short-paragraphs: sections[{i}].paragraphs[{j}] has {len(_sentences(p))} sentences; "
                         f"at most {lim['paragraph_max_sentences']}")
    eligible = n_docs - len(embedded)
    floor = min(need_refs, eligible)
    if len(cited) < floor:
        v.append(f"reference-every-claim: cites {len(cited)} source(s); report from at least {floor}")
    hl = essay.get("highlights") or []
    if len(hl) > lim["highlights_max_per_post"]:
        v.append(f"whole-sentence-highlights: {len(hl)} highlights; at most {lim['highlights_max_per_post']}")
    for k, h in enumerate(hl):
        n, text, sec = (h or {}).get("discussion"), str((h or {}).get("text") or ""), (h or {}).get("section")
        if not isinstance(n, int) or not 1 <= n <= n_docs:
            v.append(f"whole-sentence-highlights: highlights[{k}].discussion {n!r} is not a source number")
            continue
        if n in embedded:
            v.append(f"whole-sentence-highlights: highlights[{k}] is from {platform_name(doc_sources[n - 1])}, "
                     "which is embedded, never quoted")
        if not isinstance(sec, int) or not 0 <= sec < len(essay.get("sections") or []):
            v.append(f"whole-sentence-highlights: highlights[{k}].section {sec!r} is not a section index")
        nw = len(_words(text))
        if not lim["highlight_min_words"] <= nw <= lim["highlight_max_words"]:
            v.append(f"whole-sentence-highlights: highlights[{k}] has {nw} words; "
                     f"{lim['highlight_min_words']} to {lim['highlight_max_words']}")
        if not _whole_sentence_in(text, doc_texts[n - 1]):
            v.append(f"whole-sentence-highlights: highlights[{k}] is not one whole sentence of source {n}, "
                     f"word for word, start to full stop: {text[:90]!r}")
    body = [p for s in essay.get("sections") or [] for p in s.get("paragraphs") or []]
    body += [str(qa.get("answer") or "") for qa in essay.get("faq") or []]
    body += [essay.get("dek", ""), essay.get("tldr", "")]
    sents = [s for p in body for s in _sentences(p)]
    if sents:
        avg = sum(len(_words(s)) for s in sents) / len(sents)
        if avg > lim["sentence_average_words"]:
            v.append(f"short-sentences: sentences average {avg:.1f} words; at most "
                     f"{lim['sentence_average_words']}")
        for s in sents:
            if len(_words(s)) > lim["sentence_max_words"]:
                v.append(f"short-sentences: a {len(_words(s))}-word sentence (at most "
                         f"{lim['sentence_max_words']}): {s[:120]!r}")
    n_whether = sum(len(re.findall(r"\bwhether\b", t, re.I)) for t in all_prose)
    if n_whether > lim["whether_max_per_post"]:
        v.append(f"whether-sparingly: \"whether\" appears {n_whether} times; at most "
                 f"{lim['whether_max_per_post']}")
    return v


def check(essay: dict, context: str, rules: dict | None = None, experiences: str = "",
          seo: dict | None = None, doc_texts: list[str] | None = None,
          doc_sources: list[str] | None = None, embed_only: tuple[str, ...] = (),
          facts_text: str = "") -> list[str]:
    rules = rules or LEGACY_RULES
    # THE REPORTED STYLE (2026-10-20, blog_rules.yaml): the quote rules below
    # step aside - a «fragment» is itself a violation there - and
    # reported_violations checks the newsroom rules instead.
    reported = rules.get("style") == "reported"
    # EMBEDDED POSTS ARE THEIR AUTHORS' WORDS ON THE PAGE. Which platforms are
    # embedded decides which credits need no «» (the credit rule and the embed
    # rule fought for nine repairs running until this, 2026-10-13).
    embeds = essay.get("embeds") or []
    embedded_platforms = set()
    if doc_sources:
        for e in embeds:
            n = e.get("discussion") if isinstance(e, dict) else None
            if isinstance(n, int) and 1 <= n <= len(doc_sources) and doc_sources[n - 1] in embed_only:
                embedded_platforms.add(platform_name(doc_sources[n - 1]).lower())
    ctx = norm(context)
    # FIGURES MAY COME FROM OUR OWN NOTES; QUOTES MAY NOT. A WHAT WE TRIED note is
    # our record, not an engineer's words, so it joins the number check and never
    # the «verbatim» check - a quote must still be found in a discussion.
    exp = norm(experiences)
    ctx_nums = re.sub(r"(?<=\d),(?=\d{3})", "", ctx + "\n" + exp)
    v: list[str] = []

    def verbatim(path, frag):
        f = norm(frag)
        if f in ctx:
            return
        # THE RULE DOES NOT LOOSEN; THE REFUSAL GETS PRECISE. Measured
        # 2026-10-01: Flash missed the same quote three rounds running because
        # it wrote "it has" for the source's "It has", and "not verbatim" gave
        # it nothing to correct. Each hint names the source's exact text.
        hint = "copy it exactly or drop it"
        if exp and f.lower().rstrip(".,;:!?") in exp.lower():
            # OUR OWN NOTE, QUOTED AS IF AN ENGINEER SAID IT (2026-10-13): held
            # a draft for five repairs under the generic hint.
            hint = ("that is a WHAT WE TRIED note - our own record, not an engineer's words; "
                    "retell it in plain words without «»")
        elif f.rstrip(".,;:!?") in ctx:
            hint = "the source has no trailing punctuation there — end the fragment where the source does"
        elif (i := ctx.lower().find(f.lower())) >= 0:
            hint = f"capitalisation differs — the source reads «{ctx[i:i + len(f)]}»"
        else:
            words = f.split()
            for n in range(len(words) - 1, 3, -1):
                head = " ".join(words[:n])
                if head in ctx:
                    hint = f"the source diverges after «{head}» — end the fragment there or copy what follows exactly"
                    break
        v.append(f"{path}: «{frag[:90]}» is not verbatim in any discussion — {hint}")

    # WRITER HABITS OVER THE WHOLE POST (contract/writer_habits.yaml `capped`,
    # slop audit 2026-12-23): 'in our view' is counted across every prose field.
    v += [f"post: {w}" for w in wh.piece_problems([t for _p, t in prose_fields(essay)])]
    for path, text in prose_fields(essay):
        for frag in ([] if reported else GUILLEMET.findall(text)):
            verbatim(path, frag)
        for span in OTHER_QUOTE.findall(GUILLEMET.sub("", text)):
            if len(span.split()) >= 3:
                v.append(f"{path}: quotation marks around \"{span[:70]}\" — use «» with exact words, or remove the marks")
        for num in NUMBER.findall(REF.sub("", GUILLEMET.sub("", text))):
            bare = num.strip("$%").replace(",", "")
            if not re.search(rf"(?<![\d.]){re.escape(bare)}(?![\d])", ctx_nums):
                v.append(f"{path}: the number {num} appears in no discussion and not in the fact sheet")
        for pat, why in BANNED:
            if why.startswith("a ratio or multiple"):
                # A MULTIPLE THE SOURCES STATE IS A FIGURE, NOT ARITHMETIC.
                # Measured 2026-10-05: a cost teardown failed six rounds on
                # "0.1×" and "1.25×", which the source states verbatim ("Cache
                # read tokens - 0.1×"). Only a multiple absent from the sources
                # is refused - the same test every other number gets.
                for m in re.finditer(pat, text, re.I):
                    num = re.match(r"\s*([\d.]+)", m.group(0))
                    if num and re.search(rf"(?<![\d.]){re.escape(num.group(1))}\s*[x×]", ctx_nums, re.I):
                        continue
                    v.append(f"{path}: {why}: {m.group(0)!r}")
                continue
            m = re.search(pat, text, re.I)
            if m:
                v.append(f"{path}: {why}: {m.group(0)!r}")
        # WRITER HABITS (contract/writer_habits.yaml; writing handover,
        # 2026-12-22): one list for posts and news reports. Text inside «» is a
        # source's and is not read.
        for why in (wh.title_problems(text) if path == "title" else wh.prose_problems(text)):
            v.append(f"{path}: {why}")
        if path != "title":
            v += [f"{path}: advice: {why}" for why in wh.advisory_problems(text)]
        for sent in re.split(r"(?<=[.!?])\s+", GUILLEMET.sub(_QMARK, text)):
            m = ATTRIBUTION.search(sent)
            if m and embedded_platforms and any(names_platform(sent, p) for p in embedded_platforms):
                m = None
            if m and _QMARK not in sent and not reported:
                # NAME THE WAY OUT OF THE OTHER RULE TOO. Measured 2026-10-13:
                # in 10 Luna runs that failed the embed rule, the quote often
                # arrived as the "fix" for this one - a sentence describing an
                # embedded post, refused here, quoted, refused there.
                out = ("; if it describes an EMBED ONLY post, do not quote it - name its platform in this "
                       "sentence instead ('a Reddit poster', 'one engineer on X')" if embedded_platforms else "")
                v.append(f"{path}: credits practitioners ({m.group(0)!r}) without a «verbatim» fragment "
                         f"in the same sentence{out}: {sent[:110]!r}")
            if (e := experience_unanchored(sent, exp)):
                v.append(f"{path}: {e}: {sent[:110]!r}")
    secs = essay.get("sections", [])
    for i, s in enumerate(secs):
        if "code" in s and s["code"] not in (None, {}) and not isinstance(s["code"], dict):
            v.append(f"sections[{i}].code: must be one object with `label` and `source`, not a "
                     f"{type(s['code']).__name__}; give at most one example here")
        if s.get("pull_quote") and not reported:
            verbatim(f"sections[{i}].pull_quote", s["pull_quote"])
        plo, phi = rules.get("per_section", (3, 99))
        n_par = len(s.get("paragraphs", []))
        if not plo <= n_par <= phi:
            v.append(f"sections[{i}]: needs {plo} to {phi} paragraphs, has {n_par}")
    lo, hi = rules["sections"]
    if not lo <= len(secs) <= hi:
        v.append(f"needs {lo} to {hi} sections, has {len(secs)}")
    if rules["matrix"] and not 5 <= len(essay.get("scenario_matrix", {}).get("rows", [])) <= 8:
        v.append("scenario_matrix needs 5 to 8 rows")
    if rules["tree"] and not 3 <= len(essay.get("decision_tree", {}).get("branches", [])) <= 5:
        v.append("decision_tree needs 3 to 5 branches")
    n_code = sum(has_code(s) for s in secs)
    clo, chi = rules["code"]
    if n_code < clo:
        v.append(f"needs at least {clo} code or configuration example(s), has {n_code}")
    if n_code > chi:
        v.append(f"at most {chi} code example(s) for this format, has {n_code}")
    for i, s in enumerate(secs):
        if has_code(s) and not (s["code"].get("label") or "").strip():
            v.append(f"sections[{i}].code: needs a label saying what the example shows")
    wlo, whi = rules["words"]
    # READING LENGTH, AS THE PAGE COUNTS IT (2026-10-13): body, short answer,
    # FAQ and the words in tables, charts and diagrams - everything views.js
    # counts for "N min read". The ask was an 8 to 15 minute read, not a body
    # of 1,850 words; counting the body alone held a 9-minute post at "1,531".
    if (w := reading_words(essay)) < wlo:
        v.append(f"the post reads as {w} words (~{max(1, round(w / 230))} min); write {wlo:,} to {whi:,} "
                 "- mostly by deepening the sections, not by adding visuals")
    if "para_words" in rules:
        v += _distinctiveness(essay, rules)
    if rules.get("titles"):
        v += title_violations(essay.get("title", ""), rules)
    if "visuals" in rules:
        v += visual_violations(essay, rules["visuals"], ctx_nums)
        if rules.get("figures"):
            n_sec = len(essay.get("sections") or [])
            pics = essay.get("pictures")
            if pics is not None:
                v += picture_violations(essay, n_sec, picture_settings())
            v += figure_violations(essay, n_sec, tuple(rules["figures"]),
                                   picture_cover=isinstance(pics, list) and bool(pics))
        else:
            v += illustration_violations(essay, len(essay.get("sections") or []))
    if essay.get("pictures") is not None and not ("visuals" in rules and rules.get("figures")):
        # Drawn only for a format with `figures` (ingest), so anywhere else they
        # would be silently dropped (#734 review).
        v.append("pictures: this format takes no pictures - only a format with `figures` does")
    if seo:
        v += seo_violations(essay, seo)
    # FAQ QUESTIONS ALREADY ANSWERED ON THIS SUBJECT (2026-10-30): set by the planner.
    v += faq_violations(essay.get("faq") or [], set(rules.get("taken_faq") or ()))
    if rules.get("guide") and not doc_texts:
        # A guide's code check needs the sources' texts; without them it would
        # pass by having nothing to compare (rule 12).
        v.append("guide: the official sources' texts were not given to the check; nothing can be verified")
    if doc_texts:
        embedded = set()
        if doc_sources:
            v += embed_violations(essay, doc_texts, doc_sources, embed_only,
                                  allowed=EMBEDS_PER_GUIDE if rules.get("guide") else EMBEDS_PER_POST)
            embedded = {e["discussion"] - 1 for e in embeds
                        if isinstance(e, dict) and isinstance(e.get("discussion"), int)}
        # HOW MANY VOICES, AND HOW MUCH RETRACING, IS THE FORMAT'S (2026-10-16):
        # an explainer written from one post cannot quote three. A rules dict
        # built before the keys existed carries the floors every format had.
        # A GUIDE'S CODE IS COPIED, NEVER WRITTEN (2026-10-30, Guides phase B).
        if rules.get("guide"):
            v += guide_violations(essay, doc_texts, rules)
        if reported:
            v += reported_violations(essay, doc_texts, doc_sources or [], embed_only, facts_text,
                                     need_refs=rules.get("voices", LEGACY_RULES["voices"]))
            return v
        v += voices_violations(essay, doc_texts, need=rules.get("voices", LEGACY_RULES["voices"]),
                               embedded=embedded)
        v += retrace_violations(essay, min_count=rules.get("retrace", LEGACY_RULES["retrace"]),
                                exempt_sections={e.get("section") for e in embeds if isinstance(e, dict)},
                                embedded_platforms=embedded_platforms)
    return v


#: How many posts one essay may embed. Configuration beside the prompt that
#: names it, like ILLUSTRATIONS_PER_POST.
EMBEDS_PER_POST = (1, 4)
#: A GUIDE MAY EMBED NONE (2026-12-25). Its steps rest on the official sources,
#: and its reports are matched loosely to one narrow task, so the only Reddit or
#: X posts in a pack can be about something else. The floor of one made writers
#: embed them anyway: they flagged 6 of the 30 guides written on 2026-12-25.
EMBEDS_PER_GUIDE = (0, 4)


def embed_violations(essay: dict, doc_texts: list[str], doc_sources: list[str],
                     embed_only: tuple[str, ...], allowed: tuple[int, int] = EMBEDS_PER_POST) -> list[str]:
    """Embed-only platforms are never quoted, and only they are embedded.

    Re-reviewed 2026-10-13 (contract/publication.yaml `derived_posts.embed_only`).
    A quote that appears ONLY in embed-only discussions is refused, with the
    section that already embeds the post named so the writer knows the fix.
    """
    texts = [norm(t) for t in doc_texts]
    embeds = [e for e in essay.get("embeds") or [] if isinstance(e, dict)]
    v: list[str] = []

    def place(path, frag):
        f = norm(frag)
        hit = [i for i, t in enumerate(texts) if f in t]
        if hit and all(doc_sources[i] in embed_only for i in hit):
            n = hit[0] + 1
            plat = platform_name(doc_sources[n - 1])
            at = [e.get("section") for e in embeds if e.get("discussion") == n]
            fix = (f"it is embedded in section {at[0]}, so here remove the «» and say what that {plat} "
                   "poster reported in your own words" if at else
                   f"say what the poster reported in your own words and add discussion {n} to embeds")
            # The second half stops the swap back: naming the platform is what
            # credits an embedded poster, so the credit rule needs no «» here.
            v.append(f"{path}: «{frag[:70]}» copies the words of a {plat} post (discussion {n}). "
                     f"{plat} posts are never quoted: {fix}. Keep '{plat}' in that sentence "
                     f"(e.g. 'a {plat} poster reported ...') - that credits them, no «» needed")

    for path, t in prose_fields(essay):
        for frag in GUILLEMET.findall(t):
            place(path, frag)
    for i, s in enumerate(essay.get("sections") or []):
        if s.get("pull_quote"):
            place(f"sections[{i}].pull_quote", s["pull_quote"])
    n_sec = len(essay.get("sections") or [])
    lo, hi = allowed
    eligible = [str(i + 1) for i, src in enumerate(doc_sources) if src in embed_only]
    if eligible and not lo <= len(embeds) <= hi:
        v.append(f"embeds: {len(embeds)}; embed {lo} to {hi} of the EMBED ONLY discussions ({', '.join(eligible)})")
    if not eligible and embeds:
        v.append("embeds: no discussion here is EMBED ONLY, so embeds must be empty")
    seen = set()
    for k, e in enumerate(embeds):
        n, sec, cap = e.get("discussion"), e.get("section"), e.get("caption") or ""
        if not isinstance(n, int) or not 1 <= n <= len(doc_sources):
            v.append(f"embeds[{k}].discussion: {n!r} is not a discussion number")
            continue
        if doc_sources[n - 1] not in embed_only:
            v.append(f"embeds[{k}]: discussion {n} is from {platform_name(doc_sources[n - 1])}, which is quoted, "
                     "not embedded")
        if n in seen:
            v.append(f"embeds[{k}]: discussion {n} is embedded twice")
        seen.add(n)
        if not isinstance(sec, int) or not 0 <= sec < n_sec:
            v.append(f"embeds[{k}].section: {sec!r} is not a section index (0 to {n_sec - 1})")
        if "«" in cap or not cap.strip() or len(cap.split()) > 35:
            v.append(f"embeds[{k}].caption: one sentence in your own words, at most 35, no «quotes»")
    return v


def voices_violations(essay: dict, doc_texts: list[str], need: int = 3,
                     embedded: set[int] | None = None) -> list[str]:
    """Engineers' «words» from at least `need` different discussions - so
    agreement and disagreement come from more than one voice. An embedded post
    counts: it is that engineer's own words, on the page."""
    docs = [norm(t) for t in doc_texts]
    found = set(embedded or ())
    for _p, t in prose_fields(essay):
        for frag in GUILLEMET.findall(t):
            f = norm(frag)
            found |= {i for i, d in enumerate(docs) if f in d}
    for s in essay.get("sections") or []:
        if s.get("pull_quote"):
            f = norm(s["pull_quote"])
            found |= {i for i, d in enumerate(docs) if f in d}
    if len(found) < need:
        return [f"voices: engineers are quoted from {len(found)} discussion(s); quote «exact words» from at "
                f"least {need} different discussions, setting agreeing and disagreeing voices side by side"]
    return []


#: How many generated illustrations a planned post carries, and how they are
#: drawn. Configuration, kept here beside the prompt that names it until the
#: blog configuration moves to contract/ (see blog_formats.yaml's header).
#:
#: FOUR FROM ONE CALL (2026-10-14, team ask: smaller pictures, more of them for
#: the same cost, and every post opens on one). A picture is billed per call,
#: not per pixel - 19 calls on 2026-10-13 cost $0.0387 to $0.0390 each, all at
#: 1024x1024 - so the model draws the four scenes as ONE 16:9 picture laid out
#: 2x2 and code cuts the panels out. Probe, 2026-10-14, one call at $0.0388:
#: 1344x768, four separate panels of about 460x260 on a dark ground. The first
#: picture opens the article; the other three sit in sections.
ILLUSTRATIONS_PER_POST = (4, 4)
IMAGE_ASPECT = "16:9"
IMAGE_MODEL = os.environ.get("BLOG_IMAGE_MODEL", "google/gemini-2.5-flash-image")
#: How the panels are cut out (split_panels). A pixel is panel when it parts
#: from the quarter's ground colour by more than PANEL_GROUND_DIFF (greyscale
#: of the difference, 0-255); a row or column is panel when PANEL_ROW_SHARE of
#: it is; runs bridge gaps of PANEL_RUN_GAP; the strip of PANEL_GUTTER_SHARE
#: beside the centre lines is ignored (a thin divider drawn there); and a panel
#: must fill PANEL_MIN_SHARE of its quarter each way. Set on two real draws of
#: 2026-10-14 (tests/fixtures/blog_grid_probe*, panels filling 68% and 83% each
#: way) and synthetic grids - unmeasured on any other draw.
PANEL_GROUND_DIFF = 12
PANEL_ROW_SHARE = 0.15
PANEL_RUN_GAP = 4
PANEL_GUTTER_SHARE = 0.02
PANEL_MIN_SHARE = 0.45
#: The wording of the second probe (2026-10-14). The model still drew margins
#: round each panel, but on a flat ground (spread 1.0 in the gutters) with crisp
#: panels filling ~83% of each quarter; the first wording ("panels on one plain
#: dark ground, divided by gutters") gave a vignetted ground and 68%.
GRID_LAYOUT = ("LAYOUT: FOUR SEPARATE illustrations in a 2x2 grid. Each fills its quarter of the canvas "
               "completely, edge to edge, with NO border, margin or background showing around it; the four meet "
               "along one thin straight dividing line forming a cross at the exact centre. Each panel is its own "
               "complete composition; nothing crosses the dividing lines. Same style in all four.")
IMAGE_MAX_WIDTH = 1200
IMAGE_JPEG_QUALITY = 78
#: Every picture shares one look, so a post's illustrations read as a set and
#: as illustrations - never as a photograph of something that happened.
IMAGE_STYLE = ("Editorial illustration for a technical blog about AI models. Flat vector style with soft "
               "gradients, a muted dark navy background with blue and violet accents, clean geometric "
               "shapes, generous negative space, wide 16:9 composition. Absolutely no text, letters, "
               "numbers, logos, brand marks, user-interface screenshots, charts or real people's likenesses.")

#: What a generated picture must not depict - each is either data that belongs
#: in a checked visual, or something a picture would falsely assert.
#: "table" and "plot" ONLY IN THEIR DATA SENSE (2026-10-14): a long-context post
#: failed 4 repairs on "two figures sit at opposite ends of a long table" -
#: furniture, which a picture may show. A data table or a plotted line may not.
SCENE_REFUSED = re.compile(
    r"\d|\b(logo|logos|brand|trademark|screenshot|screen ?shot|dashboard|chart|graph|"
    r"(?:data |pivot |comparison |results? |lookup )table|tables? of|spreadsheet|"
    r"(?:scatter|line|bar|box) ?plot|plotted|"
    r"text|words|letters|label|caption|headline|sign|signage|watermark|photo of|photograph of|"
    r"anthropic|openai|google|gemini|deepseek|claude|gpt|chatgpt|llama|meta|mistral|qwen|kimi|glm|grok|"
    r"microsoft|nvidia|amazon|apple|openrouter|hugging ?face|github|reddit|twitter)\b", re.I)


#: Words that continue a list of things a picture leaves out ("without any
#: numerals, brand marks, or recognisable logos"). A negation consumes only
#: these, so "a robot without a logo, holding a chart" still shows a chart.
_NEG_START = re.compile(r"\b(?:without|no|not|never|nor|free of|devoid of|lacking)\b", re.I)
_NEG_LIST = frozenset({
    "a", "an", "any", "the", "or", "and", "nor", "other", "visible", "readable", "legible",
    "recognisable", "recognizable", "identifiable", "real", "actual", "written", "on-screen",
    "marks", "mark", "names", "name", "numerals", "numeral", "labels", "faces", "face", "people",
    "person", "persons", "likenesses", "likeness", "screens", "screen", "signs", "symbols",
    "icons", "writing", "characters", "typography", "lettering", "wordmarks", "trademarks"})


def scene_shows(scene: str) -> str:
    """The scene minus what it says the picture does NOT show.

    Measured 2026-10-14: a field report failed all 5 repairs on one scene
    because the writer kept listing what the picture leaves out - "without
    numerals, brand marks, or recognizable logos" - and the word check read
    "brand", then "text", then "logos" as things shown. The style prompt
    already forbids all of them, so the list was never needed either.
    """
    out, i = [], 0
    for m in _NEG_START.finditer(scene):
        if m.start() < i:
            continue
        out.append(scene[i:m.start()])
        j = m.end()
        for t in re.finditer(r"\s*,?\s*([A-Za-z-]+)", scene[j:]):
            word = t.group(1).lower()
            if word in _NEG_LIST or SCENE_REFUSED.fullmatch(word):
                j = m.end() + t.end()
                continue
            break
        i = j
    out.append(scene[i:])
    return " ".join(out)


# ── FIGURES DRAWN FOR THE POST (2026-10-16) ──────────────────────────────────
#
# Team ask: pictures that show what the article is actually about, not the
# generic scenes the image model drew. While blogs make no OpenRouter call
# there is no image model, so the WRITER draws each figure as an SVG file in
# its pack (blog_packs/<key>/fig-*.svg): a cover and diagrams of the mechanism
# the post explains. Code checks every figure the way it checks prose - its
# words and numbers are prose fields (every digit must be in a source) - and
# refuses anything an SVG could use to run code or fetch from elsewhere. The
# page shows them as <img> (an image-context SVG runs no script), labelled as
# drawn for the post.

FIGURE_FILE = re.compile(r"^fig-[a-z0-9-]{1,40}\.svg$")
FIGURE_MAX_BYTES = 80_000
FIGURE_MODEL = "Claude Code (figure drawn as SVG)"
_SVG_NS = "{http://www.w3.org/2000/svg}"
_SVG_TAGS = frozenset({
    "svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "tspan", "linearGradient", "radialGradient", "stop", "marker", "clipPath", "mask", "pattern",
    "use", "symbol",
})


def svg_problems(svg: str) -> tuple[list[str], str]:
    """(problems, the figure's visible words). An SVG is accepted only as a
    drawing: known shape and text elements, no script, no event handler, no
    embedded document or image, no link out of the file."""
    import xml.etree.ElementTree as ET

    if len(svg.encode("utf-8")) > FIGURE_MAX_BYTES:
        return [f"is {len(svg.encode('utf-8')):,} bytes; keep a figure under {FIGURE_MAX_BYTES:,}"], ""
    if re.search(r"<!DOCTYPE|<!ENTITY", svg, re.I):
        return ["declares a DOCTYPE or ENTITY; a figure needs neither"], ""
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        return [f"is not well-formed XML: {e}"], ""
    out, words = [], []
    if root.tag not in (f"{_SVG_NS}svg", "svg"):
        out.append("the root element must be <svg> in the SVG namespace")
    if not root.get("viewBox"):
        out.append("the <svg> needs a viewBox, so it scales to the page")
    for el in root.iter():
        tag = el.tag.split("}", 1)[-1]
        if tag not in _SVG_TAGS:
            out.append(f"<{tag}> is not allowed in a figure")
        for k, val in el.attrib.items():
            name = k.split("}", 1)[-1].lower()
            if name.startswith("on"):
                out.append(f"<{tag}> has an event handler ({name})")
            if name == "href" and not str(val).startswith("#"):
                out.append(f"<{tag}> links out of the file ({val[:40]!r}); only '#id' references")
            for ref in re.findall(r"url\(\s*([^)]*)\)", str(val)):
                if not ref.strip("'\" ").startswith("#"):
                    out.append(f"<{tag}> {name} points a url() outside the file")
        # THE WORDS A READER SEES: every <text> element whole (its <tspan>s
        # included), plus <title> and <desc>, which screen readers announce.
        if tag in ("text", "title", "desc"):
            words.append(" ".join("".join(el.itertext()).split()))
    return sorted(set(out)), " ".join(w for w in words if w)


def figure_violations(essay: dict, n_sections: int, span: tuple, picture_cover: bool = False) -> list[str]:
    """One cover (section 0, cover true) and `span` figures in sections, at most
    one per section; each loaded and clean (attach_figures did the loading).
    With `picture_cover` a generated picture opens the post, so no figure may
    be the cover."""
    v: list[str] = []
    figs = [f for f in essay.get("figures") or [] if isinstance(f, dict)]
    covers = [f for f in figs if f.get("cover")]
    inner = [f for f in figs if not f.get("cover")]
    if picture_cover:
        if covers:
            v.append("figures: the cover is the first of `pictures`, so no figure may set cover: true")
    elif len(covers) != 1:
        v.append(f"figures: exactly 1 cover (cover: true), has {len(covers)}")
    elif covers[0].get("section") != 0:
        v.append("figures: the cover's section must be 0")
    lo, hi = span
    if not lo <= len(inner) <= hi:
        v.append(f"figures: {lo} to {hi} figures inside sections besides the cover, has {len(inner)}")
    secs = [f.get("section") for f in inner]
    for i, f in enumerate(figs):
        sec = f.get("section")
        if not isinstance(sec, int) or isinstance(sec, bool) or not 0 <= sec < max(1, n_sections):
            v.append(f"figures[{i}].section: must be a section index from 0 to {n_sections - 1}, not {sec!r}")
        if not FIGURE_FILE.match(str(f.get("file") or "")):
            v.append(f"figures[{i}].file: name it fig-<something>.svg, not {f.get('file')!r}")
        for k in ("alt", "caption"):
            if not str(f.get(k) or "").strip():
                v.append(f"figures[{i}].{k}: empty")
        if len(str(f.get("alt") or "")) > 125:
            v.append(f"figures[{i}].alt: at most 125 characters")
        for prob in f.get("_problems") or []:
            v.append(f"figures[{i}] ({f.get('file')}): {prob}")
    if len(set(secs)) != len(secs):
        v.append("figures: at most one figure per section besides the cover")
    return v


def attach_figures(essay: dict, pack_dir: Path) -> None:
    """Load each figure's SVG from the pack into the essay (`_svg`, `_words`,
    `_problems`) so check() can read it. Leading underscores never export."""
    for f in essay.get("figures") or []:
        if not isinstance(f, dict):
            continue
        name = str(f.get("file") or "")
        path = pack_dir / name
        if not FIGURE_FILE.match(name) or not path.is_file():
            f["_problems"] = [f"no file {name!r} in the pack"]
            continue
        svg = path.read_text(encoding="utf-8")
        f["_svg"] = svg
        f["_problems"], f["_words"] = svg_problems(svg)


def figure_illustrations(essay: dict) -> list[dict]:
    """The checked figures in the shape export_post places pictures in."""
    import base64

    out = []
    for f in essay.get("figures") or []:
        src = "data:image/svg+xml;base64," + base64.b64encode(f["_svg"].encode("utf-8")).decode("ascii")
        out.append({"section": f["section"], "src": src, "alt": f["alt"], "caption": f["caption"],
                    "model": FIGURE_MODEL, "cover": bool(f.get("cover")), "kind": "figure"})
    return out


# ── GENERATED PICTURES FOR A CLAUDE-CODE POST (2026-12-08) ───────────────────
#
# Settings and the reason are in blog_formats.yaml `pictures`. The writer
# proposes a prompt; code checks it, sends it, records the spend and keeps the
# picture. A model proposes the picture and decides nothing (rule 2); a person
# sees every picture beside its post before approving it.
PICTURE_KEYS = ("model", "endpoint", "resolution", "aspect_ratio", "per_post", "prompt_max_chars",
                "max_bytes", "daily_budget_usd", "style", "anchor_terms")
PICTURE_RUN = "blog-picture:"
#: The form judge/news_reports.check accepts for a report's photo.
PHOTO_ID = re.compile(r"[A-Za-z0-9_-]{6,32}")


def resolve_photo(photo_id: str) -> dict:
    """One Unsplash photo's address and credit, its use recorded there, under
    the settings and terms Analysis reports use (contract/news_reports.yaml
    `photos`, judge/news_report_photos.py). Free: no model is called."""
    from judge import news_report_photos, news_reports

    try:
        return news_report_photos.resolve(photo_id, news_reports.rules()["photos"])
    except news_report_photos.PhotoError as e:
        raise BuildError(f"the photo {photo_id} could not be used: {e}") from e


def picture_settings() -> dict | None:
    """blog_formats.yaml `pictures`, or None when absent. A block missing a key
    raises: no default stands in for a setting that decides spend (rule 12)."""
    raw = (yaml.safe_load(FORMATS_FILE.read_text(encoding="utf-8")) or {}).get("pictures")
    if raw is None:
        return None
    missing = [k for k in PICTURE_KEYS if k not in (raw or {})]
    if missing:
        raise BuildError(f"blog_formats.yaml pictures: missing {', '.join(missing)}")
    if raw["endpoint"] != "images":
        raise BuildError(f"blog_formats.yaml pictures.endpoint {raw['endpoint']!r}: only 'images' is built")
    return raw


def picture_violations(essay: dict, n_sections: int, settings: dict | None) -> list[str]:
    """The essay's `pictures`: how many, where, and a prompt whose words for
    what it SHOWS (scene_shows) carry none of SCENE_REFUSED: a digit, a data
    or text word, logo/brand/trademark, screenshot, "photo of", or one of the
    listed AI vendors, models and platforms. NOT CHECKED: real people, any
    other brand, and what the picture actually shows - the approver's job."""
    pics = essay.get("pictures")
    if pics is None:
        return []
    if settings is None:
        return ["pictures: blog_formats.yaml has no `pictures` block, so a post may not carry pictures"]
    if not isinstance(pics, list) or not all(isinstance(p, dict) for p in pics):
        return ["pictures: a list of {section, cover, prompt, anchor, alt, caption}"]
    v: list[str] = []
    if len(pics) != settings["per_post"]:
        v.append(f"pictures: exactly {settings['per_post']}, has {len(pics)}")
    covers = [i for i, p in enumerate(pics) if p.get("cover")]
    if covers != [0]:
        v.append("pictures: the first, and only the first, sets cover: true")
    figure_secs = {f.get("section") for f in essay.get("figures") or [] if isinstance(f, dict)
                   and not f.get("cover")}
    inner_secs = []
    for i, p in enumerate(pics):
        sec = p.get("section")
        if not isinstance(sec, int) or isinstance(sec, bool) or not 0 <= sec < max(1, n_sections):
            v.append(f"pictures[{i}].section: must be a section index from 0 to {n_sections - 1}, not {sec!r}")
        elif p.get("cover") and sec != 0:
            v.append("pictures[0].section: the cover's section must be 0")
        elif not p.get("cover"):
            inner_secs.append(sec)
            if sec in figure_secs:
                v.append(f"pictures[{i}].section: section {sec} already has a figure - one picture per section")
        for k in ("alt", "caption"):
            if not str(p.get(k) or "").strip():
                v.append(f"pictures[{i}].{k}: empty")
        if len(str(p.get("alt") or "")) > 125:
            v.append(f"pictures[{i}].alt: at most 125 characters")
        # A REAL PHOTOGRAPH, NAMED BY ITS UNSPLASH ID (2026-12-31, anooj), instead
        # of a prompt: nothing is generated, so nothing below applies to it.
        if "photo" in p:
            if not PHOTO_ID.fullmatch(str(p["photo"] or "")):
                v.append(f"pictures[{i}].photo: {p['photo']!r} is not an Unsplash photo id")
            if p.get("prompt") or p.get("anchor"):
                v.append(f"pictures[{i}]: a photo takes no prompt and no anchor - name one or the other")
            if not p.get("cover"):
                v.append(f"pictures[{i}].photo: only the cover may be a photo")
            continue
        prompt = " ".join(str(p.get("prompt") or "").split())
        n = len(prompt.split())
        if n < 15:
            v.append(f"pictures[{i}].prompt: at least 15 words saying what the picture shows, has {n}")
        if len(prompt) > settings["prompt_max_chars"]:
            v.append(f"pictures[{i}].prompt: at most {settings['prompt_max_chars']} characters")
        if (m := SCENE_REFUSED.search(scene_shows(prompt))):
            v.append(f"pictures[{i}].prompt: shows {m.group(0)!r} - no digits, data, text, brands or products; "
                     "the style already forbids them, so do not list exclusions either")
        # THE ANCHOR (2026-12-08): the literal thing from the post's subject the
        # picture shows, copied from its prompt. Required, and in the prompt,
        # so the writer has to name one; whether it is literal is a WEIGHT
        # (anchor_terms, a style line), since that list is unmeasured (rule 8).
        # Read by this check only; it is not sent and not stored (rule 9).
        anchor = " ".join(str(p.get("anchor") or "").split())
        if not anchor:
            v.append(f"pictures[{i}].anchor: empty - name the thing from the post's own subject the picture shows")
        elif len(anchor) > 80:
            v.append(f"pictures[{i}].anchor: at most 80 characters")
        elif anchor.lower() not in prompt.lower():
            v.append(f"pictures[{i}].anchor: {anchor!r} is not in the prompt - copy it from the prompt")
        elif not re.search(r"\b(?:" + "|".join(re.escape(t) for t in settings["anchor_terms"]) + r")s?\b",
                           anchor, re.I):
            v.append(f"pictures[{i}].anchor: names nothing from anchor_terms ({anchor!r}) - a metaphor? "
                     "show the subject itself where it has a visible form")
    if len(set(inner_secs)) != len(inner_secs):
        v.append("pictures: at most one picture per section besides the cover")
    return v


def slug_taken(conn, slug: str) -> str | None:
    """Why the store would keep its own post under `slug` rather than this
    one, or None. An approved or rejected post is never replaced
    (judge/blog_store.store_drafts); a pending one is, by a newer draft."""
    row = conn.execute("SELECT state, doc->>'title' FROM blog_post WHERE slug = %s", (slug,)).fetchone()
    if row and row[0] in ("approved", "rejected"):
        return f"slug {slug!r} is already {row[0]} in the store ({row[1]!r})"
    return None


def picture_spend_today(ledger_dsn: str | None) -> tuple[float, int, str]:
    """(dollars, unpriced calls, where they were read) for today's blog pictures.

    THE CAP IS THE BOARD'S, NOT ONE MACHINE'S (#734 review, point 1). With a
    ledger database, every machine's rows are read from the `spend_ledger`
    table and merged with this machine's file on the call id
    (spend_ledger.read_everywhere), so a row not yet mirrored still counts.
    A ledger database that was given and cannot be read RAISES: the cap would
    otherwise shrink to this machine's share without saying so (rule 12).
    Without one, only this machine's file is read, and the returned `where`
    says so for the printed line.

    THE READ IS PATIENT (2026-12-23): since it refuses rather than reading a
    floor, it waits spend_ledger.PATIENT_READ_CONNECT_TIMEOUT, not the per-call
    2s, and is not skipped by a pause an earlier miss started. With the 2s
    connect it failed twice in one ingest on a connection that took 1.5-1.7s.

    IT ASKS FOR TODAY'S ROWS ONLY (#844 review): the cap needs one day, so the
    query carries `where at >= <start of today>` rather than reading the whole
    ledger and filtering here. And a refusal says WHY the read failed (a
    timeout, a refused connection, no address), so it is never mistaken for
    an empty table, which reads as readable with no rows."""
    from judge import spend_ledger

    start = spend_ledger.day_start()
    if ledger_dsn:
        calls, readable, why = spend_ledger.read_everywhere_why(
            dsn=ledger_dsn, patient=True, since=start)
        if not readable:
            raise BuildError(f"the spend_ledger table cannot be read ({why or 'no reason recorded'}), "
                             "so today's picture spend on other machines is unknown; "
                             "no pictures until it can be read")
        where = "every machine (the spend_ledger table and this machine's file)"
    else:
        calls = spend_ledger.read_all()
        where = "THIS MACHINE'S FILE ONLY - no ledger database was given, so other machines are not counted"
    calls = [c for c in calls if c.stage == "blog" and c.at >= start
             and str(c.run_id or "").startswith(PICTURE_RUN)]
    return sum(c.usd for c in calls), sum(1 for c in calls if c.unpriced), where


def draw_pictures(post: dict, essay: dict, key: str, pack_dir: Path, ledger_dsn: str | None,
                  post_fn=None) -> list[dict]:
    """The essay's checked `pictures`, drawn, in the shape export_post places
    pictures in. Raises BuildError - before anything is stored - when a
    picture cannot be had, so a post is never stored missing one.

    A PAID PICTURE IS KEPT before any check on it, as `pic-<hash>.png` in the
    pack, the hash of model and sent prompt; the same prompt is never sent
    twice. The size check runs after, on a new or a kept picture alike."""
    import base64
    import hashlib
    import io

    import httpx
    from PIL import Image

    from judge import spend_ledger

    pics = essay.get("pictures") or []
    if not pics:
        return []
    s = picture_settings()
    if s is None:
        raise BuildError("the essay has pictures but blog_formats.yaml has no `pictures` block")
    E = env()
    post_fn = post_fn or httpx.post
    out = []
    for i, p in enumerate(pics):
        if "photo" in p:
            ph = resolve_photo(p["photo"])
            out.append({"section": p["section"], "src": ph["url"], "alt": p["alt"].strip(),
                        "caption": p["caption"].strip(), "model": None, "cover": bool(p.get("cover")),
                        "kind": "photo", "credit": {**ph["credit"], "provider": ph["provider"], "id": ph["id"]}})
            continue
        sent = f"{' '.join(str(p['prompt']).split())} {' '.join(s['style'].split())}"
        kept = pack_dir / f"pic-{hashlib.sha256((s['model'] + '|' + sent).encode()).hexdigest()[:16]}.png"
        if kept.is_file():
            data = kept.read_bytes()
        else:
            spent, blind, where = picture_spend_today(ledger_dsn)
            print(f"  [{key}] blog pictures today: ${spent:.4f} of ${s['daily_budget_usd']}, read from {where}",
                  flush=True)
            if blind:
                raise BuildError(f"{blind} blog picture call(s) today came back unpriced, so the daily cap "
                                 "cannot be checked; no more pictures today")
            if spent >= s["daily_budget_usd"]:
                raise BuildError(f"today's blog picture spend is ${spent:.4f}; the cap is ${s['daily_budget_usd']}")
            api_key, base = E.get("OPENROUTER_API_KEY"), (E.get("OPENROUTER_BASE_URL") or "").rstrip("/")
            if not api_key or not base:
                raise BuildError("OPENROUTER_API_KEY and OPENROUTER_BASE_URL must both be set to draw pictures")
            payload = {"model": s["model"], "prompt": sent, "aspect_ratio": s["aspect_ratio"],
                       "resolution": s["resolution"], "n": 1, "response_format": "b64_json"}
            try:
                r = post_fn(f"{base}/images", headers={"Authorization": f"Bearer {api_key}"}, json=payload,
                            timeout=240)
            except httpx.HTTPError as e:
                raise BuildError(f"[{key}] picture {i + 1}: the image model did not answer: "
                                 f"{type(e).__name__}") from e
            if r.status_code != 200:
                raise BuildError(f"[{key}] picture {i + 1}: the image model answered {r.status_code}: "
                                 f"{r.text[:300]}")
            try:
                body = r.json()
            except ValueError:
                body = None
            if not isinstance(body, dict):
                body = None
            usage = (body or {}).get("usage") or {}
            # Recorded the moment a reply exists: a reply without a picture was
            # still billed, and an unreported cost is unpriced, never free. A
            # 200 whose body is not a JSON object is recorded too, as unpriced.
            call = spend_ledger.record(stage="blog", model=(body or {}).get("model") or s["model"],
                                       input_tokens=int(usage.get("prompt_tokens") or 0),
                                       output_tokens=int(usage.get("completion_tokens") or 0),
                                       run_id=f"{PICTURE_RUN}{key}#{i}", reported=True,
                                       reported_usd=usage.get("cost"), to_database=False)
            if ledger_dsn:
                mirrored = spend_ledger.append_to_database([call], dsn=ledger_dsn)
                print(f"  [{key}] picture {i + 1} spend: {mirrored}", flush=True)
            if body is None:
                raise BuildError(f"[{key}] picture {i + 1}: the image model answered 200 with a body that is "
                                 "not a JSON object; its call is recorded as unpriced")
            try:
                data = base64.b64decode(body["data"][0]["b64_json"], validate=True)
            except (KeyError, IndexError, TypeError, ValueError) as e:
                raise BuildError(f"[{key}] picture {i + 1}: the reply carried no picture "
                                 f"(keys: {sorted(body)})") from e
            # KEPT BEFORE ANY CHECK ON IT (#734 review, point 3): it is paid
            # for, so a refusal below must not make a re-ingest pay again.
            kept.write_bytes(data)
            print(f"  [{key}] picture {i + 1} drawn by {s['model']} (${usage.get('cost') or 0:.4f}); "
                  f"kept as {kept.name}", flush=True)
        # Checked on a kept picture too, so one kept while over the limit is
        # refused on every ingest without a new call, until max_bytes changes.
        if len(data) > s["max_bytes"]:
            raise BuildError(f"[{key}] picture {i + 1}: {len(data)} bytes, over max_bytes {s['max_bytes']}; "
                             f"kept as {kept.name}, so raising max_bytes uses it without a new call")
        img = Image.open(io.BytesIO(data)).convert("RGB")
        out.append({"section": p["section"], "src": jpeg_data_url(img), "alt": p["alt"].strip(),
                    "caption": p["caption"].strip(), "model": s["model"], "cover": bool(p.get("cover")),
                    "kind": "illustration"})
    return out


def illustration_violations(essay: dict, n_sections: int) -> list[str]:
    """The pictures the essay proposes: how many, which section, and a scene
    that depicts no data, brand, product, real person or text."""
    v: list[str] = []
    ills = essay.get("illustrations") or []
    lo, hi = ILLUSTRATIONS_PER_POST
    if not lo <= len(ills) <= hi:
        v.append(f"illustrations: {len(ills)}; propose exactly {lo}" if lo == hi else
                 f"illustrations: {len(ills)}; propose {lo} to {hi}")
    if ills and (ills[0] or {}).get("section") != 0:
        v.append("illustrations[0].section: the first picture opens the article - set its section to 0 and "
                 "picture the post's central situation")
    later = [(il or {}).get("section") for il in ills[1:]]
    if len(later) != len(set(map(str, later))):
        v.append("illustrations: the second, third and fourth pictures need three different sections")
    for k, il in enumerate(ills):
        p = f"illustrations[{k}]"
        sec = (il or {}).get("section")
        if not isinstance(sec, int) or not 0 <= sec < n_sections:
            v.append(f"{p}.section: must be a section index from 0 to {n_sections - 1}")
        scene = (il or {}).get("scene", "")
        if not 15 <= len(scene.split()) <= 80:
            v.append(f"{p}.scene: {len(scene.split())} words; describe the picture in 15 to 80")
        if (m := SCENE_REFUSED.search(scene_shows(scene))):
            v.append(f"{p}.scene: {m.group(0)!r} - a generated picture shows no text, numbers, brands, products, "
                     "real people, screens or charts; describe the situation as a scene or metaphor. Do not "
                     "list what it leaves out - the picture style already forbids all of these")
        if not (il or {}).get("alt", "").strip() or len(il.get("alt", "")) > 125:
            v.append(f"{p}.alt: alt text of 1 to 125 characters describing the picture")
        if not (il or {}).get("caption", "").strip():
            v.append(f"{p}.caption: one short sentence")
    return v


def grid_prompt(scenes: list[str]) -> str:
    where = ["top left", "top right", "bottom left", "bottom right"]
    return (f"{IMAGE_STYLE}\n\n{GRID_LAYOUT}\n"
            + "\n".join(f"Panel {i + 1} ({where[i]}): {sc}" for i, sc in enumerate(scenes)))


def draw_grid(scenes: list[str], key: str, base: str):
    """(PIL image, usage, body) for ONE call drawing the four scenes as a 2x2
    grid. RAISES when no picture came back. A picture that came back is paid
    for, so cutting it up is the caller's job, AFTER the spend is recorded."""
    import base64
    import io

    from PIL import Image

    r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                   timeout=180, json={"model": IMAGE_MODEL, "modalities": ["image", "text"],
                                      "image_config": {"aspect_ratio": IMAGE_ASPECT},
                                      "messages": [{"role": "user", "content": grid_prompt(scenes)}],
                                      "usage": {"include": True}})
    r.raise_for_status()
    body = r.json()
    msg = (body.get("choices") or [{}])[0].get("message") or {}
    images = msg.get("images") or []
    if not images:
        raise BuildError(f"the image model returned no image ({str(msg.get('content'))[:120]!r})")
    url = (images[0].get("image_url") or {}).get("url", "")
    if not url.startswith("data:image/") or ";base64," not in url:
        raise BuildError("the image model returned an image that is not an inline base64 picture")
    img = Image.open(io.BytesIO(base64.b64decode(url.split(";base64,", 1)[1]))).convert("RGB")
    return img, body.get("usage") or {}


def _longest_run(flags: list[bool], gap: int) -> tuple[int, int] | None:
    """(first, last) index of the longest run of True, bridging gaps of up to
    `gap` False entries. A stray line at the canvas edge is a separate short
    run, so it is never taken for the panel."""
    best, start, last = None, None, None
    for i, f in enumerate(flags + [False] * (gap + 1)):
        if f:
            if start is None or i - last > gap + 1:
                if start is not None and (best is None or last - start > best[1] - best[0]):
                    best = (start, last)
                start = i
            last = i
    if start is not None and (best is None or last - start > best[1] - best[0]):
        best = (start, last)
    return best


def split_panels(img) -> list:
    """The four panels of a 2x2 picture, each trimmed to its own content.

    HOW A PANEL IS FOUND. The ground is the median colour of the quarter's
    outer frame. A row or column is panel when PANEL_ROW_SHARE of it parts
    from the ground by more than PANEL_GROUND_DIFF, and the panel is the
    longest unbroken run of such rows and of such columns. Measured on two real
    draws (tests/fixtures/blog_grid_probe*): on the second, whose wording
    GRID_LAYOUT now uses, all four panels were found to within ~20 pixels. On
    the first, a panel whose dark top faded into a vignetted ground was cut
    tight enough to clip the top of its lighthouse - a cut can be TOO TIGHT,
    and nothing here detects that. A reviewer sees every picture.

    RETURNS (picture or None, how) per quarter, and NEVER THROWS A PAID PICTURE
    AWAY. It used to raise on a panel too small or one reaching the centre
    line, and on 2026-10-14 that refused 5 of the 10 grids drawn for
    regenerated posts ($0.19, no pictures kept): thresholds set on two draws,
    shipped as a gate (rule 8). Now a panel whose edges are not found cleanly
    is cut as its whole quarter, and `how` says so - "trimmed", "quarter" or
    "empty" - so the post records it and a reviewer knows which pictures to
    look at. A quarter cut through a scene that was not really a grid is
    VISIBLE on review; a refusal was not.
    """
    from statistics import median_low

    from PIL import Image, ImageChops

    w, h = img.size
    cx, cy = w // 2, h // 2
    gx, gy = max(2, round(w * PANEL_GUTTER_SHARE)), max(2, round(h * PANEL_GUTTER_SHARE))
    out = []
    for left, top in [(True, True), (False, True), (True, False), (False, False)]:
        # The quarter, minus a strip beside the centre lines (the gutter).
        x0, x1 = (0, cx - gx) if left else (cx + gx, w)
        y0, y1 = (0, cy - gy) if top else (cy + gy, h)
        q = img.crop((x0, y0, x1, y1))
        qw, qh = q.size
        px = q.load()
        frame = [px[x, y] for x in range(qw) for y in (0, 1, qh - 2, qh - 1)] +                 [px[x, y] for y in range(qh) for x in (0, 1, qw - 2, qw - 1)]
        ground = tuple(int(median_low(c[i] for c in frame)) for i in range(3))
        mask = ImageChops.difference(q, Image.new("RGB", q.size, ground)).convert("L")             .point(lambda v: 255 if v > PANEL_GROUND_DIFF else 0)
        mp = mask.load()
        cols = _longest_run([sum(1 for y in range(qh) if mp[x, y]) >= PANEL_ROW_SHARE * qh
                             for x in range(qw)], PANEL_RUN_GAP)
        rows = _longest_run([sum(1 for x in range(qw) if mp[x, y]) >= PANEL_ROW_SHARE * qw
                             for y in range(qh)], PANEL_RUN_GAP)
        if cols is None or rows is None:
            out.append((None, "empty"))  # nothing drawn here: this one picture is left out
            continue
        bw, bh = cols[1] - cols[0] + 1, rows[1] - rows[0] + 1
        small = bw < PANEL_MIN_SHARE * qw or bh < PANEL_MIN_SHARE * qh
        # Content reaching the gutter strip may continue past the centre line.
        reaches = (cols[1] >= qw - 1 if left else cols[0] <= 0) or (rows[1] >= qh - 1 if top else rows[0] <= 0)
        if small or reaches:
            out.append((q, "quarter"))  # the edges were not found cleanly: the whole quarter, said
        else:
            out.append((q.crop((cols[0], rows[0], cols[1] + 1, rows[1] + 1)), "trimmed"))
    return out


def jpeg_data_url(img) -> str:
    import base64
    import io

    if img.width > IMAGE_MAX_WIDTH:
        img = img.resize((IMAGE_MAX_WIDTH, round(img.height * IMAGE_MAX_WIDTH / img.width)))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=IMAGE_JPEG_QUALITY, optimize=True, progressive=True)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def illustrate(post: dict, essay: dict, key: str, base: str, started: str) -> tuple[list[dict], list[dict]]:
    """(pictures, calls): the essay's four scenes drawn in ONE call and cut
    apart. The first picture is the post's cover.

    The call is recorded in the spend ledger (stage 'blog') as soon as a
    picture comes back - before the cut, which can still fail. Pictures that
    fail are LEFT OUT AND SAID: the post is still worth reviewing without
    them, and the run log names why. `calls` carries the cost ONCE per call,
    never once per picture, which would count one call four times.
    """
    ills = essay.get("illustrations") or []
    if not ills:
        return [], []
    try:
        img, usage = draw_grid([il["scene"] for il in ills], key, base)
    except Exception as e:  # noqa: BLE001
        print(f"  [{post['key']}] pictures not rendered: {type(e).__name__}: {e}", flush=True)
        return [], []
    calls = [{"model": IMAGE_MODEL, "usd": usage.get("cost")}]
    try:
        from judge import spend_ledger

        call = spend_ledger.record(stage="blog", model=IMAGE_MODEL,
                                   input_tokens=int(usage.get("prompt_tokens") or 0),
                                   output_tokens=int(usage.get("completion_tokens") or 0),
                                   at=datetime.fromisoformat(started),
                                   run_id=f"blog-image:{post['key']}@{started}#grid",
                                   reported=True, reported_usd=usage.get("cost"), to_database=False)
        if (dsn := env().get("DATABASE_URL")):
            spend_ledger.append_to_database([call], dsn=dsn)
    except Exception as e:  # noqa: BLE001
        print(f"  [{post['key']}] picture spend not recorded: {e}", flush=True)
    # THE GRID IS KEPT (2026-10-14): five paid grids were refused by the cutter
    # and never saved, so nothing could re-cut them. Now any grid can be.
    try:
        d = RUNS / post["key"]
        d.mkdir(parents=True, exist_ok=True)
        img.save(d / f"grid-{started.replace(':', '')}.jpg", "JPEG", quality=90)
    except OSError as e:
        print(f"  [{post['key']}] grid not saved: {e}", flush=True)
    out = []
    for k, (il, (panel, how)) in enumerate(zip(ills, split_panels(img), strict=False)):
        if panel is None:
            print(f"  [{post['key']}] picture {k + 1} LEFT OUT: its quarter of the grid is empty", flush=True)
            continue
        out.append({"section": il["section"], "src": jpeg_data_url(panel), "alt": il["alt"],
                    "caption": il["caption"], "model": IMAGE_MODEL, "cover": k == 0, "cut": how})
    hows = [o["cut"] for o in out]
    print(f"  [{post['key']}] {len(out)} pictures from one {IMAGE_MODEL} call "
          f"({img.width}x{img.height}, ${usage.get('cost') or 0:.4f}; cut: {', '.join(hows)})", flush=True)
    return out, calls


def reading_words(essay: dict) -> int:
    """Words a reader reads: section paragraphs, the short answer, the FAQ, and
    the text of every table, chart and diagram."""
    n = words_in(essay)
    n += len(GUILLEMET.sub(r"\1", essay.get("tldr", "")).split())
    for qa in essay.get("faq") or []:
        n += len(((qa or {}).get("question", "") + " " + (qa or {}).get("answer", "")).split())
    for vis in essay.get("visuals") or []:
        vis = vis or {}
        bits = [vis.get("caption", "")] + list(vis.get("columns") or []) + list(vis.get("steps") or [])
        bits += [c for r in vis.get("rows") or [] for c in (r or [])]
        bits += [(b or {}).get("label", "") for b in vis.get("bars") or []]
        n += sum(len(str(b).split()) for b in bits)
    return n


def _num_text(x) -> str:
    """A chart value as the sources would write it: 16384, 0.0205, 2.5."""
    f = float(x)
    return str(int(f)) if f.is_integer() else f"{f:.10f}".rstrip("0").rstrip(".")


def visual_violations(essay: dict, span: tuple, ctx_nums: str) -> list[str]:
    """Tables, charts and diagrams (2026-10-13): how many, one per section, and
    well-formed. A chart's VALUES are figures like any other: each must appear
    in the discussions, the fact sheet or a WHAT WE TRIED note (rule 3 - nothing
    plotted is computed). Text in a visual is checked with the prose."""
    v: list[str] = []
    secs = essay.get("sections") or []
    vis = list(enumerate(essay.get("visuals") or []))
    lo, hi = span
    if len(vis) < lo:
        v.append(f"visuals: {len(vis)} in the post; add {lo - len(vis)} more (a table, chart or diagram) "
                 "to sections that need one")
    elif len(vis) > hi:
        # NAMES THEM (2026-10-13): "add 2 to 5" held a draft at 8 - one per
        # section - for two repairs; it never said to remove any.
        where = ", ".join(f"visuals[{i}] ({(x or {}).get('kind')}, section {(x or {}).get('section')})"
                          for i, x in vis)
        v.append(f"visuals: {len(vis)} in the post, at most {hi}; REMOVE {len(vis) - hi} - keep only those a "
                 f"section cannot do without. They are in: {where}")
    used: set = set()
    for i, x in vis:
        x = x or {}
        p = f"visuals[{i}]"
        sec = x.get("section")
        if not isinstance(sec, int) or not 0 <= sec < len(secs):
            v.append(f"{p}.section: must be a section index from 0 to {len(secs) - 1}")
        elif sec in used:
            v.append(f"{p}.section: section {sec} already has a visual - at most one per section")
        else:
            used.add(sec)
        kind = x.get("kind")
        if not (x.get("caption") or "").strip():
            v.append(f"{p}: needs a caption saying what it shows")
        if kind == "table":
            cols, rows = x.get("columns") or [], x.get("rows") or []
            if not 2 <= len(cols) <= 6 or not 2 <= len(rows) <= 12:
                v.append(f"{p}: a table needs 2 to 6 columns and 2 to 12 rows")
            if any(len(r or []) != len(cols) for r in rows):
                v.append(f"{p}: every table row needs one cell per column")
        elif kind == "chart":
            bars = x.get("bars") or []
            if not 2 <= len(bars) <= 10:
                v.append(f"{p}: a chart needs 2 to 10 bars")
            if not (x.get("unit") or "").strip():
                v.append(f"{p}: a chart names the unit its bars share")
            for b, bar in enumerate(bars):
                try:
                    val = _num_text((bar or {}).get("value"))
                except (TypeError, ValueError):
                    v.append(f"{p}.bars[{b}]: value must be a number")
                    continue
                if float(val) < 0:
                    v.append(f"{p}.bars[{b}]: a bar cannot be negative")
                if not re.search(rf"(?<![\d.]){re.escape(val)}(?![\d])", ctx_nums):
                    v.append(f"{p}.bars[{b}]: the value {val} appears in no discussion, the fact sheet or a "
                             "WHAT WE TRIED note - chart only stated figures")
        elif kind == "diagram":
            steps = x.get("steps") or []
            if not 3 <= len(steps) <= 8:
                v.append(f"{p}: a diagram needs 3 to 8 steps")
            for st, step in enumerate(steps):
                if len(str(step).split()) > 12:
                    v.append(f"{p}.steps[{st}]: at most 12 words per step")
        else:
            v.append(f"{p}: kind must be table, chart or diagram")
    return v


#: Retracing ONE engineer's work in our voice (2026-10-13): reading it, going
#: through it, walking through it. Honest first-person framing - the work and
#: its result stay theirs - so each such paragraph must quote them.
RETRACE = re.compile(
    r"\b(?:I|we)(?:'ve| have)? (read|went through|gone through|walked through|walk through|"
    r"retraced|retrace|dug into|looked closely at|followed|traced|stepped through|reviewed)\b", re.I)


def retrace_violations(essay: dict, min_count: int = 1, exempt_sections: set | None = None,
                       embedded_platforms: set | None = None) -> list[str]:
    """Each paragraph that retraces an engineer's work quotes them; and the
    post retraces at least `min_count` piece of work. A paragraph in a section
    that embeds the engineer's post needs no «»: their words are beside it.

    NOR DOES ONE THAT NAMES AN EMBEDDED PLATFORM (2026-10-14), the credit
    rule's exemption applied here too. A MiniMax M3 post failed 3 repairs
    running: the engineer it retraced posted on Reddit, which may not be
    quoted, so "add their «exact words»" could never be met."""
    v: list[str] = []
    n = 0
    for path, text in prose_fields(essay):
        if not RETRACE.search(text):
            continue
        n += 1
        m = re.match(r"sections\[(\d+)\]", path)
        if m and int(m.group(1)) in (exempt_sections or set()):
            continue
        if any(names_platform(text, pl) for pl in embedded_platforms or ()):
            continue
        if not GUILLEMET.search(text):
            out = ("; if that engineer posted on an EMBED ONLY platform, do not quote them - name the "
                   "platform in this paragraph instead ('a Reddit poster', 'one engineer on X')"
                   if embedded_platforms else "")
            v.append(f"{path}: retraces an engineer's work ({RETRACE.search(text).group(0)!r}) without "
                     "quoting them - add their «exact words» in the same paragraph, so it is clear the "
                     f"test and result are theirs{out}")
    if n < min_count:
        v.append("retracing: walk the reader through at least one engineer's test or opinion in our voice "
                 "(\"we went through one engineer's ...\", \"we retraced ...\") and quote them in that paragraph")
    return v


#: A first-person EXPERIENCE: something this team did or saw. Opinions ("we
#: think", "we disagree") are not matched - they need no record.
EXPERIENCE = re.compile(
    r"\bwe(?:'ve| have| had)? (tried|ran|run|tested|measured|benchmarked|switched|moved|deployed|swapped|"
    r"migrated|built|compared|watched|saw|hit|pinned|turned|fed|gave|asked|used)\b"
    r"|\bour (test|tests|run|runs|pipeline|extractor|benchmark|experiment|experiments)\b", re.I)


def experience_unanchored(sentence: str, notes: str) -> str | None:
    """Why a first-person experience sentence is refused, or None.

    "We tried X and got Y" must retell a WHAT WE TRIED note (blog_experiences.yaml):
    the sentence carries a figure from a note, or four consecutive words of one.
    With no notes for this post, any first-person experience is refused - the
    post states an opinion or quotes an engineer instead. Never an invented one.
    """
    m = EXPERIENCE.search(sentence)
    if not m:
        return None
    if not notes:
        return f"first-person experience ({m.group(0)!r}) but this post has no WHAT WE TRIED note to retell"
    body = norm(sentence)
    nums = re.sub(r"(?<=\d),(?=\d{3})", "", notes)
    for num in NUMBER.findall(body):
        bare = num.strip("$%").replace(",", "")
        if len(bare) >= 2 and re.search(rf"(?<![\d.]){re.escape(bare)}(?![\d])", nums):
            return None
    words = re.findall(r"[a-z0-9.$'-]+", body.lower())
    low = " ".join(re.findall(r"[a-z0-9.$'-]+", notes.lower()))
    if any(" ".join(words[i:i + 4]) in low for i in range(len(words) - 3)):
        return None
    # SHOW THE NOTE (2026-10-14). The bare message held a reasoning post for 5
    # repairs: the writer retold the note in its own words every round and never
    # saw which figure or wording would anchor it.
    figs = list(dict.fromkeys(n for n in NUMBER.findall(notes)
                              if len(n.strip("$%").replace(",", "")) >= 2))[:5]
    return (f"first-person experience ({m.group(0)!r}) that retells no WHAT WE TRIED note - "
            f"carry one of its figures ({', '.join(figs) or 'none'}) or four words in a row from it "
            f"(it opens: {' '.join(notes.split()[:12])!r} ...), or make it an opinion")


def _kw_in(text: str, kw: str) -> bool:
    """Every word of the keyword appears in the text, in order (case and
    punctuation ignored): 'Claude Opus 5 vs GPT-6 Sol' reads 'claude opus 5 vs gpt 6 sol'."""
    toks = re.findall(r"[a-z0-9]+", norm(text).lower())
    want = re.findall(r"[a-z0-9]+", kw.lower())
    it = iter(toks)
    return bool(want) and all(w in it for w in want)


# A QUESTION KEYWORD IS ANSWERED IN THE OPENING AND ASKED WHERE A READER SEES A
# QUESTION (#829 review, Parvathi, 2026-12-22). The opening must answer ("Claude
# Code is ..."), never quote the search ("For anyone asking what is ..."), and a
# check wanting "what is Claude Code" word for word in the opening could only be
# passed by quoting it. So for the three forms that name what they ask about,
# the opening needs that SUBJECT, and the full question goes in the description
# and the first FAQ question. Measured on the 487 stored posts not rejected
# (2026-12-22, doc.keywords[0], shared database): what is 170, what are 36,
# how does/do 22 are handled; not a question 192, how to 46, can 8, why 7,
# other how 5 keep the full keyword in the opening, as before.
_QUESTION_KEYWORD = re.compile(r"^\s*(what\s+(?:is|are)|how\s+(?:does|do))\s+(.+?)\s*\??\s*$", re.I)


def keyword_subject(kw: str) -> str | None:
    """What a question keyword asks about, or None when the keyword is not one
    of the handled forms (then it is required in full, in order, as before).

    'what is Claude Code' -> 'Claude Code'; 'what are AI coding agents' -> 'AI
    coding agents'; 'how does memory work in AI agents' -> 'memory in AI
    agents' (the verb 'work' is the question's, not the subject's);
    'how does AI video generation work' -> 'AI video generation'."""
    m = _QUESTION_KEYWORD.match(kw or "")
    if not m:
        return None
    rest = m.group(2)
    if m.group(1).lower().startswith("how"):
        rest = re.sub(r"\bworks?\b", " ", rest, count=1, flags=re.I)
    rest = " ".join(rest.split())
    return rest or None


def seo_violations(essay: dict, seo: dict) -> list[str]:
    """The primary keyword where search reads it, a FAQ that answers, and at
    least two sentences that take a position."""
    v: list[str] = []
    kw = seo.get("primary") or ""
    if kw:
        # THE TITLE NAMES THE SUBJECT; THE KEYWORD PHRASE GOES ELSEWHERE
        # (2026-10-14). Requiring "{a} review" verbatim in the title gave four
        # model posts the same opening - "Claude Opus 5.5 review: ...", "Claude
        # Opus 4.6 review: ...", "Claude Fable 5 review: ...", "MiniMax M3
        # review: ..." - which is the sameness the team asked to remove. The
        # phrase is still required in the description, the keywords and the
        # FAQ, where a searcher's query is matched as well (not the opening,
        # since 2026-12-23; see below).
        # `title_names`, when a pack sets it, is what the title must name; a
        # topic post sets it empty (planned_topic_post). A pack written before
        # 2026-12-21 has no such key and is checked as it was written.
        for name in (seo["title_names"] if "title_names" in seo else (seo.get("subject") or [kw])):
            if not _kw_in(essay.get("title", ""), name):
                v.append(f"title: must name {name!r}")
        if not _kw_in(essay.get("description", ""), kw):
            v.append(f"description: must contain the primary keyword {kw!r}")
        # THE OPENING IS THE READER'S (anooj, 2026-12-23, slop audit decision
        # 5). The keyword phrase was required in the tldr or the first
        # paragraph, which wrote openings such as "To answer what is the EU AI
        # Act for your team:". It is now required where search reads it and a
        # reader does not stumble on it: the description, the keywords and
        # the FAQ. A question keyword is still asked in full as faq[0].
        faq_qs = [(qa or {}).get("question", "") for qa in essay.get("faq") or []]
        if keyword_subject(kw):
            if not _kw_in((faq_qs or [""])[0], kw):
                v.append(f"faq[0].question: must ask the primary keyword {kw!r} in full")
        elif not any(_kw_in(q, kw) for q in faq_qs):
            v.append(f"faq: one question must contain the primary keyword {kw!r}")
        kws = essay.get("keywords") or []
        if not kws or not _kw_in(kws[0], kw):
            v.append(f"keywords: list the primary keyword {kw!r} first")
    faq = essay.get("faq") or []
    # ONE TO THREE (slop audit, 2026-12-23): "Drop an FAQ that repeats the
    # text." Exactly 3 made every post carry the same skeleton. At least one
    # stays, because that is where the primary keyword is asked.
    if not 1 <= len(faq) <= 3:
        v.append(f"faq: needs 1 to 3 questions, has {len(faq)}")
    for i, qa in enumerate(faq):
        q, a = (qa or {}).get("question", ""), (qa or {}).get("answer", "")
        if not q.strip().endswith("?"):
            v.append(f"faq[{i}].question: phrase it as the question a searcher types, ending with '?'")
        n = len(GUILLEMET.sub(r"\1", a).split())
        if not 40 <= n <= 90:
            v.append(f"faq[{i}].answer: {n} words; answer in 40 to 90")
        first = sentences(a)[:1]
        if first and len(first[0].split()) > 30:
            v.append(f"faq[{i}].answer: open with a direct one-sentence answer of at most 30 words")
    # THE FAQ LIVES IN `faq` ONLY (2026-10-13). An Opus 5 vs GPT-5.6 Sol draft
    # also wrote a section headed "FAQ" holding the same three answers, so the
    # page carried them twice.
    for i, sec in enumerate(essay.get("sections") or []):
        if FAQ_HEADING.search(sec.get("heading") or ""):
            v.append(f"sections[{i}].heading: {sec.get('heading')!r} - the questions belong in `faq` only; "
                     "remove this section or turn it into a section of the argument")
    names = seo.get("subject") or ([kw] if kw else [])
    if names and faq and not any(_kw_in((qa or {}).get("question", ""), n) for qa in faq for n in names):
        v.append(f"faq: at least one question must name {' or '.join(map(repr, names))}")
    # TAKING POSITIONS (2026-10-13). The first sample under the blogger voice
    # agreed or disagreed with nobody: a format's own voice overrode it. Two
    # stance sentences is the floor, not a style - a post may hold many more.
    stances = sum(1 for _p, t in prose_fields(essay) for snt in sentences(GUILLEMET.sub("", t))
                  if STANCE.search(snt))
    if stances < 2:
        v.append(f"voice: {stances} sentence(s) take a position; write at least 2 where we agree, "
                 "disagree or give our view (\"we agree with ...\", \"we are not convinced ...\", \"we think ...\")")
    # "In our view" at most once is not checked here: it is a `capped` phrase
    # in contract/writer_habits.yaml (proposed 2026-12-23), so one rule serves
    # blog posts and news reports alike.
    return v


#: A section heading that is the FAQ under another name.
FAQ_HEADING = re.compile(r"\b(faq|frequently asked|questions people ask|common questions|questions and answers|q ?& ?a)\b",
                         re.I)


#: A sentence where WE take a position on a claim or a choice.
STANCE = re.compile(
    r"\bwe(?:'d| would| do| don't| do not| are| aren't)? (agree|disagree|think|believe|doubt|recommend|"
    r"prefer|suspect|would not|wouldn't|push back|side with|are not convinced|aren't convinced)\b"
    r"|\bwe(?:'re| are) (not )?(convinced|skeptical|sceptical|wary)\b|\bin our (view|experience|reading)\b"
    r"|\bour (take|view|verdict|advice)\b", re.I)


_TITLE_STOP = frozenset({
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "at", "by", "is", "are", "be",
    "with", "its", "it", "your", "you", "vs", "versus", "not", "but", "how", "what", "why", "when",
    "which",
})


def title_words(title: str, names: list[str]) -> set[str]:
    """A title's own words: lower-case, without the subject's names, numbers
    and stop words - what is left is how THIS title chose to say it."""
    drop = {w for n in names for w in re.findall(r"[a-z0-9]+", (n or "").lower())}
    return {w for w in re.findall(r"[a-z]+", norm(title).lower())
            if len(w) > 2 and w not in _TITLE_STOP and w not in drop}


def title_violations(title: str, rules: dict) -> list[str]:
    """A TITLE NO OTHER POST HAS ALREADY WRITTEN (2026-10-14, team ask: "the
    headings of our posts seem very similar").

    Two checks, because one misses what the other catches - measured over the
    21 titles on disk that day, all 210 pairs:
      echo     the same own-words as a title in use: at least
               `echo_shared_words_min` shared, making up `echo_share_min` of
               the shorter title. Flagged 2 pairs - 'A Safe Migration Guide'
               twice, and 'review: the (real) cost of ... work' twice - and no
               other pair.
      pattern  a shape that is already worn, whatever the words: 'X review:',
               'Route/Choose by Workload', ', Not Y'. The echo test cannot see
               these ('Route by Workload' / 'Choose by Workload' share one
               word). Listed in blog_formats.yaml `titles.refused`, each with
               the titles that wore it out.
    """
    cfg = rules["titles"]
    names = rules.get("title_names") or rules.get("pick_names") or []
    v: list[str] = []
    for r in cfg["refused"]:
        if re.search(r["pattern"], title, re.I):
            v.append(f"title: {title!r} uses a worn title shape ({r['why']}); write a title only this post "
                     "could have")
    mine = title_words(title, names)
    for other in rules.get("taken_titles") or []:
        theirs = title_words(other, names)
        shared = mine & theirs
        if not mine or not theirs:
            continue
        if len(shared) >= cfg["echo_shared_words_min"] and \
                len(shared) / min(len(mine), len(theirs)) >= cfg["echo_share_min"]:
            v.append(f"title: {title!r} echoes another post's title {other!r} (shares "
                     f"{', '.join(sorted(shared))}); say it in different words")
    return v


def _distinctiveness(essay: dict, rules: dict) -> list[str]:
    """The checks that keep one format's posts from reading like another's
    (2026-10-05): paragraph size and rhythm, heading rules, headings already
    used elsewhere, and the format's signature block."""
    v: list[str] = []
    secs = essay.get("sections", [])
    paras = [p for s in secs for p in s.get("paragraphs", [])]
    lo, hi = rules["para_words"]
    sizes = [len(GUILLEMET.sub(r"\1", p).split()) for p in paras]
    if sizes:
        med = sorted(sizes)[len(sizes) // 2]
        if not lo <= med <= hi:
            v.append(f"paragraphs: median length is {med} words; this format wants {lo} to {hi}")
        for i, n in enumerate(sizes):
            if n > hi * 1.5:
                v.append(f"paragraph {i + 1}: {n} words is far longer than this format's {lo}-{hi}; split it")
        firsts = [re.sub(r"[^a-z]", "", (p.split() or [""])[0].lower()) for p in paras]
        top = max(set(firsts), key=firsts.count) if firsts else ""
        if top and firsts.count(top) >= 3 and firsts.count(top) > len(firsts) / 3:
            # NAMES THEM (2026-10-13): the count alone held a draft for three
            # repairs. Each paragraph is shown by its opening words.
            shown = "; ".join(repr(" ".join(p.split()[:6]) + " ...") for p, f in zip(paras, firsts, strict=True)
                              if f == top)
            v.append(f"paragraphs: {firsts.count(top)} of {len(firsts)} open with '{top}'; reopen at least "
                     f"{firsts.count(top) - len(firsts) // 3} of these differently: {shown}")
    heads = [s.get("heading", "") for s in secs]
    taken = rules.get("taken_headings") or set()
    for i, h in enumerate(heads):
        if rules.get("heading_question") and not h.strip().endswith("?"):
            v.append(f"sections[{i}].heading: this format's headings are questions ending with '?': {h!r}")
        if rules.get("heading_no_wh") and _WH.match(h):
            v.append(f"sections[{i}].heading: must not start with What/Why/How: {h!r}")
        if norm_heading(h) in taken:
            v.append(f"sections[{i}].heading: another post already uses {h!r}; write a different one")
    firstw = [norm_heading(h).split(" ")[0] for h in heads if norm_heading(h)]
    for w in set(firstw):
        if firstw.count(w) > 2:
            v.append(f"headings: {firstw.count(w)} start with '{w}'; vary them")
    key = rules.get("special")
    if key:
        sp = SPECIALS[key]
        items = essay.get(key) or []
        ilo, ihi = sp["items"]
        if not ilo <= len(items) <= ihi:
            v.append(f"{key}: needs {ilo} to {ihi} items, has {len(items)}")
        for i, it in enumerate(items):
            for f in sp["fields"]:
                if not str((it or {}).get(f, "")).strip():
                    v.append(f"{key}[{i}].{f}: empty")
        names = rules.get("pick_names") or []
        if key == "picks" and names:
            norm_names = {norm_heading(n): n for n in names}
            for i, it in enumerate(items):
                if norm_heading((it or {}).get("pick", "")) not in norm_names:
                    v.append(f"picks[{i}].pick must be exactly one of {names}")
            for n in names:
                if sum(norm_heading((it or {}).get("pick", "")) == norm_heading(n) for it in items) < 2:
                    v.append(f"picks: needs at least two items for {n}")
        if key == "quiz":
            v += quiz_violations(items)
        if "source" in sp["fields"]:
            n_src = rules.get("n_sources") or 0
            for i, it in enumerate(items):
                src = (it or {}).get("source")
                if not isinstance(src, int) or isinstance(src, bool) or not 1 <= src <= n_src:
                    v.append(f"{key}[{i}].source: must be a SOURCE number from 1 to {n_src}, not {src!r}")
    v += _pace(essay, heads, paras, rules.get("prose"))
    return v


def quiz_violations(items: list) -> list[str]:
    """Each question answerable on the page: enough distinct options, and an
    `answer` that points at one of them. A quiz whose right answer is missing
    or out of range would mark every reader wrong."""
    v: list[str] = []
    olo, ohi = QUIZ_OPTIONS
    for i, it in enumerate(items):
        opts = [str(o).strip() for o in (it or {}).get("options") or []]
        if not olo <= len(opts) <= ohi:
            v.append(f"quiz[{i}].options: needs {olo} to {ohi} options, has {len(opts)}")
        if len({o.lower() for o in opts}) != len(opts) or not all(opts):
            v.append(f"quiz[{i}].options: every option must be non-empty and different")
        a = (it or {}).get("answer")
        if not isinstance(a, int) or isinstance(a, bool) or not 0 <= a < len(opts):
            v.append(f"quiz[{i}].answer: must be the 0-based index of one option, not {a!r}")
    return v


#: A LAST HEADING THAT IS A CHOICE. Was, on 2026-10-06, the last section of 11
#: of the 12 drafts ("When to use...", "Should your team adopt...", "How should
#: an incoming task be routed?"). The closing is the format's own
#: (blog_formats.yaml `closing`).
CHOICE_HEADING = re.compile(
    r"\b(choos\w*|choice|select\w*|which\b|when to use|should (you|your|teams?)\b|pick\w*|adopt\w*|"
    r"rout(e|es|ed|ing)\b)", re.I)


def sentences(text: str) -> list[str]:
    """Sentences of a paragraph. A «fragment»'s own full stops do not end one."""
    flat = GUILLEMET.sub(lambda m: "\u00ab" + re.sub(r"[.!?]", "", m.group(1)) + "\u00bb", text)
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\u00ab`(\d])", flat) if s.strip()]


def _pace(essay: dict, heads: list[str], paras: list[str], prose: dict | None) -> list[str]:
    """FAST PROSE, CHECKED (2026-10-06): sentence length, lead length, and a
    last section that is the format's closing rather than a choice."""
    if not prose:
        return []
    v: list[str] = []
    sents = [s for p in paras for s in sentences(p)]
    # OUR WORDS ARE COUNTED, AN ENGINEER'S QUOTE IS ONE (2026-10-13). A quote may
    # run 30 words and cannot be split, so counting it made a sentence carrying
    # one unfixable: an Opus 5 vs GPT-5.6 Sol draft held at a 43-word sentence
    # whose length was its quote. The limits are on how WE write.
    lens = [len(GUILLEMET.sub(" Q ", s).split()) for s in sents]
    if lens:
        med = sorted(lens)[len(lens) // 2]
        if med > prose["sentence_median_max"]:
            # NAMES THE LONGEST (2026-10-13): "split the long ones" alone held a
            # draft at a median of 16 for four repairs running.
            longest = sorted(zip(lens, sents, strict=True), key=lambda t: -t[0])[:4]
            shown = "; ".join(f"({n} words) {snt[:80]!r}" for n, snt in longest)
            v.append(f"sentences: the median is {med} words; keep it at {prose['sentence_median_max']} "
                     f"or under - split the long ones, starting with: {shown}")
        for s, n in [(s, n) for s, n in zip(sents, lens, strict=True) if n > prose["sentence_max"]][:5]:
            v.append(f"a sentence of {n} words (limit {prose['sentence_max']}); split it: {s[:90]!r}")
    lw = len(GUILLEMET.sub(r"\1", essay.get("tldr", "")).split())
    if lw > prose["lead_words_max"]:
        v.append(f"tldr: {lw} words; the lead is one line of at most {prose['lead_words_max']} words")
    if heads and CHOICE_HEADING.search(heads[-1]):
        v.append(f"sections[{len(heads) - 1}].heading: the last section is this format's closing, "
                 f"not a choice between options: {heads[-1]!r}")
    v += _lively(paras, lens, prose)
    return v


_LEANS_BACK = re.compile(r"^\s*(this|that|it|these|those|such)\b", re.I)
#: An "X, not Y" contrast in a sentence: a comma, then "not" and a word.
CONTRAST = re.compile(r",\s+not\s+(?:a |an |the )?[a-z][a-z-]+", re.I)
_CONTENT_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-.]{4,}")


def _lively(paras: list[str], lens: list[int], prose: dict) -> list[str]:
    """LIVELIER AND LESS ALIKE (blog_formats.yaml `prose`, measured 2026-10-08):
    stock words capped, set phrases refused, prices left to the rate card, and
    since the slop audit (2026-12-23) "X, not Y" contrasts and punchline pairs
    capped. Rhythm is NOT here: it is a recorded reading (`rhythm_cv`), not a
    gate - see blog_formats.yaml.

    THE SHORT-SENTENCE RULE IS GONE (anooj, 2026-12-23, slop audit decision 3).
    It wanted a sentence of 8 words or fewer in 40% of longer paragraphs, and
    the audit traced the paired punchlines ("The file travels. The address
    does not.") to it. Of the 498 stored posts not rejected that day, this
    check flags 66 for punchline pairs and 144 for contrasts (blog_formats.yaml
    `prose`, where the per-post distribution is)."""
    v: list[str] = []
    own = [GUILLEMET.sub(" ", p) for p in paras]
    # "X, NOT Y" (slop audit: "say what the thing is and stop"). A STYLE line:
    # some contrasts carry a rule ("per 1M tokens, not per request"), so the
    # cap leaves room for them.
    contrasts = [snt for p in own for snt in sentences(p) if CONTRAST.search(snt)]
    if len(contrasts) > prose["contrast_max"]:
        shown = "; ".join(f"{snt[:100]!r}" for snt in contrasts[:5])
        v.append(f"contrasts: {len(contrasts)} \"X, not Y\" sentences (at most {prose['contrast_max']}); "
                 f"say what the thing is and stop in: {shown}")
    pairs = []
    # The quote's words COUNT here (r"\1", as the sentence lengths above): a
    # sentence that is mostly a «quote» is not short. Blanking it made 'It
    # might be. The authors report «...».' read as two short sentences.
    for p in (GUILLEMET.sub(r"\1", p) for p in paras):
        s = sentences(p)
        if len(s) >= 3 and all(len(x.split()) <= prose["punchline_words"] for x in s[-2:]):
            pairs.append(" ".join(s[-2:]))
    if len(pairs) > prose["punchline_pairs_max"]:
        shown = "; ".join(f"{x[:100]!r}" for x in pairs[:4])
        v.append(f"punchlines: {len(pairs)} paragraphs end on two short sentences (at most "
                 f"{prose['punchline_pairs_max']}); make each one ordinary sentence: {shown}")
    body = GUILLEMET.sub(" ", " ".join(paras)).lower()
    words = re.findall(r"[a-z]+", body)
    for w, cap in prose["word_caps"].items():
        n = words.count(w)
        if n > cap:
            # THE REFUSAL NAMES THE SENTENCES (2026-10-13). A count alone left the
            # model with nothing to act on: the DeepSeek V4 Flash field report
            # held at 'whether' x3 for three repairs running and the build
            # stopped. Same fix as the verbatim hints: say exactly where.
            where = [snt for p in paras for snt in sentences(GUILLEMET.sub(" ", p))
                     if re.search(rf"\b{re.escape(w)}\b", snt, re.I)]
            shown = "; ".join(f"{snt[:90]!r}" for snt in where[:4])
            v.append(f"vocabulary: '{w}' used {n} times (at most {cap}); rewrite {n - cap} of these "
                     f"without it: {shown}")
    for phrase in prose["avoid_phrases"]:
        if phrase.lower() in body:
            # NAMES THE SENTENCE (2026-10-13): the bare refusal held a MiniMax M3
            # field report at 'not proof that' for four repairs - the phrase sat
            # at the end of a long paragraph the model never found.
            where = [snt for p in paras for snt in sentences(GUILLEMET.sub(" ", p)) if phrase.lower() in snt.lower()]
            shown = "; ".join(f"{snt[:110]!r}" for snt in where[:3])
            v.append(f"vocabulary: the stock phrase '{phrase}' is refused; say it another way"
                     + (f" in: {shown}" if shown else ""))
    n_price = body.count("per million")
    if n_price > prose["price_recital_max"]:
        where = [snt for p in paras for snt in sentences(GUILLEMET.sub(" ", p)) if "per million" in snt.lower()]
        shown = "; ".join(f"{snt[:90]!r}" for snt in where[:6])
        v.append(f"prices recited {n_price} times in prose ('per million'); the rate card shows them - "
                 f"keep at most {prose['price_recital_max']}. Remove the price from these: {shown}")
    return v


def rhythm_cv(essay: dict | None) -> float | None:
    """Sentence-length spread / mean over the essay's paragraphs, RECORDED on
    each attempt beside `prose.rhythm_cv_target` (rule 8: unmeasured, so not a
    gate). Read by the attempt line below and kept in the run record, which is
    where a later calibration reads it. None when there are too few sentences
    to say - not 0, which would read as perfectly even."""
    import statistics

    paras = [p for s in (essay or {}).get("sections") or [] for p in s.get("paragraphs") or []]
    lens = [len(GUILLEMET.sub(r"\1", s).split()) for p in paras for s in sentences(p)]
    if len(lens) < 4 or statistics.mean(lens) == 0:
        return None
    return round(statistics.pstdev(lens) / statistics.mean(lens), 3)


TRANSIENT_RETRIES = 2


def call_transient_safe(key, base, messages, label, record, tool=None) -> dict:
    import time

    for n in range(TRANSIENT_RETRIES + 1):
        try:
            return call_model(key, base, messages, tool)
        except (ProviderTransient, httpx.TransportError) as e:
            record.setdefault("transient_errors", []).append(str(e)[:300])
            if n == TRANSIENT_RETRIES:
                raise BuildError(f"provider failed {n + 1} times running: {e}") from e
            print(f"  [{label}] provider error, retrying the same request: {str(e)[:120]}", flush=True)
            time.sleep(10 * (n + 1))
    raise AssertionError("unreachable")


#: How many repair rounds style problems get before they become reviewer notes.
STYLE_REPAIRS = 1

#: THE STYLE RULES, NAMED - an allowlist on purpose. Anything not listed is an
#: integrity problem and keeps failing the draft: a new message nobody
#: classified must never be waved through as style (rule 12). Integrity, never
#: here: verbatim quotes, figures, embed-only sources, credits, handles and
#: links, scores, counts of people, visuals' values, pictures, FAQ and keywords.
STYLE_RULES = (
    re.compile(r"^paragraphs: \d+ of \d+ open with"),        # repeated paragraph openings
    re.compile(r"^paragraphs: median length"),
    re.compile(r"^vocabulary: "),                             # word caps and stock phrases
    re.compile(r"^contrasts: "),                              # "X, not Y" over the cap
    re.compile(r"^punchlines: "),                             # paragraphs ending on two short sentences
    re.compile(r"^sentences: the median"),
    re.compile(r": a sentence of \d+ words"),
    re.compile(r"^the post reads as \d+ words"),              # length
    re.compile(r"^prices recited "),
    re.compile(r"^sections\[\d+\]: needs \d+ to \d+ paragraphs"),
    re.compile(r"^headings: "),
    re.compile(r": refers to its inputs"),
    re.compile(r"^pictures\[\d+\]\.anchor: names nothing from anchor_terms"),   # a weight (rule 8)
    re.compile(r"^[^:]+: advice: "),         # writer_habits.yaml `advisory` (#853 review)
)


def is_style(violation: str) -> bool:
    return any(p.search(violation) for p in STYLE_RULES)


def synthesise(post, docs, facts, key, base) -> dict:
    context = "\n".join(d["text"] for d in docs) + "\n" + fact_lines(facts)
    seed = [{"role": "system", "content": post.get("system", SYSTEM)},
            {"role": "user", "content": user_message(post, docs, facts)}]
    messages = seed[:]
    best = None
    record = post["_record"] = {"post": post["key"], "requested_model": GEN_MODEL,
              "started": datetime.now(UTC).isoformat(timespec="seconds"),
              "selection": post.get("_selection"),
              "documents": [{k: d[k] for k in ("thread_context_id", "source", "chars", "truncated", "why") if k in d}
                            for d in docs],
              "facts": [f["canonical_id"] for f in facts], "attempts": [], "passed": False,
              "plan": post.get("plan")}
    try:
        for attempt in range(1 + MAX_REPAIRS):
            try:
                got = call_transient_safe(key, base, messages, post["key"], record, post.get("tool"))
            except CallFailed as e:
                # ANSWERED AND UNUSABLE IS STILL SPEND. Into the ledger, then fail
                # as before - the failure is the same, only no longer free.
                record["attempts"].append({**e.got, "unwrapped": False, "violations": None,
                                           "failed": str(e)[:300], "essay": None, "raw": None})
                record_spend(record, len(record["attempts"]) - 1)
                raise
            # EVERY CALL IS SPEND, a refused draft included: into the ledger
            # BEFORE the checks run, so a check that crashes cannot lose the row
            # (2026-10-13: Gemma 4 returned `code` as a list, check() raised, and
            # the call never reached the ledger). Filled in once checked.
            attempt_row = {"served": got["served"], "provider": got["provider"],
                           "generation_id": got["generation_id"], "unwrapped": False,
                           "usage": got["usage"], "violations": None, "rhythm_cv": None,
                           "essay": None, "raw": got["call"]["function"]["arguments"]}
            record["attempts"].append(attempt_row)
            record_spend(record, len(record["attempts"]) - 1)
            ui_status(item=post["key"], item_state="checking", attempt=attempt + 1)
            raw = got["call"]["function"]["arguments"]
            wrapped = False
            try:
                essay = json.loads(raw)
                # Measured 2026-10-01: after a malformed draw Flash nested the
                # whole essay as {"arguments": {...}} three times running. The
                # content is all there; unwrap it, record that we did, and let
                # the full check run on what is inside.
                while isinstance(essay, dict) and list(essay) == ["arguments"]:
                    inner = essay["arguments"]
                    essay = json.loads(inner) if isinstance(inner, str) else inner
                    wrapped = True
                if not isinstance(essay, dict):
                    raise json.JSONDecodeError("not an object", raw, 0)
                violations = check(essay, context, post.get("rules"),
                                   post.get("experience_text", ""), post.get("seo"),
                                   [d["text"] for d in docs] if post.get("names") else None,
                                   [d["source"] for d in docs] if post.get("names") else None,
                                   tuple(post.get("embed_only") or ()))
            except json.JSONDecodeError as e:
                essay, violations = None, [f"arguments are not valid JSON: {e}"]
            attempt_row.update({"unwrapped": wrapped, "violations": violations,
                                "rhythm_cv": rhythm_cv(essay), "essay": essay,
                                "raw": None if essay else raw})
            print(f"  [{post['key']}] attempt {attempt + 1}: served={got['served']} "
                  f"violations={len(violations)} words={words_in(essay) if essay else '-'} "
                  f"rhythm={record['attempts'][-1]['rhythm_cv']} "
                  f"(target {((post.get('rules') or {}).get('prose') or {}).get('rhythm_cv_target', 'n/a')}, recorded)")
            # STYLE IS ADVISORY AFTER ONE REPAIR (2026-10-13, team decision on
            # cost). Measured that day over 30 runs: 10 failed with ONLY style
            # left - every quote and figure correct - and 23% of writing spend
            # ($0.096 of $0.414) paid for repairs that fixed style alone. Style
            # gets STYLE_REPAIRS rounds; what remains passes as notes for the
            # human reviewer. Integrity rules keep every round and still fail.
            gate = [x for x in violations if not is_style(x)]
            style = [x for x in violations if is_style(x)]
            if not gate and (not style or attempt >= STYLE_REPAIRS):
                record["passed"], record["essay"] = True, essay
                record["style_notes"] = style
                return record
            if essay is None or not essay.get("sections"):
                # NOTHING TO REPAIR IN THIS DRAW. Measured 2026-10-01: feeding a
                # broken call back produced two empty essays in a row. Fall back
                # to the best draft so far if there is one - a Gemini run threw
                # away a 3-violation draft by restarting from the brief here -
                # and only start over when nothing usable exists yet.
                if best is None:
                    messages = seed[:]
                continue
            # REPAIR FROM THE BEST DRAFT SO FAR, NOT THE LATEST. Measured
            # 2026-10-01: an Opus run went 24 -> 9 -> 5 -> 10 violations, because
            # every repair rewrites the whole essay and a bad round threw away
            # the 5-violation draft. One draft in the prompt, never the history.
            if best is None or len(violations) < len(best[1]):
                best = (got, violations)
            b_got, b_viol = best
            messages = seed + [
                {"role": "assistant", "content": b_got["message"].get("content") or "",
                 "tool_calls": [b_got["call"]]},
                {"role": "tool", "tool_call_id": b_got["call"]["id"],
                 "content": ("REJECTED by the checker. Call publish_essay again with the COMPLETE essay: "
                             "copy every section, paragraph, matrix row and branch unchanged EXCEPT the "
                             "exact items listed, and fix those without introducing new problems:\n- "
                             + "\n- ".join(b_viol[:60]))},
            ]
        raise BuildError(f"{post['key']}: still failing after {MAX_REPAIRS} repairs: "
                         + "; ".join(record['attempts'][-1]['violations'][:8]))
    finally:
        save(record)


def ledger_kwargs(record: dict, i: int) -> dict:
    """The `spend_ledger.record` arguments for attempt `i` of a synthesis record:
    one model call, stage 'blog', OUTSIDE the daily cap (judge/spend_ledger.py).

    THE SAME FOR A LIVE CALL AND A BACKFILL (scripts/backfill_blog_spend.py), so
    both produce one ledger id and recording a call twice is a no-op. Hence
    `at` is the synthesis's start, not the call's moment - a post's attempts
    fall within its few minutes, and the ledger is read by month - and the
    attempt number is in `run_id`, which also names the saved record file.

    usd is what OpenRouter REPORTED for the call (`usage.cost`); a call it did
    not price is `unpriced` (usd 0), never priced here on a guess. A transport
    error before a response is not a row: no usage was returned for it.
    """
    a = record["attempts"][i]
    u = a.get("usage") or {}
    return {
        "stage": "blog",
        "model": a.get("served") or record.get("requested_model") or GEN_MODEL,
        "input_tokens": int(u.get("prompt_tokens") or 0),
        "output_tokens": int(u.get("completion_tokens") or 0),
        "at": datetime.fromisoformat(record["started"]),
        "run_id": f"blog:{record['post']}@{record['started']}#{i + 1}",
        "reported": True,
        "reported_usd": u.get("cost"),
    }


def record_spend(record: dict, i: int) -> None:
    """Write attempt `i` to the spend ledger: the local file, then the shared
    table. Never raises - the call is already paid for, and a lost telemetry row
    must not lose the draft as well.

    ⚠ THE DSN IS PASSED, NOT LEFT TO THE ENVIRONMENT. `env()` reads .env into a
      dict and never sets os.environ, so a run started from a terminal has no
      DATABASE_URL there, and `spend_ledger.record` alone wrote the local file
      only - silently (found 2026-10-07, when the backfill did the same thing).
    """
    try:
        from judge import spend_ledger

        call = spend_ledger.record(**ledger_kwargs(record, i), to_database=False)
        dsn = env().get("DATABASE_URL")
        if not dsn:
            print(f"  [{record['post']}] spend kept in the local ledger file only: no "
                  "DATABASE_URL", flush=True)
            return
        spend_ledger.append_to_database([call], dsn=dsn)
    except Exception as e:  # noqa: BLE001
        print(f"  [{record['post']}] spend not recorded: {type(e).__name__}: {e}", flush=True)


def save(record: dict) -> Path:
    d = RUNS / record["post"]
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{record['started'].replace(':', '')}.json"
    p.write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return p


def latest_passing(key: str) -> dict:
    for p in sorted((RUNS / key).glob("*.json"), reverse=True):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("passed") and rec.get("requested_model") == GEN_MODEL:
            return rec
    raise BuildError(f"--reuse: no passing run saved for {key!r} under {RUNS / key}")


# ── 4 · rendering ────────────────────────────────────────────────────────────

CSS = """
:root{
  --bg:#0a0c10; --panel:#10141b; --panel2:#151a23; --line:#222a36; --line2:#2c3544;
  --text:#e8edf5; --body:#c9d2df; --muted:#95a1b4; --dim:#667286;
  --accent:#7aa2ff; --accent2:#a78bfa; --good:#3ecf8e; --bad:#f2716b; --neu:#8492a8; --warn:#e3b341;
  --sans:Inter,"Segoe UI",system-ui,-apple-system,Roboto,Helvetica,Arial,sans-serif;
  --mono:"JetBrains Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace;
  --radius:14px;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:
  radial-gradient(900px 480px at 12% -8%,rgba(122,162,255,.09),transparent 60%),
  radial-gradient(760px 420px at 100% 0%,rgba(167,139,250,.07),transparent 60%),var(--bg);
  color:var(--text);font:17.5px/1.75 var(--sans);-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.topbar{border-bottom:1px solid var(--line);background:rgba(10,12,16,.72);backdrop-filter:blur(8px);
  position:sticky;top:0;z-index:5}
.topbar .in{max-width:1200px;margin:0 auto;padding:.7rem 1.2rem;display:flex;gap:1rem;align-items:center;
  font-family:var(--mono);font-size:.78rem;color:var(--muted)}
.topbar b{color:var(--text);letter-spacing:.06em}
.wrap{max-width:1200px;margin:0 auto;padding:2.8rem 1.2rem 5rem}
.hero{max-width:880px;margin-bottom:2.4rem}
.kicker{font-family:var(--mono);font-size:.72rem;letter-spacing:.18em;text-transform:uppercase;color:var(--accent)}
h1{font-size:clamp(2rem,4.4vw,3.2rem);line-height:1.08;letter-spacing:-.025em;margin:.55rem 0 .9rem;font-weight:700}
.dek{font-size:1.22rem;line-height:1.6;color:var(--muted);max-width:62ch;margin:0}
.byline{margin-top:1.1rem;font-family:var(--mono);font-size:.78rem;color:var(--dim);display:flex;gap:1.1rem;flex-wrap:wrap}
.tags{display:flex;gap:.45rem;flex-wrap:wrap;margin-top:.9rem}
.tag{font-family:var(--mono);font-size:.7rem;padding:.18rem .6rem;border:1px solid var(--line2);border-radius:999px;color:var(--muted)}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 290px;gap:3.2rem;align-items:start}
@media(max-width:1000px){.layout{grid-template-columns:1fr}.side{order:-1}}
article{min-width:0;max-width:770px}
article p{color:var(--body);margin:1.1rem 0}
article h2{font-size:1.66rem;letter-spacing:-.015em;line-height:1.25;margin:3.4rem 0 .5rem;padding-top:.4rem}
article h2 .num{font-family:var(--mono);font-size:.78rem;color:var(--accent);display:block;letter-spacing:.14em;margin-bottom:.35rem}
article h3{font-size:1.14rem;margin:2.1rem 0 .2rem;color:var(--text)}
.thesis{font-size:1.08rem;color:#dde4ef !important;border-left:2px solid var(--line2);padding-left:1rem}
code{font-family:var(--mono);font-size:.86em;background:var(--panel2);border:1px solid var(--line);
  border-radius:6px;padding:.08rem .36rem;color:#dbe4ff}
q.iq{quotes:"\\201C" "\\201D";color:#e9eef8;font-style:italic}
.takeaway{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line2);
  border-left:3px solid var(--accent);border-radius:var(--radius);padding:1.35rem 1.55rem;margin:0 0 2.2rem}
.takeaway .lbl{font-family:var(--mono);font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:var(--accent)}
.takeaway p{margin:.55rem 0 0;color:#dde4ef;font-size:1.06rem}
figure.pq{margin:1.6rem 0;padding:1.1rem 1.35rem;background:var(--panel);border:1px solid var(--line);
  border-left:3px solid var(--accent2);border-radius:0 12px 12px 0}
figure.pq blockquote{margin:0;font-size:1.05rem;line-height:1.62;color:#e9eef7}
figure.pq blockquote::before{content:"\\201C";color:var(--dim);margin-right:.1rem}
figure.pq blockquote::after{content:"\\201D";color:var(--dim)}
figure.pq figcaption{margin-top:.55rem;font-family:var(--mono);font-size:.72rem;color:var(--dim);letter-spacing:.04em}
.chart{margin:1.7rem 0 2rem;padding:1.15rem 1.15rem .75rem;background:var(--panel);border:1px solid var(--line);border-radius:var(--radius)}
.chart .cap{font-family:var(--mono);font-size:.74rem;color:var(--dim);margin:.45rem .2rem 0;line-height:1.55}
.chart .ttl{font-weight:600;font-size:.96rem;margin:0 .2rem .6rem;color:var(--text)}
svg{display:block;width:100%;height:auto}
.svt{font-family:var(--mono);font-size:12px;fill:var(--muted)}
.svs{font-family:var(--mono);font-size:11px;fill:var(--dim)}
.svb{font-family:var(--sans);font-size:13px;fill:var(--text);font-weight:600}
.svh{font-family:var(--mono);font-size:11px;fill:var(--accent);letter-spacing:.12em}
.good{fill:var(--good)} .bad{fill:var(--bad)} .neu{fill:var(--neu)} .acc{fill:var(--accent)} .acc2{fill:var(--accent2)}
.gridl{stroke:var(--line);stroke-width:1} .axis{stroke:var(--line2);stroke-width:1}
.tbl{border:1px solid var(--line);border-radius:12px;overflow:hidden;overflow-x:auto;margin:1.4rem 0 1.7rem}
table{width:100%;border-collapse:collapse;font-size:.9rem;margin:0}
th,td{padding:.66rem .85rem;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{font-family:var(--mono);font-size:.7rem;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);background:var(--panel2);font-weight:500}
td{color:var(--body)} tr:last-child td{border-bottom:0}
td.n{font-family:var(--mono);text-align:right;white-space:nowrap;color:var(--text)}
td b{color:var(--text)}
.bdg{font-family:var(--mono);font-size:.68rem;padding:.14rem .52rem;border-radius:999px;border:1px solid;white-space:nowrap}
.bdg.g{color:var(--good);border-color:rgba(62,207,142,.4)} .bdg.r{color:var(--bad);border-color:rgba(242,113,107,.4)}
.bdg.y{color:var(--warn);border-color:rgba(227,179,65,.4)} .bdg.b{color:var(--accent);border-color:rgba(122,162,255,.4)}
.bdg.p{color:var(--accent2);border-color:rgba(167,139,250,.4)} .bdg.m{color:var(--muted);border-color:var(--line2)}
.ratios{display:grid;grid-template-columns:repeat(3,1fr);gap:.8rem;margin:1.3rem 0}
@media(max-width:640px){.ratios{grid-template-columns:1fr}}
.ratio{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:1rem}
.ratio .v{font-family:var(--mono);font-size:1.7rem;font-weight:600;color:var(--text);line-height:1}
.ratio .k{font-size:.82rem;color:var(--muted);margin-top:.4rem;line-height:1.45}
.callout{border:1px solid var(--line2);background:var(--panel2);border-radius:12px;padding:1rem 1.25rem;margin:1.5rem 0}
.callout .lbl{font-family:var(--mono);font-size:.7rem;letter-spacing:.14em;text-transform:uppercase;color:var(--warn)}
.callout p{margin:.45rem 0 0;font-size:.95rem}
.codehead{font-family:var(--mono);font-size:.72rem;color:var(--dim);margin:1.6rem 0 -.9rem;letter-spacing:.06em}
pre{background:#0d1117;border:1px solid var(--line);border-radius:12px;padding:1rem 1.15rem;overflow-x:auto;
  font-family:var(--mono);font-size:.8rem;line-height:1.65;color:#c9d6ea;margin:1.3rem 0}
pre .c{color:#6f7f96} pre .s{color:#8fd6a6} pre .k{color:#c4a5ff}
.side{position:sticky;top:4.4rem}
@media(max-width:1000px){.side{position:static}}
.scard{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:1.1rem 1.2rem}
.scard + .scard{margin-top:1rem}
.scard .lbl{font-family:var(--mono);font-size:.68rem;letter-spacing:.16em;text-transform:uppercase;color:var(--accent)}
.scard ol{margin:.6rem 0 0;padding-left:1.15rem;font-size:.88rem}
.scard ol li{margin:.32rem 0;color:var(--muted)}
.scard ol li a{color:var(--muted)} .scard ol li a:hover{color:var(--text)}
.scard ul.dec{list-style:none;margin:.6rem 0 0;padding:0;font-size:.88rem}
.scard ul.dec li{position:relative;padding-left:1.15rem;margin:.55rem 0;color:var(--body);line-height:1.5}
.scard ul.dec li::before{content:"\\2192";position:absolute;left:0;color:var(--accent);font-family:var(--mono)}
.scard a.rel{display:block;padding:.55rem .7rem;border:1px solid var(--line);border-radius:10px;margin-top:.5rem;font-size:.86rem}
footer{margin-top:4rem;border-top:1px solid var(--line);padding-top:1.4rem;color:var(--dim);font-size:.82rem;max-width:770px}
.hub-h{max-width:840px;margin-bottom:2.4rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:1.2rem}
.card{display:block;background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line);
  border-radius:var(--radius);padding:1.45rem 1.45rem 1.2rem;color:var(--text);transition:border-color .15s,transform .15s}
.card:hover{border-color:var(--line2);transform:translateY(-2px);text-decoration:none}
.card h3{font-size:1.3rem;line-height:1.3;margin:.55rem 0 .5rem;letter-spacing:-.01em}
.card p{color:var(--muted);font-size:.93rem;margin:.4rem 0}
.card .meta{display:flex;justify-content:space-between;font-family:var(--mono);font-size:.72rem;color:var(--dim);margin-top:1rem}
.card .sum{border-top:1px solid var(--line);margin-top:.9rem;padding-top:.8rem;font-size:.88rem;color:var(--body)}
""" + """
.tldr{background:linear-gradient(180deg,var(--panel2),var(--panel));border:1px solid var(--line2);
  border-left:3px solid var(--accent);border-radius:var(--radius);padding:1.35rem 1.55rem;margin:0 0 2.2rem}
.tldr .lbl{font-family:var(--mono);font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:var(--accent)}
.tldr p{margin:.55rem 0 0;color:#dde4ef;font-size:1.06rem}
.mx td.route{white-space:nowrap}
.dtree{margin:1.6rem 0 2.2rem}
.dtree .q{background:var(--panel2);border:1px solid var(--accent);border-radius:12px;padding:.9rem 1.15rem;
  font-weight:600;color:var(--text);text-align:center;max-width:560px;margin:0 auto;position:relative}
.dtree .q::after{content:"";position:absolute;left:50%;bottom:-1.3rem;height:1.3rem;border-left:1px solid var(--line2)}
.dtree .br{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:.9rem;margin-top:1.3rem;
  padding-top:1.3rem;border-top:1px solid var(--line2)}
.dtree .b{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:.9rem 1rem;position:relative}
.dtree .b::before{content:"";position:absolute;left:50%;top:-1.3rem;height:1.3rem;border-left:1px solid var(--line2)}
.dtree .cond{font-family:var(--mono);font-size:.74rem;color:var(--warn);letter-spacing:.02em}
.dtree .out{color:var(--body);font-size:.92rem;margin:.45rem 0 .6rem;line-height:1.5}
.illus{font-family:var(--mono);font-size:.66rem;letter-spacing:.12em;text-transform:uppercase;color:var(--accent2);margin-right:.5rem}
"""


def inline(text: str) -> str:
    s = esc(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"«([^»]+)»", r'<q class="iq">\1</q>', s)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "section"


def code_block(src: str, label: str) -> str:
    out = []
    for line in esc(src.rstrip()).split("\n"):
        i = line.find("#")
        out.append(line[:i] + f'<span class="c">{line[i:]}</span>' if i >= 0 else line)
    return (f'<div class="codehead"><span class="illus">Illustrative</span>{esc(label)}</div>'
            "<pre>" + "\n".join(out) + "</pre>")


def official_embed(source: str, url: str) -> dict:
    """What the page needs to draw the platform's OWN embed of a post.

    Reddit: its oEmbed endpoint, so the title, author and community are what
    Reddit returns - the hand-written blockquote did not render (2026-10-13).
    Only those fields travel, never Reddit's HTML: views.js rebuilds the
    documented markup from them. X: the post URL alone; X renders the rest.
    A post that cannot be fetched (deleted, removed) fails the export rather
    than shipping an embed of nothing (rule 12).
    """
    if source == "x":
        if not re.match(r"^https://(x|twitter)\.com/\w+/status/\d+", url or ""):
            raise BuildError(f"not an X post URL: {url!r}")
        return {"platform": "x", "url": url}
    if source == "reddit":
        if not re.match(r"^https://www\.reddit\.com/r/\w+/comments/\w+", url or ""):
            raise BuildError(f"not a Reddit post URL: {url!r}")
        ua = env().get("USER_AGENT")
        if not ua:
            raise BuildError("USER_AGENT is not set; the oEmbed request needs an identifying User-Agent (NFR-5)")
        r = httpx.get("https://www.reddit.com/oembed", params={"url": url}, timeout=20,
                      headers={"User-Agent": ua}, follow_redirects=True)
        if r.status_code != 200:
            raise BuildError(f"Reddit oEmbed {r.status_code} for a chosen post; it may be deleted")
        o = r.json()
        community = re.match(r"^https://www\.reddit\.com/r/(\w+)/", url).group(1)
        return {"platform": "reddit", "url": url, "title": o.get("title") or "",
                "author": o.get("author_name") or "", "community": community}
    raise BuildError(f"no official embed for source {source!r}")


def source_of(passage: str, docs, avoid: frozenset | set = frozenset()) -> dict:
    """The document a verbatim passage came from. Raises if none holds it: the
    check already proved it is there, so a miss here is a defect, not absence.

    A document whose source is in `avoid` is taken only when no other holds the
    passage - the same rule `embed_violations` applies (a quote is refused only
    when it appears in embed-only sources ALONE). Measured 2026-10-14: «100%»
    sat in a Reddit thread and a quotable source, the check passed it, and this
    took the Reddit thread because it came first - failing a paid, passing post
    at export."""
    n = norm(passage)
    held = [d for d in docs if n in norm(d["text"])]
    if not held:
        raise BuildError(f"quoted passage not found at render time: {passage[:60]!r}")
    return next((d for d in held if d["source"] not in avoid), held[0])


def route_badge(route: str) -> str:
    r = route.lower()
    tone = "p" if "opus" in r else "b" if "sonnet" in r else "g" if "haiku" in r or "low" in r else "y"
    return f'<span class="bdg {tone}">{esc(route)}</span>'


def price_table(facts) -> str:
    rows = "".join(
        f"<tr><td><b>{esc(fact_name(f))}</b></td>"
        f"<td class=\"n\">{esc(money(f['price_in']) or 'not published')}</td>"
        f"<td class=\"n\">{esc(money(f['price_out']) or 'not published')}</td>"
        f"<td class=\"n\">{esc(money(f['price_cached_read']) or 'not published')}</td></tr>"
        for f in facts)
    return ('<h3>List prices</h3><div class="tbl"><table><thead><tr><th>Model</th><th>Input $/M</th>'
            f'<th>Output $/M</th><th>Cached input $/M</th></tr></thead><tbody>{rows}</tbody></table></div>'
            '<p style="font-size:.85rem;color:var(--dim)">OpenRouter list prices as last polled into the '
            'registry. A price the provider does not publish is shown as not published, never as zero.</p>')


def render(post, essay, docs, facts):
    toc, body = [], []
    body.append(f'<div class="tldr"><div class="lbl">The short answer</div><p>{inline(essay["tldr"])}</p></div>')
    for i, s in enumerate(essay["sections"], 1):
        a = slug(s["heading"])
        toc.append((a, s["heading"]))
        body.append(f'<h2 id="{a}"><span class="num">{i:02d}</span>{esc(s["heading"])}</h2>')
        paras = [f"<p>{inline(p)}</p>" for p in s["paragraphs"]]
        if s.get("pull_quote"):
            pq = (f'<figure class="pq"><blockquote>{esc(s["pull_quote"])}</blockquote>'
                  f'<figcaption>Engineer report</figcaption></figure>')
            paras.insert(min(2, len(paras)), pq)
        if has_code(s):
            paras.append(code_block(s["code"]["source"], s["code"]["label"]))
        body += paras
    m, t = essay["scenario_matrix"], essay["decision_tree"]
    toc.append(("matrix", m["title"]))
    rows = "".join(f"<tr><td><b>{inline(r['scenario'])}</b></td><td>{inline(r['tradeoff'])}</td>"
                   f"<td>{inline(r['mitigation'])}</td><td class=\"route\">{route_badge(r['route'])}</td></tr>"
                   for r in m["rows"])
    body.append(f'<h2 id="matrix"><span class="num">Matrix</span>{esc(m["title"])}</h2>'
                '<div class="tbl mx"><table><thead><tr><th>Production scenario</th><th>Behavioral trade-off</th>'
                f'<th>Recommended mitigation</th><th>Route</th></tr></thead><tbody>{rows}</tbody></table></div>')
    toc.append(("decision", "Decision tree"))
    br = "".join(f'<div class="b"><div class="cond">{inline(b["condition"])}</div>'
                 f'<div class="out">{inline(b["outcome"])}</div>{route_badge(b["route"])}</div>'
                 for b in t["branches"])
    body.append(f'<h2 id="decision"><span class="num">Decision tree</span>{inline(t["question"])}</h2>'
                f'<div class="dtree"><div class="q">{inline(t["question"])}</div><div class="br">{br}</div></div>')
    body.append(price_table(facts))
    article = "\n".join(body)
    words = len(re.sub(r"<[^>]+>", " ", article).split())
    mins = max(1, math.ceil(words / 230))
    return article, toc, words, mins


def page(post, essay, article, toc, words, mins, related) -> str:
    title, desc = essay["title"], essay["description"][:160]
    ld = json.dumps({"@context": "https://schema.org", "@type": "Article", "headline": title,
                     "description": desc, "datePublished": TODAY.isoformat(),
                     "dateModified": TODAY.isoformat(), "wordCount": words,
                     "keywords": essay["keywords"], "author": {"@type": "Organization", "name": ORG},
                     "publisher": {"@type": "Organization", "name": ORG}, "isAccessibleForFree": True},
                    ensure_ascii=False, indent=2).replace("</", "<\\/")
    tags = "".join(f'<span class="tag">{esc(x)}</span>' for x in post["tags"])
    toc_html = "".join(f'<li><a href="#{a}">{esc(h)}</a></li>' for a, h in toc)
    dec = "".join(f"<li>{inline(d)}</li>" for d in essay.get("decisions") or [])
    rel = "".join(f'<a class="rel" href="./{f}">{esc(t)}</a>' for t, f in related)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta property="og:type" content="article">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta name="robots" content="noindex,nofollow">
<script type="application/ld+json">
{ld}
</script>
<style>{CSS}</style>
</head>
<body>
<div class="topbar"><div class="in"><b>FIELD NOTES</b><span>{esc(ORG)}</span><span style="margin-left:auto"><a href="./index.html">All essays</a></span></div></div>
<div class="wrap">
<header class="hero"><div class="kicker">{esc(post["kicker"])}</div><h1>{esc(title)}</h1>
<p class="dek">{inline(essay["dek"])}</p><div class="byline"><span>{TODAY.strftime("%d %B %Y")}</span><span>{mins} min read</span></div>
<div class="tags">{tags}</div></header>
<div class="layout">
<article>
{article}
</article>
<aside class="side">
<div class="scard"><div class="lbl">In this essay</div><ol>{toc_html}</ol></div>
{f'<div class="scard"><div class="lbl">Decisions it supports</div><ul class="dec">{dec}</ul></div>' if dec else ''}
<div class="scard"><div class="lbl">Continue reading</div>{rel}</div>
</aside>
</div>
<footer>
<p>Published {TODAY.isoformat()} · {esc(ORG)}. Synthesised by a language model from engineers' public
discussions. Passages in quotation marks are verified verbatim against the source text at build time, and
every figure in the prose is checked against the source text or the registry price sheet. Code samples are
illustrative patterns. No model is scored or ranked on quality.</p>
<p>Draft — not for external publication.</p>
</footer>
</div>
</body>
</html>
"""


def hub(entries) -> str:
    cards = []
    for post, essay, mins in entries:
        t = "".join(f'<span class="tag">{esc(x)}</span>' for x in post["tags"])
        cards.append(f'<a class="card" href="./{post["file"]}"><div class="kicker">{esc(post["kicker"])}</div>'
                     f'<h3>{esc(essay["title"])}</h3><p>{inline(essay["dek"])}</p><div class="tags">{t}</div>'
                     f'<div class="sum">{inline(essay["tldr"])}</div>'
                     f'<div class="meta"><span>{mins} min read</span><span>{TODAY.strftime("%d %b %Y")}</span></div></a>')
    ld = json.dumps({"@context": "https://schema.org", "@type": "CollectionPage", "name": f"Field Notes — {ORG}",
                     "hasPart": [{"@type": "Article", "headline": e["title"], "url": p["file"]}
                                 for p, e, _ in entries]}, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Field Notes — {esc(ORG)}</title>
<meta name="description" content="Long-form engineering essays on AI models in production.">
<meta property="og:title" content="Field Notes — {esc(ORG)}">
<meta property="og:description" content="Long-form engineering essays on AI models in production.">
<meta name="robots" content="noindex,nofollow">
<script type="application/ld+json">{ld}</script>
<style>{CSS}</style></head><body>
<div class="topbar"><div class="in"><b>FIELD NOTES</b><span>{esc(ORG)}</span></div></div>
<div class="wrap"><header class="hub-h"><div class="kicker">Field notes · {esc(ORG)}</div>
<h1>How AI models behave in production</h1><p class="dek">Long-form engineering essays on running frontier
models in real systems — the failure modes, the architecture that contains them, and the economics that decide
what is worth building.</p></header><div class="cards">{"".join(cards)}</div>
<footer><p>Draft — not for external publication.</p></footer></div></body></html>
"""


# ── UI export ────────────────────────────────────────────────────────────────

#: Where the UI's Blogs section reads drafts from. `judge/blog_posts.py` serves
#: this directory at GET /blog-posts; BLOG_POSTS_DIR in .env must point here.
POSTS_OUT = ROOT / "blog_posts"


def post_slug(post) -> str:
    return post["file"].removesuffix(".html")


def _export_special(post, essay, text, docs=()):
    key = (post.get("format_cfg") or {}).get("special")
    if not key or not essay.get(key):
        return None
    sp = SPECIALS[key]
    items = [{f: (([text(str(x)) for x in it.get(f) or []] if isinstance(it.get(f), list)
                   else text(str(it.get(f, "")))) if f in sp["prose"] else it.get(f))
              for f in sp["fields"]} for it in essay[key]]
    # A SOURCE NUMBER IS THE WRITER'S; THE LINK IS CODE'S. The page shows the
    # paper's or post's own title and address, never a number it cannot read.
    for it in items:
        n = it.get("source")
        if isinstance(n, int) and 1 <= n <= len(docs):
            d = docs[n - 1]
            it["ref"] = {"title": d.get("title") or credit_of(d["source"], d["url"])["what"], "url": d["url"],
                         "platform": platform_name(d["source"])}
    return {"type": key, "title": sp["title"], "items": items}


def _arrangement_for(fmt_key: str | None, slug: str) -> str | None:
    """'a' or 'b': alternate by how many OTHER drafts of this format exist on
    this machine. None for a post with no format (the first three), which
    views.js then alternates by order."""
    if not fmt_key:
        return None
    same = 0
    for f in POSTS_OUT.glob("*.json"):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if doc.get("slug") != slug and (doc.get("provenance") or {}).get("format") == fmt_key:
            same += 1
    return "ab"[same % 2]


def guide_export(post, essay, docs) -> tuple[dict, dict, list | None]:
    """A checked guide's blocks: {section: [code blocks]}, {section: [video
    cards]}, and the sources stamp. Built only from the pack - the code from
    the essay (already matched to its source by guide_violations), every
    source and talk field from the pack's own records."""
    from judge import guide_blocks as gb

    def src(n: int) -> dict:
        d = docs[n - 1]
        o = d["official"]
        return {"label": d["title"], "repo": o["repo"], "path": o["path"], "url": o["url"], "ref": o["ref"]}

    snippets: dict[int, list] = {}
    used: list[int] = []
    for i, s in enumerate(essay.get("sections") or []):
        for sn in s.get("snippets") or []:
            tabs = [{"lang": v["language"], "code": v["code"].rstrip(), "source": src(v["source"])}
                    for v in sn["variants"]]
            used += [v["source"] for v in sn["variants"]]
            block = (gb.code_block(sn["label"], **tabs[0]) if len(tabs) == 1 else gb.code_tabs_block(sn["label"], tabs))
            snippets.setdefault(i, []).append(block)
    talks = {v["ref"]: v for v in (post.get("guide") or {}).get("videos") or []}
    videos: dict[int, list] = {}
    for ref in essay.get("videos") or []:
        t = talks[ref["video"]]
        videos.setdefault(ref["section"], []).append(gb.video_block(
            title=t["title"], speakers=t["speakers"], event=t["event"], date=t["date"], url=t["url"],
            thumbnail=t["thumbnail"], host=t["host"], duration=t["duration"]))
    official = set(post["rules"]["guide"]["official"])
    cited = {int(x) for _p, t in prose_fields(essay) for m in REF.finditer(t or "") for x in m.group(1).split(",")}
    # COPIED OR CITED, SAID APART (#595 review): only a source code was copied
    # from was matched character for character; one the text only cites is
    # what the guide refers to, and the stamp says so.
    items, seen = [], set()
    for n in [*used, *sorted(cited)]:
        if n not in official or n in seen:
            continue
        seen.add(n)
        o = docs[n - 1]["official"]
        items.append({"label": docs[n - 1]["title"], "repo": o["repo"], "ref": o["ref"], "url": o["url"],
                      "read_at": o["read_at"], "licence": o["licence"],
                      "basis": "copied" if n in used else "cited"})
    return snippets, videos, (gb.sources_stamp_block(items) if items else None)


def export_post(post, essay, docs, facts, rec, mins, rel_posts) -> Path:
    """Write one post in the shape `web/src/board/views.js` `vPost` renders.

    QUOTE + ATTRIBUTION + LINK (re-reviewed 2026-10-13, approved by the MD).
    Every quote is matched to its document here, in code, and numbered into
    `sources` (platform, who, what, link) through `cite`. An embed-only source
    (`derived_posts.embed_only`) is never quoted - export refuses one that is -
    and appears only as an `embed` block: the platform's own rendering of the
    post. Was "Engineer report", no platform name and no link (2026-10-01).
    """
    embed_only = set(post.get("embed_only") or ())
    sources: list[dict] = []
    cite: dict[str, int] = {}

    def verified(frag: str) -> str:
        d = source_of(frag, docs, embed_only)  # proves it is still in the text; raises otherwise
        if d["source"] in embed_only:
            raise BuildError(f"export: «{frag[:60]}» quotes an embed-only source ({d['source']}); "
                             "the check should have refused this draft")
        if not d.get("url"):
            raise BuildError(f"export: «{frag[:60]}» has no source URL to credit (rule 12)")
        n = next((s["n"] for s in sources if s["url"] == d["url"]), None)
        if n is None:
            n = len(sources) + 1
            credit = credit_of(d["source"], d["url"])
            if d.get("title"):  # a topic source has its own title; it beats one read off the URL
                credit["what"] = d["title"]
            sources.append({"n": n, **credit,
                            "posted": d["posted"].date().isoformat() if d.get("posted") else None})
        cite.setdefault(frag, n)
        return frag

    embed_blocks = {}
    for e in essay.get("embeds") or []:
        d = docs[e["discussion"] - 1]
        if d["source"] not in embed_only:
            raise BuildError(f"export: discussion {e['discussion']} ({d['source']}) is not embed-only")
        embed_blocks.setdefault(e["section"], []).append(
            ["embed", {**official_embed(d["source"], d["url"]), "caption": GUILLEMET.sub(r"\1", e["caption"])}])

    def cited(n: int) -> int:
        """A reference to source `n` of the pack -> its number in `sources`."""
        d = docs[n - 1]
        if d["source"] in embed_only:
            raise BuildError(f"export: [{n}] cites an embed-only source ({d['source']}); the check should "
                             "have refused this draft")
        if not d.get("url"):
            raise BuildError(f"export: source {n} has no URL to credit (rule 12)")
        k = next((x["n"] for x in sources if x["url"] == d["url"]), None)
        if k is None:
            k = len(sources) + 1
            credit = credit_of(d["source"], d["url"])
            if d.get("title"):
                credit["what"] = d["title"]
            sources.append({"n": k, **credit,
                            "posted": d["posted"].date().isoformat() if d.get("posted") else None})
        return k

    def text(t: str) -> str:
        # «fragment» stays marked so the page can style it as a quotation.
        t = GUILLEMET.sub(lambda m: f"\u00ab{verified(m.group(1))}\u00bb", t)
        # [n] (a pack's source number) becomes [k], the post's reference number.
        return REF.sub(lambda m: "[" + ", ".join(str(cited(int(x))) for x in m.group(1).split(",")) + "]", t)

    # A GUIDE'S BLOCKS (2026-10-30): copied code with its source, talks as title
    # cards, and the stamp saying which official files the post was checked
    # against. Shapes: judge/guide_blocks.py.
    guide = (post.get("rules") or {}).get("guide")
    snippet_blocks, video_blocks, stamp = (guide_export(post, essay, docs) if guide else ({}, {}, None))

    highlights: dict[int, list] = {}
    for h in essay.get("highlights") or []:
        highlights.setdefault(h["section"], []).append(
            ["highlight", {"text": h["text"], "n": cited(h["discussion"])}])

    # Headings carry the essay layout's number and anchor, so the page can build
    # its "In this essay" contents from the body rather than from a second list.
    # THE COVER OPENS THE POST (2026-10-14). Absent when no picture was drawn -
    # never a placeholder (rule 6); the page then draws none.
    first = next((c for c in post.get("_illustrations") or [] if c.get("cover")), None)
    cover = ({"cover": {"src": first["src"], "alt": first["alt"], "caption": first["caption"],
                        "generated_by": first["model"], "cut": first.get("cut"),
                        "kind": first.get("kind", "illustration"),
                        **({"credit": first["credit"]} if first.get("credit") else {})}} if first else {})
    body: list[list] = []
    for n, s in enumerate(essay["sections"], 1):
        body.append(["h2", {"text": s["heading"], "num": f"{n:02d}", "id": slug(s["heading"])}])
        # NO SKIM LINES (2026-10-13): the skim view read as an incomplete post,
        # so paragraphs travel as plain text and the page shows them in full.
        paras = [["p", text(p)] for p in s["paragraphs"]]
        # A GENERATED PICTURE sits after the section's first paragraph, always
        # labelled as AI-generated on the page (views.js).
        for il in post.get("_illustrations") or []:
            if il["section"] == n - 1 and not il.get("cover"):
                paras.insert(1, ["image", {"src": il["src"], "alt": il["alt"], "caption": il["caption"],
                                           "generated_by": il["model"], "cut": il.get("cut"),
                                           "kind": il.get("kind", "illustration")}])
        if s.get("pull_quote"):
            paras.insert(min(2, len(paras)), ["quote", verified(s["pull_quote"])])
        # A WHOLE SENTENCE FROM A SOURCE, in its box, after the section's
        # second paragraph (the reported style, blog_rules.yaml).
        for hb in highlights.get(n - 1, []):
            paras.insert(min(2, len(paras)), hb)
        body += paras
        if has_code(s):
            body.append(["code", {"label": s["code"]["label"], "language": s["code"].get("language", ""),
                                  "source": s["code"]["source"]}])
        body += snippet_blocks.get(n - 1, [])
        # A TABLE, CHART OR DIAGRAM travels as one `visual` block (views.js
        # essayBlock draws it). Text is exported like prose: «fragments» verified.
        for vis in [x for x in essay.get("visuals") or [] if (x or {}).get("section") == n - 1][:1]:
            out = {"kind": vis["kind"], "caption": text(vis.get("caption", ""))}
            if vis["kind"] == "table":
                out |= {"columns": [text(c) for c in vis.get("columns") or []],
                        "rows": [[text(c) for c in r] for r in vis.get("rows") or []]}
            elif vis["kind"] == "chart":
                out |= {"unit": vis.get("unit", ""),
                        "bars": [{"label": text(b["label"]), "value": float(b["value"])} for b in vis["bars"]]}
            else:
                out |= {"steps": [text(x) for x in vis.get("steps") or []]}
            body.append(["visual", out])
        # THE PLATFORM'S OWN POST, after the section that discusses it.
        body += embed_blocks.get(n - 1, [])
        body += video_blocks.get(n - 1, [])
    if stamp:
        body.insert(0, stamp)
    # A format may carry no matrix, no tree, or no price table; the three
    # original posts carry all three.
    m, t = essay.get("scenario_matrix"), essay.get("decision_tree")
    if m and m.get("rows"):
        body += [["h2", {"text": m["title"], "num": "Matrix", "id": "matrix"}],
                 ["table", {"kind": "matrix",
                            "cols": ["Production scenario", "Behavioral trade-off", "Recommended mitigation", "Route"],
                            "rows": [[text(r["scenario"]), text(r["tradeoff"]), text(r["mitigation"]), r["route"]]
                                     for r in m["rows"]]}]]
    if t and t.get("branches"):
        body += [["h2", {"text": t["question"], "num": "Decision tree", "id": "decision"}],
                 ["tree", {"question": t["question"],
                           "branches": [{"condition": text(b["condition"]), "outcome": text(b["outcome"]),
                                         "route": b["route"]} for b in t["branches"]]}]]
    # THE FAQ IS A SECTION OF ITS OWN (2026-10-13): question headings and short
    # direct answers, the shape search engines quote. Rendered by views.js as an
    # ordinary section - h3 per question, a paragraph per answer.
    if essay.get("faq"):
        body.append(["h2", {"text": "Questions people ask", "num": "FAQ", "id": "faq"}])
        for qa in essay["faq"]:
            body += [["h3", qa["question"]], ["p", text(qa["answer"])]]
    # AGAIN HERE: a pack can wait days between its fact sheet and its ingest,
    # and one built before contract/retired_models.yaml carries no mark.
    facts = without_retired(facts, keep=post.get("facts") or ())
    if post.get("prices", True) and facts:
        body += [["h3", "List prices"],
                 ["table", {"kind": "prices", "cols": ["Model", "Input $/M", "Output $/M", "Cached input $/M"],
                            "rows": [[fact_name(f), money(f["price_in"]) or "not published",
                                      money(f["price_out"]) or "not published",
                                      money(f["price_cached_read"]) or "not published"] for f in facts],
                            "note": ("OpenRouter list prices as last polled into the registry. A price the "
                                     "provider does not publish is shown as not published, never as zero.")}]]
    served = sorted({a["served"] for a in rec.get("attempts", [])}) or [rec["requested_model"]]
    doc = {
        "slug": post_slug(post),
        "status": "draft",
        "tag": post["kicker"],
        "feat": post["key"] == "opus",
        "title": essay["title"],
        "dek": GUILLEMET.sub(r"\1", essay["dek"]),
        "by": post.get("byline") or ("Draft for team review · written by a language model from engineers' public "
                                     "reports · checked in code"),
        "lead": text(essay["tldr"]),
        **cover,
        # THE META DESCRIPTION AND KEYWORDS TRAVEL WITH THE POST (2026-10-13).
        # The model wrote both on every draft and export dropped them, so the
        # page's meta description fell back to the dek (rule 9: paid for and
        # never read). Read by web/src/seo/pages.js blogPost and structured.js.
        "description": GUILLEMET.sub(r"\1", essay.get("description") or "") or None,
        "keywords": [k for k in (essay.get("keywords") or []) if str(k).strip()],
        # The essay layout's hero and sidebar (read by views.js vPost).
        "kicker": post["kicker"],
        "tags": post["tags"],
        "read": mins,
        # OPTIONAL SINCE THE SLOP AUDIT (2026-12-23): only the parts a story
        # needs. views.js renders no box for an empty list.
        "decisions": [text(d) for d in essay.get("decisions") or []],
        # The page structure this format renders with (views.js); absent on the
        # first three posts, which keep the original essay layout.
        "layout": (post.get("format_cfg") or {}).get("layout"),
        # WHICH OF THE FORMAT'S TWO ARRANGEMENTS (views.js arrangementOf). Two
        # head-to-heads shared one page (2026-10-08), so posts of a format
        # alternate a, b, a ... by how many of that format exist here already.
        # Recorded on the post, so a preview and the published page agree.
        "arrangement": _arrangement_for((post.get("plan") or {}).get("format"), post_slug(post)),
        "special": _export_special(post, essay, text, docs),
        # ARXIV'S ACKNOWLEDGEMENT (blog_topics.yaml posts.arxiv_acknowledgement),
        # on every post that draws on an arXiv source. Read by views.js vPost.
        "acknowledgement": (post.get("arxiv_acknowledgement")
                            if any(d["source"] == "arxiv" for d in docs) else None),
        "meta": [TODAY.strftime("%d %B %Y"), f"~{mins} min read", "Draft — not reviewed"],
        "body": body,
        # QUOTE CREDITS (views.js): `cite` maps each quoted fragment to its
        # number in `sources`. Embedded posts credit themselves.
        "sources": sources,
        "cite": cite,
        # THE WRITING STYLE (blog_rules.yaml): "reported" posts cite [n] in the
        # text and quote only whole sentences in highlight boxes; views.js
        # words the reference list's note by it.
        "style": (post.get("rules") or {}).get("style") or "quoted",
        "rel": [[f"post:{slug}", title] for slug, title in rel_posts],
        # READ BY vPost's "How this draft was made" block (rule 9). No platform
        # and no per-document source field: thread ids only.
        "provenance": {
            "model": rec["requested_model"], "served_as": served,
            "generated_at": rec["started"], "rechecked_from": rec.get("rechecked_from"),
            "documents": [d.get("thread_context_id") or d.get("topic_item_id") or d.get("official_id")
                          for d in docs],
            # Counted, for "How this post was made": where its discussions were
            # posted, and how many are shown as the platform's own embed.
            "platforms": {platform_name(k): sum(d["source"] == k for d in docs)
                          for k in dict.fromkeys(d["source"] for d in docs)},
            "embedded": sum(len(b) for b in embed_blocks.values()),
            "checks": ("the newsroom rules: own words, a reference on every reported fact, whole-sentence "
                       "highlights, figures, sentence length and banned phrasing - passed"
                       if (post.get("rules") or {}).get("style") == "reported"
                       else "verbatim quotes, figures, attributions and banned phrasing - passed")
                      + ("; every code block matched character for character to the official source it names"
                         if guide else ""),
            # STYLE NOTES LEFT FOR THE REVIEWER (advisory after one repair,
            # 2026-10-13). Read by Admin -> Blogs' reviewer; never on the page.
            "style_notes": rec.get("style_notes") or [],
            # The planner reads plan_key so it never writes the same
            # (format, subject) twice; legacy posts carry theirs from LEGACY_PLAN_KEYS.
            "plan_key": (post.get("plan") or {}).get("plan_key") or LEGACY_PLAN_KEYS.get(post["key"]),
            "format": (post.get("plan") or {}).get("format"),
            "reviewed_by": None,
        },
    }
    POSTS_OUT.mkdir(exist_ok=True)
    out = POSTS_OUT / f"{doc['slug']}.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# ── the planner: which posts to write next ────────────────────────────────────
#
# CODE DECIDES WHAT GETS WRITTEN; THE MODEL ONLY WRITES IT. Formats come from
# blog_formats.yaml (each read off the collected practitioner blogs), subjects
# from the board's own evidence. Nothing here calls a model.

FORMATS_FILE = ROOT / "blog_formats.yaml"
STRUCT_HEAD = "STRUCTURE (call publish_essay exactly once)"
#: The three original posts, so the planner treats their subjects as written.
LEGACY_PLAN_KEYS = {"opus": "deep-dive:anthropic/claude-opus-5",
                    "compare": "head-to-head:anthropic/claude-opus-5+anthropic/claude-sonnet-5",
                    "reasoning": "capability-analysis:capability/reasoning"}
VERIFIED = "be.quote_verified AND coalesce(be.ruling,'') <> 'declined'"


#: ONE STRUCTURED BLOCK PER FORMAT, ONLY THAT FORMAT CARRIES IT (2026-10-05).
#: The first nine posts drew on the same five blocks, so every page looked the
#: same whatever its format. Each entry: the tool-schema item, which fields are
#: prose (checked like any paragraph), item-count bounds, and the instruction.
#: `status` values are categorical words chosen from a fixed list - never a
#: number - so rule 3 is not in play.
#: The explainer's quiz: questions per post, options per question.
QUIZ_QUESTIONS = (3, 5)
QUIZ_OPTIONS = (3, 4)

SPECIALS: dict[str, dict] = {
    "findings": {
        "title": "Findings", "items": (4, 8), "prose": ["finding"],
        "fields": {"finding": {"type": "string"},
                   "status": {"type": "string", "enum": ["established", "not established"]}},
        "ask": "FINDINGS: 4 to 8 one-sentence findings about the subject, each marked 'established' "
               "(the discussions show it) or 'not established' (claimed or suspected, not shown).",
    },
    "picks": {
        "title": "Pick it when", "items": (4, 8), "prose": ["when"],
        "fields": {"pick": {"type": "string"}, "when": {"type": "string"}},
        "ask": "PICKS: 4 to 8 items; each names one of the two models exactly as given in SUBJECT "
               "('pick') and one concrete situation where it is the better choice ('when'). "
               "At least two for each model.",
    },
    "drivers": {
        "title": "Cost drivers", "items": (4, 7), "prose": ["driver", "mechanism", "lever"],
        "fields": {"driver": {"type": "string"}, "mechanism": {"type": "string"}, "lever": {"type": "string"}},
        "ask": "DRIVERS: 4 to 7 cost drivers: the driver (a short noun phrase), the mechanism by which "
               "it grows the bill, and the lever that reduces it. Figures only as the discussions give them.",
    },
    "steps": {
        "title": "Runbook", "items": (5, 9), "prose": ["step", "action", "check"],
        "fields": {"step": {"type": "string"}, "action": {"type": "string"}, "check": {"type": "string"}},
        "ask": "STEPS: 5 to 9 ordered migration steps: a short imperative title, the action to take, and "
               "the check that confirms it worked before moving on.",
    },
    "layers": {
        "title": "The layers", "items": (3, 6), "prose": ["layer", "role", "failure_contained"],
        "fields": {"layer": {"type": "string"}, "role": {"type": "string"},
                   "failure_contained": {"type": "string"}},
        "ask": "LAYERS: 3 to 6 architecture layers from the outside in: the layer's name, its role, and "
               "the failure it contains.",
    },
    "claims": {
        "title": "Claims against reality", "items": (3, 6), "prose": ["claim", "finding"],
        "fields": {"claim": {"type": "string"}, "finding": {"type": "string"},
                   "status": {"type": "string", "enum": ["holds", "partly holds", "not shown"]}},
        "ask": "CLAIMS: 3 to 6 claims made about the subject, what practitioners found, and whether the "
               "claim 'holds', 'partly holds' or is 'not shown' by the discussions.",
    },
    "probes": {
        "title": "What is measured, and what is missed", "items": (3, 6),
        "prose": ["measure", "tests", "misses"],
        "fields": {"measure": {"type": "string"}, "tests": {"type": "string"}, "misses": {"type": "string"}},
        "ask": "PROBES: 3 to 6 rows, one per evaluation or claim: what is reported ('measure'), what it "
               "actually tests ('tests'), and what it misses for a production workload ('misses').",
    },
    # TOPIC POSTS (2026-10-16). A synthesis carries the terms a newcomer meets;
    # an explainer closes on a quiz the reader answers on the page (views.js).
    "glossary": {
        "title": "Terms in this piece", "items": (4, 8), "prose": ["term", "meaning"],
        "fields": {"term": {"type": "string"}, "meaning": {"type": "string"}},
        "ask": "GLOSSARY: 4 to 8 terms a reader new to this topic meets in this post, each with a one-sentence "
               "plain meaning ('meaning'). Same grounding rules as the prose.",
    },
    # MORE STYLES (2026-10-16, team ask: ten topic posts of different styles,
    # not all with a quiz). `source` is the 1-based SOURCE number the item
    # rests on; export turns it into the paper's or post's title and link.
    "lab": {
        "title": "Try it yourself", "items": (3, 6), "prose": ["step", "how", "look_for"],
        "fields": {"step": {"type": "string"}, "how": {"type": "string"}, "look_for": {"type": "string"}},
        "ask": "LAB: 3 to 6 hands-on steps a reader can run on a laptop or a hosted notebook to see the idea "
               "work: a short imperative title ('step'), what to do ('how'), and what they should see if it "
               "worked ('look_for'). Illustrative, never a claim about a product's API.",
    },
    "myths": {
        "title": "Myth or not", "items": (4, 7), "prose": ["myth", "reality"],
        "fields": {"myth": {"type": "string"}, "reality": {"type": "string"},
                   "verdict": {"type": "string", "enum": ["myth", "partly true", "true"]}},
        "ask": "MYTHS: 4 to 7 beliefs people hold about this topic ('myth', stated as people say it), what "
               "the evidence says ('reality'), and a verdict word: 'myth', 'partly true' or 'true'.",
    },
    "radar": {
        "title": "On the radar", "items": (4, 8), "prose": ["item", "what", "why"],
        "fields": {"item": {"type": "string", "description": "A short name for the idea or method."},
                   "what": {"type": "string"}, "why": {"type": "string"},
                   "stage": {"type": "string", "enum": ["new idea", "early results", "in use"]},
                   "source": {"type": "integer", "description": "The SOURCE number it comes from."}},
        "ask": "RADAR: 4 to 8 ideas or methods from the sources worth watching: a short name ('item'), what "
               "it is in one sentence ('what'), why it matters ('why'), a stage word - 'new idea', 'early "
               "results' or 'in use' - and the SOURCE number it comes from ('source').",
    },
    "positions": {
        "title": "Two sides", "items": (2, 4), "prose": ["side", "case", "weakness"],
        "fields": {"side": {"type": "string"}, "case": {"type": "string"}, "weakness": {"type": "string"}},
        "ask": "POSITIONS: 2 to 4 positions in the debate this post is about: a short label ('side'), its "
               "strongest case in one or two sentences ('case'), and where it breaks ('weakness').",
    },
    "checklist": {
        "title": "Before you ship", "items": (5, 10), "prose": ["check", "why"],
        "fields": {"check": {"type": "string"}, "why": {"type": "string"}},
        "ask": "CHECKLIST: 5 to 10 checks an engineer should run before shipping this technique: the check "
               "as an instruction ('check') and the failure it catches ('why').",
    },
    "results": {
        "title": "What was measured", "items": (3, 8), "prose": ["result", "setup"],
        "fields": {"result": {"type": "string"}, "setup": {"type": "string"},
                   "source": {"type": "integer", "description": "The SOURCE number that reports it."}},
        "ask": "RESULTS: 3 to 8 results the sources report: the finding with its figure exactly as given "
               "('result'), the conditions it held under ('setup'), and the SOURCE number ('source').",
    },
    # GUIDES (2026-10-30, phase B). A developer guide and a tutorial close on
    # the steps as a checklist (the runbook page draws it); an error fix on its
    # causes, each with the fix and how to confirm it (the field-guide page).
    "guide_steps": {
        "title": "The steps", "items": (4, 9), "prose": ["step", "action", "check"],
        "fields": {"step": {"type": "string"}, "action": {"type": "string"}, "check": {"type": "string"}},
        "ask": "GUIDE_STEPS: 4 to 9 ordered steps, the same order as the sections: a short imperative title "
               "('step'), what to do in one sentence ('action'), and what the reader sees when it worked ('check'). "
               "Every API detail as an official source states it.",
    },
    "fixes": {
        "title": "Causes and fixes", "items": (2, 6), "prose": ["cause", "fix", "check"],
        "fields": {"cause": {"type": "string"}, "fix": {"type": "string"}, "check": {"type": "string"}},
        "ask": "FIXES: 2 to 6 causes of this error, most common first: the cause ('cause'), the fix ('fix'), and "
               "how to confirm the fix worked ('check'). A cause only an engineer reported is labelled as their "
               "report, never stated as the provider's documented behaviour.",
    },
    "quiz": {
        "title": "Check what you took away", "items": QUIZ_QUESTIONS, "prose": ["question", "options", "explanation"],
        "fields": {"question": {"type": "string"},
                   "options": {"type": "array", "items": {"type": "string"},
                               "description": f"{QUIZ_OPTIONS[0]} to {QUIZ_OPTIONS[1]} answers, one of them right."},
                   "answer": {"type": "integer", "description": "0-based index of the right option."},
                   "explanation": {"type": "string",
                                   "description": "One or two sentences: why the right answer is right."}},
        "ask": f"QUIZ: {QUIZ_QUESTIONS[0]} to {QUIZ_QUESTIONS[1]} multiple-choice questions on the ideas this post "
               f"taught, each with {QUIZ_OPTIONS[0]} to {QUIZ_OPTIONS[1]} distinct options, the 0-based index of the "
               "right one in `answer`, and a short explanation. Test understanding, not recall of a figure; no trick "
               "options. Same grounding rules as the prose.",
    },
}
_WH = re.compile(r"^\s*(what|why|how)\b", re.I)


def norm_heading(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (h or "").lower())).strip()


def load_formats() -> dict:
    cfg = yaml.safe_load(FORMATS_FILE.read_text(encoding="utf-8"))
    need = {"key", "name", "subject", "shape", "layout", "voice", "paragraphs", "heading_rules",
            "special", "sections", "words", "blocks", "opening", "closing"}
    prose = cfg.get("prose") or {}
    lacking = {"sentence_median_max", "sentence_max", "lead_words_max", "rhythm_cv_target",
               "word_caps", "avoid_phrases", "price_recital_max", "contrast_max", "punchline_pairs_max",
               "punchline_words"} - set(prose)
    if lacking:  # rule 12: no limit in code stands in for one the file forgot
        raise BuildError(f"blog_formats.yaml: prose is missing {sorted(lacking)}")
    titles = cfg.get("titles") or {}
    lacking = {"echo_shared_words_min", "echo_share_min", "refused"} - set(titles)
    if lacking:
        raise BuildError(f"blog_formats.yaml: titles is missing {sorted(lacking)}")
    for r in titles["refused"]:
        if not (r.get("pattern") and r.get("why")):
            raise BuildError(f"blog_formats.yaml: titles.refused entry needs pattern and why: {r!r}")
        re.compile(r["pattern"])  # a broken pattern fails here, not mid-run
    for f in cfg["formats"]:
        f["prose"] = prose
        f["titles"] = titles
        missing = need - set(f)
        if missing:  # rule 12: a half-specified format must not run on defaults
            raise BuildError(f"blog_formats.yaml: format {f.get('key')!r} is missing {sorted(missing)}")
        if "visuals" not in (f.get("blocks") or {}):
            raise BuildError(f"blog_formats.yaml: format {f.get('key')!r} blocks has no `visuals` range")
        if f["subject"] in GUIDE_SUBJECTS:
            sn = (f.get("blocks") or {}).get("snippets")
            if not (isinstance(sn, list) and len(sn) == 2 and all(isinstance(x, int) for x in sn) and 0 < sn[0] <= sn[1]):
                raise BuildError(f"blog_formats.yaml: guide format {f.get('key')!r} needs `blocks.snippets: [min, max]`")
            if list(f["blocks"].get("code") or []) != [0, 0]:
                raise BuildError(f"blog_formats.yaml: guide format {f.get('key')!r} must carry `code: [0, 0]` - its "
                                 "code is copied from official sources as snippets, never written")
            if not f["blocks"].get("figures"):
                raise BuildError(f"blog_formats.yaml: guide format {f.get('key')!r} needs `figures` (no picture model runs)")
        if f["subject"] == "concept" and not (isinstance(f.get("sources"), list) and len(f["sources"]) == 2):
            raise BuildError(f"blog_formats.yaml: topic format {f.get('key')!r} needs `sources: [min, max]`")
        for k in ("voices", "retrace"):
            if not isinstance((f.get("blocks") or {}).get(k), int):
                raise BuildError(f"blog_formats.yaml: format {f.get('key')!r} blocks needs a whole-number `{k}`")
        if f["special"] not in SPECIALS:
            raise BuildError(f"blog_formats.yaml: format {f['key']!r} names unknown special {f['special']!r}")
        # A FLOOR THE FORMAT'S OWN SHAPE CANNOT REACH IS A CONTRADICTION, NOT A
        # QUALITY BAR. Measured 2026-10-05: cost-teardown asked for 4-6
        # sections of 2-3 paragraphs of 40-90 words (typically ~810 words) with
        # a 1,000-word floor, and failed six rounds at ~880 words.
        mid = (sum(f["sections"]) / 2 * sum(f["paragraphs"]["per_section"]) / 2
               * sum(f["paragraphs"]["words"]) / 2)
        if f["words"][0] > mid:
            raise BuildError(f"blog_formats.yaml: format {f['key']!r} has a {f['words'][0]}-word floor, above the "
                             f"~{mid:.0f} words its sections/paragraphs produce; lower the floor or widen the shape")
    return cfg


def sentence_limits(fmt: dict) -> tuple[int, int | None]:
    """The longest sentence a post may carry and the average it must keep, as
    the checks apply them - so the prompt states one limit, not two.

    TWO FILES SET A SENTENCE LIMIT AND THE PROMPT USED TO STATE ONLY ONE
    (2026-12-08). blog_formats.yaml's `sentence_max` (30) was written into the
    prompt; blog_rules.yaml's `sentence_max_words` (25) and
    `sentence_average_words` (16) are checked in the reported style
    (reported_violations) and reached the writer only in the newsroom rules
    further down. The writers of the 2026-12-08 batch (49 posts) reported the
    30/25 conflict over and over, each time at the cost of a check round. The
    binding limit is the lower one; the average applies only where the
    newsroom checks run."""
    cap, avg = fmt["prose"]["sentence_max"], None
    if newsroom_style() == "reported":
        lim = newsroom()["limits"]
        cap, avg = min(cap, lim["sentence_max_words"]), lim["sentence_average_words"]
    return cap, avg


def system_for(fmt: dict) -> str:
    """SYSTEM with its STRUCTURE section rebuilt for this format. Voice and
    grounding - everything above the STRUCTURE heading - are unchanged."""
    lo, hi = fmt["sections"]
    wlo, whi = fmt["words"]
    b = fmt["blocks"]
    clo, chi = b["code"]
    plo, phi = fmt["paragraphs"]["per_section"]
    pwlo, pwhi = fmt["paragraphs"]["words"]
    cap, avg = sentence_limits(fmt)
    lines = [STRUCT_HEAD,
             f"- FORMAT: {fmt['name']}. {fmt['shape']}",
             f"- VOICE FOR THIS FORMAT: {fmt['voice']} This sets how paragraphs are built. The blogger voice "
             "above still applies throughout: speak as \"we\", talk to \"you\", and take positions - at least two "
             "sentences where we agree, disagree or give our view.",
             f"- {lo} to {hi} sections, each with {plo} to {phi} paragraphs of {pwlo} to {pwhi} words. "
             f"Total length {wlo:,} to {whi:,} words. Vary how paragraphs open: do not start more than a "
             "third of them with the same word.",
             f"- HEADINGS: {fmt['heading_rules']} Write your own headings for this subject; do not reuse "
             "any heading listed under HEADINGS ALREADY USED in the brief.",
             f"- {SPECIALS[fmt['special']]['ask']}",
             f"- OPENING: the first section's first paragraph opens on {fmt['opening']}.",
             f"- CLOSING: the last section is {fmt['closing']}. Do not end on choosing, selecting, routing or "
             "adopting a model; those decisions belong in the matrix, the tree and the decisions list.",
             f"- The tldr is one line of at most {fmt['prose']['lead_words_max']} words. Sentences have a median "
             f"of at most {fmt['prose']['sentence_median_max']} words"
             + (f" and an average of at most {avg}" if avg else "")
             + f", and none runs over {cap} - in the paragraphs, the FAQ answers, the dek and the tldr alike.",
             f"- At most {fmt['prose']['contrast_max']} \"X, not Y\" contrasts in the post and at most "
             f"{fmt['prose']['punchline_pairs_max']} paragraph ending on two short punchline sentences; "
             "\"in our view\" at most once.",
             "- NEVER USE these phrases: " + "; ".join(f'"{p}"' for p in fmt['prose']['avoid_phrases']) + ". "
             "Use each of these words at most as often as shown: "
             + ", ".join(f"{w} {n}" for w, n in fmt['prose']['word_caps'].items()) + ".",
             "- At most one pull quote per section, verbatim as above.",
             f"- VISUALS: the `visuals` list holds {fmt['blocks']['visuals'][0]} to {fmt['blocks']['visuals'][1]} for the "
             "WHOLE post - not one per section. Each names its `section`; at most one per section, chosen by what "
             "that section needs - never for decoration. A `table` compares options, "
             "settings or results side by side. A `chart` plots figures that share one unit and one scale. A "
             "`diagram` shows a sequence, a flow or an architecture as 3 to 8 short steps. Use whichever kinds "
             "the topic calls for; you need not use all three. Every number in a table or chart must appear in "
             "the discussions, the FACT SHEET or a WHAT WE TRIED note; a chart never plots counts of people, "
             "scores or ratings.",
             "- A `faq` of 1 to 3 questions, as SEARCH describes - one section at the end, not the shape "
             "of the whole post.",
             f"- ILLUSTRATIONS: exactly {ILLUSTRATIONS_PER_POST[0]} AI-generated pictures. The FIRST opens the "
             "article (set its section to 0) and pictures the post's central situation; the other three go to "
             "three different sections, each the one whose situation is easiest to picture. Describe each scene: a "
             "concrete moment or a clear visual metaphor (a queue of requests stalling at one gate, a "
             "developer comparing two diverging paths). The picture carries NO text, numbers, logos, brand or "
             "product names, real people, screenshots, dashboards or charts - data belongs in the visuals, "
             "never in a generated picture."]
    if b.get("figures"):
        flo, fhi = b["figures"]
        lines = [x for x in lines if not x.startswith("- ILLUSTRATIONS:")]
        lines.append(
            f"- FIGURES: draw 1 COVER and {flo} to {fhi} figures inside sections, each an SVG file in the pack "
            "folder, listed in `figures`. Each shows what THIS post explains - the mechanism, the data flow, the "
            "architecture, the trade-off, the failure - never a generic scene. The cover is the post's central "
            "idea as one strong picture. Short labels only; every number drawn must appear in a source; no "
            "logos, real people or product screenshots. A figure that plots quantities uses only sourced "
            "values. Plain SVG shapes and text: no script, no external link, no embedded image.")
    if fmt["subject"] in GUIDE_SUBJECTS:
        slo, shi = b["snippets"]
        lines.append(f"- SNIPPETS: {slo} to {shi} copied code steps in the whole post, in the sections they belong to "
                     "(a section's `snippets`). Copy each from ONE official SOURCE, character for character, and give "
                     "that SOURCE's number. Never write, shorten, merge, rename or fix code yourself. The same step "
                     "in a second language is a second variant of the same snippet, never a second snippet.")
        lines.append("- VIDEOS: you may list talks from VIDEO REFERENCES in `videos`, by their id (V1, V2 ...), "
                     "each in the section it belongs to. They are optional.")
    else:
        lines.append(f"- {clo} to {chi} code or configuration examples, attached to the section they belong to."
                     if chi else "- No code examples.")
    if b["matrix"]:
        lines.append("- One scenario matrix (5 to 8 rows), as the brief describes.")
    if b["tree"]:
        lines.append("- One decision tree (3 to 5 branches), as the brief describes.")
    base = (TOPIC_SYSTEM if fmt["subject"] == "concept" else GUIDE_SYSTEM if fmt["subject"] in GUIDE_SUBJECTS
            else SYSTEM)
    return base.split(STRUCT_HEAD)[0] + "\n".join(lines)


def tool_for(fmt: dict) -> dict:
    """TOOL with the blocks this format does not use removed, so the model is
    never asked for a matrix or tree the format does not carry."""
    t = copy.deepcopy(TOOL)
    params = t["function"]["parameters"]
    for block, field in (("matrix", "scenario_matrix"), ("tree", "decision_tree")):
        if not fmt["blocks"][block]:
            params["properties"].pop(field)
            params["required"].remove(field)
    if not fmt["blocks"]["code"][1]:
        params["properties"]["sections"]["items"]["properties"].pop("code")
    # THE SCHEMA SAID "2 to 5" FOR EVERY FORMAT (until 2026-12-08), while
    # system_for() states this format's range - [1, 3] for most topic formats
    # - so a writer read two counts for one list.
    vlo, vhi = fmt["blocks"]["visuals"]
    params["properties"]["visuals"]["description"] = (
        f"{vlo} to {vhi} tables, charts or diagrams for the WHOLE post - not one per section. "
        "Only the sections that cannot do without one.")
    if fmt["blocks"].get("figures"):
        lo, hi = fmt["blocks"]["figures"]
        params["properties"].pop("illustrations", None)
        params["properties"]["figures"] = {
            "type": "array",
            "description": f"1 cover plus {lo} to {hi} figures inside sections. Each is an SVG file you write in "
                           "this pack's folder; this lists them.",
            "items": {"type": "object", "required": ["file", "section", "cover", "alt", "caption"], "properties": {
                "file": {"type": "string", "description": "fig-<name>.svg, in this pack's folder."},
                "section": {"type": "integer", "description": "0-based section it belongs to; the cover is 0."},
                "cover": {"type": "boolean", "description": "true for exactly one figure: the post's cover."},
                "alt": {"type": "string", "description": "What the figure shows, at most 125 characters."},
                "caption": {"type": "string", "description": "One sentence tying it to the text."}}}}
        params["required"].append("figures")
    sp = SPECIALS[fmt["special"]]
    params["properties"][fmt["special"]] = {
        "type": "array", "description": sp["ask"],
        "items": {"type": "object", "required": list(sp["fields"]), "properties": copy.deepcopy(sp["fields"])}}
    params["required"].append(fmt["special"])
    if fmt["subject"] in GUIDE_SUBJECTS:
        params["properties"]["sections"]["items"]["properties"]["snippets"] = copy.deepcopy(SNIPPETS_SCHEMA)
        params["properties"]["videos"] = copy.deepcopy(VIDEOS_SCHEMA)
        params["properties"]["embeds"]["description"] = (
            f"The EMBED ONLY reports that are about this guide's task, shown as the original post: "
            f"{EMBEDS_PER_GUIDE[0]} to {EMBEDS_PER_GUIDE[1]}. Empty when none is.")
    return t


def rules_for(fmt: dict, a: str = "", b: str = "") -> dict:
    question = bool(fmt.get("headings_end_with_question"))
    return {"sections": tuple(fmt["sections"]), "matrix": fmt["blocks"]["matrix"],
            "tree": fmt["blocks"]["tree"], "code": tuple(fmt["blocks"]["code"]), "words": tuple(fmt["words"]),
            "per_section": tuple(fmt["paragraphs"]["per_section"]),
            "para_words": tuple(fmt["paragraphs"]["words"]),
            "heading_question": question, "heading_no_wh": not question,
            "special": fmt["special"], "pick_names": [x for x in (a, b) if x],
            "visuals": tuple(fmt["blocks"]["visuals"]),
            "voices": fmt["blocks"]["voices"], "retrace": fmt["blocks"]["retrace"],
            "figures": tuple(fmt["blocks"]["figures"]) if fmt["blocks"].get("figures") else None,
            # GUIDES (2026-10-30): how many copied code steps; `guide` (which
            # SOURCE numbers are official, the pack's video ids) is set per post
            # by run_guide_pack and read by guide_violations.
            "snippets": tuple(fmt["blocks"]["snippets"]) if fmt["blocks"].get("snippets") else None,
            "prose": fmt["prose"],
            # Filled per post by run_plan: every heading other posts already use.
            "taken_headings": set(),
            # And every title, with the names a title may share (the subject).
            "titles": fmt["titles"], "taken_titles": [], "title_names": []}


def brief_for(fmt: dict, label: str, a: str, b: str) -> str:
    lines = [f"SUBJECT: {label}.", f"FORMAT: {fmt['name']}. {fmt['shape']}"]
    if fmt["blocks"]["matrix"]:
        title = fmt.get("matrix_title", "Where this fits").format(a=a, b=b)
        lines.append(f"SCENARIO MATRIX: title it '{title}'. Each row is a production scenario, the behavioural "
                     "trade-off there, the mitigation, and the route (which model or configuration to use).")
    if fmt["blocks"]["tree"]:
        q = fmt.get("tree_question", "What should an architect decide here?").format(a=a, b=b)
        lines.append(f"DECISION TREE: the question is '{q}'; each branch is a condition and the resulting choice.")
    return "\n".join(lines)


BLOG_KEYWORDS = ROOT / "blog_keywords.yaml"
BLOG_EXPERIENCES = ROOT / "blog_experiences.yaml"


def load_keywords() -> dict:
    """blog_keywords.yaml. Absent or malformed RAISES: a post written to no
    keyword would pass every check while missing the point of the change."""
    cfg = yaml.safe_load(BLOG_KEYWORDS.read_text(encoding="utf-8"))
    for kind in ("model", "pair", "topic"):
        t = cfg["templates"][kind]
        if not t.get("primary") or not isinstance(t.get("secondary"), list):
            raise ValueError(f"blog_keywords.yaml: templates.{kind} needs a primary and a secondary list")
    return cfg


def load_experiences() -> list[dict]:
    """blog_experiences.yaml entries. A missing file means NO first-person
    experience may be written - it never means "anything goes"."""
    if not BLOG_EXPERIENCES.exists():
        return []
    out = yaml.safe_load(BLOG_EXPERIENCES.read_text(encoding="utf-8")).get("experiences") or []
    for e in out:
        if not (e.get("id") and e.get("said") and e.get("source") and e.get("date")):
            raise ValueError(f"blog_experiences.yaml: {e.get('id')!r} needs id, date, source and said")
    return out


#: A trailing build stamp ("0423", "0731", "20260423") - part of the registry
#: name, never part of what people search for.
_BUILD_STAMP = re.compile(r"\s+(?:\d{4}|\d{8})$")


def search_name(name: str) -> str:
    """'DeepSeek V4 Flash 0423' -> 'DeepSeek V4 Flash'. Measured on the first
    sample (2026-10-13): the dated name made the keyword 'DeepSeek V4 Flash 0423
    review', and the FAQ wrote 'Is DeepSeek V4 Flash 0423 review evidence ...'."""
    return _BUILD_STAMP.sub("", (name or "").strip())


def keyword_plan(names: dict, cfg: dict) -> dict:
    """{'primary', 'secondary', 'subject'} for one subject, from the templates.
    `subject` is what an FAQ question must name - the model(s) or the topic -
    so the questions read as people ask them, not as the keyword phrase."""
    t = cfg["templates"][names["kind"]]
    a, b = search_name(names.get("a") or names.get("label", "")), search_name(names.get("b", ""))
    fill = {"a": a, "b": b, "label": (names.get("label") or "").lower()}
    sec = [x.format(**fill) for x in t["secondary"]]
    subject = [x for x in (a, b) if x] if names["kind"] != "topic" else [fill["label"]]
    return {"primary": t["primary"].format(**fill), "secondary": [x for x in sec if x.strip()],
            "subject": subject}


def experiences_for(post: dict, entries: list[dict]) -> list[dict]:
    """The WHAT WE TRIED notes that belong to this post: a model it is about,
    or a topic its subject names. Dated builds match their undated family."""
    ids = {str(x).lower() for x in (post.get("subject") or [])}
    fam = {re.sub(r"-\d{4}$", "", x) for x in ids}
    label = ((post.get("plan") or {}).get("subject") or "").lower()
    picked = []
    for e in entries:
        models = {str(m).lower() for m in e.get("models") or []}
        if models & ids or {re.sub(r"-\d{4}$", "", m) for m in models} & fam or \
                any(str(t).lower() in label for t in e.get("topics") or []):
            picked.append(e)
    return picked


def trending_terms(cur, window_days: int | None = None, top: int | None = None) -> list[str]:
    """The sections engineers reported on most in the last `window_days`, by
    distinct documents - what is being talked about now, read from the board's
    own entries. NOT search volume: there is no trend feed. Declined entries
    excluded, as on the board."""
    cfg = load_keywords().get("trending") or {}
    days = window_days or int(cfg.get("window_days", 14))
    n = top or int(cfg.get("top", 6))
    cur.execute(
        "SELECT name, count(DISTINCT document_id) AS docs FROM board_entry "
        "WHERE created_at > now() - make_interval(days => %s) AND ruling IS DISTINCT FROM 'declined' "
        "AND name IS NOT NULL GROUP BY name ORDER BY docs DESC, name LIMIT %s", (days, n))
    return [r["name"] if isinstance(r, dict) else r[0] for r in cur.fetchall()]


def add_search_and_experience(post: dict, trending: list[str] | None = None) -> None:
    """Keywords, our own notes and trending terms into one planned post's brief,
    and the matching check inputs onto the post (`seo`, `experience_text`)."""
    if post.get("names") and not post.get("seo"):  # a topic post brings its own (blog_topics.yaml)
        post["seo"] = keyword_plan(post["names"], load_keywords())
        post["brief"] += (f"\nPRIMARY KEYWORD: {post['seo']['primary']}"
                          f"\nSECONDARY KEYWORDS: {'; '.join(post['seo']['secondary'])}")
    notes = experiences_for(post, load_experiences())
    post["experience_text"] = "\n".join(e["said"] for e in notes)
    if notes:
        post["brief"] += "\nWHAT WE TRIED (our own tests - the only first-person experience you may write):" + "".join(
            f"\n- ({e['date']}) {' '.join(str(e['said']).split())}" for e in notes)
    if trending:
        post["brief"] += "\nTRENDING IN RECENT REPORTS: " + "; ".join(trending)
    if post.get("agreement"):
        post["brief"] += ("\nWHERE ENGINEERS AGREE AND SPLIT (our board entries for the discussions below, "
                          "counted by discussion - for planning only, never quote these counts):\n"
                          + post["agreement"])


def existing_headings() -> set[str]:
    """Every section heading the drafts already on disk use, normalised."""
    out: set[str] = set()
    for f in POSTS_OUT.glob("*.json"):
        try:
            body = json.loads(f.read_text(encoding="utf-8")).get("body") or []
        except (OSError, json.JSONDecodeError):
            continue
        for t, v in body:
            if t == "h2" and isinstance(v, dict) and v.get("num") not in ("Matrix", "Decision tree"):
                out.add(norm_heading(v.get("text", "")))
            elif t == "h2" and isinstance(v, str):
                out.add(norm_heading(v))
    out.discard("")
    return out


def stored_plan_keys(cur) -> set[str]:
    """(format, subject) keys of posts in the shared `blog_post` table - REJECTED
    ONES INCLUDED. A rejected post is kept, content and all, and its key is what
    stops the planner writing it again and paying for it twice (migration
    20261006T1500). A database without the table has no rejections to remember,
    so that one case reads as none; any other error stops the run."""
    try:
        with cur.connection.transaction():  # a savepoint: the plan's transaction survives
            cur.execute("SELECT plan_key FROM blog_post WHERE plan_key IS NOT NULL")
            return {r["plan_key"] for r in cur.fetchall()}
    except psycopg.errors.UndefinedTable:
        return set()


def existing_plan_keys(cur=None) -> set[str]:
    keys = stored_plan_keys(cur) if cur is not None else set()
    # A PACK WAITING FOR ITS WRITER IS A POST BEING WRITTEN (2026-10-16): two
    # --pack runs must not plan the same (format, subject) twice.
    for f in PACKS.glob("*/pack.json"):
        try:
            k = (json.loads(f.read_text(encoding="utf-8")).get("post") or {}).get("plan", {}).get("plan_key")
        except (OSError, json.JSONDecodeError):
            continue
        if k:
            keys.add(k)
    for f in POSTS_OUT.glob("*.json"):
        try:
            k = (json.loads(f.read_text(encoding="utf-8")).get("provenance") or {}).get("plan_key")
        except (OSError, json.JSONDecodeError):
            continue
        if k:
            keys.add(k)
    return keys | set(LEGACY_PLAN_KEYS.values())


def candidates(cur, kind: str, cfg: dict) -> list[dict]:
    """Subjects with enough evidence, most-evidenced first (an internal order)."""
    lim = cfg["candidates_per_kind"]
    # Counted over the threads a draft MAY use (`_public_thread_sql`), so a
    # subject qualifies on evidence the selector will not then refuse.
    ok = f"{VERIFIED} AND {_public_thread_sql('tc.id')}"
    if kind == "model":
        cur.execute(f"""SELECT mv.canonical_id AS id, max(mv.display_name) AS name
            FROM board_entry be{ENTRY_THREAD} JOIN model_version mv ON mv.id = be.model_version_id
            WHERE {ok} GROUP BY mv.canonical_id
            HAVING count(DISTINCT tc.id) >= %s
            ORDER BY count(DISTINCT tc.id) DESC, mv.canonical_id LIMIT %s""",
                    (cfg["min_threads_model"], lim))
        return [{"ids": [r["id"]], "label": clean(r["name"]), "a": clean(r["name"]), "b": ""} for r in cur.fetchall()]
    if kind == "pair":
        cur.execute(f"""WITH t AS (SELECT DISTINCT tc.id AS tc, mv.canonical_id AS m, mv.display_name AS n
                FROM board_entry be{ENTRY_THREAD} JOIN model_version mv ON mv.id = be.model_version_id
                WHERE {ok})
            SELECT a.m AS m1, max(a.n) AS n1, b.m AS m2, max(b.n) AS n2 FROM t a JOIN t b ON a.tc = b.tc AND a.m < b.m
            GROUP BY a.m, b.m HAVING count(*) >= %s ORDER BY count(*) DESC, a.m, b.m LIMIT %s""",
                    (cfg["min_threads_pair"], lim))
        return [{"ids": [r["m1"], r["m2"]], "label": f"{clean(r['n1'])} and {clean(r['n2'])}",
                 "a": clean(r["n1"]), "b": clean(r["n2"])} for r in cur.fetchall()]
    if kind == "topic":
        cur.execute(f"""SELECT be.section, coalesce(nullif(be.ruling_target,''), be.slug) AS key, max(be.name) AS name
            FROM board_entry be{ENTRY_THREAD}
            WHERE {ok} AND be.section IN ('capability', 'best_for')
            GROUP BY be.section, coalesce(nullif(be.ruling_target,''), be.slug)
            HAVING count(DISTINCT tc.id) >= %s AND count(DISTINCT be.model_version_id) >= %s
            ORDER BY count(DISTINCT tc.id) DESC, 2 LIMIT %s""",
                    (cfg["min_threads_topic"], cfg["min_models_topic"], lim))
        return [{"section": r["section"], "topic": r["key"], "label": r["name"], "a": r["name"], "b": ""}
                for r in cur.fetchall()]
    raise BuildError(f"blog_formats.yaml: unknown subject kind {kind!r}")


def planned_post(fmt: dict, cand: dict) -> dict:
    if fmt["subject"] == "topic":
        subject_key = f"{cand['section']}/{cand['topic']}"
        where = ("be.section = %(section)s AND "
                 "coalesce(nullif(be.ruling_target,''), be.slug) = %(topic)s")
        extra = {"subject": None, "params": {"section": cand["section"], "topic": cand["topic"]}, "facts": []}
        tags = [cand["label"], fmt["name"]]
    else:
        subject_key = "+".join(sorted(cand["ids"]))
        where = "mv.canonical_id = ANY(%(subject)s)"
        extra = {"subject": cand["ids"], "params": {}, "facts": list(cand["ids"])}
        tags = [x for x in (cand["a"], cand["b"]) if x] + [fmt["name"]]
    plan_key = f"{fmt['key']}:{subject_key}"
    slug = re.sub(r"[^a-z0-9]+", "-", plan_key.lower()).strip("-")[:90]
    return {"key": slug, "file": f"{slug}.html", "kicker": fmt["name"], "where": where, "tags": tags,
            "brief": brief_for(fmt, cand["label"], cand["a"], cand["b"]), "system": system_for(fmt),
            "tool": tool_for(fmt), "rules": rules_for(fmt, cand["a"], cand["b"]),
            "prices": fmt["blocks"]["prices"], "format_cfg": fmt,
            "plan": {"plan_key": plan_key, "format": fmt["key"], "subject": cand["label"]},
            "names": {"kind": "topic" if "section" in cand else ("pair" if cand.get("b") else "model"),
                      "a": cand.get("a") or "", "b": cand.get("b") or "", "label": cand["label"]},
            # Read from the contract on every plan; absent raises (rule 6).
            "embed_only": derived_posts_embed_only(),
            **extra}


def plan_posts(cur, reader, n: int, only_format: str | None = None,
               only_subject: str | None = None) -> list[tuple]:
    """Pick the next `n` posts: distinct formats, least-written formats first,
    never a (format, subject) already written, never one subject twice in a
    batch. Each pick must have its documents on this machine.

    `only_format` / `only_subject` (--format / --subject, 2026-10-13) write ONE
    chosen post - to regenerate it on purpose, so the already-written guard is
    skipped for it. A subject is the plan key's subject: model ids joined by
    '+' in sorted order, or a topic key."""
    cfg = load_formats()
    done = existing_plan_keys(cur)
    # TOPIC FORMATS ARE PLANNED BY --topic-pack (2026-10-16): their subjects
    # come from the blog's own harvest, not from board entries.
    board = [f for f in cfg["formats"] if f["subject"] in BOARD_SUBJECTS]
    order = sorted(board, key=lambda f: (sum(k.startswith(f["key"] + ":") for k in done),
                                         board.index(f)))
    if only_format:
        order = [f for f in order if f["key"] == only_format]
        if not order:
            raise BuildError(f"--format {only_format!r} is not a format in blog_formats.yaml")
    forced = bool(only_format or only_subject)
    # WHAT ALREADY EXISTS (2026-10-30): sources go to the back of a selection
    # when any post used them, and a subject is passed over when most of its
    # new post's sources are already in a post on it - see max_repeat_share.
    records = post_records(cur)
    used_any, by_subject = used_sources(records)
    cap_share = max_repeat_share(cfg)
    cap_posts = max_auto_posts(cfg)
    pools: dict[str, list] = {}
    picked, subjects = [], set()
    at_cap: dict[str, int] = {}
    for fmt in order:
        if len(picked) == n:
            break
        pool = pools.setdefault(fmt["subject"], candidates(cur, fmt["subject"], cfg["planner"]))
        # SUBJECTS NO POST COVERS YET COME FIRST. Measured 2026-10-01: without
        # this the first plan was Opus 5 and Opus/Sonnet again, in new formats -
        # allowed, but a blog of one model in seven shapes. A stable sort keeps
        # the evidence order within each group.
        covered = {k.split(":", 1)[1] for k in done}
        pool = sorted(pool, key=lambda c: planned_post(fmt, c)["plan"]["plan_key"].split(":", 1)[1] in covered)
        for cand in pool:
            post = planned_post(fmt, cand)
            subj = post["plan"]["plan_key"].split(":", 1)[1]
            if only_subject and subj != only_subject:
                continue
            if (post["plan"]["plan_key"] in done and not forced) or subj in subjects:
                continue
            # A SUBJECT WITH ENOUGH POSTS IS NOT PICKED AUTOMATICALLY (2026-12-21):
            # a fourth format on it is chosen by a person, with --subject.
            if not forced and (have := saturated(records, subj, cap_posts)):
                at_cap[subj] = have  # printed once, after planning, not once per format
                continue
            post["_used_any"] = used_any
            try:
                docs, skipped = select_documents(cur, post, reader)
                post["agreement"] = agreement_map(cur, post, docs)
            except BuildError:
                continue  # not enough of its evidence on this machine - next candidate
            share = repeat_share([d["thread_context_id"] for d in docs], by_subject.get(subj, set()))
            if share > cap_share and not forced:
                print(f"  passed over {post['plan']['plan_key']}: {share:.0%} of its sources are already in "
                      f"a post on {subj} (max {cap_share:.0%})", flush=True)
                continue
            post["rules"]["taken_faq"] = taken_faq(records, subj, post["plan"]["plan_key"])
            post["_on_subject"] = posts_on_subject(records, subj, post["plan"]["plan_key"])
            picked.append((post, docs, skipped, fact_sheet(cur, post, docs)))
            subjects.add(subj)
            break
    print_at_cap(at_cap, cap_posts, len(picked), n, "--format F --subject S")
    return picked


def print_at_cap(at_cap: dict[str, int], cap: int, got: int, wanted: int, how: str) -> None:
    """One line for the subjects automatic planning passed over at the post cap,
    and one when it planned fewer than asked (#803 review: a run that ends with
    no packs must say why, not only that nothing was left)."""
    if at_cap:
        shown = ", ".join(f"{s} ({n})" for s, n in sorted(at_cap.items(), key=lambda x: -x[1])[:8])
        print(f"  passed over {len(at_cap)} subject(s) already holding {cap} or more posts "
              f"(planner.max_auto_posts_per_subject): {shown}{' ...' if len(at_cap) > 8 else ''}; "
              f"{how} writes one on purpose", flush=True)
    if got < wanted:
        print(f"  planned {got} of the {wanted} asked for", flush=True)


# ── UI status (read by judge/blog_posts.py for the Blogs page button) ─────────

UI_STATUS = RUNS / "_ui_status.json"
_ui = {"on": False}


def ui_status(**kw) -> None:
    """Merge `kw` into the status file the Blogs page polls. A no-op unless
    --status was passed, so a run from the terminal leaves no file behind."""
    if not _ui["on"]:
        return
    try:
        cur = json.loads(UI_STATUS.read_text(encoding="utf-8")) if UI_STATUS.exists() else {}
    except (OSError, json.JSONDecodeError):
        cur = {}
    item, item_state = kw.pop("item", None), kw.pop("item_state", None)
    attempt = kw.pop("attempt", None)
    cur.update(kw)
    if item:
        for it in cur.get("items", []):
            if it["key"] == item:
                it["state"] = item_state or it.get("state")
                if attempt:
                    it["attempt"] = attempt
    cur["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    RUNS.mkdir(exist_ok=True)
    UI_STATUS.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")


def run_plan(args, dsn, key, base, reader) -> None:
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=20) as conn:
        conn.read_only = True
        inputs = plan_posts(conn.cursor(), reader, args.plan,
                            only_format=args.format, only_subject=args.subject)
        trending = trending_terms(conn.cursor())
    ui_status(state="running", model=GEN_MODEL, items=[
        {"key": p["key"], "format": p["kicker"], "subject": p["plan"]["subject"], "state": "queued"}
        for p, *_ in inputs])
    print(f"planned {len(inputs)} of {args.plan}:", flush=True)
    for p, docs, skipped, _facts in inputs:
        print(f"  - {p['plan']['plan_key']}  ({len(docs)} documents; skipped {len(skipped)})", flush=True)
    if args.dry_run:
        ui_status(state="done", message="dry run - nothing generated")
        return
    if not inputs:
        ui_status(state="failed", message="no subject with enough evidence on this machine is left unwritten")
        raise BuildError("the planner found nothing left to write")
    existing = []
    for f in sorted(POSTS_OUT.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            existing.append((d["slug"], d["title"]))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    # COST IS INCOMPLETE, NOT $0, when any call did not report one - and a
    # failed post's calls were paid for too, so they are counted (review of
    # #508, item 5).
    written, failed, total_cost, cost_incomplete = [], {}, 0.0, False
    taken = existing_headings()
    for post, docs, _skipped, facts in inputs:
        ui_status(item=post["key"], item_state="writing")
        # THE BATCH AVOIDS ITSELF: each post is checked against every heading
        # already on disk plus the ones written earlier in this run, and the
        # brief lists them so the model can avoid them on the first draw.
        post["rules"]["taken_headings"] = set(taken)
        add_search_and_experience(post, trending)
        # TITLES TOO (2026-10-14): every title on disk except this post's own
        # (a rewrite replaces it), plus the ones written earlier in this run.
        others = [t for k, t in existing if k != post["key"]]
        post["rules"]["taken_titles"] = others
        post["rules"]["title_names"] = (post.get("seo") or {}).get("subject") or post["rules"].get("pick_names") or []
        if others:
            post["brief"] += "\nTITLES ALREADY USED (yours must not echo their wording or shape): " + "; ".join(others)
        if taken:
            post["brief"] += ("\nHEADINGS ALREADY USED (do not reuse any): "
                              + "; ".join(sorted(taken)))
        try:
            rec = synthesise(post, docs, facts, key, base)
        except BuildError as e:
            failed[post["key"]] = str(e)
            if post.get("_record"):
                f_cost, _tin, _tout = spend(post["_record"])
                if f_cost is None:
                    cost_incomplete = True
                else:
                    total_cost += f_cost
            ui_status(item=post["key"], item_state="failed", cost_usd=round(total_cost, 4),
                      cost_incomplete=cost_incomplete)
            print(f"  [{post['key']}] FAILED: {e}", flush=True)
            continue
        cost, tin, tout = spend(rec)
        if cost is None:
            cost_incomplete = True
        else:
            total_cost += cost
        essay = rec["essay"]
        post["_illustrations"], image_calls = illustrate(post, essay, key, base, rec["started"])
        for c in image_calls:
            if c.get("usd") is None:
                cost_incomplete = True
            else:
                total_cost += c["usd"]
        # THE CARD COUNTS WHAT THE CHECK COUNTS (2026-10-13). It used body words
        # only while check() enforced reading_words, so an Opus 5 vs GPT-5.6 Sol
        # draft passed the 8-minute floor and was listed as "7 min read".
        mins = max(1, math.ceil(reading_words(essay) / 230))
        rel = existing[-3:]  # the most recent other drafts, for "Continue reading"
        # ONE POST'S EXPORT MUST NOT STOP THE BATCH (2026-10-13): an embed that
        # could not be built ended a 3-post run after post 1, so posts 2 and 3
        # never started. The post is FAILED, loudly, with its reason; its passed
        # draft stays in the run record for --reuse.
        try:
            out = export_post(post, essay, docs, facts, rec, mins, rel)
        except BuildError as e:
            failed[post["key"]] = f"export: {e}"
            ui_status(item=post["key"], item_state="failed", cost_usd=round(total_cost, 4),
                      cost_incomplete=cost_incomplete)
            print(f"  [{post['key']}] FAILED at export: {e}", flush=True)
            continue
        written.append(post["key"])
        existing.append((post["key"], essay["title"]))
        taken |= {norm_heading(s.get("heading", "")) for s in essay.get("sections", [])}
        ui_status(item=post["key"], item_state="done", cost_usd=round(total_cost, 4),
                  cost_incomplete=cost_incomplete)
        print(f"  [{post['key']}] wrote {out.relative_to(ROOT)} - {len(rec['attempts'])} call(s), "
              f"cost {f'${cost:.4f}' if cost is not None else 'not reported'}, "
              f"tokens {tin:,} in / {tout:,} out", flush=True)
    ui_status(state="done" if not failed else ("failed" if not written else "partial"),
              message=f"{len(written)} written, {len(failed)} failed",
              finished_at=datetime.now(UTC).isoformat(timespec="seconds"))
    if failed:
        # Loud (non-zero exit) WITHOUT raising: the BuildError handler would
        # overwrite the "partial" status above with "failed", and a run that
        # wrote two of three posts is not a failed run.
        print(f"BUILD INCOMPLETE: {len(failed)} planned post(s) failed: {sorted(failed)}", flush=True)
        sys.exit(1)


# ── main ─────────────────────────────────────────────────────────────────────

def spend(record: dict) -> tuple[float | None, int, int]:
    reported, tin, tout, complete = 0.0, 0, 0, True
    for a in record["attempts"]:
        u = a.get("usage") or {}
        tin += u.get("prompt_tokens") or 0
        tout += u.get("completion_tokens") or 0
        if u.get("cost") is None:
            complete = False
        else:
            reported += float(u["cost"])
    return (reported if complete else None), tin, tout


# ── writing packs: Claude Code writes, code checks (2026-10-16) ──────────────
#
# THE OPENROUTER DRAFTS ARE PAUSED (blog_formats.yaml `writer`). The team's
# review found no journalistic improvement, so until the prompt is tuned a post
# is written by Claude Code (Opus 5.5) from a WRITING PACK, and nothing here
# calls a model:
#
#   --pack N      plan N posts exactly as --plan does (same planner, same
#                 selection, same brief), and write each one's pack:
#                 blog_packs/<key>/prompt.md   what the writer reads
#                 blog_packs/<key>/pack.json   what --ingest checks against
#   (Claude Code writes blog_packs/<key>/essay.json)
#   --ingest KEY  run every check the model path runs, on that essay, and
#                 store a passing post as a PENDING draft in the shared
#                 database (BLOG_DRAFTS_DATABASE_URL). A person approves it
#                 in Admin -> Blogs, as before. A failing one writes
#                 checks.txt beside it and stores nothing.
#
# THE CHECKS ARE THE SAME FUNCTION. `check(...)` is called with the arguments
# `synthesise` passes it, so a hand-written post clears the same bar a model
# draft did - verbatim fragments, embeds, voices, retrace, SEO, titles, prose.

PACKS = ROOT / "blog_packs"
CLAUDE_WRITER = "anthropic/claude-opus-5.5 (Claude Code)"


def writer() -> str:
    """blog_formats.yaml `writer`: 'claude-code' or 'openrouter'. No default."""
    raw = yaml.safe_load(FORMATS_FILE.read_text(encoding="utf-8")) or {}
    w = raw.get("writer")
    if w not in ("claude-code", "openrouter"):
        raise BuildError(f"blog_formats.yaml `writer` must be claude-code or openrouter, not {w!r}")
    return w


def _jsonable(x):
    if isinstance(x, set):
        return sorted(x)
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items() if not k.startswith("_")}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    return x


def picture_brief(settings: dict) -> str:
    """What a writer needs to propose pictures that pass `picture_violations`,
    for the pack's prompt.md. Parvathi, #739 review (2026-12-11): the `anchor`
    field was described only outside the repo, so a writer meeting it first
    would meet it as a refusal. Numbers and the style come from the settings,
    so the brief cannot drift from the check."""
    return "\n".join([
        "## Pictures (optional)",
        "",
        "This format takes generated pictures. To add them, put `pictures` in essay.json beside",
        f"`figures`: exactly {settings['per_post']}, each",
        '`{"section": 0, "cover": true, "prompt": "...", "anchor": "...", "alt": "...", "caption": "..."}`.',
        "",
        "- The first, and only the first, is the cover: `cover: true`, section 0. Every other picture",
        "  takes its own section, not one that already has a figure.",
        f"- `prompt`: at least 15 words and at most {settings['prompt_max_chars']} characters saying what",
        "  the picture shows. LITERAL BEFORE METAPHOR: show the post's own subject where it has a",
        "  visible form (a screen, a terminal, a server rack, a robot). No digits, data or text words,",
        "  logos, brands, products or AI vendor and model names, and do not list exclusions: the style",
        "  below is appended by code and already forbids them.",
        "- `anchor` (required): the literal thing from the post's subject that the picture shows,",
        "  copied word for word from the prompt, at most 80 characters. Empty, or not in the prompt,",
        "  refuses the post. One naming nothing from `anchor_terms` in blog_formats.yaml is recorded as",
        '  a style line ("a metaphor?"); answer it by changing the scene, not the anchor.',
        "- `alt`: at most 125 characters. `caption`: required.",
        "- OR A REAL PHOTOGRAPH, cover only: `\"photo\": \"<Unsplash photo id>\"` in place of `prompt` and",
        "  `anchor`, found with `scripts/news_reports.py photos \"<query>\"` and looked at. It must show the",
        "  post's own subject. Code credits the photographer; nothing is generated or spent.",
        "",
        "The style appended to every prompt:",
        "",
        "```text",
        " ".join(str(settings["style"]).split()),
        "```",
        "",
    ])


def write_pack(post: dict, docs: list[dict], facts: list[dict]) -> Path:
    # THE HOUSE STYLE (blog_rules.yaml `style`): a reported post's pack carries
    # the newsroom rules in place of the quoting instructions, and its schema
    # takes `highlights` instead of `pull_quote`. --ingest reads the style back
    # from the pack, so a post is checked in the style it was written in.
    if newsroom_style() == "reported":
        post.setdefault("rules", {})["style"] = "reported"
        post["system"] = reported_system(post.get("system", SYSTEM))
        post["tool"] = {**post["tool"], "function": {**post["tool"]["function"],
                        "parameters": reported_schema(post["tool"]["function"]["parameters"])}}
    d = PACKS / post["key"]
    d.mkdir(parents=True, exist_ok=True)
    pack = {
        "written_for": CLAUDE_WRITER,
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "post": _jsonable(post),
        "docs": docs,
        "facts": _jsonable(facts),
    }
    (d / "pack.json").write_text(json.dumps(pack, ensure_ascii=False, indent=1, default=str),
                                 encoding="utf-8")
    schema = json.dumps(post["tool"]["function"]["parameters"], ensure_ascii=False, indent=1)
    prompt = "\n".join([
        f"# Writing pack: {post['plan']['subject']} ({post['kicker']})",
        "",
        f"Plan key: `{post['plan']['plan_key']}`. Written for {CLAUDE_WRITER}.",
        "",
        "Write the post as `essay.json` in this folder: ONE JSON object that matches the schema at the",
        f"end (the `{post['tool']['function']['name']}` tool's parameters). Then run",
        f"`python generate_sample_blogs.py --ingest {post['key']}`. It runs every check a model draft",
        "faces and stores a passing post as a pending draft for review in Admin -> Blogs.",
        "",
        "## System prompt",
        "",
        "```text",
        post.get("system", SYSTEM),
        "```",
        "",
        "## Brief, sources and fact sheet",
        "",
        "```text",
        (topic_user_message(post, docs) if post.get("topic")
         else guide_user_message(post, docs, facts) if (post.get("rules") or {}).get("guide")
         else user_message(post, docs, facts)),
        "```",
        "",
        "## Output schema",
        "",
        "```json",
        schema,
        "```",
        "",
    ])
    # Pictures are checked only for a format with `figures` (check()), so the
    # brief describes them only there.
    rules = post.get("rules") or {}
    if "visuals" in rules and rules.get("figures") and (pics := picture_settings()):
        prompt += "\n" + picture_brief(pics)
    if kpm.applies("blogs"):
        prompt += "\n## Kite Pulse\n\n" + kite_pulse_slot() + "\n"
    (d / "prompt.md").write_text(prompt, encoding="utf-8")
    return d


#: This run's view of the Blogs section's last stored posts (Kite Pulse or not,
#: newest last), read once from the shared store, then extended by every pack this
#: run writes: a 'must' pack counted as a Kite Pulse post, any other as not.
_KP_SEQUENCE: list[bool] | None = None


def kite_pulse_slot() -> str:
    """The Kite Pulse instruction for the next pack (contract/kite_pulse_mix.yaml).
    --ingest checks the same count against the store, so a pack that could not
    read it says so instead of guessing (rule 6)."""
    global _KP_SEQUENCE
    if _KP_SEQUENCE is None:
        dsn = env().get("BLOG_DRAFTS_DATABASE_URL")
        if not dsn:
            return ("The store's last posts could not be read (BLOG_DRAFTS_DATABASE_URL is not set), "
                    "so this pack does not know whether this post must be a Kite Pulse post. --ingest "
                    "checks it. " + kpm.brief("blogs", "may"))
        try:
            with psycopg.connect(dsn, connect_timeout=20) as conn:
                _KP_SEQUENCE = kpm.recent(conn, "blogs")
        except psycopg.Error as e:
            return (f"The store's last posts could not be read ({type(e).__name__}), so this pack does "
                    "not know whether this post must be a Kite Pulse post. --ingest checks it. "
                    + kpm.brief("blogs", "may"))
    which = kpm.slot(_KP_SEQUENCE, "blogs")
    _KP_SEQUENCE.append(which == "must")
    return kpm.brief("blogs", which)


def run_pack(args, dsn, reader) -> None:
    """Plan N posts and write their packs. Calls no model."""
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=20) as conn:
        conn.read_only = True
        inputs = plan_posts(conn.cursor(), reader, args.pack,
                            only_format=args.format, only_subject=args.subject)
        trending = trending_terms(conn.cursor())
    if not inputs:
        raise BuildError("the planner found nothing left to write on this machine (the lines above say what "
                         "it passed over and why)")
    existing = []
    for f in sorted(POSTS_OUT.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            existing.append((d["slug"], d["title"]))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    taken = existing_headings()
    for post, docs, skipped, facts in inputs:
        # THE SAME BRIEF the model path builds in run_plan, so a pack asks for
        # exactly what a model draft was asked for.
        post["rules"]["taken_headings"] = set(taken)
        add_search_and_experience(post, trending)
        reader = (yaml.safe_load(FORMATS_FILE.read_text(encoding="utf-8")) or {}).get("model_post_reader")
        if not reader:
            raise BuildError("blog_formats.yaml: `model_post_reader` is missing")
        post["brief"] += "\n" + " ".join(str(reader).split())
        on = post.get("_on_subject") or []
        others = [t for k, t in existing if k != post["key"]]
        # THE SUBJECT'S STORED TITLES TOO (2026-12-21): `existing` is this
        # machine's exports only, so on a fresh worktree the echo check saw none.
        others += [r["title"] for r in on if r.get("title") and r["title"] not in others]
        post["rules"]["taken_titles"] = others
        post["rules"]["title_names"] = ((post.get("seo") or {}).get("subject")
                                        or post["rules"].get("pick_names") or [])
        if others:
            post["brief"] += "\nTITLES ALREADY USED (yours must not echo their wording or shape): " + "; ".join(others)
        if taken:
            post["brief"] += "\nHEADINGS ALREADY USED (do not reuse any): " + "; ".join(sorted(taken))
        if post["rules"].get("taken_faq"):
            post["brief"] += ("\nFAQ QUESTIONS ALREADY ANSWERED ON THIS SUBJECT (ask different ones): "
                              + "; ".join(sorted(post["rules"]["taken_faq"])))
        post["brief"] += on_subject_brief(on, [d["thread_context_id"] for d in docs])
        d = write_pack(post, docs, facts)
        print(f"  pack {d.relative_to(ROOT)}  ({len(docs)} documents; skipped {len(skipped)})", flush=True)


def blog_kp_parts(essay: dict) -> list:
    """The post in reading order for the Kite Pulse check: everything outside the
    sections (title, dek, summary, FAQ, glossary, highlights, captions, picture
    text) as its opening, then one part per section. So the product named
    anywhere but the last section is caught."""
    def flat(v) -> str:
        if isinstance(v, dict):
            return " ".join(flat(x) for x in v.values())
        if isinstance(v, list):
            return " ".join(flat(x) for x in v)
        return str(v) if isinstance(v, str) else ""

    opening = flat({k: v for k, v in essay.items() if k != "sections"})
    parts = [kpm.Part("", opening)]
    for s in essay.get("sections") or []:
        if isinstance(s, dict):
            parts.append(kpm.Part(str(s.get("heading") or ""),
                                  flat({k: v for k, v in s.items() if k != "heading"})))
    return parts


CHECK_RUNS = "_check_runs.jsonl"
_ECHO = "echoes another post's title"


def record_check_run(key: str, mode: str, gate: list[str], style: list[str]) -> None:
    """Append one line per check run to blog_packs/_check_runs.jsonl.

    THE #803 REVIEW ASKED FOR A RATE (2026-12-21): the title echo check refused 0
    of 935 stored same-subject pairs, but those titles were written under the same
    check, and checks.txt keeps only a pack's LAST run, so no refusal was ever on
    record. A draft is checked many times before it is stored; only a log of
    every run can say how often the check objects to a first draft. Read by no
    code: its reader is the next audit of the check (rule 9), which counts the
    `title_echo` field over the runs."""
    line = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "key": key, "mode": mode,
            "blocking": len(gate), "style": len(style), "title_echo": sum(_ECHO in x for x in gate)}
    with (PACKS / CHECK_RUNS).open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def check_runs_tally() -> str:
    """'title echo refused in k of n check runs (p packs) since DATE', from the log."""
    try:
        runs = [json.loads(x) for x in (PACKS / CHECK_RUNS).read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return "no check runs recorded on this machine"
    if not runs:
        return "no check runs recorded on this machine"
    hit = [r for r in runs if r.get("title_echo")]
    return (f"title echo refused in {len(hit)} of {len(runs)} check runs ({len({r['key'] for r in runs})} packs) "
            f"on this machine since {min(r['at'] for r in runs)[:10]}")


def ingest(key: str, dsn: str, check_only: bool = False) -> None:
    """Check a Claude-written essay against its pack; store it if it passes.

    `check_only` (--check KEY) runs the same checks, writes checks.txt and the
    check-run line, and stores nothing: it is what a writer runs between drafts,
    so the checks between drafts and at ingest are one code path."""
    d = PACKS / key
    pack = json.loads((d / "pack.json").read_text(encoding="utf-8"))
    post, docs, facts = pack["post"], pack["docs"], pack["facts"]
    # A DATE COMES BACK FROM pack.json AS TEXT (json default=str); export reads
    # it as a datetime, so it is parsed back here - and a value that does not
    # parse raises rather than reaching the page as some other date (rule 12).
    for x in docs:
        if isinstance(x.get("posted"), str):
            x["posted"] = datetime.fromisoformat(x["posted"])
    rules = post.get("rules") or {}
    if isinstance(rules.get("taken_headings"), list):
        rules["taken_headings"] = set(rules["taken_headings"])
    if isinstance(rules.get("taken_faq"), list):
        rules["taken_faq"] = set(rules["taken_faq"])
    # THE PROSE LIMITS ARE TODAY'S, NOT THE PACK'S (slop audit, 2026-12-23). A
    # pack stores the rules it was built with; one built before the audit holds
    # the short-sentence gate that was removed and none of the caps that
    # replaced it, so its own copy would gate on a dead rule or fail on a
    # missing key. load_formats refuses a file that lacks any limit (rule 12).
    if rules.get("prose") is not None:
        rules["prose"] = load_formats()["prose"]
    essay_path = d / "essay.json"
    if not essay_path.exists():
        raise BuildError(f"{essay_path.relative_to(ROOT)} does not exist - write the post first")
    is_kp, kp_problems = False, []
    try:
        essay = json.loads(essay_path.read_text(encoding="utf-8"))
        if not isinstance(essay, dict):
            raise json.JSONDecodeError("not an object", "", 0)
        context = "\n".join(x["text"] for x in docs) + "\n" + fact_lines(facts)
        # A KITE PULSE POST (2026-12-14, contract/kite_pulse_mix.yaml): its closing
        # section's product facts come from the product overview, so the overview
        # joins what its figures are checked against - for that post only.
        if kpm.applies("blogs"):
            is_kp, kp_problems = kpm.piece_problems(blog_kp_parts(essay))
            if is_kp:
                kp = kpm.rules()
                context += f"\n{kp['name']}.\n" + kpm.overview_text()
        attach_figures(essay, d)
        every = post.get("names") or rules.get("style") == "reported"
        violations = check(essay, context, rules, post.get("experience_text", ""), post.get("seo"),
                           [x["text"] for x in docs] if every else None,
                           [x["source"] for x in docs] if every else None,
                           tuple(post.get("embed_only") or ()), facts_text=fact_lines(facts))
    except json.JSONDecodeError as e:
        essay, violations = None, [f"essay.json is not a JSON object: {e}"]
    violations += [f"kite-pulse: {p}" for p in kp_problems]
    # THE MIX: 1-2 Kite Pulse posts in every 5 stored (pending or approved), read
    # from the shared store the post goes to. Asked before any picture is paid for.
    if essay is not None and kpm.applies("blogs"):
        with psycopg.connect(dsn, connect_timeout=20) as conn:
            recent = kpm.recent(conn, "blogs", skip_slug=post_slug(post))
        if why := kpm.window_problem(recent, is_kp, "blogs"):
            violations.append(f"kite-pulse: {why}")
    gate = [x for x in violations if not is_style(x)]
    style = [x for x in violations if is_style(x)]
    new_here = new_here_state(d)
    (d / "checks.txt").write_text(
        f"{len(gate)} blocking, {len(style)} style\n\nBLOCKING\n" + "\n".join(f"- {x}" for x in gate)
        + "\n\nSTYLE (recorded, not blocking)\n" + "\n".join(f"- {x}" for x in style) + "\n"
        + f"\nNEW HERE (recorded, not checked): {new_here}\n",
        encoding="utf-8")
    print(f"[{key}] {len(gate)} blocking, {len(style)} style violation(s); see "
          f"{(d / 'checks.txt').relative_to(ROOT)}", flush=True)
    print(f"[{key}] brief.md New here line: {new_here}; {new_here_tally()}", flush=True)
    record_check_run(key, "check" if check_only else "ingest", gate, style)
    print(f"[{key}] {check_runs_tally()}", flush=True)
    if check_only:
        print(f"[{key}] --check: nothing stored", flush=True)
        return
    if gate:
        raise BuildError(f"{key}: {len(gate)} blocking violation(s); fix essay.json and ingest again")
    # A REVIEWED SLUG IS NEVER OVERWRITTEN (judge/blog_store), so the store
    # would answer "already" and keep the old post. Asked BEFORE any picture is
    # paid for: on 2026-12-08 two new posts drew $0.19 of pictures and then
    # stored nothing, because their pack keys were the slugs of two approved
    # October posts - packs are planned against this machine's files, not the
    # store.
    if essay.get("pictures"):
        with psycopg.connect(dsn, connect_timeout=20) as conn:
            if (why := slug_taken(conn, post_slug(post))):
                raise BuildError(f"{key}: {why}; set a new post.file in pack.json and ingest again")
    # PICTURES ARE DRAWN AFTER EVERY CHECK PASSES AND BEFORE ANYTHING IS STORED
    # (2026-12-08): a failed picture stops the ingest, so no post is stored
    # missing one, and no picture is paid for on a post that would be refused.
    pictures = draw_pictures(post, essay, key, d, dsn) if rules.get("figures") else []
    rec = {"post": key, "requested_model": CLAUDE_WRITER,
           "started": datetime.now(UTC).isoformat(timespec="seconds"),
           "documents": [{k: x[k] for k in ("thread_context_id", "topic_item_id", "official_id", "source", "chars",
                                            "truncated", "why")
                          if k in x} for x in docs],
           "facts": [f.get("canonical_id") for f in facts],
           "attempts": [{"served": CLAUDE_WRITER, "provider": "Claude Code", "generation_id": None,
                         "unwrapped": False, "usage": None, "violations": violations,
                         "rhythm_cv": rhythm_cv(essay), "essay": _jsonable(essay), "raw": None}],
           "passed": True, "essay": _jsonable(essay), "style_notes": style, "plan": post.get("plan")}
    save(rec)
    # THE PICTURE MODEL IS AN OPENROUTER CALL, paused with the rest; a format
    # that draws figures brings its own, checked above.
    post["_illustrations"] = pictures + figure_illustrations(essay) if (rules.get("figures")) else []
    existing = []
    for f in sorted(POSTS_OUT.glob("*.json")):
        try:
            existing.append((json.loads(f.read_text(encoding="utf-8"))["slug"], ""))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    mins = max(1, math.ceil(reading_words(essay) / 230))
    out = export_post(post, essay, docs, facts, rec, mins, existing[-3:])
    from judge import blog_store

    with psycopg.connect(dsn, connect_timeout=20) as conn:
        stored = blog_store.store_drafts(conn, [json.loads(out.read_text(encoding="utf-8"))])
        conn.commit()
    print(f"[{key}] wrote {out.relative_to(ROOT)}; store ({db_where(dsn)}): "
          + ", ".join(f"{k} {len(v)}" for k, v in stored.items()), flush=True)


def db_where(dsn: str) -> str:
    """host:port/database of a DSN, without its credentials - so a run says
    WHICH database it stored in, and never prints a password."""
    return dsn.rsplit("@", 1)[-1].split("?", 1)[0]


def drafts_dsn(E: dict[str, str]) -> str:
    """Where --ingest stores a passing draft: BLOG_DRAFTS_DATABASE_URL.

    THE SHARED DATABASE, NOT THIS MACHINE'S (2026-10-20). A pack reads its
    sources from DATABASE_URL, which on a writing machine is the local
    Postgres; until this date the draft was stored there too, so the 20
    reported posts sat in a database only one machine could see, and the
    reviewer approving them could not. Drafts now go to the database the
    team reviews in (Admin -> Blogs on the deployment).

    No fallback to DATABASE_URL: falling back would succeed on exactly the
    wrong input - a local database - and look like a stored draft (rule 12).
    """
    dsn = E.get("BLOG_DRAFTS_DATABASE_URL")
    if not dsn:
        raise BuildError(
            "BLOG_DRAFTS_DATABASE_URL is not set. --ingest stores drafts in the shared database "
            "the team reviews in; set it in .env (it is not DATABASE_URL, which on a writing "
            "machine is the local Postgres the packs read)")
    return dsn


# ── topic posts: general AI, from the blog's own harvest (2026-10-16) ────────
#
# The board-entry planner can only write about MODELS. A reader searching
# "what is RAG?" or "System 1 vs System 2 AI" found nothing here, so a second
# planner writes about TOPICS (blog_topics.yaml), from the posts
# scripts/harvest_topics.py collected on each:
#
#   --topic-pack auto [N]   the N most active topics that have a source, as
#                           judge/topics.plan() lists them
#   --topic-pack KEY        one topic, by its blog_topics.yaml key
#
# Several sources make a `topic-synthesis`; one makes a `topic-explainer` with
# a quiz (judge/topics.shape_for). The pack, the writer, --ingest and every
# check are the board posts' own. No model is called here.

TOPIC_FORMAT = {"combined article": "topic-synthesis", "explainer with a quiz": "topic-explainer"}
TOPIC_BYLINE = ("Draft for team review · written by Claude Code from published research and engineering "
                "writing · checked in code")


BRIDGE_ENTRIES = """
SELECT tc.id, tc.flattened_text_ref, d.source, d.url, d.created_at, be.quote, mv.display_name
  FROM board_entry be""" + ENTRY_THREAD + """
  JOIN model_version mv ON mv.id = be.model_version_id
 WHERE be.quote_verified AND coalesce(be.ruling,'') <> 'declined'
   AND d.source <> ALL(%s)"""


def board_bridge(conn, reader, key: str, limit: int) -> list[dict]:
    """Board threads with a GENUINE link to topic `key`: their verified quotes
    match the topic's own terms (judge/topics._patterns) at least
    `min_matching_quotes` times. Code decides the link; the writer only reads
    what it is given. Embed-only and withheld sources are left out, so every
    bridged thread can be quoted with a credit and a link. Most matching
    quotes first, then the newest. Returns at most `limit` documents.
    """
    from judge import topics

    cfg = topics.config()["posts"].get("board_bridge")
    if not cfg or "max_threads" not in cfg or "min_matching_quotes" not in cfg:
        raise BuildError("blog_topics.yaml posts.board_bridge needs max_threads and min_matching_quotes")
    limit = min(limit, int(cfg["max_threads"]))
    if limit <= 0:
        return []
    rx = dict(topics._patterns())[key]
    left_out = sorted(set(derived_posts_embed_only()) | set(withheld_sources()))
    threads: dict[str, dict] = {}
    for tc_id, ref, source, url, created, quote, model in conn.execute(BRIDGE_ENTRIES, (left_out,)):
        if not quote or not rx.search(quote):
            continue
        t = threads.setdefault(tc_id, {"ref": ref, "source": source, "url": url, "newest": created,
                                       "quotes": 0, "models": set()})
        t["quotes"] += 1
        t["models"].add(model)
        if created and (t["newest"] is None or created > t["newest"]):
            t["newest"] = created
    ranked = sorted(((k, t) for k, t in threads.items() if t["quotes"] >= int(cfg["min_matching_quotes"])),
                    key=lambda kt: (-kt[1]["quotes"], -(kt[1]["newest"].timestamp() if kt[1]["newest"] else 0)))
    out = []
    for tc_id, t in ranked:
        if len(out) == limit:
            break
        got = reader.resolve(t["ref"]) if t["ref"] else None
        if not got or not got.text:
            continue  # not on this machine - the next thread, never an empty source
        text = got.text
        # THE TITLE: the harvested feed title for this URL where there is one;
        # else the thread's first line of three or more words, markdown marks
        # stripped. A section label such as "## Abstract" is not a title.
        row = conn.execute("SELECT title FROM topic_item WHERE url = %s LIMIT 1", (t["url"],)).fetchone()
        first = row[0] if row else next(
            (ln.strip("# ").strip()[:120] for ln in text.splitlines()
             if len(ln.strip("# ").split()) >= 3), "")
        out.append({"thread_context_id": tc_id, "source": t["source"], "url": t["url"],
                    "title": first or f"An engineer discussion of {', '.join(sorted(t['models']))}",
                    "posted": t["newest"], "text_from": "board thread",
                    "chars": len(text), "truncated": len(text) > MAX_DOC_CHARS, "text": text[:MAX_DOC_CHARS],
                    "why": {"topic": key, "bridge": {"models": sorted(t["models"]),
                                                     "matching_quotes": t["quotes"]}}})
    return out


# ── full text for a topic source the harvest stored as a blurb (2026-10-18) ──
#
# The topic harvest stores what a search returns: a dev.to article's one-line
# description, a Hacker News story's title and link. Measured 2026-10-18 on the
# local clone: 17 of 157 topic-labelled dev.to items and 11 of 181 Hacker News
# items had full text in the document store. A post cannot quote a blurb, so a
# source a pack SELECTS is fetched in full here - through the same gated
# adapter, stored in the raw store first - and only then. Anything that fails
# falls back to the blurb, which the brief labels as such.

_LIVE: dict = {}
_HN_TAG = re.compile(r"<[^>]+>")


def _live_harvester(source: str):
    if source not in _LIVE:
        from collect.adapters import devto, hackernews
        from collect.http import build_client
        from collect.registry.sources import load_sources

        contract = load_sources()
        row = next((x for x in contract.platforms if x.get("id") == source), None)
        mod = {"devto": devto, "hackernews": hackernews}[source]
        if row is None:
            raise BuildError(f"no `{source}` source row in contract/sources.yaml")
        _LIVE.setdefault("client", build_client())
        store = RawStore(env().get("RAW_STORE_PATH") or "./raw_store")
        _LIVE[source] = (mod, mod.harvester_for_source(row, rulings=contract.rulings,
                                                         client=_LIVE["client"], store=store))
    return _LIVE[source]


def _hn_thread_text(item: dict) -> str:
    """A Hacker News story and its comments, in reading order, as plain text."""
    def clean(t):
        return re.sub(r"\s+", " ", html.unescape(_HN_TAG.sub(" ", t or ""))).strip()

    lines = [clean(item.get("title")), clean(item.get("text"))]

    def walk(node, depth):
        for c in node.get("children") or []:
            body = clean(c.get("text"))
            if body:
                lines.append(("  " * min(depth, 4)) + body)
            walk(c, depth + 1)

    walk(item, 0)
    return "\n\n".join(x for x in lines if x)


def live_text(it: dict) -> tuple[str | None, str | None]:
    """Full text for a dev.to or Hacker News topic item, or (None, None)."""
    from datetime import UTC as _UTC

    source = it["source"].split(":", 1)[0]
    if source not in ("devto", "hackernews"):
        return None, None
    try:
        mod, h = _live_harvester(source)
        ext = it["id"].split(":", 1)[1]
        now = datetime.now(_UTC)
        if source == "devto":
            got = h.fetch_article(mod.DevtoHit(
                article_id=int(ext), title="", description="", url=it["url"], published_at=None,
                tags=(), author_external_id=None, author_handle=None, language=None,
                reactions=0, comments=0), mod.DevtoRun(query=f"article:{ext}", started_at=now))
            return ((got.body, "article") if got and got.body else (None, None))
        got = h.fetch_item(ext, mod.HnRun(query=f"item:{ext}", started_at=now))
        text = _hn_thread_text(got[1]) if got else ""
        return (text, "discussion") if text else (None, None)
    except Exception as e:  # noqa: BLE001 - a source that cannot be fetched stays a blurb
        print(f"  live text for {it['id']} not fetched: {type(e).__name__}: {e}", flush=True)
        return None, None


def topic_docs(conn, reader, key: str, cap: int | None = None) -> tuple[list[dict], list[dict]]:
    """The sources a post on `key` is written from: judge/topics.sources(),
    each with its article text from the raw store where the evidence harvest
    stored it, an arXiv paper's abstract and authors, or else the feed's own
    summary - and which of these it is.

    ABOUT THE TOPIC FIRST: a topic term in the title counts most, then in the
    summary, and naming a language-model focus term counts too
    (blog_topics.yaml posts.focus_terms); then newest first. Measured
    2026-10-16: `evals` had 110 items in the window, most of them papers that
    merely report a benchmark."""
    from judge import topics

    cfg = topics.config()["posts"]
    cap = cap or cfg["max_sources"]
    rx = dict(topics._patterns())[key]
    focus = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(f) for f in cfg["focus_terms"]) + r")(?![\w-])", re.I)

    def relevance(it) -> int:
        title, summary = it["title"] or "", it.get("summary") or ""
        return (3 * len(rx.findall(title)) + min(len(rx.findall(summary)), 3)
                + (2 if focus.search(f"{title} {summary}") else 0))

    # FRESH SOURCES FIRST (2026-10-16): an item another pack already wrote
    # from goes to the back, so a second post on a topic - in another style -
    # is not the first one retold. A weight, not a gate: used items still
    # fill a pack when nothing fresh is left.
    used = used_topic_items(conn)
    # Stable: equal rank keeps sources()' newest-first order.
    ranked = sorted(topics.sources(conn, key), key=lambda it: (source_key(it["id"]) in used, -relevance(it)))
    # THE BOARD BRIDGE (2026-10-18): board threads whose verified quotes are
    # about this topic take up to `max_threads` of the slots, never all of them,
    # so the post is still about the topic first.
    bridge = board_bridge(conn, reader, key, limit=cap - 1)
    cap -= len(bridge)
    docs, skipped = [], []
    for it in ranked:
        if len(docs) == cap:
            break
        # THE FLATTENED TEXT, NOT THE RAW PAGE: a blog document's own text_ref
        # is the fetched HTML (measured 2026-10-16 - a pack opened on
        # "<!DOCTYPE html>"), while its thread_context holds the extracted text
        # the evidence pipeline reads.
        row = conn.execute(
            "SELECT d.source, (SELECT tc.flattened_text_ref FROM thread_context tc "
            "                  WHERE tc.thread_root_id = d.id ORDER BY tc.id DESC LIMIT 1) "
            "FROM document d WHERE d.url = %s ORDER BY d.fetched_at DESC NULLS LAST LIMIT 1",
            (it["url"],)).fetchone()
        text, text_from = None, None
        if row and row[1]:
            got = reader.resolve(row[1])
            text, text_from = (got.text, "article") if got.text else (None, None)
        if not text:
            text, text_from = live_text(it)
        if not text and it["source"] == "arxiv" and it.get("summary"):
            by = ", ".join(it.get("authors") or []) or "not listed"
            text, text_from = f"{it['title']}\nAuthors: {by}\n\n{it['summary']}", "abstract"
        # A HUGGING FACE PAPER IS AN arXiv ABSTRACT (2026-10-18): same label,
        # and the post carries arXiv's acknowledgement for it too.
        if not text and it["source"] == "huggingface" and it.get("summary"):
            by = ", ".join(it.get("authors") or []) or "not listed"
            text, text_from = f"{it['title']}\nAuthors: {by}\n\n{it['summary']}", "abstract"
        if not text and it.get("summary"):
            text, text_from = f"{it['title']}\n\n{it['summary']}", "feed summary"
        if not text:
            skipped.append({"topic_item_id": it["id"], "outcome": "no article text and no feed summary"})
            continue
        # TOO THIN TO QUOTE (2026-10-18): a Hacker News story with no comments
        # yet, or a one-line blurb, gives a writer nothing to quote. Skipped and
        # named; the next source takes the slot.
        if len(text) < int(cfg["min_source_chars"]):
            skipped.append({"topic_item_id": it["id"],
                            "outcome": f"only {len(text)} characters of text ({text_from})"})
            continue
        source = (row[0] if row else None) or it["source"].split(":", 1)[0]
        docs.append({"topic_item_id": it["id"], "source": source, "url": it["url"], "title": it["title"],
                     "posted": it["published_at"], "text_from": text_from,
                     "chars": len(text), "truncated": len(text) > MAX_DOC_CHARS, "text": text[:MAX_DOC_CHARS],
                     "why": {"topic": key}})
    return docs + bridge, skipped


def used_topic_items(conn=None) -> set[str]:
    """Every topic item an existing post or writing pack was written from.

    THE SHARED STORE TOO (2026-10-30). This read this machine's packs only, so
    on a fresh worktree - or anyone else's machine - nothing was "used" and the
    fresh-first ordering in topic_docs did nothing: the deception debate and
    synthesis, and the image-generation guide and build-and-break, were each
    written from the same six sources (measured over the 283 stored posts not
    rejected, 2026-10-30)."""
    used, _by = used_sources(post_records(conn))
    return used


def _subject(plan_key: str | None) -> str | None:
    """The subject half of a plan key: `anthropic/claude-opus-5`,
    `a+b` for a pair, `concept/rag` for a topic."""
    return plan_key.split(":", 1)[1] if plan_key and ":" in plan_key else None


def faq_questions(body) -> list[str]:
    """The FAQ questions of an exported post body: the h3s under the
    `Questions people ask` h2 (export_post writes them there)."""
    out, inside = [], False
    for blk in body or []:
        if not isinstance(blk, list) or not blk:
            continue
        if blk[0] == "h2":
            inside = isinstance(blk[1], dict) and blk[1].get("id") == "faq"
        elif inside and blk[0] == "h3" and isinstance(blk[1], str):
            out.append(blk[1])
    return out


#: The shared table's posts, read once per connection (a run plans many posts on
#: one). Keyed by the connection object itself, so a freed connection's id can
#: never hand its records to the next one (#588 review).
_STORED_RECORDS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _stored_posts(c) -> tuple[list[dict], set[str]]:
    """(records of the table's posts NOT rejected, every plan key the table holds)."""
    if c not in _STORED_RECORDS:
        stored: list[dict] = []
        keys: set[str] = set()
        try:
            # THE HEADINGS ONLY, not the bodies: every stored body is ~7.8 MB
            # (2026-10-30) and took 12.5 s to read from a developer machine.
            # The title, format name and date are what a new pack's brief
            # lists for the posts already on its subject (posts_on_subject).
            with c.transaction(), c.cursor(row_factory=tuple_row) as cur:
                # The date is read from the doc's provenance in Python: the
                # table's own date column holds the same value and is declared
                # unread (contract/column_states.yaml), which a query naming it
                # would change.
                cur.execute("SELECT plan_key, state, doc->'provenance', "
                            "jsonb_path_query_array(doc->'body', '$[*] ? (@[0] == \"h2\" || @[0] == \"h3\")'), "
                            "slug, doc->>'title', doc->>'kicker' "
                            "FROM blog_post")
                for plan_key, state, prov, heads, slug_, title, kicker in cur.fetchall():
                    if plan_key:
                        keys.add(plan_key)
                    if state != "rejected":
                        prov = prov if isinstance(prov, dict) else {}
                        made = prov.get("generated_at")
                        stored.append({"plan_key": plan_key, "subject": _subject(plan_key),
                                       "documents": _source_keys(prov.get("documents")),
                                       "faq": faq_questions(heads),
                                       "slug": slug_, "title": title, "kicker": kicker,
                                       "date": made[:10] if isinstance(made, str) and made[:10] else None})
        except psycopg.errors.UndefinedTable:
            pass  # a database without the table has no stored posts (stored_plan_keys' rule)
        _STORED_RECORDS[c] = (stored, keys)
    return _STORED_RECORDS[c]


def post_records(conn=None) -> list[dict]:
    """Every post that already exists, as {plan_key, subject, documents, faq}.

    THE SHARED TABLE DECIDES FOR ANY POST IT HOLDS (#588 review). Its posts not
    rejected are read from it; a rejected post's sources and questions are free
    again. This machine's exported posts and writing packs add only the posts
    the table does not hold yet - so a local export of a post the table rejected
    no longer holds its sources on the machine that wrote it.

    A PACK THE TABLE HAS NEVER SEEN is a post being written, and counts, the same
    rule existing_plan_keys() applies to its plan key. An abandoned one holds its
    subject on this machine until its folder is deleted."""
    recs: list[dict] = []
    table_keys: set[str] = set()
    if conn is not None:
        stored, table_keys = _stored_posts(getattr(conn, "connection", conn))
        recs += stored

    def local(plan_key: str | None) -> bool:
        return not (plan_key and plan_key in table_keys)

    for f in POSTS_OUT.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        prov = d.get("provenance") or {}
        if local(prov.get("plan_key")):
            recs.append({"plan_key": prov.get("plan_key"), "subject": _subject(prov.get("plan_key")),
                         "documents": _source_keys(prov.get("documents")),
                         "faq": faq_questions(d.get("body")),
                         "slug": d.get("slug"), "title": d.get("title"), "kicker": d.get("kicker"), "date": None})
    for f in PACKS.glob("*/pack.json"):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        key = ((p.get("post") or {}).get("plan") or {}).get("plan_key")
        if not local(key):
            continue
        ids = _source_keys(x.get("topic_item_id") or x.get("thread_context_id") or x.get("official_id")
                           for x in p.get("docs") or [])
        faq: list[str] = []
        title = None
        essay = f.parent / "essay.json"
        if essay.exists():
            try:
                e = json.loads(essay.read_text(encoding="utf-8"))
                faq = [qa.get("question", "") for qa in e.get("faq") or []]
                title = e.get("title") if isinstance(e.get("title"), str) else None
            except (OSError, json.JSONDecodeError, AttributeError):
                faq = []
        post = p.get("post") or {}
        recs.append({"plan_key": key, "subject": _subject(key), "documents": ids, "faq": faq,
                     "slug": str(post.get("file") or "").removesuffix(".html") or None, "title": title,
                     "kicker": post.get("kicker"), "date": str(p.get("created") or "")[:10] or None})
    return recs


def source_key(i: str | None) -> str | None:
    """A source id as it is compared, never as it is stored: the one spelling
    difference between the tables a post's sources come from is folded (rule 10).
    The coding lane names a blog article `feeds:blog:<host>|<url>` and topic_item
    names the same article `blog:<host>|<url>`; measured 2026-12-21 on the
    shared store, all 35 coding_item `feeds:` rows were topic_item rows under
    the `blog:` id, and dev.to, arXiv and Hacker News rows used one string in
    both (55). Unfolded, a post written from the lane and a topic pack holding
    the same article read as sharing nothing (#803 review)."""
    return i[len("feeds:"):] if isinstance(i, str) and i.startswith("feeds:") else i


def _source_keys(ids) -> set[str]:
    """The set of compared ids; a missing id (None, '') is no source."""
    return {source_key(i) for i in ids or [] if i}


def used_sources(records: list[dict]) -> tuple[set[str], dict[str, set[str]]]:
    """(every source id any post used, subject -> the source ids its posts used)."""
    used: set[str] = set()
    by_subject: dict[str, set[str]] = {}
    for r in records:
        used |= r["documents"]
        if r["subject"]:
            by_subject.setdefault(r["subject"], set()).update(r["documents"])
    return used, by_subject


def _models_of(subject: str) -> set[str]:
    """The models a board subject names (one, or two for a pair); a capability,
    job or topic subject names none and is related only to itself."""
    if not subject or subject.startswith(("capability/", "best_for/", "concept/")):
        return set()
    return set(subject.split("+"))


def taken_faq(records: list[dict], subject: str, own_key: str | None = None) -> set[str]:
    """FAQ questions already answered by a post on this subject, or - for a
    model or a pair - on any subject naming one of the same models. Measured
    2026-10-30: 81 questions were answered in 2 to 5 posts each, across 157 of
    the 283 posts not rejected; nearly all of them on one topic or model.

    `own_key` is the post being written: a rewrite (--format/--subject) replaces
    it, so its own questions are not taken - the rule titles already follow
    (#588 review)."""
    mine = _models_of(subject)
    out: set[str] = set()
    for r in records:
        s = r["subject"]
        if own_key and r.get("plan_key") == own_key:
            continue
        if s and (s == subject or (mine and mine & _models_of(s))):
            out |= {norm_heading(q) for q in r["faq"] if q}
    return out


def repeat_share(ids: list[str], same_subject: set[str]) -> float:
    """The share of a new post's sources already in a post on its subject."""
    return sum(source_key(i) in same_subject for i in ids) / len(ids) if ids else 0.0


def max_repeat_share(cfg: dict) -> float:
    """blog_formats.yaml `planner.max_repeat_share`. Required (rule 12)."""
    v = (cfg.get("planner") or {}).get("max_repeat_share")
    if not isinstance(v, (int, float)) or not 0 < v <= 1:
        raise BuildError("blog_formats.yaml: planner.max_repeat_share must be a number in (0, 1]")
    return float(v)


#: A `New here:` line in a pack's brief.md (the writer skill's section 0), with
#: something after it. Markdown list or bold markers around the label allowed.
_NEW_HERE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**New here:\**[ \t]*\S", re.M | re.I)


def new_here_state(pack_dir: Path) -> str:
    """'present', 'absent' or 'no brief.md' for one pack (#803 review, rule 9).
    RECORDED, NOT CHECKED: the line is a request to the writer, and this is how
    the next audit tells whether writers make it. Read by ingest(), which writes
    it to checks.txt and prints it with new_here_tally()."""
    brief = pack_dir / "brief.md"
    if not brief.exists():
        return "no brief.md"
    try:
        return "present" if _NEW_HERE.search(brief.read_text(encoding="utf-8")) else "absent"
    except OSError:
        return "no brief.md"


def new_here_tally() -> str:
    """How many of this machine's packs with a brief.md carry the line."""
    states = [new_here_state(p) for p in PACKS.glob("*") if p.is_dir()]
    briefs = [s for s in states if s != "no brief.md"]
    return f"{sum(s == 'present' for s in briefs)} of {len(briefs)} packs with a brief.md on this machine carry one"


def max_auto_posts(cfg: dict) -> int:
    """blog_formats.yaml `planner.max_auto_posts_per_subject`. Required (rule 12)."""
    v = (cfg.get("planner") or {}).get("max_auto_posts_per_subject")
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise BuildError("blog_formats.yaml: planner.max_auto_posts_per_subject must be a whole number >= 1")
    return v


def posts_on_subject(records: list[dict], subject: str, own_key: str | None = None) -> list[dict]:
    """The posts already on exactly this subject, oldest first (undated last).
    `own_key` is the post being written, which a rewrite replaces."""
    on = [r for r in records if r.get("subject") == subject and not (own_key and r.get("plan_key") == own_key)]
    return sorted(on, key=lambda r: (r.get("date") is None, r.get("date") or "", r.get("title") or ""))


def saturated(records: list[dict], subject: str, cap: int) -> int | None:
    """How many posts the subject holds when automatic planning should pass it
    over (`cap` or more), else None. A count, read from the store and this
    machine's packs; rejected posts do not count."""
    n = len(posts_on_subject(records, subject))
    return n if n >= cap else None


def on_subject_brief(on: list[dict], ids: list[str]) -> str:
    """The brief's list of posts already on this subject (2026-12-21, anooj: "we
    need a clean up and build strong rules to avoid repetition"). Measured that
    day over the 475 stored posts not rejected: 288 sat in one of 49 subjects
    holding 3 or more posts, and concept/code-generation alone held 15 - each
    pack written with no view of the others. A list for the writer, not a check:
    nothing here refuses a post (rule 8)."""
    if not on:
        return ""
    mine = _source_keys(ids)
    lines = []
    for r in on:
        # NOT KNOWN, NEVER 0, where either side has no source ids (rule 4, #803
        # review): a post stored without its documents would otherwise read as
        # "shares 0", which a writer takes for "no overlap".
        theirs = r.get("documents") or set()
        shared = (f"shares {len(mine & theirs)} of this pack's {len(mine)} sources" if mine and theirs
                  else "sources shared: not known (no source ids recorded)")
        where = ", ".join(x for x in (r.get("kicker"), r.get("date")) if x)
        lines.append(f"- {r.get('title') or '(a pack not yet written)'!s}"
                     + (f" ({where})" if where else "")
                     + (f" [{r['slug']}]" if r.get("slug") else "")
                     + f"; {shared}")
    return ("\nPOSTS ALREADY ON THIS SUBJECT (" + str(len(on)) + "; do not retell them):\n" + "\n".join(lines)
            + "\nBEFORE DRAFTING, write one line in brief.md headed `New here:` naming what this post tells a "
              "reader that none of the posts above does: a board count they did not have, a source none of "
              "them used, or a finding they did not reach. If there is none, do not write the post; say so.")


def faq_violations(faq: list, taken: set[str]) -> list[str]:
    """A question another post on this subject already answers is refused: two
    of our pages answering one search question compete with each other."""
    return [f"faq[{i}].question: a post on this subject already answers {(qa or {}).get('question')!r}; "
            "ask a different question" for i, qa in enumerate(faq or [])
            if norm_heading((qa or {}).get("question", "")) in taken]


def planned_topic_post(fmt: dict, t: dict) -> dict:
    """A planned post for topic `t` (a blog_topics.yaml entry) in format `fmt`,
    in the shape planned_post() gives a board post."""
    plan_key = f"{fmt['key']}:concept/{t['key']}"
    slug = re.sub(r"[^a-z0-9]+", "-", plan_key.lower()).strip("-")[:90]
    # THE TITLE NEED NOT NAME THE TOPIC (2026-12-21). Requiring the short name
    # in every title gave one topic's posts one opening: 15 stored posts on
    # concept/code-generation that day, their titles led by the same two words.
    # The name is still required in the description, the opening, the keywords
    # and an FAQ question (seo_violations), where a searcher's query is matched;
    # `title_names` empty is what lifts it from the title alone.
    seo = {"primary": t["search"], "secondary": [t["name"]], "subject": [t["short"]], "title_names": []}
    brief = brief_for(fmt, t["name"], t["short"], "") + (
        f"\nPRIMARY KEYWORD: {seo['primary']}\nSECONDARY KEYWORDS: {'; '.join(seo['secondary'])}"
        f"\nTHE TOPIC'S SHORT NAME: {t['short']}. The title may name it, but need not, and should not "
        "open with it: other posts on this topic already do. Name the thing this post found.")
    return {"key": slug, "file": f"{slug}.html", "kicker": fmt["name"], "where": None,
            "tags": [t["short"], fmt["name"]], "brief": brief, "system": system_for(fmt),
            "tool": tool_for(fmt), "rules": rules_for(fmt, t["short"], ""),
            "prices": False, "format_cfg": fmt, "byline": TOPIC_BYLINE, "seo": seo, "topic": t["key"],
            "plan": {"plan_key": plan_key, "format": fmt["key"], "subject": t["name"]},
            "names": {"kind": "concept", "a": t["short"], "b": "", "label": t["name"]},
            "embed_only": derived_posts_embed_only(), "subject": None, "params": {}, "facts": []}


def topic_user_message(post, docs) -> str:
    parts = [post["brief"], "", "SOURCES:"]
    for i, d in enumerate(docs, 1):
        when = d["posted"].date().isoformat() if hasattr(d.get("posted"), "date") else (d.get("posted") or "undated")
        site = credit_of(d["source"], d["url"])["who"] or platform_name(d["source"])
        how = {"article": "the full post", "abstract": "the paper's arXiv abstract (the paper itself was not read)",
               "discussion": "the Hacker News story and its full comment thread",
               }.get(d["text_from"], "the feed's summary only - the full post was not fetched")
        bridge = (d.get("why") or {}).get("bridge")
        if bridge:
            # The reader of `why.bridge` (rule 9): the writer is told what the
            # link is, so the post can say which models the discussion is about.
            how = ("an engineer discussion from the model board, about "
                   + ", ".join(bridge["models"]) + f"; {bridge['matching_quotes']} of its verified "
                   "quotes are on this topic - use it to show how the topic plays out with real models")
        credit = (REPORTED_HOW if newsroom_style() == "reported"
                  else "quote exactly in «», the page credits it")
        parts += [f"\n<<<SOURCE {i} - \"{d['title']}\" - {site}, {when} - {how}; {credit}>>>",
                  d["text"], f"<<<END SOURCE {i}>>>"]
    parts.append("\nWrite the essay now by calling publish_essay.")
    return "\n".join(parts)


def run_topic_pack(args, dsn, reader) -> None:
    """Write packs for topic posts. Calls no model."""
    from judge import topics

    cfg = load_formats()
    fmts = {f["key"]: f for f in cfg["formats"]}
    want, n = args.topic_pack[0], int(args.topic_pack[1]) if len(args.topic_pack) > 1 else 1
    forced = args.topic_format
    if forced and (forced not in fmts or fmts[forced]["subject"] != "concept"):
        raise BuildError(f"--topic-format {forced!r} is not a topic format in blog_formats.yaml")
    with psycopg.connect(dsn, connect_timeout=20) as conn:
        conn.read_only = True
        if want == "auto":
            # A TOPIC WITH ENOUGH POSTS IS NOT PICKED AUTOMATICALLY (2026-12-21),
            # as plan_posts does for board subjects; naming it writes it.
            recs, cap_posts, keys = post_records(conn), max_auto_posts(cfg), []
            at_cap: dict[str, int] = {}
            for x in topics.plan(conn):
                if len(keys) == n:
                    break
                if not x["shape"]:
                    continue
                if have := saturated(recs, f"concept/{x['key']}", cap_posts):
                    at_cap[f"concept/{x['key']}"] = have
                    continue
                keys.append(x["key"])
            print_at_cap(at_cap, cap_posts, len(keys), n, "--topic-pack TOPIC")
            if not keys:
                raise BuildError("no topic left for automatic planning: every topic with a usable source "
                                 f"already holds {cap_posts} or more posts (see the line above); name one")
        else:
            topics.topic(want)  # an unknown key raises here, before anything is written
            keys = [want]
        picked = []
        for key in keys:
            if forced:
                # A CHOSEN FORMAT takes its own number of sources, and refuses
                # a topic that has fewer than it needs rather than writing thin.
                lo, hi = fmts[forced]["sources"]
                docs, skipped = topic_docs(conn, reader, key, cap=hi)
                if len(docs) < lo:
                    print(f"  {key}: {len(docs)} usable source(s); {forced} needs {lo}; nothing written",
                          flush=True)
                    continue
                fmt = fmts[forced]
            else:
                docs, skipped = topic_docs(conn, reader, key)
                shape = topics.shape_for(len(docs))
                if not shape:
                    print(f"  {key}: no source a post may use ({len(skipped)} without text); nothing written",
                          flush=True)
                    continue
                fmt = fmts[TOPIC_FORMAT[shape]]
                docs = docs[: fmt["sources"][1]]
            post = planned_topic_post(fmt, topics.topic(key))
            # MOSTLY RETOLD? (2026-10-30) The fresh-first ordering in topic_docs
            # puts used sources last; a topic with too few fresh ones would
            # still be written from the same sources as its earlier post.
            records = post_records(conn)
            subj = f"concept/{key}"
            share = repeat_share([x.get("topic_item_id") or x.get("thread_context_id") for x in docs],
                                 used_sources(records)[1].get(subj, set()))
            if share > max_repeat_share(cfg):
                print(f"  {key}: {share:.0%} of its sources are already in a post on this topic (max "
                      f"{max_repeat_share(cfg):.0%}); nothing written", flush=True)
                continue
            post["rules"]["taken_faq"] = taken_faq(records, subj, post["plan"]["plan_key"])
            post["_on_subject"] = posts_on_subject(records, subj, post["plan"]["plan_key"])
            post["rules"]["n_sources"] = len(docs)
            if any(d["source"] in ("arxiv", "huggingface") for d in docs):
                post["arxiv_acknowledgement"] = topics.config()["posts"]["arxiv_acknowledgement"]
            picked.append((post, docs, skipped))
    if not picked:
        raise BuildError("no topic has a source a post may use; see Admin -> Blogs -> Topics")
    existing = []
    for f in sorted(POSTS_OUT.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            existing.append((d["slug"], d["title"]))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    taken = existing_headings()
    for post, docs, skipped in picked:
        # THE SAME BRIEF FINISHING run_pack gives a board post.
        post["rules"]["taken_headings"] = set(taken)
        add_search_and_experience(post)
        on = post.get("_on_subject") or []
        others = [t for k, t in existing if k != post["key"]]
        others += [r["title"] for r in on if r.get("title") and r["title"] not in others]
        post["rules"]["taken_titles"] = others
        post["rules"]["title_names"] = post["seo"]["subject"]
        if others:
            post["brief"] += "\nTITLES ALREADY USED (yours must not echo their wording or shape): " + "; ".join(others)
        if taken:
            post["brief"] += "\nHEADINGS ALREADY USED (do not reuse any): " + "; ".join(sorted(taken))
        if post["rules"].get("taken_faq"):
            post["brief"] += ("\nFAQ QUESTIONS ALREADY ANSWERED ON THIS SUBJECT (ask different ones): "
                              + "; ".join(sorted(post["rules"]["taken_faq"])))
        post["brief"] += on_subject_brief(on, [x.get("topic_item_id") or x.get("thread_context_id") for x in docs])
        d = write_pack(post, docs, [])
        print(f"  pack {d.relative_to(ROOT)}  ({post['kicker']}; {len(docs)} source(s), "
              f"{sum(x['text_from'] == 'article' for x in docs)} full post(s); skipped {len(skipped)})", flush=True)


# ── guides: developer guides, tutorials, error fixes (2026-10-30, phase B) ───
#
# A GUIDE IS INSTRUCTIONS, SO IT RESTS ON THE PROVIDER'S OWN MATERIAL. Phase A
# (collect/official/) harvested the providers' cookbooks, SDK release notes and
# PyVideo's talk index into official_doc / official_release / video_ref. A
# guide pack gathers, for one subject:
#
#   official sources  the provider's cookbook files that mention the subject's
#                     terms, best first, and its SDK release notes that do
#   the fact sheet    the provider's tracked models, as the registry has them
#   engineer reports  board threads about the provider's models whose text
#                     mentions the terms, through the board's selection rules
#   video references  PyVideo talks matched on title / description / LLM tags,
#                     metadata only
#
# EVERY RANKING HERE IS A WEIGHT (rule 8): plain term matching, scores recorded
# in the pack, caps counted. The one thing that stops a subject is having no
# official source that mentions it at all - an official source is the point of
# these formats - and the run prints that, by subject.
#
#   --guide-pack FORMAT auto N   the next N subjects of that format not yet written
#   --guide-pack FORMAT SUBJECT  one subject: provider/task-slug, provider/error-slug,
#                                or an official_doc id for a tutorial
#
# The writer is Claude Code, from the pack, as for every other post; --ingest
# runs check() - which for these formats includes guide_violations: the code
# is copied, never written. No model is called here.

KEYWORD_PLAN_FILE = ROOT / "seo" / "keyword_plan.yaml"
OFFICIAL_SOURCES_FILE = ROOT / "contract" / "official_sources.yaml"
GUIDE_BYLINE = ("Draft for team review · written by Claude Code from the providers' official sources and "
                "engineers' public reports · code copied from the official sources and checked in code")
#: Every key blog_formats.yaml `guides:` must carry (rule 12: none defaulted).
GUIDE_KEYS = ("vendors", "keywords", "match_weights", "text_hits_cap", "max_official_docs",
              "max_official_doc_chars", "max_release_notes", "max_release_note_chars", "max_board_threads",
              "board_candidates", "max_videos", "llm_talk_weight", "scores_recorded", "max_source_code_share",
              "devtask_terms", "error_terms")
#: The guide formats, by what a subject of each is.
GUIDE_FORMAT_OF = {"provider-task": "developer-guide", "notebook": "tutorial", "provider-error": "error-fix"}
_CODE_LANG = re.compile(r"^[a-z0-9+#.-]{1,20}$")
_FENCE = re.compile(r"^(```|~~~)[^\n]*\n(.*?)^\1[ \t]*$", re.M | re.S)
_TICKS = re.compile(r"`([^`\n]+)`")


def guides_cfg() -> dict:
    """blog_formats.yaml `guides:`, checked. A missing key raises."""
    raw = yaml.safe_load(FORMATS_FILE.read_text(encoding="utf-8")) or {}
    cfg = raw.get("guides")
    if not isinstance(cfg, dict):
        raise BuildError("blog_formats.yaml: `guides:` is missing")
    lacking = [k for k in GUIDE_KEYS if k not in cfg]
    if lacking:
        raise BuildError(f"blog_formats.yaml: guides is missing {lacking}")
    for fmt in GUIDE_FORMAT_OF.values():
        kw = (cfg["keywords"] or {}).get(fmt) or {}
        if not kw.get("primary") or not isinstance(kw.get("secondary"), list):
            raise BuildError(f"blog_formats.yaml: guides.keywords.{fmt} needs a primary and a secondary list")
    for k in ("title", "path", "text"):
        if not isinstance((cfg["match_weights"] or {}).get(k), (int, float)):
            raise BuildError(f"blog_formats.yaml: guides.match_weights.{k} must be a number")
    share = cfg["max_source_code_share"]
    if not isinstance(share, (int, float)) or not 0 < share <= 1:
        raise BuildError("blog_formats.yaml: guides.max_source_code_share must be a number in (0, 1]")
    for name, v in cfg["vendors"].items():
        if not all(isinstance((v or {}).get(k), str) and v[k] for k in ("name", "api", "registry")):
            raise BuildError(f"blog_formats.yaml: guides.vendors.{name} needs name, api and registry")
    return cfg


def planner_lists() -> dict[str, list[str]]:
    """The keyword planner's entity lists a guide's subjects come from
    (seo/keyword_plan.yaml): devtask, error, vendor, and the task and job
    phrases a tutorial notebook's title is matched against."""
    raw = yaml.safe_load(KEYWORD_PLAN_FILE.read_text(encoding="utf-8")) or {}
    ent = raw.get("entities") or {}
    out = {}
    for k in ("devtask", "error", "vendor", "task", "job"):
        vals = ent.get(k)
        if not isinstance(vals, list) or not vals:
            raise BuildError(f"seo/keyword_plan.yaml: entities.{k} is missing or empty")
        out[k] = [str(x["name"] if isinstance(x, dict) else x) for x in vals]
    return out


def official_repos() -> dict[str, dict]:
    """repo key -> {repo, provider, kind, licence} from contract/official_sources.yaml:
    official_doc carries the key, and a guide credits owner/name under the
    licence the harvest checks against GitHub on every run."""
    raw = yaml.safe_load(OFFICIAL_SOURCES_FILE.read_text(encoding="utf-8")) or {}
    out = {}
    for r in raw.get("repos") or []:
        if not (r.get("key") and r.get("repo") and r.get("provider") and r.get("licence")):
            raise BuildError("contract/official_sources.yaml: a repository entry lacks key, repo, provider "
                             f"or licence: {r!r}")
        out[r["key"]] = {"repo": r["repo"], "provider": r["provider"], "kind": r.get("kind"),
                         "licence": r["licence"]}
    if not out:
        raise BuildError("contract/official_sources.yaml lists no repositories")
    return out


def guide_providers(cfg: dict, lists: dict) -> list[str]:
    """Providers a guide can be about: those the official sources cover AND the
    planner's `vendor` list names, in the planner's order. A covered provider
    with no `guides.vendors` entry raises rather than being skipped (rule 12)."""
    covered = {r["provider"] for r in official_repos().values()}
    out = [p for p in lists["vendor"] if p in covered]
    missing = [p for p in out if p not in cfg["vendors"]]
    if missing:
        raise BuildError(f"blog_formats.yaml: guides.vendors has no entry for {missing}")
    return out


def guide_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def terms_pattern(terms: list[str]) -> re.Pattern:
    """Whole terms, any case, longest first. `(?<![\\w])` rather than `\\b`, so a
    term that starts or ends with punctuation (`stream=True`) still matches."""
    words = sorted({str(t) for t in terms if str(t).strip()}, key=len, reverse=True)
    if not words:
        raise BuildError("a guide subject has no terms to match")
    return re.compile(r"(?<![\w])(" + "|".join(re.escape(w) for w in words) + r")(?![\w])", re.I)


def term_score(terms: list[str], *, title: str = "", path: str = "", text: str = "",
               weights: dict, cap: int) -> tuple[float, dict]:
    """(score, hits). Per term: `title` weight if it is in the title, `path` if
    in the path, `text` per occurrence in the text up to `cap`. The hits say
    which term scored where, so a reader of the pack can check the order."""
    score, hits = 0.0, {}
    path_words = re.sub(r"[_/.-]+", " ", path or "")
    for t in terms:
        rx = terms_pattern([t])
        h = {"title": bool(rx.search(title or "")), "path": bool(rx.search(path_words) or rx.search(path or "")),
             "text": min(len(rx.findall(text or "")), cap)}
        s = weights["title"] * h["title"] + weights["path"] * h["path"] + weights["text"] * h["text"]
        if s:
            hits[t] = h
            score += s
    return score, hits


def subject_terms(kind: str, phrase: str, cfg: dict) -> list[str]:
    table = cfg["devtask_terms"] if kind == "devtask" else cfg["error_terms"]
    terms = table.get(phrase)
    if not isinstance(terms, list) or not terms:
        raise BuildError(f"blog_formats.yaml: guides.{kind}_terms has no terms for {phrase!r} "
                         "(seo/keyword_plan.yaml lists it); add them rather than matching on nothing")
    return [str(t) for t in terms]


def guide_subjects(fmt_key: str, cfg: dict, lists: dict) -> list[dict]:
    """Every provider x task (developer-guide) or provider x error (error-fix)
    subject, in DIAGONAL order: provider p takes phrase (round + p) on each
    round, so the first N subjects differ in both provider and phrase."""
    kind = {"developer-guide": "devtask", "error-fix": "error"}.get(fmt_key)
    if kind is None:
        raise BuildError(f"{fmt_key!r} is not a provider subject format")
    providers, phrases = guide_providers(cfg, lists), lists[kind]
    out = []
    for r in range(len(phrases)):
        for i, p in enumerate(providers):
            phrase = phrases[(r + i) % len(phrases)]
            v = cfg["vendors"][p]
            out.append({"kind": kind, "provider": p, "phrase": phrase, "key": f"{p}/{guide_slug(phrase)}",
                        "terms": subject_terms(kind, phrase, cfg), "vendor": v["name"], "api": v["api"],
                        "registry": v["registry"],
                        "label": (f"{phrase[:1].upper()}{phrase[1:]} with the {v['api']}" if kind == "devtask"
                                  else f"{v['api']}: {phrase}")})
    return out


def clean_title(t: str) -> str:
    """An official_doc title as a reader sees it: markdown marks dropped."""
    return re.sub(r"\s+", " ", re.sub(r"[*_`#]+", "", t or "")).strip()


def notebook_terms(title: str, cfg: dict, lists: dict) -> list[dict]:
    """The planner phrases a notebook's title names, with the terms that found
    each: devtask phrases by their configured terms, task and job phrases by
    the phrase itself. Empty when the title names none."""
    out = []
    for kind in ("devtask", "task", "job"):
        for phrase in lists[kind]:
            terms = subject_terms("devtask", phrase, cfg) if kind == "devtask" else [phrase]
            if terms_pattern(terms).search(title or ""):
                out.append({"kind": kind, "phrase": phrase, "terms": terms})
    return out


def fenced_code(text: str) -> list[str]:
    """The fenced code blocks of a markdown text or a flattened notebook."""
    return [m.group(2) for m in _FENCE.finditer(text or "")]


def code_norm(s: str) -> str:
    """Whitespace collapsed, nothing else: a code check that folded quotes or
    `**` (as `norm` does for prose) would pass `f(kwargs)` for `f(**kwargs)`."""
    return re.sub(r"\s+", " ", str(s or "")).strip()


def code_lines(s: str) -> list[str]:
    """A code text's non-empty lines, each whitespace-collapsed (code_norm)."""
    return [code_norm(ln) for ln in str(s or "").splitlines() if ln.strip()]


def lines_in(snippet: list[str], block: list[str]) -> bool:
    """`snippet` is a run of WHOLE LINES of `block`, in order (#595 review): a
    fragment starting mid-token, a lone `)` inside a line, or a run joining the
    end of one fenced block to the next is not a copy of anything."""
    m = len(snippet)
    return m > 0 and any(block[i:i + m] == snippet for i in range(len(block) - m + 1))


def changelog_sections(text: str) -> list[tuple[str, str]]:
    """(version heading, body) for each `## ` section of a CHANGELOG.md."""
    parts = re.split(r"(?m)^## ", text or "")
    out = []
    for p in parts[1:]:
        head, _, body = p.partition("\n")
        out.append((head.strip(), body.strip()))
    return out


def _version_of(heading: str) -> str | None:
    m = re.search(r"\[?v?(\d+\.\d+\.\d+(?:[-.\w]*)?)\]?", heading or "")
    return m.group(1) if m else None


def guide_violations(essay: dict, doc_texts: list[str], rules: dict) -> list[str]:
    """A GUIDE'S CODE IS COPIED, NEVER WRITTEN (2026-10-30, Guides phase B).

      - every snippet variant names an OFFICIAL source by its number, and its
        code appears in that source's fenced code, whitespace-normalised;
      - at most `max_source_code_share` of one source's code is copied (a
        guide quotes, it does not reprint);
      - every `backticked` name in the prose appears in an official source;
      - a talk is referenced only by an id from the pack;
      - the post rests on at least one official source (copied or cited).
    The proposer is the writer; this is code checking it (rule 1)."""
    g = rules["guide"]
    official = set(g.get("official") or [])
    n_docs = len(doc_texts)
    v: list[str] = []
    corpus: dict[int, str] = {}

    def code_of(n: int) -> str:
        if n not in corpus:
            corpus[n] = code_norm("\n".join(fenced_code(doc_texts[n - 1])))
        return corpus[n]

    blocks: dict[int, list[list[str]]] = {}

    def in_source(lines: list[str], n: int) -> bool:
        """Whole lines of ONE of source n's fenced blocks - never across two."""
        if n not in blocks:
            blocks[n] = [code_lines(f) for f in fenced_code(doc_texts[n - 1])]
        return any(lines_in(lines, b) for b in blocks[n])

    copied: dict[int, set[str]] = {}
    n_snippets = 0
    secs = essay.get("sections") or []
    for i, s in enumerate(secs):
        sn = (s or {}).get("snippets")
        if sn is None:
            continue
        if not isinstance(sn, list):
            v.append(f"sections[{i}].snippets: must be a list of snippets")
            continue
        for j, snip in enumerate(sn):
            path = f"sections[{i}].snippets[{j}]"
            if not isinstance(snip, dict):
                v.append(f"{path}: must be an object with `label` and `variants`")
                continue
            if not str(snip.get("label") or "").strip():
                v.append(f"{path}: needs a label saying what the step's code does")
            variants = snip.get("variants")
            if not isinstance(variants, list) or not variants:
                v.append(f"{path}: needs at least one variant (language, code, source)")
                continue
            n_snippets += 1
            langs = []
            for k, var in enumerate(variants):
                vp = f"{path}.variants[{k}]"
                var = var if isinstance(var, dict) else {}
                code, n, lang = var.get("code"), var.get("source"), var.get("language")
                langs.append(lang)
                if not (isinstance(lang, str) and _CODE_LANG.match(lang)):
                    v.append(f"{vp}.language: {lang!r} is not a short lower-case language name (python, bash ...)")
                if not (isinstance(code, str) and code.strip()):
                    v.append(f"{vp}.code: no code")
                    continue
                if not isinstance(n, int) or isinstance(n, bool):
                    v.append(f"{vp}.source: names no source - give the number of the OFFICIAL SOURCE this code is "
                             "copied from")
                    continue
                if not 1 <= n <= n_docs or n not in official:
                    v.append(f"{vp}.source: {n} is not an OFFICIAL SOURCE number "
                             f"({', '.join(map(str, sorted(official))) or 'none in this pack'}); code is copied "
                             "only from an official source")
                    continue
                c, cl = code_norm(code), code_lines(code)
                if not re.search(r"\w", c):
                    v.append(f"{vp}.code: no name or value in it - a snippet of only punctuation copies nothing")
                    continue
                if in_source(cl, n):
                    copied.setdefault(n, set()).add(c)
                    continue
                elsewhere = [m for m in sorted(official) if m != n and in_source(cl, m)]
                if elsewhere:
                    hint = f"it is in source {elsewhere[0]}'s code - name that source"
                else:
                    lines = [ln for ln in code.splitlines() if ln.strip()]
                    hint = "copy whole lines, character for character, from ONE code block, or drop it"
                    for m in range(len(cl) - 1, 0, -1):
                        if in_source(cl[:m], n):
                            hint = (f"the source's code diverges after line {m} ({lines[m - 1].strip()[:60]!r}); "
                                    "end the snippet there or copy what follows exactly")
                            break
                v.append(f"{vp}.code: not whole lines of one of source {n}'s code blocks, character for "
                         f"character - {hint}")
            if len([x for x in langs if x]) != len({x for x in langs if x}):
                v.append(f"{path}: gives one language twice - a second variant is another language")
    lo, hi = rules.get("snippets") or (0, 0)
    if not lo <= n_snippets <= hi:
        v.append(f"snippets: {n_snippets} copied code step(s); this format carries {lo} to {hi}")
    cap = float(g["max_source_code_share"])
    for n, cs in sorted(copied.items()):
        total = len(code_of(n))
        got = sum(len(c) for c in cs)
        if total and got / total > cap:
            v.append(f"snippets: {got:,} of source {n}'s {total:,} characters of code are copied ({got / total:.0%}); "
                     f"at most {cap:.0%} - a guide quotes its sources, it does not reprint them")
    whole = [code_norm(doc_texts[n - 1]) for n in sorted(official) if 1 <= n <= n_docs]
    for path, text in prose_fields(essay):
        for span in _TICKS.findall(text or ""):
            if not any(code_norm(span) in w for w in whole):
                v.append(f"{path}: `{span[:60]}` is in no official source - a name in backticks must be written "
                         "exactly as an official source writes it, or not in backticks")
    ids = list(g.get("videos") or [])
    seen = set()
    for k, ref in enumerate(essay.get("videos") or []):
        ref = ref if isinstance(ref, dict) else {}
        vid, sec = ref.get("video"), ref.get("section")
        if vid not in ids:
            v.append(f"videos[{k}].video: {vid!r} is not a VIDEO REFERENCES id from this pack "
                     f"({', '.join(ids) or 'this pack has none'})")
        elif vid in seen:
            v.append(f"videos[{k}].video: {vid} is listed twice")
        seen.add(vid)
        if not isinstance(sec, int) or isinstance(sec, bool) or not 0 <= sec < len(secs):
            v.append(f"videos[{k}].section: must be a section index from 0 to {len(secs) - 1}")
    cited = {int(x) for _p, t in prose_fields(essay) for m in REF.finditer(t or "") for x in m.group(1).split(",")}
    cited |= {int((h or {}).get("discussion")) for h in essay.get("highlights") or []
              if isinstance((h or {}).get("discussion"), int)}
    if official and not (official & (cited | set(copied))):
        v.append("guide: no official source is cited or copied - a guide's steps rest on the provider's own material")
    return v


# The SQL a guide pack reads. official_* and video_ref are phase A's tables;
# board_entry / thread_context go through the board's own joins and rules.
GUIDE_OFFICIAL_DOCS = """
SELECT id, repo_key, provider, doc_kind, path, format, blob_sha, licence, html_url, title, text_ref,
       changed_at
  FROM official_doc
 WHERE provider = %s AND doc_kind = 'cookbook' AND unlisted_at IS NULL AND text_ref IS NOT NULL
 ORDER BY id"""

GUIDE_NOTEBOOKS = """
SELECT id, repo_key, provider, doc_kind, path, format, blob_sha, licence, html_url, title, text_ref,
       changed_at
  FROM official_doc
 WHERE doc_kind = 'cookbook' AND format = 'ipynb' AND unlisted_at IS NULL AND text_ref IS NOT NULL
 ORDER BY changed_at DESC, id"""

GUIDE_CHANGELOGS = """
SELECT id, repo_key, path, blob_sha, licence, html_url, text_ref, changed_at
  FROM official_doc
 WHERE provider = %s AND doc_kind = 'changelog' AND unlisted_at IS NULL AND text_ref IS NOT NULL
 ORDER BY id"""

GUIDE_RELEASES = """
SELECT id, repo_key, tag, published_at, html_url, raw_ref, changed_at
  FROM official_release
 WHERE provider = %s
 ORDER BY published_at DESC NULLS LAST, id"""

#: When each repository was last read IN FULL (outcome ok): the date a file
#: still at its stored blob was last verified against GitHub.
GUIDE_LAST_READ = """
SELECT source_key, max(fetched_at) AS read_at
  FROM official_fetch
 WHERE outcome = 'ok'
 GROUP BY source_key"""

GUIDE_VIDEOS = """
SELECT id, title, description, event, recorded, speakers, video_urls, video_hosts, thumbnail_url,
       duration_seconds, llm_terms
  FROM video_ref
 WHERE unlisted_at IS NULL
 ORDER BY id"""

GUIDE_FACTS = """
SELECT canonical_id, display_name, price_in, price_out, price_cached_read, advertised_context,
       max_output_tokens, supports_tools, supports_structured_output, supports_vision,
       supports_caching, supports_batch, retirement_date
  FROM model_version WHERE canonical_id = ANY(%s)"""

GUIDE_THREADS = """
SELECT tc.id, tc.flattened_text_ref, max(d.source) AS source, max(d.created_at) AS newest,
       count(DISTINCT be.id) FILTER (WHERE be.quote ILIKE ANY(%(likes)s)) AS quote_hits,
       bool_or(d.has_error_strings) AS error_strings,
       count(DISTINCT be.id) AS entries
  FROM board_entry be""" + ENTRY_THREAD + """
  JOIN model_version mv ON mv.id = be.model_version_id
 WHERE """ + VERIFIED + """ AND mv.provider = %(provider)s AND {public}
 GROUP BY tc.id, tc.flattened_text_ref
 ORDER BY quote_hits DESC, error_strings DESC NULLS LAST, newest DESC NULLS LAST, tc.id
 LIMIT %(lim)s"""


def _like(term: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"


class GuideReader:
    """One guide run's reads, cached: a provider's official texts are scored
    for every subject of that provider, and read once."""

    def __init__(self, conn, reader, cfg: dict):
        self.conn, self.reader, self.cfg = conn, reader, cfg
        self.repos = official_repos()
        self._docs: dict[str, list[dict]] = {}
        self._notes: dict[str, list[dict]] = {}
        self._videos: list[dict] | None = None
        self._read_at: dict[str, str] | None = None
        self.unreadable: list[dict] = []

    def rows(self, sql, params=()):
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def read_at(self, repo_key: str, fallback) -> str:
        """The repository's last full read; else - never read in full - when
        this file's bytes were fetched, which is when they were last seen."""
        if self._read_at is None:
            self._read_at = {r["source_key"]: r["read_at"].date().isoformat() for r in self.rows(GUIDE_LAST_READ)}
        return self._read_at.get(repo_key) or fallback.date().isoformat()

    def text(self, ref: str, what: str) -> str | None:
        got = self.reader.resolve(ref)
        if not got.text:
            self.unreadable.append({"what": what, "outcome": str(got.outcome)})
            return None
        return got.text

    def _repo(self, key: str, row_id: str) -> dict:
        repo = self.repos.get(key)
        if repo is None:
            raise BuildError(f"{row_id}: repository key {key!r} is not in contract/official_sources.yaml")
        return repo

    def official(self, row: dict, kind: str) -> dict:
        repo = self._repo(row["repo_key"], row["id"])
        return {"repo": repo["repo"], "path": row["path"], "ref": row["blob_sha"][:7], "licence": row["licence"],
                "read_at": self.read_at(row["repo_key"], row["changed_at"]), "url": row["html_url"], "kind": kind}

    def docs(self, provider: str) -> list[dict]:
        if provider not in self._docs:
            out = []
            for r in self.rows(GUIDE_OFFICIAL_DOCS, (provider,)):
                t = self.text(r["text_ref"], r["id"])
                if t is not None:
                    out.append({**r, "text": t, "clean_title": clean_title(r["title"])})
            self._docs[provider] = out
        return self._docs[provider]

    def notes(self, provider: str) -> list[dict]:
        """The SDK's release notes, one per version: each GitHub release (its own
        link and date), plus each CHANGELOG.md section with no release of that
        version - the same text published twice is read once."""
        if provider not in self._notes:
            out, have = [], set()
            for r in self.rows(GUIDE_RELEASES, (provider,)):
                raw = self.text(r["raw_ref"], r["id"])
                try:
                    body = (json.loads(raw) or {}).get("body") if raw else None
                except json.JSONDecodeError:
                    body = None
                if not body:
                    continue
                repo = self._repo(r["repo_key"], r["id"])
                have.add((r["repo_key"], (r["tag"] or "").lstrip("v")))
                out.append({"id": r["id"], "repo_key": r["repo_key"], "title": f"{repo.get('repo', r['repo_key'])} "
                            f"{r['tag']} release notes", "text": body, "url": r["html_url"], "posted": r["published_at"],
                            "_seen": r["changed_at"],
                            "official": {"repo": repo.get("repo"), "path": f"releases/tag/{r['tag']}", "ref": r["tag"],
                                         "licence": repo["licence"], "url": r["html_url"], "kind": "release note",
                                         "read_at": None, "_repo_key": r["repo_key"]}})
            for c in self.rows(GUIDE_CHANGELOGS, (provider,)):
                t = self.text(c["text_ref"], c["id"])
                repo = self.repos.get(c["repo_key"]) or {}
                for head, body in changelog_sections(t or ""):
                    ver = _version_of(head)
                    if not ver or (c["repo_key"], ver) in have or not body:
                        continue
                    out.append({"id": f"{c['id']}#{ver}", "repo_key": c["repo_key"],
                                "title": f"{repo.get('repo', c['repo_key'])} {ver} changelog", "text": f"## {head}\n{body}",
                                "url": c["html_url"], "posted": c["changed_at"], "_seen": c["changed_at"],
                                "official": {"repo": repo.get("repo"), "path": c["path"], "ref": c["blob_sha"][:7],
                                             "licence": c["licence"], "url": c["html_url"], "kind": "changelog",
                                             "read_at": None, "_repo_key": c["repo_key"]}})
            # A RELEASE ROW CARRIES NO LICENCE OF ITS OWN (#595 review): it is the
            # repository's, as contract/official_sources.yaml names it - the value
            # the harvest checks against GitHub. Never looked up from the
            # changelog row, which may be unlisted or never stored.
            for n in out:
                o = n["official"]
                o["read_at"] = self.read_at(o.pop("_repo_key"), n.pop("_seen"))
            self._notes[provider] = out
        return self._notes[provider]

    def videos(self) -> list[dict]:
        if self._videos is None:
            self._videos = self.rows(GUIDE_VIDEOS)
        return self._videos


def _ranked(cands: list[dict], cap: int, recorded: int) -> tuple[list[dict], dict]:
    """Best first, the first `cap` kept; the rest COUNTED, with the scores of
    the first `recorded` of them. Nothing is dropped for scoring low."""
    cands = sorted(cands, key=lambda c: (-c["score"], c.get("_order", 0), c["id"]))
    kept, rest = cands[:cap], cands[cap:]
    return kept, {"matched": len(cands), "kept": len(kept), "capped": len(rest),
                  "capped_scores": [{"id": c["id"], "title": c.get("title"), "score": c["score"]}
                                    for c in rest[:recorded]]}


def guide_official(gr: GuideReader, provider: str, terms: list[str], *, only: dict | None = None) -> tuple[list, dict]:
    """The provider's cookbook files that mention the terms, best first, as
    pack documents - or, for a tutorial, `only` that notebook."""
    cfg = gr.cfg
    w, hcap = cfg["match_weights"], int(cfg["text_hits_cap"])
    pool = [only] if only else gr.docs(provider)
    cands, unmatched = [], 0
    for r in pool:
        score, hits = term_score(terms, title=r["clean_title"], path=r["path"], text=r["text"],
                                 weights=w, cap=hcap) if terms else (0.0, {})
        if score <= 0 and not only:
            unmatched += 1
            continue
        cands.append({"id": r["id"], "title": r["clean_title"], "score": score, "hits": hits, "row": r})
    kept, summary = _ranked(cands, 1 if only else int(cfg["max_official_docs"]), int(cfg["scores_recorded"]))
    summary["considered"], summary["no_term"] = len(pool), unmatched
    cap = int(cfg["max_official_doc_chars"])
    docs = []
    for c in kept:
        r = c["row"]
        kind = "official cookbook notebook" if r["format"] == "ipynb" else "official cookbook guide"
        docs.append({"official_id": r["id"], "source": "official", "url": r["html_url"], "title": c["title"],
                     "posted": r["changed_at"], "text_from": kind, "chars": len(r["text"]),
                     "truncated": len(r["text"]) > cap, "text": r["text"][:cap],
                     "why": {"score": c["score"], "hits": c["hits"]},
                     "official": gr.official(r, kind)})
    summary["kept_scores"] = [{"id": d["official_id"], "title": d["title"], "score": d["why"]["score"],
                               "truncated": d["truncated"]} for d in docs]
    return docs, summary


def guide_notes(gr: GuideReader, provider: str, terms: list[str]) -> tuple[list, dict]:
    cfg = gr.cfg
    w, hcap = cfg["match_weights"], int(cfg["text_hits_cap"])
    cands = []
    for k, n in enumerate(gr.notes(provider)):
        score, hits = term_score(terms, text=n["text"], weights=w, cap=hcap) if terms else (0.0, {})
        if score > 0:
            cands.append({"id": n["id"], "title": n["title"], "score": score, "hits": hits, "note": n,
                          "_order": k})  # newest first among equals
    kept, summary = _ranked(cands, int(cfg["max_release_notes"]), int(cfg["scores_recorded"]))
    cap = int(cfg["max_release_note_chars"])
    docs = []
    for c in kept:
        n = c["note"]
        docs.append({"official_id": n["id"], "source": "official", "url": n["url"], "title": n["title"],
                     "posted": n["posted"], "text_from": f"official SDK {n['official']['kind']}",
                     "chars": len(n["text"]), "truncated": len(n["text"]) > cap, "text": n["text"][:cap],
                     "why": {"score": c["score"], "hits": c["hits"]}, "official": n["official"]})
    summary["kept_scores"] = [{"id": d["official_id"], "title": d["title"], "score": d["why"]["score"]} for d in docs]
    return docs, summary


def guide_threads(gr: GuideReader, post: dict, registry: str, terms: list[str], *, error_mode: bool,
                  used_any: set[str]) -> tuple[list, dict]:
    """Engineers' discussions of this provider's models that mention the
    terms, through the board's rules: verified, non-declined entries; the
    public-thread rule (`_public_thread_sql`); an embed-only source only with
    an embed; at most `max_per_source` from one platform; threads another post
    already used go to the back (a weight, #588). A matching quote counts like
    one text hit; for an error fix, a document carrying error strings
    (`document.has_error_strings`) adds the title weight - a weight, unmeasured."""
    cfg = gr.cfg
    if not terms:
        return [], {"matched": 0, "kept": 0, "note": "no terms: this subject names no task to look for"}
    w, hcap = cfg["match_weights"], int(cfg["text_hits_cap"])
    lim = int(cfg["board_candidates"])
    rows = gr.rows(GUIDE_THREADS.format(public=_public_thread_sql("tc.id")),
                   {"likes": [_like(t) for t in terms], "provider": registry, "lim": lim})
    embed_only = set(post.get("embed_only") or ())
    cands, held = [], []
    for k, r in enumerate(rows):
        if r["source"] in embed_only and r["source"] not in EMBEDDABLE:
            held.append(r["id"])
            continue
        text = gr.text(r["flattened_text_ref"], r["id"]) if r["flattened_text_ref"] else None
        if not text:
            continue
        s, hits = term_score(terms, text=text, weights=w, cap=hcap)
        if s <= 0 and not r["quote_hits"]:
            continue
        s += w["text"] * r["quote_hits"]
        if error_mode and r["error_strings"]:
            s += w["title"]
        cands.append({"id": r["id"], "score": s, "hits": hits, "row": r, "text": text, "_order": k,
                      "has_error_strings": r["error_strings"], "quote_hits": r["quote_hits"]})
    cands.sort(key=lambda c: (-c["score"], c["_order"]))
    cands.sort(key=lambda c: c["id"] in used_any)  # stable: fresh first, score order kept within
    sel = _selection_cfg()
    cap_src, n_max = int(sel["max_per_source"]), int(cfg["max_board_threads"])
    chosen, over = [], 0
    for c in cands:
        if len(chosen) == n_max:
            break
        if sum(x["row"]["source"] == c["row"]["source"] for x in chosen) >= cap_src:
            over += 1
            continue
        chosen.append(c)
    with gr.conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT tc.id, d.source, d.url, d.created_at, d.text_ref FROM thread_context tc
                         JOIN document d ON d.id = tc.thread_root_id WHERE tc.id = ANY(%s)""",
                    ([c["id"] for c in chosen],))
        roots = {r["id"]: r for r in cur.fetchall()}
    docs, skipped = [], []
    for c in chosen:
        root = roots.get(c["id"]) or {}
        source = root.get("source") or c["row"]["source"]
        url = root.get("url")
        if source in embed_only:
            url = embed_url(source, url, root.get("text_ref"), gr.reader)
            if not url:
                skipped.append({"thread_context_id": c["id"], "outcome": "no post address to embed"})
                continue
        if not url:
            skipped.append({"thread_context_id": c["id"], "outcome": "no URL to credit"})
            continue
        docs.append({"thread_context_id": c["id"], "source": source, "url": url, "posted": root.get("created_at"),
                     "text_from": "engineer report", "chars": len(c["text"]),
                     "truncated": len(c["text"]) > MAX_DOC_CHARS, "text": c["text"][:MAX_DOC_CHARS],
                     "why": {"score": c["score"], "hits": c["hits"], "quote_hits": c["quote_hits"],
                             "has_error_strings": c["has_error_strings"]}})
    rest = [c for c in cands if c not in chosen]
    return docs, {"candidates_read": len(rows), "candidate_limit_reached": len(rows) == lim,
                  "matched": len(cands), "kept": len(docs), "over_platform_cap": over,
                  "held_embed_only": len(held), "skipped": skipped,
                  "kept_scores": [{"id": d["thread_context_id"], "score": d["why"]["score"],
                                   "fresh": d["thread_context_id"] not in used_any} for d in docs],
                  "capped_scores": [{"id": c["id"], "score": c["score"]} for c in rest[:int(cfg["scores_recorded"])]]}


def guide_videos(gr: GuideReader, terms: list[str]) -> tuple[list, dict]:
    """PyVideo talks matched on title and description; a talk the index tagged
    with LLM words ranks `llm_talk_weight` higher. REFERENCES ONLY: the pack
    carries the talk's own title and description, and nothing else about it."""
    cfg = gr.cfg
    if not terms:
        return [], {"matched": 0, "kept": 0, "note": "no terms: this subject names no task to look for"}
    w, hcap = cfg["match_weights"], int(cfg["text_hits_cap"])
    cands = []
    for r in gr.videos():
        s, hits = term_score(terms, title=r["title"], text=r["description"] or "", weights=w, cap=hcap)
        if s <= 0:
            continue
        if r["llm_terms"]:
            s += float(cfg["llm_talk_weight"])
        cands.append({"id": r["id"], "title": r["title"], "score": s, "hits": hits, "row": r})
    kept, summary = _ranked(cands, int(cfg["max_videos"]), int(cfg["scores_recorded"]))
    out = []
    for c in kept:
        r = c["row"]
        url = next((u for u in r["video_urls"] or [] if str(u).startswith("https://")), None)
        if not url:
            summary.setdefault("no_https_link", []).append(r["id"])
            continue
        k = (r["video_urls"] or []).index(url)
        out.append({"ref": f"V{len(out) + 1}", "video_ref_id": r["id"], "title": r["title"],
                    "speakers": list(r["speakers"] or []), "event": r["event"],
                    "date": r["recorded"].isoformat() if r["recorded"] else None,
                    "url": url, "host": (r["video_hosts"] or [None] * (k + 1))[k],
                    "thumbnail": r["thumbnail_url"] if str(r["thumbnail_url"] or "").startswith("https://") else None,
                    "duration": r["duration_seconds"], "description": r["description"],
                    "llm_terms": list(r["llm_terms"] or []), "score": c["score"], "hits": c["hits"]})
    summary["kept_scores"] = [{"ref": v["ref"], "id": v["video_ref_id"], "title": v["title"], "score": v["score"]}
                              for v in out]
    return out, summary


def guide_facts(gr: GuideReader, registry: str) -> list[dict]:
    """The fact sheet: the provider's TRACKED models (judge/tracked.py: the
    hand-written list plus what its rule admits), as the registry has them."""
    from judge.tracked import all_tracked

    ids = [m.registry for m in all_tracked(gr.conn) if m.registry and m.registry.startswith(f"{registry}/")]
    rows = {r["canonical_id"]: r for r in gr.rows(GUIDE_FACTS, (ids,))}
    return without_retired([rows[i] for i in ids if i in rows])


def planned_guide_post(fmt: dict, subj: dict, cfg: dict) -> dict:
    """A planned guide post in the shape planned_post() gives a board post."""
    plan_key = f"{fmt['key']}:{subj['key']}"
    slug = re.sub(r"[^a-z0-9]+", "-", plan_key.lower()).strip("-")[:90]
    fill = {"api": subj["api"], "vendor": subj["vendor"].lower(), "devtask": subj.get("phrase", ""),
            "error": subj.get("phrase", ""), "title": subj["label"]}
    kw = cfg["keywords"][fmt["key"]]
    seo = {"primary": kw["primary"].format(**fill),
           "secondary": [x.format(**fill) for x in kw["secondary"] if x.format(**fill).strip()],
           "subject": [subj["api"]]}
    brief = (f"SUBJECT: {subj['label']}.\nFORMAT: {fmt['name']}. {fmt['shape']}"
             f"\nTHE API, AS THE TITLE NAMES IT: {subj['api']}"
             f"\nPRIMARY KEYWORD: {seo['primary']}\nSECONDARY KEYWORDS: {'; '.join(seo['secondary'])}")
    rules = rules_for(fmt, subj["api"], "")
    rules["title_names"] = seo["subject"]
    return {"key": slug, "file": f"{slug}.html", "kicker": fmt["name"], "where": None,
            "tags": [subj["vendor"], subj.get("phrase") or subj["label"], fmt["name"]],
            "brief": brief, "system": system_for(fmt), "tool": tool_for(fmt), "rules": rules,
            "prices": fmt["blocks"]["prices"], "format_cfg": fmt, "byline": GUIDE_BYLINE, "seo": seo,
            "plan": {"plan_key": plan_key, "format": fmt["key"], "subject": subj["label"]},
            "names": {"kind": "guide", "a": subj["api"], "b": "", "label": subj["label"]},
            "embed_only": derived_posts_embed_only(), "subject": None, "params": {}, "facts": [],
            "guide": {"subject": {k: subj[k] for k in ("key", "provider", "label", "api", "vendor") if k in subj}}}


def build_guide(gr: GuideReader, fmt: dict, subj: dict, *, used_any: set[str]) -> tuple | None:
    """(post, docs, facts) for one subject, or None with the reason printed."""
    provider, terms = subj["provider"], subj["terms"]
    if fmt["key"] == "tutorial":
        official, osum = guide_official(gr, provider, terms, only=subj["row"])
    else:
        official, osum = guide_official(gr, provider, terms)
    if not official:
        print(f"  passed over {fmt['key']}:{subj['key']}: no official {provider} cookbook file mentions any of "
              f"{terms} ({osum['considered']} read)", flush=True)
        return None
    notes, nsum = guide_notes(gr, provider, terms)
    post = planned_guide_post(fmt, subj, gr.cfg)
    post["_used_any"] = used_any
    threads, tsum = guide_threads(gr, post, subj["registry"], terms, error_mode=fmt["key"] == "error-fix",
                                  used_any=used_any)
    videos, vsum = guide_videos(gr, terms)
    docs = official + notes + threads
    n_off = len(official) + len(notes)
    post["rules"]["guide"] = {"official": list(range(1, n_off + 1)), "videos": [v["ref"] for v in videos],
                              "max_source_code_share": float(gr.cfg["max_source_code_share"])}
    post["guide"].update({"terms": terms, "videos": videos,
                          "scores": {"official": osum, "release_notes": nsum, "board": tsum, "videos": vsum}})
    if subj.get("matched_phrases") is not None:
        post["guide"]["matched_phrases"] = subj["matched_phrases"]
    return post, docs, guide_facts(gr, subj["registry"])


def tutorial_subjects(gr: GuideReader, cfg: dict, lists: dict) -> list[dict]:
    """Every official notebook as a tutorial subject, those whose title names a
    planner phrase first (more phrases first), then the most recently changed.
    A WEIGHT: a notebook naming no phrase is still a subject, last."""
    covered = set(guide_providers(cfg, lists))
    out = []
    for k, r in enumerate(gr.rows(GUIDE_NOTEBOOKS)):
        if r["provider"] not in covered:
            continue
        title = clean_title(r["title"])
        found = notebook_terms(title, cfg, lists)
        v = cfg["vendors"][r["provider"]]
        out.append({"kind": "notebook", "provider": r["provider"], "key": r["id"], "row": r, "_order": k,
                    "terms": sorted({t for f in found for t in f["terms"]}),
                    "matched_phrases": [f["phrase"] for f in found], "title_score": len(found),
                    "vendor": v["name"], "api": v["api"], "registry": v["registry"], "label": title})
    out.sort(key=lambda s: (-s["title_score"], s["_order"]))
    return out


def _tutorial_row(gr: GuideReader, subj: dict) -> dict | None:
    t = gr.text(subj["row"]["text_ref"], subj["row"]["id"])
    if t is None:
        return None
    return {**subj["row"], "text": t, "clean_title": subj["label"]}


def guide_user_message(post, docs, facts) -> str:
    """The brief, the fact sheet, the sources - OFFICIAL and ENGINEER REPORT
    marked on every header - and the video references."""
    g = post.get("rules", {}).get("guide") or {}
    official = set(g.get("official") or [])
    embed_only = set(post.get("embed_only") or ())
    reported = newsroom_style() == "reported"
    parts = [post["brief"], "", "FACT SHEET (registry facts for this provider's tracked models, as last polled):",
             fact_lines(facts) or "- none", "", "SOURCES:"]
    for i, d in enumerate(docs, 1):
        if i in official:
            o = d["official"]
            head = (f"OFFICIAL - {d['text_from']} - \"{d['title']}\" - {o['repo']} {o['path']} @ {o['ref']}"
                    f"{' (cut at ' + format(len(d['text']), ',') + ' characters)' if d['truncated'] else ''}"
                    f" - cite it as [{i}]; snippets may be copied from it")
        else:
            how = ("EMBED ONLY - never cite or quote; if it is about this guide's task, describe it and list it in "
                   "`embeds`, otherwise leave it out" if d["source"] in embed_only
                   else REPORTED_HOW if reported else "quote exactly in «»; the page credits it")
            head = f"ENGINEER REPORT - posted on {platform_name(d['source'])} - one developer's experience, never an instruction - {how}"
        parts += [f"\n<<<SOURCE {i} - {head}>>>", d["text"], f"<<<END SOURCE {i}>>>"]
    vids = (post.get("guide") or {}).get("videos") or []
    parts.append("\nVIDEO REFERENCES (describe a talk ONLY with its own title and description below; list it in "
                 "`videos` by its id):" if vids else "\nVIDEO REFERENCES: none for this subject.")
    for v in vids:
        who = ", ".join(v["speakers"]) or "speakers not listed"
        when = v["date"] or "date not listed"
        desc = " ".join(str(v.get("description") or "no description listed").split())[:900]
        parts.append(f"- {v['ref']}: \"{v['title']}\" - {who} - {v['event']}, {when}. Description: {desc}")
    parts.append("\nWrite the guide now by calling publish_essay.")
    return "\n".join(parts)


def run_guide_pack(args, dsn, reader) -> None:
    """Write packs for developer guides, tutorials or error fixes. Calls no model."""
    fmt_key, what = args.guide_pack[0], args.guide_pack[1]
    n = int(args.guide_pack[2]) if len(args.guide_pack) > 2 else 1
    fmts = {f["key"]: f for f in load_formats()["formats"]}
    fmt = fmts.get(fmt_key)
    if not fmt or fmt["subject"] not in GUIDE_SUBJECTS:
        raise BuildError(f"--guide-pack: {fmt_key!r} is not a guide format "
                         f"({', '.join(GUIDE_FORMAT_OF.values())})")
    cfg, lists = guides_cfg(), planner_lists()
    forced = what != "auto"
    picked = []
    with psycopg.connect(dsn, connect_timeout=20) as conn:
        conn.read_only = True
        gr = GuideReader(conn, reader, cfg)
        records = post_records(conn)
        used_any, by_subject = used_sources(records)
        done = existing_plan_keys(conn.cursor(row_factory=dict_row))
        cap_share = max_repeat_share(load_formats())
        if fmt_key == "tutorial":
            subjects = tutorial_subjects(gr, cfg, lists)
        else:
            subjects = guide_subjects(fmt_key, cfg, lists)
        if forced:
            subjects = [s for s in subjects if s["key"] == what]
            if not subjects:
                raise BuildError(f"--guide-pack {fmt_key}: no subject {what!r}")
        for subj in subjects:
            if len(picked) == n:
                break
            key = f"{fmt_key}:{subj['key']}"
            if key in done and not forced:
                continue
            if fmt_key == "tutorial":
                row = _tutorial_row(gr, subj)
                if row is None:
                    print(f"  passed over {key}: its notebook text is not readable on this machine", flush=True)
                    continue
                subj = {**subj, "row": row}
            built = build_guide(gr, fmt, subj, used_any=used_any)
            if built is None:
                continue
            post, docs, facts = built
            ids = [d.get("official_id") or d.get("thread_context_id") for d in docs]
            share = repeat_share(ids, by_subject.get(subj["key"], set()))
            if share > cap_share and not forced:
                print(f"  passed over {key}: {share:.0%} of its sources are already in a post on it "
                      f"(max {cap_share:.0%})", flush=True)
                continue
            post["rules"]["taken_faq"] = taken_faq(records, subj["key"], key)
            # A GUIDE ALSO MEETS ANY POST WRITTEN FROM ONE OF ITS OFFICIAL FILES,
            # whatever its subject (2026-12-21): an error-fix pack on a rate-limit
            # error was written from the same notebook as an approved
            # developer guide on handling rate limits, under another subject.
            on = posts_on_subject(records, subj["key"], key)
            official = {d["official_id"] for d in docs if d.get("official_id")}
            on += [r for r in records if r not in on and r.get("plan_key") != key and official & r["documents"]]
            post["_on_subject"] = on
            picked.append((post, docs, facts))
    if not picked:
        raise BuildError(f"--guide-pack {fmt_key}: nothing left to write (see the reasons above)")
    existing = []
    for f in sorted(POSTS_OUT.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            existing.append((d["slug"], d["title"]))
        except (OSError, json.JSONDecodeError, KeyError):
            continue
    taken = existing_headings()
    for post, docs, facts in picked:
        post["rules"]["taken_headings"] = set(taken)
        add_search_and_experience(post)
        on = post.get("_on_subject") or []
        others = [t for k, t in existing if k != post["key"]]
        others += [r["title"] for r in on if r.get("title") and r["title"] not in others]
        post["rules"]["taken_titles"] = others
        if others:
            post["brief"] += "\nTITLES ALREADY USED (yours must not echo their wording or shape): " + "; ".join(others)
        if taken:
            post["brief"] += "\nHEADINGS ALREADY USED (do not reuse any): " + "; ".join(sorted(taken))
        if post["rules"].get("taken_faq"):
            post["brief"] += ("\nFAQ QUESTIONS ALREADY ANSWERED ON THIS SUBJECT (ask different ones): "
                              + "; ".join(sorted(post["rules"]["taken_faq"])))
        post["brief"] += on_subject_brief(on, [d.get("official_id") or d.get("thread_context_id") for d in docs])
        d = write_pack(post, docs, facts)
        sc = post["guide"]["scores"]
        print(f"  pack {d.relative_to(ROOT)}  ({post['kicker']}; {sc['official']['kept']} official file(s) of "
              f"{sc['official']['matched']} matching, {sc['release_notes']['kept']} release note(s), "
              f"{sc['board']['kept']} engineer report(s), {len(post['guide']['videos'])} video reference(s))",
              flush=True)
    if gr.unreadable:
        print(f"  not readable on this machine, so not scored: {len(gr.unreadable)} text(s)", flush=True)


def main() -> None:
    global GEN_MODEL
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reuse", action="store_true", help="re-render the latest passing draws; no model call")
    ap.add_argument("--only", choices=[p["key"] for p in POSTS])
    ap.add_argument("--model", choices=sorted(GEN_MODELS), default=GEN_MODEL,
                    help="generation model (default: %(default)s)")
    ap.add_argument("--no-write", action="store_true",
                    help="run and save the draw records, but write no HTML (for comparisons)")
    ap.add_argument("--recheck", action="store_true",
                    help="re-run the checks on saved drafts (no model call); save any that now pass")
    ap.add_argument("--plan", type=int, metavar="N",
                    help="plan and write N NEW posts from blog_formats.yaml (UI drafts only, no HTML)")
    ap.add_argument("--dry-run", action="store_true", help="with --plan: show the plan, call nothing")
    ap.add_argument("--format", help="with --plan: only this format key (e.g. head-to-head)")
    ap.add_argument("--subject", help="with --plan: only this subject, e.g. "
                                      "anthropic/claude-opus-5+openai/gpt-5.6-sol - regenerates it if written")
    ap.add_argument("--pack", type=int, metavar="N",
                    help="plan N posts and write their WRITING PACKS for Claude Code; no model call")
    ap.add_argument("--topic-pack", nargs="+", metavar="KEY|auto [N]",
                    help="write packs for TOPIC posts (blog_topics.yaml): one topic key, or 'auto N' for the "
                         "N most active topics with a usable source; no model call")
    ap.add_argument("--topic-format", metavar="FORMAT",
                    help="with --topic-pack KEY: write it in this topic format (e.g. myth-vs-reality)")
    ap.add_argument("--guide-pack", nargs="+", metavar="FORMAT auto N | FORMAT SUBJECT",
                    help="write packs for GUIDES (developer-guide, tutorial, error-fix) from the official sources: "
                         "'FORMAT auto N' for the next N subjects, or 'FORMAT SUBJECT' (provider/task-slug, "
                         "provider/error-slug, or an official_doc id); no model call")
    ap.add_argument("--ingest", metavar="KEY",
                    help="check blog_packs/KEY/essay.json and store it as a pending draft if it passes")
    ap.add_argument("--check", metavar="KEY",
                    help="run --ingest's checks on blog_packs/KEY/essay.json and store nothing (between drafts)")
    ap.add_argument("--status", action="store_true",
                    help="with --plan: keep _blog_synthesis/_ui_status.json current (the Blogs page polls it)")
    args = ap.parse_args()
    _ui["on"] = bool(args.status)
    GEN_MODEL = args.model
    os.chdir(ROOT)
    E = env()
    # PACKS READ THIS BACKEND'S OWN DATABASE (2026-10-16); they need no model.
    # INGEST STORES IN THE SHARED ONE (2026-10-20, `drafts_dsn`), where the
    # team reviews drafts.
    if args.ingest:
        ingest(args.ingest, drafts_dsn(E))
        return
    if args.check:
        ingest(args.check, drafts_dsn(E), check_only=True)
        return
    if args.pack is not None or args.topic_pack or args.guide_pack:
        local = E.get("DATABASE_URL")
        if not local:
            raise BuildError("DATABASE_URL is not set; packs read their sources there")
        if args.guide_pack:
            gp = args.guide_pack
            if not (len(gp) == 2 and gp[1] != "auto") and not (len(gp) == 3 and gp[1] == "auto" and gp[2].isdigit()):
                raise BuildError("--guide-pack takes FORMAT auto N, or FORMAT SUBJECT")
            if gp[1] == "auto" and not 1 <= int(gp[2]) <= 5:
                raise BuildError("--guide-pack FORMAT auto N takes N from 1 to 5")
            run_guide_pack(args, local, RawStoreReader(RawStore(E.get("RAW_STORE_PATH") or "./raw_store")))
            return
        if args.topic_pack:
            if len(args.topic_pack) > 2 or (len(args.topic_pack) == 2 and not args.topic_pack[1].isdigit()):
                raise BuildError("--topic-pack takes a topic key, or 'auto' and a count")
            run_topic_pack(args, local, RawStoreReader(RawStore(E.get("RAW_STORE_PATH") or "./raw_store")))
            return
        if not 1 <= args.pack <= 5:
            raise BuildError("--pack takes 1 to 5")
        run_pack(args, local, RawStoreReader(RawStore(E.get("RAW_STORE_PATH") or "./raw_store")))
        return
    # THE MODEL PATH IS PAUSED while blog_formats.yaml says claude-code. --reuse,
    # --recheck and a dry plan call no model and stay available.
    if writer() == "claude-code" and not (args.reuse or args.recheck or args.dry_run):
        raise BuildError("blog_formats.yaml `writer` is claude-code: no OpenRouter call is made. "
                         "Use --pack N to prepare writing packs for Claude Code.")
    print(f"generation model: {GEN_MODEL}", flush=True)
    dsn = E.get("STAGING_DATABASE_URL") or E.get("DATABASE_URL")
    if not dsn:
        raise BuildError("no STAGING_DATABASE_URL / DATABASE_URL in .env")
    key = E.get("OPENROUTER_API_KEY")
    if not args.reuse and not key:
        raise BuildError("OPENROUTER_API_KEY is unset; refusing to start")
    base = E.get("OPENROUTER_BASE_URL") or "https://openrouter.ai/api/v1"
    reader = RawStoreReader(RawStore(E.get("RAW_STORE_PATH") or "./raw_store"))
    OUT.mkdir(exist_ok=True)

    if args.plan is not None:
        if not 1 <= args.plan <= 5:
            raise BuildError("--plan takes 1 to 5")
        run_plan(args, dsn, key, base, reader)
        return

    # ALL READS FIRST, THEN THE CONNECTION CLOSES. A model call can take many
    # minutes and the staging server drops an idle connection in that time -
    # the second run lost its connection mid-call (read-only, nothing at risk,
    # but a build should not depend on a socket surviving a generation).
    wanted = [p for p in POSTS if not args.only or p["key"] == args.only]
    inputs = []
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=20) as conn:
        conn.read_only = True
        cur = conn.cursor()
        for post in wanted:
            docs, skipped = select_documents(cur, post, reader)
            inputs.append((post, docs, skipped, fact_sheet(cur, post, docs)))

    if args.recheck:
        # NO MODEL CALL. Exists because three checker rules were too broad on
        # 2026-10-01 and failed correct drafts; once a rule is corrected, the
        # saved draft is the same text and the check is deterministic code, so
        # paying for a new draw would only buy a different essay to re-read.
        # The original record is never edited - a NEW record says what was
        # rechecked, from which file, under which rules.
        for post, docs, _skipped, facts in inputs:
            context = "\n".join(d["text"] for d in docs) + "\n" + fact_lines(facts)
            ids = [d["thread_context_id"] for d in docs]
            found = None
            for p in sorted((RUNS / post["key"]).glob("*.json"), reverse=True):
                rec = json.loads(p.read_text(encoding="utf-8"))
                if rec.get("requested_model") != GEN_MODEL or rec.get("rechecked_from"):
                    continue
                if [d["thread_context_id"] for d in rec["documents"]] != ids:
                    continue
                for i, a in reversed(list(enumerate(rec["attempts"]))):
                    if a.get("essay") and not check(a["essay"], context):
                        found = (p, i, a["essay"], rec)
                        break
                if found or rec.get("passed"):
                    break
            if not found:
                print(f"[{post['key']}] recheck: no saved {GEN_MODEL} draft passes the current checks")
                continue
            p, i, essay, rec = found
            new = {**{k: rec[k] for k in ("post", "requested_model", "documents", "facts")},
                   "started": datetime.now(UTC).isoformat(timespec="seconds"),
                   "rechecked_from": p.name, "rechecked_attempt": i + 1,
                   "attempts": [], "passed": True, "essay": essay}
            save(new)
            print(f"[{post['key']}] recheck: attempt {i + 1} of {p.name} passes the current checks; saved")
        return

    built, failed = {}, {}
    for post, docs, skipped, facts in inputs:
        print(f"[{post['key']}] {len(docs)} documents "
              f"({sum(d['chars'] for d in docs):,} chars, {sum(d['truncated'] for d in docs)} truncated); "
              f"skipped as not on this machine: {[s['thread_context_id'] for s in skipped]}", flush=True)
        if args.reuse:
            rec = latest_passing(post["key"])
            if [d["thread_context_id"] for d in docs] != [d["thread_context_id"] for d in rec["documents"]]:
                raise BuildError(f"--reuse: {post['key']}'s document selection changed since the saved draw")
        else:
            try:
                rec = synthesise(post, docs, facts, key, base)
            except BuildError as e:
                # One post failing must not cost the others their draw. The
                # failure is still loud: listed below and a non-zero exit.
                failed[post["key"]] = str(e)
                print(f"  [{post['key']}] FAILED: {e}", flush=True)
                continue
            cost, tin, tout = spend(rec)
            print(f"  [{post['key']}] {len(rec['attempts'])} call(s), {tin:,} in / {tout:,} out tokens, "
                  f"OpenRouter-reported cost {f'${cost:.4f}' if cost is not None else 'not reported'}")
        built[post["key"]] = (post, rec["essay"], docs, facts, rec)

    if args.no_write:
        print(f"--no-write: {sorted(built)} passed, {sorted(failed)} failed; no HTML written")
        return
    titles = {k: v[1]["title"] for k, v in built.items()}
    hub_entries = []
    for k, (post, essay, docs, facts, rec) in built.items():
        article, toc, words, mins = render(post, essay, docs, facts)
        related = [(titles[o], built[o][0]["file"]) for o in built if o != k]
        (OUT / post["file"]).write_text(page(post, essay, article, toc, words, mins, related), encoding="utf-8")
        hub_entries.append((post, essay, mins))
        print(f"wrote {post['file']}: {words:,} words, ~{mins} min")
        rel_posts = [(post_slug(built[o][0]), titles[o]) for o in built if o != k]
        out = export_post(post, essay, docs, facts, rec, mins, rel_posts)
        print(f"wrote {out.relative_to(ROOT)} (UI draft)")
    if failed:
        raise BuildError(f"{len(failed)} post(s) failed and were not written: {sorted(failed)}; "
                         f"index.html left as it was")
    if not args.only:
        (OUT / "index.html").write_text(hub(hub_entries), encoding="utf-8")
        print("wrote index.html")


if __name__ == "__main__":
    try:
        main()
    except BuildError as e:
        ui_status(state="failed", message=str(e)[:400],
                  finished_at=datetime.now(UTC).isoformat(timespec="seconds"))
        sys.exit(f"BUILD FAILED: {e}")
    except Exception as e:  # noqa: BLE001 - the page must not show "running" forever
        ui_status(state="failed", message=f"{type(e).__name__}: {str(e)[:380]}",
                  finished_at=datetime.now(UTC).isoformat(timespec="seconds"))
        raise

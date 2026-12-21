"""REDDIT COMMUNITY DISCOVERY, stage 1 (Parvathi, 2026-12-18): which subreddits discuss
AI in one industry, from the keyword-found Reddit posts the shared database already
holds. NO MODEL AND NO METERED CALL: the posts are read through a read-only session
(`default_transaction_read_only=on`, RAILWAY_DATABASE_URL) and the answer is a report
under var/discovery/ (gitignored). Nothing is written to any database, and nothing is
listed or watched from it: a person reads the report.

Per subreddit, code counts its found posts (kept and dropped), its AI posts, the AI
posts naming each industry and their authors and days, and its junk, removed, one-voice
and question shares; `contract/community_discovery.yaml` holds every bar. Each
community is an INDUSTRY community (one industry, steady AI posts in it), a GENERAL AI
community, or set aside with its reasons.

The posts are search results, so they lean to AI posts: an AI share here is an upper
bound on the community's own, and its activity is unread (a later, metered stage reads
its listing).

  python scripts/discover_reddit_communities.py
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# The contract and its check are the run branch's (scripts/community_branch.py), so
# the report and the run read one set of bars.
from collect.industry_ai.community_discovery import (  # noqa: E402
    load,
    name_reasons,
    subreddit_of,
)

OUT_DIR = ROOT / "var" / "discovery"

# Every keyword-found Reddit post (kept and dropped): a post a watch list found is
# AI Watch's, never this stage's input.
POSTS_SQL = (
    "SELECT url, author_id, created_at, verdict, drop_reason, flags, domains, "
    "removed_by, flair, query_keys, content_type FROM iai_item "
    "WHERE platform = 'reddit' AND url IS NOT NULL"
)


def watched_subreddits(rows) -> set[str]:
    """The subreddits AI Watch's watch lists name (`watch:reddit:r/<name>`)."""
    out = set()
    for r in rows:
        for k in r["query_keys"] or []:
            if k.startswith("watch:reddit:r/"):
                out.add(k[len("watch:reddit:r/") :].lower())
    return out


def _share(n: int, d: int) -> float:
    return n / d if d else 0.0


def community_counts(posts: list[dict], cfg: dict) -> dict:
    """One subreddit's counts from its keyword-found posts. An AI post is one the AI
    sieve passed (kept, or dropped by a later rule); an industry post is a kept post
    naming an industry (`domains`)."""
    j = cfg["junk"]
    junk_reasons = set(j["reasons"])
    found = len(posts)
    ai = [
        p
        for p in posts
        if not (p["verdict"] == "dropped" and p["drop_reason"] in ("no_ai_term", "outside_window"))
    ]
    kept = [p for p in posts if p["verdict"] == "kept"]
    by_ind: dict[str, list[dict]] = defaultdict(list)
    for p in kept:
        for d in p["domains"] or []:
            by_ind[d].append(p)
    named = [p for p in kept if p["domains"]]
    top, top_posts = (
        max(by_ind.items(), key=lambda kv: (len(kv[1]), kv[0])) if by_ind else (None, [])
    )
    junk = sum(1 for p in posts if p["verdict"] == "dropped" and p["drop_reason"] in junk_reasons)
    removed = sum(1 for p in posts if p["removed_by"])
    authors = Counter(p["author_id"] for p in ai if p["author_id"])
    top3 = sum(n for _, n in authors.most_common(3))
    products = sum(1 for p in kept if p.get("content_type") == "tool_or_product")
    questions = sum(
        1
        for p in kept
        if "question_post" in (p["flags"] or []) or "question" in (p["flair"] or "").lower()
    )
    return {
        "found": found,
        "ai_posts": len(ai),
        "kept": len(kept),
        "ai_share_of_found": round(_share(len(ai), found), 3),
        "industry_posts": len(named),
        "by_industry": {k: len(v) for k, v in sorted(by_ind.items(), key=lambda kv: -len(kv[1]))},
        "top_industry": top,
        "top_posts": len(top_posts),
        "top_authors": len({p["author_id"] for p in top_posts if p["author_id"]}),
        "top_days": len({p["created_at"].date() for p in top_posts if p["created_at"]}),
        "top_share": round(_share(len(top_posts), len(named)), 3),
        "ai_authors": len(authors),
        "junk_posts": junk,
        "junk_share": round(_share(junk, found), 3),
        "removed_posts": removed,
        "removed_share": round(_share(removed, found), 3),
        "one_voice_share": round(_share(top3, len(ai)), 3),
        "question_share": round(_share(questions, len(kept)), 3),
        "product_posts": products,
        "product_share": round(_share(products, len(kept)), 3),
        # Industry fit: the top industry's posts as a share of all its AI posts.
        "fit_share": round(_share(len(top_posts), len(ai)), 3),
        "first": min((p["created_at"] for p in posts if p["created_at"]), default=None),
        "last": max((p["created_at"] for p in posts if p["created_at"]), default=None),
    }


def classify(name: str, c: dict, cfg: dict) -> tuple[str, list[str], list[str]]:
    """(list, reasons, labels): `industry`, `general_ai` or `set_aside`. Junk is read
    first; an industry community needs every industry bar; a general AI community is
    one with many AI posts from many people and no one industry."""
    j, ind, gen = cfg["junk"], cfg["industry"], cfg["general_ai"]
    why = name_reasons(name, cfg)
    if c["junk_posts"] >= j["min_flagged_posts"] and c["junk_share"] > j["max_junk_share"]:
        why.append("junk_share")
    if c["removed_posts"] >= j["min_flagged_posts"] and c["removed_share"] > j["max_removed_share"]:
        why.append("removed_share")
    if (
        c["ai_posts"] >= j["one_voice_min_posts"]
        and c["one_voice_share"] > j["max_one_voice_share"]
    ):
        why.append("one_voice")
    if c["product_posts"] >= j["min_flagged_posts"] and c["product_share"] > j["max_product_share"]:
        why.append("product_showcase")
    labels = (
        ["mostly_questions"]
        if c["kept"] and c["question_share"] > cfg["labels"]["question_share_above"]
        else []
    )
    if why:
        return "set_aside", why, labels
    short = []
    if c["top_posts"] < ind["min_posts"]:
        short.append("few_industry_posts")
    if c["top_authors"] < ind["min_authors"]:
        short.append("few_industry_authors")
    if c["top_days"] < ind["min_days"]:
        short.append("few_industry_days")
    if c["top_posts"] and c["fit_share"] < ind["min_fit_share"]:
        short.append("weak_industry_fit")
    if c["industry_posts"] and c["top_share"] < ind["min_top_share"]:
        short.append("no_one_industry")
    if not short:
        return "industry", [], labels
    if c["ai_posts"] >= gen["min_ai_posts"] and c["ai_authors"] >= gen["min_authors"]:
        return "general_ai", [], labels
    return "set_aside", short, labels


def run(rows: list[dict], cfg: dict, names: dict[str, str]) -> dict:
    watched = watched_subreddits(rows) if cfg["leave_out_watched"] else set()
    by_sub: dict[str, list[dict]] = defaultdict(list)
    watch_only = 0
    for r in rows:
        if any(k.startswith("watch:") for k in r["query_keys"] or []):
            watch_only += 1
            continue
        s = subreddit_of(r["url"])
        if s:
            by_sub[s].append(r)
    out = {
        "industry": defaultdict(list),
        "general_ai": [],
        "set_aside": Counter(),
        "watched_left_out": sorted(s for s in by_sub if s in watched),
    }
    for s, posts in by_sub.items():
        if s in watched:
            continue
        c = community_counts(posts, cfg)
        lst, why, labels = classify(s, c, cfg)
        row = {"subreddit": s, "labels": labels, **c}
        if lst == "industry":
            out["industry"][c["top_industry"]].append(row)
        elif lst == "general_ai":
            out["general_ai"].append(row)
        else:
            out["set_aside"].update(why)
    for v in out["industry"].values():
        v.sort(key=lambda r: (-r["top_posts"], -r["top_authors"], r["subreddit"]))
    out["general_ai"].sort(key=lambda r: (-r["ai_posts"], r["subreddit"]))
    out["counts"] = {
        "posts_read": len(rows),
        "watch_list_posts_left_out": watch_only,
        "subreddits": len(by_sub),
        "watched_left_out": len(out["watched_left_out"]),
        "industry": sum(len(v) for v in out["industry"].values()),
        "general_ai": len(out["general_ai"]),
        "set_aside_reasons": dict(out["set_aside"]),
    }
    out["names"] = names
    return out


def report(out: dict, cfg: dict, at: str) -> str:
    c, names = out["counts"], out["names"]
    lines = [
        f"# Reddit communities, stage 1 ({cfg['pipeline_version']}, {at})",
        "",
        "From the shared database's keyword-found Reddit posts, read-only. No model, no "
        "metered call. AI shares are upper bounds (the posts are search results); "
        "activity is not read yet.",
        "",
        f"- posts read: {c['posts_read']:,} ({c['watch_list_posts_left_out']:,} found by "
        f"watch lists left out)",
        f"- subreddits: {c['subreddits']:,}; already watched, left out: {c['watched_left_out']}",
        f"- industry communities: {c['industry']}; general AI communities: {c['general_ai']}",
        "- set aside, by reason (a community can have several): "
        + ", ".join(
            f"{k} {v:,}" for k, v in sorted(c["set_aside_reasons"].items(), key=lambda kv: -kv[1])
        ),
        "",
    ]
    for ind in sorted(out["industry"], key=lambda k: -len(out["industry"][k])):
        rows = out["industry"][ind]
        lines += [
            f"## {names.get(ind, ind)} ({len(rows)})",
            "",
            "| subreddit | posts in industry | authors | days | its industry posts in this one "
            "| AI posts / found | junk | one voice | labels |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            lines.append(
                f"| r/{r['subreddit']} | {r['top_posts']} | {r['top_authors']} | "
                f"{r['top_days']} | {r['top_share']:.0%} | {r['ai_posts']}/{r['found']} | "
                f"{r['junk_share']:.0%} | {r['one_voice_share']:.0%} | "
                f"{', '.join(r['labels'])} |"
            )
        lines.append("")
    lines += [
        f"## General AI communities ({len(out['general_ai'])})",
        "",
        "| subreddit | AI posts / found | authors | industry posts | top industry | labels |",
        "|---|---|---|---|---|---|",
    ]
    for r in out["general_ai"]:
        lines.append(
            f"| r/{r['subreddit']} | {r['ai_posts']}/{r['found']} | {r['ai_authors']} | "
            f"{r['industry_posts']} | {names.get(r['top_industry'], r['top_industry'] or '-')} "
            f"| {', '.join(r['labels'])} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import psycopg
    from dotenv import dotenv_values
    from psycopg.rows import dict_row

    from collect.industry_ai import config as iai_config

    cfg = load()
    names = {k: d.name for k, d in iai_config.load().domains.items()}
    dsn = os.environ.get("RAILWAY_DATABASE_URL") or dotenv_values(ROOT / ".env").get(
        "RAILWAY_DATABASE_URL"
    )
    if not dsn:
        print("RAILWAY_DATABASE_URL: not set. Nothing was read.")
        return 1
    with psycopg.connect(
        dsn, options="-c default_transaction_read_only=on", row_factory=dict_row, connect_timeout=20
    ) as conn:
        if (
            conn.execute("SHOW default_transaction_read_only").fetchone()[
                "default_transaction_read_only"
            ]
            != "on"
        ):
            print("the session is not read-only. Nothing was read.")
            return 1
        rows = conn.execute(POSTS_SQL).fetchall()
    out = run(rows, cfg, names)
    at = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    md = OUT_DIR / f"reddit-communities-{at}.md"
    md.write_text(report(out, cfg, at), encoding="utf-8")
    (OUT_DIR / f"reddit-communities-{at}.json").write_text(
        json.dumps({k: v for k, v in out.items() if k != "names"}, default=str, indent=1),
        encoding="utf-8",
    )
    c = out["counts"]
    print(
        f"Reddit communities, stage 1 | {c['posts_read']:,} posts, {c['subreddits']:,} "
        f"subreddits | industry {c['industry']}, general AI {c['general_ai']} | report {md}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

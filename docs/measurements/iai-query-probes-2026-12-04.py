# ruff: noqa: E501, E402 - a measurement script: report lines kept whole; imports follow the path and .env setup.
"""Query probes for iai-14 (anooj, 2026-12-04): does each platform's engagement
option REACH the platform's index on our route, and what does it bring?

Resale and public routes have dropped unrecognised syntax silently before (the
OR probe, scripts/x_operator_probe.py), so every option is checked by what comes
BACK, never by the request being accepted:

  1. REDDIT COMMUNITIES - every candidate subreddit for the domains: one listing
     page, newest first. It counts only when its posts name the subreddit asked
     for (a made-up name answered 200 with 25 posts naming no subreddit, 2026-11-25).
  2. REDDIT SEARCH SORT - RELEVANCE (today) vs NEW vs TOP on three contract
     queries: posts inside the run window, median score, posts naming an AI term.
  3. X - one clubbed contract query with the iai-14 qualifier: Latest (today) vs
     Top, and Latest with `min_faves:20` (honoured only if every post has >= 20
     likes); and how many posts name none of the old four qualifier words (the
     wider OR reaching the index).
  4. BLUESKY - sort=latest (today) vs sort=top: median likes.
  5. HACKER NEWS - relevance (today) vs `numericFilters=points>=10` (honoured only
     if every hit has >= 10 points).
  6. DEV.TO - search (today) vs `/articles?tag=ai&top=7` (honoured only if every
     article is from the last 7 days).

Counts only: no post text is printed or saved. Spends about 60 Reddit and 3 X
requests (RapidAPI); HN, Bluesky and dev.to are free public APIs. Writes nothing
to any database (raw pages go to the raw store, as every fetch does).
Output: iai-query-probes-2026-12-04.out.json beside this file.
"""
import json
import statistics
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from dotenv import load_dotenv

load_dotenv(REPO / ".env")
import httpx
import yaml

from collect.adapters import reddit, x
from collect.config import settings
from collect.industry_ai import config as iai_config
from collect.industry_ai.rules import ai_terms_found
from collect.rawstore import RawStore
from collect.registry.sources import load_sources

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path(__file__).with_suffix("").with_name("iai-query-probes-2026-12-04.out.json")
NOW = datetime.now(UTC)
cfg = iai_config.load()
RAW = yaml.safe_load((REPO / "contract" / "industry_ai.yaml").read_text(encoding="utf-8"))
WINDOW = timedelta(days=int(cfg.run["window_days"]))
UA = {"User-Agent": settings().user_agent}
CANDIDATES = {
    "finance": ["ai_trading", "algotrading", "FPandA", "taxpros", "CFO", "CPA", "actuary", "quant"],
    "healthcare": ["clinicalresearch", "biotech", "Residency"],
    "hospitality": ["RevenueManagement", "hotels"],
    "legal": ["legaltech", "patentlaw"],
    "education": ["languagelearning", "Anki", "PhD"],
    "retail": ["dropshipping", "AutomateShopify"],
    "media": ["aigamedev", "IndieDev", "aitubers"],
    "film": ["vfx", "aivideomaking", "aifilmmaking"],
    "marketing": ["branding", "copywriting", "DigitalMarketing", "AskMarketing"],
    "design_creative": ["MotionDesign", "ColorGrading", "davinciresolve"],
    "security_it": ["netsecstudents", "SecurityCareerAdvice", "soc2"],
    "leaders_founders": ["smallbusiness", "smallbusinessowner"],
    "personal": ["jobsearchhacks", "jobs"],
}


def med(xs):
    xs = [v for v in xs if isinstance(v, (int, float))]
    return statistics.median(xs) if xs else None


def when(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, UTC)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.strptime(str(v), "%a %b %d %H:%M:%S %z %Y")
        except ValueError:
            return None


out = {"ran_at": NOW.isoformat(), "pipeline_version": cfg.pipeline_version}
contract = load_sources()
store = RawStore(Path(settings().raw_store_path))

# 1 + 2. Reddit
src = next(s for s in contract.platforms if s.get("id") == "reddit")
with reddit.build_client() as rc:
    h = reddit.harvester_for_source(src, client=rc, store=store, max_pages=1)
    subs = {}
    print("1. REDDIT COMMUNITIES (one listing page, newest first)")
    for dom, names in CANDIDATES.items():
        for name in names:
            run = h.list_subreddit(name, pages=1)
            posts = run.posts
            named = sum(1 for p in posts if (p.subreddit or "").lower() == name.lower())
            fresh = sum(1 for p in posts if (d := when(p.created_utc if hasattr(p, "created_utc") else getattr(p, "created_at", None))) and NOW - d <= timedelta(days=7))
            ai = sum(1 for p in posts if ai_terms_found(f"{p.title}\n{getattr(p, 'body', '') or getattr(p, 'selftext', '') or ''}", cfg))
            ok = bool(posts) and named == len(posts)
            subs[name] = {"domain": dom, "posts": len(posts), "name_matches": named, "last_7_days": fresh,
                          "name_an_ai_term": ai, "median_score": med([p.score for p in posts]), "ok": ok}
            print(f"  {dom:16} r/{name:22} posts {len(posts):3} named {named:3} 7d {fresh:3} AI-term {ai:3} median score {subs[name]['median_score']}  {'OK' if ok else 'REFUSE'}")
    out["reddit_communities"] = subs

    print("\n2. REDDIT SEARCH SORT (one page each)")
    qs = [RAW["domains"][d]["queries"]["reddit"]["search"][0] for d in ("finance", "healthcare", "legal")]
    sorts = {}
    for q in qs:
        for s in ("RELEVANCE", "NEW", "TOP"):
            run = h.search(q, sort=s, pages=1)
            posts = run.posts
            inside = sum(1 for p in posts if (d := when(getattr(p, "created_utc", None) or getattr(p, "created_at", None))) and NOW - d <= WINDOW)
            ai = sum(1 for p in posts if ai_terms_found(f"{p.title}\n{getattr(p, 'body', '') or getattr(p, 'selftext', '') or ''}", cfg))
            sorts[f"{q} | {s}"] = {"posts": len(posts), "inside_window": inside, "name_an_ai_term": ai,
                                   "median_score": med([p.score for p in posts])}
            print(f"  {q[:34]:34} {s:9} posts {len(posts):3} inside {WINDOW.days}d {inside:3} AI-term {ai:3} median score {sorts[f'{q} | {s}']['median_score']}")
    out["reddit_sort"] = sorts

# 3. X
OLD4 = {"ai", "chatgpt", "claude", "llm", "llms"}
xsrc = next(s for s in contract.platforms if s.get("id") == "x")
xq = next(q for q in RAW["domains"]["finance"]["queries"]["x"]["search"] if q.startswith("("))
suffix = cfg.query_suffix.get("x", "")
with httpx.Client(timeout=30.0) as xc:
    xh = x.harvester_for_source(xsrc, client=xc, store=store, max_pages=1)
    res = {}
    print("\n3. X (one page each) - query:", xq[:90], "...")
    for label, q, st in (("Latest (today)", f"{xq} {suffix}", "Latest"), ("Top", f"{xq} {suffix}", "Top"),
                         ("Latest + min_faves:20", f"{xq} {suffix} min_faves:20", "Latest")):
        run = xh.search(q, search_type=st)
        likes = [(p.metrics or {}).get("favorite_count") for p in run.posts]
        outside4 = sum(1 for p in run.posts if (t := {s.lower() for s in ai_terms_found(p.text, cfg)}) and not (t & OLD4))
        res[label] = {"posts": len(run.posts), "median_likes": med(likes),
                      "with_10_likes": sum(1 for v in likes if isinstance(v, int) and v >= 10),
                      "with_20_likes": sum(1 for v in likes if isinstance(v, int) and v >= 20),
                      "ai_terms_outside_old_four": outside4, "errors": run.http_errors}
        print(f"  {label:24} posts {len(run.posts):3} median likes {res[label]['median_likes']} >=20 likes {res[label]['with_20_likes']} naming only the new qualifier names {outside4}")
    out["x"] = {"query": xq, "suffix": suffix, "results": res}

# 4-6. free public APIs
with httpx.Client(timeout=30.0, headers=UA) as c:
    print("\n4. BLUESKY")
    bs = {}
    for q in ("AI accounting", "AI fraud detection"):
        for sort in ("latest", "top"):
            r = c.get("https://api.bsky.app/xrpc/app.bsky.feed.searchPosts", params={"q": q, "sort": sort, "limit": 50})
            posts = r.json().get("posts", []) if r.status_code == 200 else []
            likes = [p.get("likeCount") for p in posts]
            bs[f"{q} | {sort}"] = {"status": r.status_code, "posts": len(posts), "median_likes": med(likes),
                                   "with_5_likes": sum(1 for v in likes if isinstance(v, int) and v >= 5)}
            print(f"  {q:22} {sort:7} posts {len(posts):3} median likes {bs[f'{q} | {sort}']['median_likes']} >=5 likes {bs[f'{q} | {sort}']['with_5_likes']}")
    out["bluesky"] = bs

    print("\n5. HACKER NEWS")
    hn = {}
    since = int((NOW - WINDOW).timestamp())
    for q in ("AI accounting", "LLM healthcare"):
        for label, nf in (("relevance (today)", f"created_at_i>{since}"), ("points>=10", f"created_at_i>{since},points>=10")):
            r = c.get("https://hn.algolia.com/api/v1/search", params={"query": q, "tags": "story", "numericFilters": nf, "hitsPerPage": 30})
            hits = r.json().get("hits", []) if r.status_code == 200 else []
            pts = [h_.get("points") for h_ in hits]
            hn[f"{q} | {label}"] = {"hits": len(hits), "median_points": med(pts),
                                    "below_10": sum(1 for v in pts if isinstance(v, int) and v < 10)}
            print(f"  {q:16} {label:18} hits {len(hits):3} median points {hn[f'{q} | {label}']['median_points']} below 10 {hn[f'{q} | {label}']['below_10']}")
    out["hackernews"] = hn

    print("\n6. DEV.TO")
    dv = {}
    for label, url, params in (("search (today)", "https://dev.to/api/search/feed_content", {"search_fields": "AI fintech", "per_page": 30, "class_name": "Article"}),
                               ("tag=ai top=7", "https://dev.to/api/articles", {"tag": "ai", "top": 7, "per_page": 30})):
        r = c.get(url, params=params)
        arts = r.json() if r.status_code == 200 else []
        arts = arts if isinstance(arts, list) else arts.get("result", [])
        dates = [when(a.get("published_at") or a.get("published_timestamp")) for a in arts]
        reacts = [a.get("public_reactions_count") or a.get("public_reaction_count") for a in arts]
        dv[label] = {"status": r.status_code, "articles": len(arts),
                     "last_7_days": sum(1 for d in dates if d and NOW - d <= timedelta(days=7)),
                     "median_reactions": med(reacts)}
        print(f"  {label:16} articles {len(arts):3} in last 7 days {dv[label]['last_7_days']:3} median reactions {dv[label]['median_reactions']}")
    out["devto"] = dv

OUT.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
print(f"\nwrote {OUT.name}")

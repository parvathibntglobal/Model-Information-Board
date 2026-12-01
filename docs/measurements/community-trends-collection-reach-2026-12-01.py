# ruff: noqa: E501, E402 - a measurement script: report lines kept whole so the output reads as one record; imports follow the path and .env setup.
"""Does an observer run read each watched source back far enough? (#703 review, A and B.)
COUNTS ONLY, read-only on the shared DB.

  py -I docs/measurements/community-trends-collection-reach-2026-12-01.py

A. REACH OF ONE RUN'S PAGE, per watched source. `iai_item.last_seen_at` is set to now()
   whenever a run stores or re-sees a post (collect/industry_ai/store.py _UPSERT), so the
   posts with last_seen_at >= the LATEST observer run's start are exactly what that run
   read. For each watch source: reach = run start - the oldest created_at on its page.
   Only the latest run can be measured this way: every later sighting overwrites
   last_seen_at, so earlier runs' pages are not recoverable from the database.
B. THE RUNS CUT OFF AT THE JOB'S TIME LIMIT (26-29 Nov 2026). For each observer run:
   the watch platforms and sources its newly stored posts came from, compared with
   completed runs measured the same way, and the verdicts those posts carry now.
"""
import os
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from dotenv import load_dotenv

load_dotenv(REPO / ".env")
import psycopg

from judge import community_trends as ct

PLATFORMS = ("reddit", "x", "bluesky", "hackernews", "instagram")

with psycopg.connect(os.environ["RAILWAY_DATABASE_URL"]) as c:
    c.execute("SET TRANSACTION READ ONLY")
    runs = ct.observer_runs(c)
    latest = runs[-1]
    print(f"observer runs: {len(runs)}; latest started {latest:%Y-%m-%d %H:%M} UTC")

    # ── A ───────────────────────────────────────────────────────────────────
    rows = c.execute("""
        SELECT k, min(created_at), count(*)
        FROM iai_item, unnest(query_keys) AS k
        WHERE left(k, 6) = 'watch:' AND last_seen_at >= %s AND created_at IS NOT NULL
        GROUP BY k""", (latest,)).fetchall()
    # A page that came back FULL (the run's own query record says `truncated`) may have
    # stopped before the source's older posts; a page that is not full returned all the
    # source had in the window, however recent its oldest post (an account that posted
    # once today reads as "5 h back" and is still read whole).
    (rid, queries), = c.execute("SELECT id, queries FROM iai_run WHERE started_at = %s", (latest,)).fetchall()
    full = {q["key"] for q in (queries or []) if str(q.get("detail") or "").startswith("truncated")}
    by_platform = defaultdict(list)
    for key, oldest, n in rows:
        by_platform[key.split(":")[1]].append((key, (latest - oldest) / timedelta(hours=1), n, key in full))
    print(f"\nA. REACH of the latest run's page ({rid}), per watched source, hours back from the run's start")
    print("   A source can miss part of a day only when its page came back FULL and reached back less than 24 h.")
    for p in PLATFORMS:
        src = sorted(by_platform.get(p, []), key=lambda t: t[1])
        if not src:
            print(f"  {p}: no source read in that run")
            continue
        hours = [s[1] for s in src]
        short_full = [s for s in src if s[1] < 24 and s[3]]
        print(f"  {p}: {len(src)} sources read; full page {sum(s[3] for s in src)}; full page AND reach < 24 h: "
              f"{len(short_full)}; shortest {hours[0]:.0f} h, median {hours[len(hours) // 2]:.0f} h")
        for key, h, n, _ in short_full:
            print(f"      full, under 24 h: {key.split(':', 2)[2][:60]}  {h:.1f} h  ({n} posts on the page)")

    # How much of the counted population comes from those sources.
    short = [k for p in PLATFORMS for k, h, _, is_full in by_platform.get(p, []) if h < 24 and is_full]
    if short:
        n_short, n_all = c.execute("""
            SELECT count(*) FILTER (WHERE query_keys && %s::text[]), count(*)
            FROM iai_item WHERE verdict = 'kept' AND created_at >= now() - interval '7 days'
              AND EXISTS (SELECT 1 FROM unnest(query_keys) AS k WHERE left(k, 6) = 'watch:')""",
            (short,)).fetchone()
        print(f"  kept watch-found posts of the last 7 days that one of these sources found: {n_short} of {n_all}")

    # ── B ───────────────────────────────────────────────────────────────────
    print("\nB. EACH OBSERVER RUN: newly stored posts only watch lists found, by platform; sources with any; verdicts now")
    per_run = c.execute("""
        SELECT r.id, r.status, r.started_at, i.platform, count(*),
               count(DISTINCT k) FILTER (WHERE left(k, 6) = 'watch:'),
               count(*) FILTER (WHERE i.verdict = 'kept'),
               count(*) FILTER (WHERE i.drop_stage = 'pending')
        FROM iai_run r JOIN iai_item i ON i.first_run_id = r.id
        CROSS JOIN LATERAL unnest(i.query_keys) AS k
        WHERE r.started_at = ANY(%s)
          AND NOT EXISTS (SELECT 1 FROM unnest(i.query_keys) AS q WHERE left(q, 6) <> 'watch:')
        GROUP BY 1, 2, 3, 4 ORDER BY 3, 4""", (runs,)).fetchall()
    table = defaultdict(dict)
    meta = {}
    for rid, status, started, platform, n, sources, kept, pending in per_run:
        table[rid][platform] = (n, sources, kept, pending)
        meta[rid] = (status, started)
    for rid in sorted(table, key=lambda r: meta[r][1]):
        status, started = meta[rid]
        parts = []
        for p in PLATFORMS:
            if p in table[rid]:
                n, s, kept, pending = table[rid][p]
                parts.append(f"{p} {n} posts/{s} src (kept {kept}, unlabelled {pending})")
            else:
                parts.append(f"{p} -")
        print(f"  {started:%m-%d %H:%M} {status:8s} " + "; ".join(parts))
    totals = Counter()
    for per_platform in table.values():
        for n, _sources, _kept, pending in per_platform.values():
            totals["posts"] += n
            totals["pending"] += pending
    print(f"  all observer runs: {totals['posts']} newly stored watch-only posts, {totals['pending']} still unlabelled")

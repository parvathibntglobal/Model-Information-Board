"""Account discovery: a FUNNEL that finds genuine accounts and communities posting real AI
work (PROPOSED, 2026-12-10; Reddit communities, the quality judge and publishing
2026-12-11).

    python scripts/run_account_discovery.py --plan
        queries, caps and the most a run spends; no network
    python scripts/run_account_discovery.py --dry-run
        searches and stage A/B counts; no database write, no lookup, no judge call
        (X quota IS spent)
    python scripts/run_account_discovery.py
        the run: searches, sightings, lookups, the qualify and score gates, the quality judge
    python scripts/run_account_discovery.py --publish
        the run, then the accounts that passed every gate are copied to the SHARED
        database (contract `publish.database_env`), and only those
    python scripts/run_account_discovery.py --publish-only
        no searches: only the copy to the shared database

LOCAL DATABASE ONLY while it is built (Parvathi, 2026-12-10): a full run refuses a
DATABASE_URL that is not this machine. No keyword post is stored (D1): posts are read
in memory, and only accounts, counts and labels are written. The stored backlog is
never read. Each run's log goes to logs/discovery-<run_id>.log (the transcript) and
var/discovery/<run_id>.jsonl (one JSON line per event), like the model fetch, and its
summary to `iai_discovery_run`, which Admin -> Account discovery lists.
Plan: ai-watch-account-discovery-plan.md; contract: contract/account_discovery.yaml.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import time
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect.config import settings  # noqa: E402
from collect.industry_ai import config as iai_config  # noqa: E402
from collect.industry_ai import discovery as disc  # noqa: E402

#: Where each run's JSON lines go, beside the model fetch's var/fetch/.
EVENTS_DIR = ROOT / "var" / "discovery"


class RunLog:
    """The transcript (printed and written to logs/discovery-<run_id>.log) and the
    event file (var/discovery/<run_id>.jsonl). A character the console cannot encode
    is escaped, never fatal (run_industry_ai.py `say`)."""

    def __init__(self, run_id: str | None):
        self.run_id = run_id
        self.text = self.events = None
        if run_id:
            from logging_setup import logs_dir

            d = logs_dir()
            d.mkdir(parents=True, exist_ok=True)
            self.text_path = d / f"discovery-{run_id}.log"
            EVENTS_DIR.mkdir(parents=True, exist_ok=True)
            self.events_path = EVENTS_DIR / f"{run_id}.jsonl"
            self.text = self.text_path.open("a", encoding="utf-8")
            self.events = self.events_path.open("a", encoding="utf-8")

    def say(self, line: str = "") -> None:
        try:
            print(line, flush=True)
        except UnicodeEncodeError:
            enc = sys.stdout.encoding or "ascii"
            print(line.encode(enc, "backslashreplace").decode(enc), flush=True)
        if self.text:
            self.text.write(f"{datetime.now(UTC):%H:%M:%S} {line}\n")
            self.text.flush()

    def event(self, kind: str, **data) -> None:
        if self.events:
            self.events.write(disc.as_json({"at": datetime.now(UTC), "event": kind, **data})
                              + "\n")
            self.events.flush()

    def close(self) -> None:
        for f in (self.text, self.events):
            if f:
                f.close()


def say_budget(dcfg: dict, platforms: tuple[str, ...], say) -> None:
    """THE MOST ONE RUN CAN SPEND, from the caps (every cap is checked before a request)."""
    ceil = disc.request_ceiling(dcfg, platforms=platforms)
    j = dcfg["judge"]
    say("\nBudget: the most one run can spend")
    x = sum(v for k, v in ceil.items() if k.startswith("x_"))
    for k, v in ceil.items():
        say(f"  {k:<24} at most {v} request(s)")
    if "x" in platforms:
        say(f"  X in all                 at most {x} request(s) = {x} RapidAPI quota unit(s) "
            "(a subscription quota, no per-request price)")
    if "reddit" in platforms:
        rd = sum(v for k, v in ceil.items() if k.startswith("reddit_"))
        say(f"  Reddit in all            at most {rd} request(s) on the RapidAPI Reddit "
            "subscription the board's harvest uses")
    if j["enabled"]:
        # The judge's price per call is not measured yet: the cap is the day's budget,
        # read across every machine's spend-ledger rows before each call.
        say(f"  Quality judge            {j['model']} on OpenRouter, one call per account "
            f"that passed every code check (up to {int(j['top_posts']) + int(j['sample_posts'])}"
            f" posts), at most {j['max_calls']} call(s), stopped at ${j['daily_budget_usd']} "
            "a day")
    else:
        say("  Quality judge            off (judge.enabled is false): $0")
    say("  Bluesky                  free (public search, profiles, starter packs, lists)")
    if "devto" in platforms:
        say("  dev.to                   free (public API)")


def say_plan(dcfg: dict, cfg, platforms: tuple[str, ...], say) -> None:
    planned = disc.plan(dcfg, cfg, platforms=platforms)
    s = dcfg["search"]
    say(f"\nSearches (plan only; nothing is requested): {len(planned)}")
    for arm in disc.ARMS:
        qs = disc.in_turn([p for p in planned if p.arm == arm])
        if not qs:
            continue
        pages = s["x_pages"] if arm.startswith("x") else 1
        say(f"  {arm}: {len(qs)} quer(ies) x {pages} page(s), cap "
            f"{s['max_requests'][arm]} request(s)")
        for p in qs:
            say(f"    {p.domain:<24} {p.query}")
    lk = dcfg["lookup"]
    say(f"\nLookups: up to {lk['max_accounts']} account(s) a run "
        f"({int(float(lk['random_share']) * 100)}% at random), each account's own posts "
        f"back {lk['lookback_days']} days; X {lk['x_pages']} page(s) plus "
        f"{lk['x_ai_pages']} page(s) of its AI posts, Bluesky "
        f"{lk['bluesky_pages']} page(s) an account, plus Bluesky profiles")


# ── the database: LOCAL ONLY ─────────────────────────────────────────────────────────


def local_dsn() -> str:
    from judge.writeguard import is_local

    dsn = settings().database_url
    if not dsn:
        raise SystemExit("DATABASE_URL is not set: point it at this machine's Postgres. "
                         "Nothing was requested.")
    if not is_local(dsn):
        raise SystemExit("refusing: DATABASE_URL is not this machine. Account discovery "
                         "runs on the local database only while it is built. Nothing was "
                         "requested.")
    return dsn


def missing_tables(conn) -> list[str]:
    want = ["iai_discovery_run", "iai_candidate", "iai_candidate_week", "iai_source",
            "iai_source_event", "iai_discovery_kind", "iai_discovery_rating", "iai_set_aside",
            "iai_sighting",
            "iai_referral"]
    have = {r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_name = ANY(%s)",
        (want,)).fetchall()}
    out = [t for t in want if t not in have]
    # The seventh migration adds a column, not a table: asked for by name.
    if "iai_sighting" in have and not conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_name = 'iai_sighting' "
            "AND column_name = 'post_ids'").fetchone():
        out.append("iai_sighting.post_ids")
    return out


def known_accounts(conn, cfg, dcfg: dict, now: datetime
                   ) -> tuple[set[tuple[str, str]], dict[str, set[str]], set[tuple[str, str]],
                              dict[tuple[str, str], datetime]]:
    """(ids already known, watched handles per platform, ids set aside as junk, ids that
    did not qualify -> when). Known = an AI Watch source (so a watched account is not
    found again), or a candidate a person already decided on. SET ASIDE as junk within
    `retention.candidate_days` is skipped, so it is not stored, looked up or sent to the judge
    again. One that DID NOT QUALIFY is skipped too, unless a search sees it again with
    real work after `lookup.recheck_days` (the caller decides that). A watched handle is
    matched by handle, since the contract's watch list holds handles, not ids."""
    ids, aside, unqualified = set(), set(), {}
    if conn is not None:
        rows = conn.execute(
            "SELECT platform, account_id, stage, set_aside_at FROM iai_set_aside "
            "WHERE set_aside_at >= %s",
            (now - timedelta(days=int(dcfg["retention"]["candidate_days"])),)).fetchall()
        aside = {(r[0], r[1]) for r in rows if r[2] != "qualify"}
        unqualified = {(r[0], r[1]): r[3] for r in rows if r[2] == "qualify"}
        ids |= {tuple(r) for r in conn.execute(
            "SELECT platform, account_id FROM iai_source").fetchall()}
        ids |= {tuple(r) for r in conn.execute(
            "SELECT platform, account_id FROM iai_candidate "
            "WHERE status IN ('approved', 'rejected', 'retired')").fetchall()}
    handles = {"x": {h.lower() for h in cfg.watch.get("x", [])},
               "bluesky": {h.lower() for h in cfg.watch.get("bluesky", [])}}
    # A SUBREDDIT THE BOARD ALREADY READS (its watch list, a domain's subreddits) is
    # known: discovery looks for communities it does not read yet (2026-12-11).
    ids |= {("reddit", name) for name in disc.known_subreddits(cfg)}
    # GENERIC AI SUBREDDITS are never looked up (`community.skip`, 2026-12-11).
    ids |= {("reddit", name) for name in dcfg["community"]["skip"]}
    return ids, handles, aside, unqualified


def write_set_aside(conn, run_id: str, stage: str, platform: str, account_id: str, *,
                    handle: str | None, domains, reasons: list[str], counts: dict) -> None:
    """One account SET ASIDE (Parvathi, 2026-12-11): its row in `iai_set_aside` with
    the reasons and the counts they were read from, and its candidate row removed (with
    its sightings and judge ratings) unless a person already decided on it.

    WHETHER THIS MACHINE HAD PUBLISHED IT is kept on the set-aside row (`counts.
    published`, review 2026-12-11): the candidate row goes, and `publish` must still
    know to remove the copy it made on the shared database - and only that copy."""
    was = conn.execute(
        "SELECT published_at IS NOT NULL FROM iai_candidate WHERE platform = %s AND "
        "account_id = %s", (platform, account_id)).fetchone()
    if was and was[0]:
        counts = {**counts, "published": True}
    # ITS SEARCH EVIDENCE GOES WITH IT (rework fix 22): the points and weekly counts that
    # queued it, so a few runs show which evidence levels lead to kept accounts.
    ev = conn.execute(
        "SELECT c.points, coalesce(sum(w.kept), 0), coalesce(sum(w.real_work), 0), "
        "coalesce(sum(w.strong), 0), count(DISTINCT w.week) FROM iai_candidate c LEFT JOIN "
        "iai_candidate_week w ON w.platform = c.platform AND w.account_id = c.account_id "
        "WHERE c.platform = %s AND c.account_id = %s GROUP BY c.points",
        (platform, account_id)).fetchone()
    if ev:
        counts = {**counts, "search_evidence": {
            "points": ev[0], "kept": int(ev[1]), "real_work": int(ev[2]),
            "strong": int(ev[3]), "weeks": int(ev[4])}}
    conn.execute(
        "INSERT INTO iai_set_aside (platform, account_id, handle, domains, stage, reasons, "
        "counts, run_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (platform, account_id) DO UPDATE SET handle = coalesce(EXCLUDED.handle, "
        "iai_set_aside.handle), domains = EXCLUDED.domains, stage = EXCLUDED.stage, "
        "reasons = EXCLUDED.reasons, run_id = EXCLUDED.run_id, set_aside_at = now(), "
        # A publication recorded earlier is never forgotten by a later set-aside.
        "counts = CASE WHEN coalesce((iai_set_aside.counts->>'published')::boolean, false) "
        "THEN EXCLUDED.counts || '{\"published\": true}'::jsonb ELSE EXCLUDED.counts END",
        (platform, account_id, handle, sorted(domains), stage, reasons,
         disc.as_json(counts), run_id))
    conn.execute("DELETE FROM iai_candidate WHERE platform = %s AND account_id = %s "
                 "AND status IN ('seen', 'looked_up')", (platform, account_id))


def watched_ids(items: dict, authors: dict, handles: dict[str, set[str]]) -> set:
    out = set()
    for it in items.values():
        who = disc.author_of(it)
        h = disc.handle_from(it, authors)
        if who and h and h.lower() in handles.get(it.platform, set()):
            out.add(who)
    return out


def write_sighted(conn, run_id: str, sighted: dict, week: str) -> None:
    """WATCHED authors (stage 2): one row a week in `iai_sighting` with this run's
    evidence - kept, real-work and strong posts, and its points - so a later week can
    queue it once its points (with these carried) reach the threshold. Never a
    candidate row. `points` is the WEEK's total, already this run's plus the week's
    earlier runs' under `evidence.weekly_cap` (`carried_points`); the post counts keep
    the higher of the week's runs."""
    for (platform, aid), c in sighted.items():
        e = c["evidence"]
        conn.execute(
            "INSERT INTO iai_sighting (platform, account_id, week, handle, domains, kept, "
            "run_id, real_work, strong, points, post_ids) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (platform, account_id, week) DO UPDATE "
            "SET handle = coalesce(EXCLUDED.handle, iai_sighting.handle), domains = "
            "(SELECT array_agg(DISTINCT d ORDER BY d) FROM unnest(iai_sighting.domains || "
            "EXCLUDED.domains) d), kept = greatest(iai_sighting.kept, EXCLUDED.kept), "
            "real_work = greatest(iai_sighting.real_work, EXCLUDED.real_work), "
            "strong = greatest(iai_sighting.strong, EXCLUDED.strong), "
            "points = EXCLUDED.points, post_ids = EXCLUDED.post_ids, "
            "run_id = EXCLUDED.run_id",
            (platform, aid, week, c["handle"],
             sorted(d for d, dd in c["domains"].items() if dd["kept"]),
             e["kept"], run_id, e["real_work"], e["strong"], e["points"],
             sorted(c.get("week_post_ids") or [])))


def _pairs(who: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    return [p for p, _ in who], [a for _, a in who]


def week_post_ids(conn, who: list[tuple[str, str]], week: str
                  ) -> dict[tuple[str, str], set[str]]:
    """The posts each author's points were already counted from this week."""
    if not who:
        return {}
    rows = conn.execute(
        "SELECT platform, account_id, post_ids FROM iai_sighting WHERE week = %s AND "
        "(platform, account_id) IN (SELECT * FROM unnest(%s::text[], %s::text[]))",
        (week, *_pairs(who))).fetchall()
    return {(r[0], r[1]): set(r[2] or []) for r in rows}


def carried_points(conn, who: list[tuple[str, str]], week: str, dcfg: dict
                   ) -> tuple[dict[tuple[str, str], float], dict[tuple[str, str], float]]:
    """Each author's stored evidence (stage 2): (its EARLIER WEEKS' points within
    `evidence.carry_weeks`, times `evidence.carry_factor`; THIS WEEK's points from the
    week's earlier runs, in full). Runs search only since the last run, so two runs in
    one week see different posts and their points add up, under the weekly cap."""
    if not who:
        return {}, {}
    ev = dcfg["evidence"]
    since = (datetime.fromisoformat(week) - timedelta(weeks=int(ev["carry_weeks"]))).date()
    rows = conn.execute(
        "SELECT platform, account_id, coalesce(sum(points) FILTER (WHERE week < %s), 0), "
        "coalesce(sum(points) FILTER (WHERE week = %s), 0) FROM iai_sighting WHERE "
        "week <= %s AND week >= %s AND (platform, account_id) IN (SELECT * FROM "
        "unnest(%s::text[], %s::text[])) GROUP BY 1, 2",
        (week, week, week, since, *_pairs(who))).fetchall()
    return ({(r[0], r[1]): float(r[2]) * float(ev["carry_factor"]) for r in rows},
            {(r[0], r[1]): float(r[3]) for r in rows})


def referral_counts(conn, who: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
    """Distinct confirmed accounts pointing to each author by a mention, a reply or a
    named subreddit (a pack or list member is a referral of its own, `promote_referred`)."""
    if not who:
        return {}
    rows = conn.execute(
        "SELECT platform, account_id, count(DISTINCT (by_platform, by_account_id)) FROM "
        "iai_referral WHERE NOT via = ANY(%s) AND (platform, account_id) IN (SELECT * FROM "
        "unnest(%s::text[], %s::text[])) GROUP BY 1, 2",
        (list(CURATED_VIA), *_pairs(who))).fetchall()
    return {(r[0], r[1]): int(r[2]) for r in rows}


def write_sightings(conn, run_id: str, cands: dict, week: str) -> None:
    """Each candidate this run saw: upserted, its STAGE B LABELS REPLACED by this run's
    (review, 2026-12-10: one run's "selling" stayed for good), its stage C labels kept.
    One sighting row per domain; selling is not on it (it is the account's, over every
    domain, and summing it over the rows counted it once per domain)."""
    for (platform, aid), c in cands.items():
        conn.execute(
            "INSERT INTO iai_candidate (platform, account_id, handle, domains, labels, "
            "account_created_at, first_seen_run, last_seen_run, points) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (platform, account_id) DO UPDATE SET "
            "handle = coalesce(EXCLUDED.handle, iai_candidate.handle), "
            "domains = (SELECT array_agg(DISTINCT d ORDER BY d) FROM "
            "unnest(iai_candidate.domains || EXCLUDED.domains) d), "
            "labels = (SELECT coalesce(array_agg(DISTINCT l ORDER BY l), '{}') FROM "
            "unnest(ARRAY(SELECT x FROM unnest(iai_candidate.labels) x "
            "WHERE NOT x = ANY(%s)) || EXCLUDED.labels) l), "
            "account_created_at = coalesce(iai_candidate.account_created_at, "
            "EXCLUDED.account_created_at), "
            "last_seen_run = EXCLUDED.last_seen_run, last_seen_at = now(), "
            # ITS EVIDENCE POINTS (stage 2): the lookup queue's order.
            "points = EXCLUDED.points",
            (platform, aid, c["handle"], sorted(c["domains"]), c["labels"], c["created_at"],
             run_id, run_id, (c.get("evidence") or {}).get("total"),
             list(disc.STAGE_B_LABELS)))
        for d, dd in c["domains"].items():
            conn.execute(
                "INSERT INTO iai_candidate_week (run_id, platform, account_id, domain, week, "
                "returned, kept, priority, first_hand, real_work, strong) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (run_id, platform, aid, d, week, dd["returned"], dd["kept"], dd["priority"],
                 dd.get("first_hand", 0), dd.get("real_work", 0), dd.get("strong", 0)))


def search_since(conn, dcfg: dict, now: datetime, run_id: str,
                 platforms) -> dict[str, datetime]:
    """THE SEARCH WINDOW (rework fix 2), PER PLATFORM: since the last finished run in
    which THAT platform's searches ran (`counts.searched`), less
    `search.window_overlap_hours`, never further back than `search.window_days`. A run
    where a platform was skipped or stopped (X down) does not move its window on, so
    no post from the gap is missed. A run before `searched` was recorded counts for
    none: the window then reaches back `window_days`."""
    s = dcfg["search"]
    floor = now - timedelta(days=int(s["window_days"]))
    out = {}
    for p in platforms:
        last = conn.execute(
            "SELECT max(started_at) FROM iai_discovery_run WHERE status = 'finished' "
            "AND id <> %s AND counts->'searched' ? %s", (run_id, p)).fetchone()[0]
        out[p] = floor if last is None else max(
            floor, last - timedelta(hours=float(s["window_overlap_hours"])))
    return out


def retired_queries(conn, dcfg: dict, run_id: str) -> set[str]:
    """SEARCHES THAT LEAD NOWHERE (the feedback loop): a search that was asked in each of
    the last `search.retire_after_runs` finished runs that recorded what it led to, and
    in none of them found an account that is kept by the judge or earning evidence
    points (`kept`, `watched`). A RETIRED SEARCH STAYS RETIRED: the last finished run's
    `counts.retired` is carried forward, since a retired search is not asked and so
    could never again show `n` runs of asking."""
    n = int(dcfg["search"]["retire_after_runs"])
    if n <= 0:
        return set()
    rows = conn.execute(
        "SELECT queries, counts->'retired' FROM iai_discovery_run WHERE status = "
        "'finished' AND id <> %s AND counts ? 'judge_decided' ORDER BY started_at DESC "
        "LIMIT %s", (run_id, n)).fetchall()
    carried = set(rows[0][1] or []) if rows else set()
    if len(rows) < n:
        return carried
    seen: dict[str, list[int]] = {}
    for qs, _ in rows:
        for q in qs or []:
            if q.get("status") == "ok" and "kept" in q:
                seen.setdefault(q["key"], []).append(int(q["kept"]) + int(q.get("watched", 0)))
    return carried | {k for k, v in seen.items() if len(v) == n and not any(v)}


def profile_step(conn, run_id: str, queue: list[dict], bsky, dcfg: dict, now: datetime,
                 log: RunLog) -> tuple[list[dict], Counter]:
    """STAGE 3 FOR BLUESKY (the rework): the queued Bluesky accounts' profiles are read
    first (getProfiles, free, in batches; at most four times the run's lookups, highest
    points first), before any of their posts. A profile label (`profile_check`) puts an
    account last in the lookup order; one in `set_aside.profile` sets it aside here,
    unless it was kept or verified before (fix 19: those are only labelled). X reads the
    profile on its lookup's first page (`disc.lookup`); dev.to has none."""
    out = Counter()
    bl = sorted((r for r in queue if r["platform"] == "bluesky"),
                key=lambda r: -float(r.get("useful") or 0))
    bl = bl[: 4 * int(dcfg["lookup"]["max_accounts"]["bluesky"])]
    if not bl:
        return queue, out
    profs, _, _ = bsky.profiles([r["account_id"] for r in bl])
    out["read"] = len(profs)
    drop = set()
    for r in bl:
        prof = profs.get(r["account_id"])
        if prof is None:
            continue
        made = disc.when_of(prof.get("created_at"))
        labels, aside = disc.profile_check(prof, r.get("handle"),
                                           (now - made).days if made else None, dcfg)
        r["profile_labels"] = labels
        if aside and not r.get("was_qualified"):
            write_set_aside(conn, run_id, "profile", "bluesky", r["account_id"],
                            handle=r["handle"], domains=r["domains"], reasons=aside,
                            counts={"profile_labels": labels})
            drop.add(r["account_id"])
            out["set_aside"] += 1
            log.event("set_aside", stage="profile", platform="bluesky",
                      account_id=r["account_id"], handle=r["handle"], reasons=aside)
        elif labels:
            r["labelled"] = True
            out["labelled"] += 1
    conn.commit()
    return [r for r in queue if not (r["platform"] == "bluesky"
                                     and r["account_id"] in drop)], out


def requeue_floor_failures(conn, dcfg: dict, run_id: str) -> int:
    """WITH `qualify.judge_decides` (2026-12-11): an account that did not qualify on the
    floors alone (`discovery.FLOOR_REASONS`) under the earlier rules is queued again,
    with the points its search evidence had, so it is looked up and judged. Its
    set-aside row goes. One that failed a junk or account-level check stays set aside.
    Run every run: once requeued, a later failure under these rules is never floors
    alone, so nothing is requeued twice."""
    if not dcfg["qualify"]["judge_decides"]:
        return 0
    rows = conn.execute(
        "SELECT platform, account_id, handle, domains, "
        "(counts->'search_evidence'->>'points')::real FROM iai_set_aside "
        "WHERE stage = 'qualify' AND reasons <@ %s::text[] AND handle IS NOT NULL",
        (sorted(disc.FLOOR_REASONS),)).fetchall()
    for platform, aid, handle, domains, points in rows:
        conn.execute(
            "INSERT INTO iai_candidate (platform, account_id, handle, domains, "
            "first_seen_run, last_seen_run, points) VALUES (%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (platform, account_id) DO NOTHING",
            (platform, aid, handle, list(domains or []), run_id, run_id, points))
        conn.execute("DELETE FROM iai_set_aside WHERE platform = %s AND account_id = %s",
                     (platform, aid))
    return len(rows)


def lookup_queue(conn, dcfg: dict, now: datetime) -> list[dict]:
    """Queued accounts not looked up within `lookup.recheck_days`, with the counts the
    lookup order reads (real-work posts, kept posts, weeks). An account with no handle
    cannot be searched by handle, so it is not queued (it would take a lookup place and
    make no request)."""
    since = now - timedelta(days=int(dcfg["lookup"]["recheck_days"]))
    rows = conn.execute(
        # LABELLED = a search-stage or profile label (looked up last); a lookup or
        # judge label (lookup_failed, judge_dip...) never pushes a retry back.
        "SELECT c.platform, c.account_id, c.handle, c.domains, c.labels && %s::text[], "
        "count(DISTINCT w.week), coalesce(sum(w.kept), 0), "
        "coalesce(sum(w.priority + w.first_hand), 0), c.labels, "
        # KEPT BEFORE = kept by the quality judge (or verified by a person): a recheck
        # that fails moves it to Needs recheck, never sets it aside.
        "(c.status = 'looked_up' AND coalesce((c.inputs->'judge'->>'kept')::boolean, false)) "
        " OR c.status = 'approved', "
        # REFERRALS (2026-12-11): distinct confirmed accounts, packs and lists pointing to
        # it. They count with real work in the queue's order.
        "(SELECT count(DISTINCT (f.by_platform, f.by_account_id)) FROM iai_referral f "
        " WHERE f.platform = c.platform AND f.account_id = c.account_id), "
        # ONLY A PACK OR LIST NAMED IT (2026-12-11): no mention or reply by a confirmed
        # account. With no search sighting either, it is looked up after the accounts
        # searches found (the first run: 0 of the pack members looked up qualified).
        "coalesce((SELECT bool_and(f.via IN ('starter_pack', 'list')) FROM iai_referral f "
        " WHERE f.platform = c.platform AND f.account_id = c.account_id), false), "
        # ITS EVIDENCE POINTS (stage 2) order the queue; its status, so a VERIFIED account
        # is rechecked too (rework fix 19) and never set aside by a recheck.
        "coalesce(c.points, 0), c.status, "
        "coalesce((c.inputs->'judge'->>'fails')::int, 0), (c.inputs->'judge'->>'rating')::int "
        "FROM iai_candidate c LEFT JOIN iai_candidate_week w "
        "ON w.platform = c.platform AND w.account_id = c.account_id "
        "WHERE c.status IN ('seen', 'looked_up', 'approved') AND c.handle IS NOT NULL "
        "AND (c.looked_up_at IS NULL OR c.looked_up_at < %s "
        # QUALIFIED BEFORE THE REWORK and never rated by the quality judge: due now, so
        # it is judged rather than left hidden as awaiting the judge for 30 days.
        " OR (c.status = 'looked_up' AND c.inputs ? 'qualified' AND NOT c.inputs ? 'judge') "
        # HELD AS "WEEKS NOT ALL READ" and never rated: with `qualify.judge_decides` weeks
        # are a signal, not a floor, so it is looked up and judged now (2026-12-11).
        " OR (%s AND 'weeks_unread' = ANY(c.labels) AND NOT c.inputs ? 'judge')) "
        "GROUP BY c.platform, c.account_id",
        (list(disc.STAGE_B_LABELS) + list(disc.PROFILE_LABELS), since,
         bool(dcfg["qualify"]["judge_decides"]))).fetchall()
    return [{"platform": r[0], "account_id": r[1], "handle": r[2], "domains": list(r[3]),
             "labelled": r[4], "weeks_seen": r[5], "kept": int(r[6]),
             "useful": float(r[12]), "referrals": int(r[10]),
             "curated_only": bool(r[11]) and int(r[5]) == 0,
             "labels": list(r[8]), "was_qualified": bool(r[9]), "status": r[13],
             "judge_fails": int(r[14]), "judge_rating": r[15]} for r in rows]


def write_lookups(conn, run_id: str, picked: dict, looked: dict, results: dict, dcfg: dict,
                  now: datetime, log: RunLog, cfg=None, is_bot=None
                  ) -> tuple[list[dict], Counter, Counter]:
    """Stage C per account: inputs, labels and sample links onto its candidate row.

    A `not_run` lookup (no request made: the cap, a failing provider, no handle) is
    LEFT AS IT WAS (review, 2026-12-10): it stays `seen` and is queued again next run,
    rather than being marked looked up for `recheck_days` with nothing read. A `failed`
    lookup (a request the provider failed) is labelled and also asked again next run.

    THE GATE (2026-12-11): after the junk checks, `disc.qualify` decides whether the
    account is a genuine account with real posts. One that does not qualify is set
    aside (stage `qualify`, with its reasons) and its candidate row removed; only a
    QUALIFIED account is kept, and only its on-topic original posts in the domains it
    qualifies in go to the judge.

    Returns (accounts for the judge, label counts, lookup results, qualified id -> how it
    qualified in each domain, reasons it did not qualify). Each account for the judge
    carries its best posts and a random sample of its other own posts
    (`discovery.judge_posts`), from this run's lookup only."""
    judge_accounts, labels_n, states = [], Counter(), Counter()
    qualified, not_why = {}, Counter()
    for platform, rows in picked.items():
        for r in rows:
            who = (platform, r["account_id"])
            got = looked.get(who, {"items": [], "status": "not_run", "detail": "not asked"})
            states[got["status"]] += 1
            log.event("lookup", platform=platform, account_id=r["account_id"],
                      handle=r["handle"], picked=r.get("picked"), status=got["status"],
                      detail=got.get("detail"))
            if got["status"] == "not_run":
                continue
            if got["status"] == "failed":
                # A REQUEST WAS MADE AND THE PROVIDER FAILED IT (an outage, a 5xx): said on
                # the row (`lookup_status`, the `lookup_failed` label) but NOT marked
                # looked up, so the next run asks again rather than waiting
                # `recheck_days` with nothing read (review, 2026-12-10).
                conn.execute(
                    "UPDATE iai_candidate SET lookup_status = 'failed', lookup_run = %s, "
                    "labels = (SELECT array_agg(DISTINCT l ORDER BY l) FROM "
                    "unnest(labels || '{lookup_failed}'::text[]) l) "
                    "WHERE platform = %s AND account_id = %s",
                    (run_id, platform, r["account_id"]))
                labels_n["lookup_failed"] += 1
                continue
            created = got.get("created_at")
            kept_before = bool(r.get("was_qualified"))
            # STAGE 3 ON X (rework fix 6): the profile check ran on the lookup's first
            # page; one it sets aside never had its AI-posts page read. A kept or
            # verified account is never set aside by a recheck (fix 19): it is labelled.
            if got.get("profile_aside") and not kept_before:
                write_set_aside(conn, run_id, "profile", platform, r["account_id"],
                                handle=r["handle"], domains=r["domains"],
                                reasons=got["profile_aside"],
                                counts={"profile_labels": got.get("profile_labels")})
                states["set_aside_profile"] += 1
                log.event("set_aside", stage="profile", platform=platform,
                          account_id=r["account_id"], handle=r["handle"],
                          reasons=got["profile_aside"])
                continue
            inputs, labels, sample = disc.account_inputs(
                got["items"], results, domains=r["domains"], dcfg=dcfg, created_at=created,
                lookup_status=got["status"], truncated=got.get("truncated"), now=now,
                cfg=cfg, profile=got.get("profile"), platform=platform, handle=r["handle"],
                is_bot=is_bot, share_ids=got.get("share_ids"))
            inputs["picked"] = r.get("picked")
            inputs["other_authors"] = got.get("other_authors", 0)
            labels_n.update(labels)
            why = disc.lookup_set_aside(labels, dcfg)
            ok, why_not, routes = ([], [], {}) if why else disc.qualify(
                inputs, r.get("labels") or [], dcfg)
            gate_ok, gate = (False, {}) if (why or not ok) else disc.score_gate(inputs, ok, dcfg)
            if ok and not gate_ok and not why:
                why_not = ["below_score_gate"]
            # WHAT THE JUDGE WOULD READ (stage 5): its best posts and a random sample of
            # its other own posts, this run's, dated, each through the code checks.
            posts = []
            if ok and gate_ok and not why:
                bio = ((inputs.get("profile") or {}).get("bio_domain_terms") or {})
                posts = disc.judge_posts(
                    got["items"], results, ok, dcfg, seed=f"{run_id}:{platform}:{r['account_id']}",
                    cfg=cfg, is_bot=is_bot, bio_ok=any(bio.get(d) for d in ok))
                if len(posts) < int(dcfg["judge"]["min_posts"]):
                    why_not = ["too_little_to_judge"]
            failed_now = bool(why) or not ok or not gate_ok or bool(why_not)
            # WEEKS UNREAD ONCE, NOT FOREVER (review, 2026-12-11): an account already
            # labelled `weeks_unread` by its last recheck is judged this time on the posts
            # read, so one always cut off short of the weeks never waits for good.
            unread_again = "weeks_unread" in (r.get("labels") or [])
            keep_as = ("weeks_unread" if not why and why_not == ["too_few_weeks_read"]
                       and not unread_again
                       else "went_quiet" if failed_now and kept_before else None)
            if keep_as:
                # KEPT, NOT SET ASIDE. `weeks_unread`: a cut-off lookup whose only failure is
                # weeks it could not read - unknown, not a fail (rule 6); asked again after
                # `lookup.recheck_days`. `went_quiet` (Needs recheck): kept or verified
                # before and failing now - by junk, the floor, the score gate or too few
                # posts; its earlier counts and the judge's last rating stay, the recheck
                # beside them. Not sent to the judge this run.
                reasons = why or why_not
                recheck = {"recheck": {"run": run_id, "at": now.isoformat(),
                                       "reasons": reasons, "account": inputs["account"]}}
                conn.execute(
                    "UPDATE iai_candidate SET inputs = CASE WHEN %s THEN coalesce(inputs, "
                    "'{}'::jsonb) || %s::jsonb ELSE %s::jsonb END, looked_up_at = now(), "
                    "lookup_run = %s, lookup_status = %s, "
                    "account_created_at = coalesce(account_created_at, %s), "
                    "labels = (SELECT coalesce(array_agg(DISTINCT l ORDER BY l), '{}') FROM "
                    "unnest(ARRAY(SELECT x FROM unnest(labels) x WHERE x = ANY(%s)) || "
                    "%s::text[]) l) WHERE platform = %s AND account_id = %s",
                    (kept_before, json.dumps(recheck),
                     json.dumps({**inputs, **recheck}), run_id, got["status"], created,
                     list(disc.STAGE_B_LABELS), [*labels, keep_as], platform,
                     r["account_id"]))
                states[keep_as] += 1
                not_why.update(reasons)
                log.event(keep_as, platform=platform, account_id=r["account_id"],
                          handle=r["handle"], reasons=reasons)
                continue
            if why:
                # SET ASIDE after its lookup (2026-12-11): junk, never sent to the judge.
                write_set_aside(conn, run_id, "lookup", platform, r["account_id"],
                                handle=r["handle"], domains=r["domains"], reasons=why,
                                counts={**inputs, "labels": labels})
                states["set_aside"] += 1
                log.event("set_aside", stage="lookup", platform=platform,
                          account_id=r["account_id"], handle=r["handle"], reasons=why,
                          posts=inputs["account"]["posts"], kept=inputs["account"]["kept"])
                continue
            if failed_now:
                stage = "judge" if why_not == ["too_little_to_judge"] else "qualify"
                write_set_aside(conn, run_id, stage, platform, r["account_id"],
                                handle=r["handle"], domains=r["domains"], reasons=why_not,
                                counts={**inputs, "labels": labels, "gate": gate})
                states["not_qualified"] += 1
                not_why.update(why_not)
                log.event("not_qualified", platform=platform, account_id=r["account_id"],
                          handle=r["handle"], reasons=why_not,
                          originals=inputs["account"]["originals"],
                          on_topic={d: v["on_topic"] for d, v in inputs["domains"].items()},
                          gate=gate)
                continue
            inputs["qualified"] = ok
            inputs["qualified_by"] = routes
            inputs["gate"] = gate
            qualified[(platform, r["account_id"])] = routes
            states["qualified"] += 1
            # A qualifying account that did not qualify before leaves the set-aside list.
            conn.execute("DELETE FROM iai_set_aside WHERE platform = %s AND account_id = %s",
                         (platform, r["account_id"]))
            conn.execute(
                "UPDATE iai_candidate SET status = CASE WHEN status = 'seen' THEN 'looked_up' "
                "ELSE status END, "
                # The industries its own posts name join its searches' (2026-12-11).
                "domains = (SELECT array_agg(DISTINCT d ORDER BY d) FROM "
                "unnest(domains || %s::text[]) d), "
                # The judge's last answer stays until this run's is in, so a kept account
                # the judge cannot reach this run stays kept (and published).
                "inputs = CASE WHEN inputs ? 'judge' THEN %s::jsonb || "
                "jsonb_build_object('judge', inputs->'judge') ELSE %s::jsonb END, "
                "sample_links = %s, looked_up_at = now(), "
                # SEEN, by its own posts: retention counts from here too (review,
                # 2026-12-11), so an account that keeps qualifying is never expired for
                # not turning up in a week's keyword search.
                "last_seen_at = now(), "
                "lookup_run = %s, lookup_status = %s, "
                "account_created_at = coalesce(account_created_at, %s), "
                "labels = (SELECT coalesce(array_agg(DISTINCT l ORDER BY l), '{}') FROM "
                "unnest(ARRAY(SELECT x FROM unnest(labels) x WHERE x = ANY(%s)) || %s::text[]) l) "
                "WHERE platform = %s AND account_id = %s",
                (list(r["domains"]), json.dumps(inputs), json.dumps(inputs), sample, run_id,
                 got["status"], created, list(disc.STAGE_B_LABELS), labels, platform,
                 r["account_id"]))
            log.event("stage_c", platform=platform, account_id=r["account_id"], labels=labels,
                      posts=inputs["account"]["posts"], kept=inputs["account"]["kept"],
                      truncated=got.get("truncated"), gate=gate)
            names = [cfg.domains[d].name if cfg is not None and d in cfg.domains else d
                     for d in ok]
            judge_accounts.append({
                # THE JUDGE'S QUEUE ORDER (`score.gate.drop: false`): the best gate total
                # over its industries, then its evidence points.
                "order": (max((g["total"] for g in gate.values()), default=0),
                          float(r.get("useful", 0))),
                "platform": platform, "account_id": r["account_id"], "routes": routes,
                "industries": names, "posts": posts, "kept_before": kept_before,
                # WHAT THE JUDGE IS TOLD about the account (2026-12-11): its followers,
                # engagement and links to its own sites, and its bio.
                "facts": disc.account_facts(got["items"], r["handle"], inputs.get("profile"),
                                            inputs["account"]),
                "bio": (inputs.get("profile") or {}).get("bio"),
                "prev_rating": r.get("judge_rating"), "prev_fails": r.get("judge_fails", 0)})
    return judge_accounts, labels_n, states, qualified, not_why


def retention(conn, dcfg: dict, now: datetime) -> dict:
    r = dcfg["retention"]
    weeks = conn.execute(
        "DELETE FROM iai_candidate_week WHERE week < %s",
        ((now - timedelta(weeks=int(r["sighting_weeks"]))).date(),)).rowcount
    cut = now - timedelta(days=int(r["candidate_days"]))
    # AN EXPIRED ACCOUNT THAT WAS PUBLISHED is recorded as set aside (went quiet), so the
    # next publish removes it from the shared database too (review, 2026-12-11).
    conn.execute(
        "INSERT INTO iai_set_aside (platform, account_id, handle, domains, stage, reasons, "
        "counts, run_id) SELECT platform, account_id, handle, domains, 'qualify', "
        "ARRAY['went_quiet'], jsonb_build_object('expired', true, 'published', true, "
        "'last_seen_at', last_seen_at), coalesce(lookup_run, last_seen_run) FROM iai_candidate "
        "WHERE status IN ('seen', 'looked_up') AND last_seen_at < %s "
        "AND published_at IS NOT NULL ON CONFLICT (platform, account_id) DO NOTHING", (cut,))
    cands = conn.execute(
        "DELETE FROM iai_candidate WHERE status IN ('seen', 'looked_up') "
        "AND last_seen_at < %s", (cut,)).rowcount
    aside = conn.execute(
        "DELETE FROM iai_set_aside WHERE set_aside_at < %s",
        (now - timedelta(days=int(r["candidate_days"])),)).rowcount
    sighted = conn.execute(
        "DELETE FROM iai_sighting WHERE week < %s",
        ((now - timedelta(weeks=int(r["sighting_weeks"]))).date(),)).rowcount
    # A RATING with neither a candidate nor a set-aside row left is removed with them
    # (the ratings table has no foreign key since 20261216T1200).
    conn.execute(
        "DELETE FROM iai_discovery_rating d WHERE NOT EXISTS (SELECT 1 FROM iai_candidate c "
        "WHERE c.platform = d.platform AND c.account_id = d.account_id) AND NOT EXISTS "
        "(SELECT 1 FROM iai_set_aside s WHERE s.platform = d.platform "
        "AND s.account_id = d.account_id)")
    return {"sighting_rows": weeks + sighted, "candidates": cands, "set_aside": aside}


def confirm_with_judge(conn, run_id: str, accounts: list[dict], results: dict, dcfg: dict,
                       log: RunLog, *, judge_ran: bool) -> Counter:
    """THE QUALITY JUDGE'S DECISION (the rework's stage 5), for each account sent to it:

      kept        rated at least `judge.keep_min_rating`: `inputs.judge.kept`, filed under
                  its category; the only accounts `--publish` copies;
      set aside   a NEW account rated under the bar: stage `judge`, with its reason;
      dip         a KEPT or VERIFIED account rated under the bar is moved to Needs recheck
                  (`went_quiet`) only after `judge.drop.fails_in_a_row` such ratings in a
                  row or a fall of at least `judge.drop.points` (rework fix 20);
                  otherwise it stays kept, labelled `judge_dip`; never set aside;
      awaiting    the judge did not answer (failed, refused, an invalid answer, or not
                  asked: budget, time, --no-judge): labelled `awaiting_judge`, its last
                  verdict kept; looked up again next run only when the judge was tried and
                  it has waited at most `judge.max_waits` times.
    Returns counts by outcome."""
    jd = dcfg["judge"]
    bar = int(jd["keep_min_rating"])
    out = Counter()
    for a in accounts:
        who = (a["platform"], a["account_id"])
        res = results.get(who) or {"state": "not_asked"}
        prev = conn.execute("SELECT inputs->'judge' FROM iai_candidate WHERE platform = %s "
                            "AND account_id = %s", who).fetchone()
        prev = (prev[0] if prev else None) or {}
        base = {"run": run_id, "at": datetime.now(UTC).isoformat()}
        if res["state"] != "answered":
            waits = int(prev.get("waits") or 0) + 1
            again = judge_ran and waits <= int(jd["max_waits"])
            judge = {**prev, "waits": waits, "last_state": res["state"],
                     "last_detail": res.get("detail")}
            conn.execute(
                "UPDATE iai_candidate SET inputs = inputs || %s::jsonb, "
                "looked_up_at = CASE WHEN %s THEN NULL ELSE looked_up_at END, "
                "labels = (SELECT array_agg(DISTINCT l ORDER BY l) FROM "
                "unnest(labels || '{awaiting_judge}'::text[]) l) "
                "WHERE platform = %s AND account_id = %s",
                (json.dumps({"judge": judge}), again, *who))
            out["awaiting_judge"] += 1
            log.event("awaiting_judge", platform=who[0], account_id=who[1],
                      state=res["state"], detail=res.get("detail"), waits=waits)
            continue
        rating = int(res["rating"])
        verdict = {**base, "rating": rating, "category": res["category"],
                   "category_2": res.get("category_2"), "quotes": res.get("quotes") or [],
                   "reason": res.get("reason"), "waits": 0}
        if rating >= bar:
            conn.execute(
                "UPDATE iai_candidate SET inputs = inputs || %s::jsonb, labels = "
                "(SELECT coalesce(array_agg(DISTINCT l ORDER BY l), '{}') FROM unnest(labels) l "
                "WHERE l NOT IN ('awaiting_judge', 'judge_dip', 'went_quiet')) "
                "WHERE platform = %s AND account_id = %s",
                (json.dumps({"judge": {**verdict, "kept": True, "fails": 0}}), *who))
            out["kept"] += 1
            out[f"category:{res['category']}"] += 1
            log.event("judge_kept", platform=who[0], account_id=who[1], rating=rating,
                      category=res["category"])
        elif a["kept_before"]:
            fails = int(a.get("prev_fails") or 0) + 1
            fell = (a.get("prev_rating") is not None
                    and int(a["prev_rating"]) - rating >= int(jd["drop"]["points"]))
            needs = fails >= int(jd["drop"]["fails_in_a_row"]) or fell
            label = "went_quiet" if needs else "judge_dip"
            conn.execute(
                "UPDATE iai_candidate SET inputs = inputs || %s::jsonb, labels = "
                "(SELECT array_agg(DISTINCT l ORDER BY l) FROM unnest(labels || %s::text[]) l) "
                "WHERE platform = %s AND account_id = %s",
                (json.dumps({"judge": {**verdict, "kept": True, "fails": fails}}), [label],
                 *who))
            out[label] += 1
            log.event(label, platform=who[0], account_id=who[1], rating=rating, fails=fails)
        else:
            row = conn.execute("SELECT handle, domains FROM iai_candidate WHERE platform = %s "
                               "AND account_id = %s", who).fetchone()
            write_set_aside(conn, run_id, "judge", who[0], who[1],
                            handle=row[0] if row else None,
                            domains=list(row[1]) if row else [],
                            reasons=[f"judge_rating:{rating}"],
                            counts={"judge": verdict, "routes": a["routes"]})
            out["set_aside"] += 1
            out[f"rating:{rating}"] += 1
            log.event("set_aside", stage="judge", platform=who[0], account_id=who[1],
                      rating=rating, reason=res.get("reason"))
    return out


# ── the snowball, starter packs and lists: referrals ─────────────────────────────────

CURATED_VIA = ("starter_pack", "list")


def write_referrals(conn, run_id: str, rows: list[tuple]) -> int:
    """`rows`: (platform, account_id, handle, via, ref, by_platform, by_account_id,
    domains). Kept once per (candidate, via, ref)."""
    n = 0
    for r in rows:
        n += conn.execute(
            "INSERT INTO iai_referral (platform, account_id, handle, via, ref, by_platform, "
            "by_account_id, domains, run_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (platform, account_id, via, ref) DO NOTHING",
            (*r[:7], sorted(r[7]), run_id)).rowcount
    return n


def promote_referred(conn, run_id: str, dcfg: dict, known: set, bsky, log: RunLog, *,
                     watched: dict[str, set[str]], limit: int, curated_limit: int) -> Counter:
    """REFERRED ACCOUNTS JOIN THE QUEUE (2026-12-11): a member of a starter pack or a
    curated list, or one pointed to by at least `snowball.min_referrers` different
    confirmed accounts; never one already a candidate, known, set aside, or on AI
    Watch's watch list (`watched`: handles per platform, lower case; review
    2026-12-11); at most `limit` (what is left of `snowball.max_new_per_run` this run),
    counted AFTER the ones whose handle cannot be read are left out, so they never
    take the places. A Bluesky account named only by its DID gets its handle from
    getProfiles (free); one whose handle cannot be read waits."""
    sb = dcfg["snowball"]
    if limit <= 0:
        return Counter()
    rows = conn.execute(
        "SELECT f.platform, f.account_id, max(f.handle), "
        "(SELECT array_agg(DISTINCT d) FROM iai_referral g, unnest(g.domains) d WHERE "
        " g.platform = f.platform AND g.account_id = f.account_id), "
        "count(DISTINCT (f.by_platform, f.by_account_id)), bool_or(f.via = ANY(%s)), "
        # Confirmed accounts pointing to it by a mention, a reply or a named subreddit.
        "count(DISTINCT (f.by_platform, f.by_account_id)) FILTER (WHERE NOT f.via = ANY(%s)) "
        "FROM iai_referral f WHERE NOT EXISTS (SELECT 1 FROM iai_candidate c WHERE "
        "c.platform = f.platform AND c.account_id = f.account_id) AND NOT EXISTS ("
        "SELECT 1 FROM iai_set_aside a WHERE a.platform = f.platform AND "
        "a.account_id = f.account_id) GROUP BY f.platform, f.account_id",
        (list(CURATED_VIA), list(CURATED_VIA))).fetchall()
    want = [r for r in rows if (r[0], r[1]) not in known
            and (r[5] or int(r[4]) >= int(sb["min_referrers"]))]

    def curated(r) -> bool:
        """Queued ONLY because a pack or list named it (2026-12-11)."""
        return int(r[6]) < int(sb["min_referrers"])

    # Pointed to by confirmed accounts first; pack and list members after, under their
    # own cap `snowball.max_curated_per_run` (the first run: 0 of them qualified).
    want.sort(key=lambda r: (curated(r), -int(r[4]), r[0], r[1]))
    handles = {(r[0], r[1]): r[2] for r in want}
    # Handles are read for at most a few times the places, in order, so one run never
    # asks for thousands of profiles.
    dids = [r[1] for r in want[: 4 * limit] if r[0] == "bluesky" and not r[2]]
    if dids and bsky is not None:
        profs, _, _ = bsky.profiles(dids)
        for did, prof in profs.items():
            handles[("bluesky", did)] = prof.get("handle")
    out = Counter()
    for r in want:
        if sum(v for k, v in out.items() if k.startswith("queued:")) >= limit:
            break
        if curated(r) and out["curated_queued"] >= curated_limit:
            out["curated_over_cap"] += 1
            continue
        h = handles.get((r[0], r[1]))
        if not h:
            out["no_handle"] += 1
            continue
        if h.lower().lstrip("@") in watched.get(r[0], set()):
            out["watched"] += 1
            continue
        conn.execute(
            "INSERT INTO iai_candidate (platform, account_id, handle, domains, first_seen_run, "
            "last_seen_run) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (r[0], r[1], h, sorted(r[3] or []), run_id, run_id))
        out[f"queued:{r[0]}"] += 1
        out["curated_queued"] += curated(r)
        log.event("referred", platform=r[0], account_id=r[1], handle=h, referrers=int(r[4]),
                  curated_only=curated(r))
    return out


def snowball_rows(confirmed: dict, looked: dict) -> list[tuple]:
    """Referral rows from CONFIRMED accounts' own posts read at their lookup: whom they
    mention or reply to, and the subreddits a community's posts name."""
    out = []
    for who, domains in confirmed.items():
        for platform, aid, handle, via, post_id in (looked.get(who) or {}).get("refs") or []:
            out.append((platform, aid, handle, via, f"{who[0]}:{post_id}", who[0], who[1],
                        domains))
    return out


def curated_rows(bsky, dcfg: dict, *, confirmed: dict | None, log: RunLog) -> list[tuple]:
    """Referral rows from BLUESKY STARTER PACKS found by each industry's names
    (`search.starter_packs`), or - with `confirmed` - from the curated lists the
    confirmed Bluesky accounts made. Free; at most `max_packs` packs or lists a run,
    `max_members` members each."""
    sp = dcfg["search"]["starter_packs"]
    budget, out = int(sp["max_packs"]), []
    if confirmed is None:
        seen = set()
        for d, queries in sp["queries"].items():
            for q in queries:
                if budget <= 0:
                    break   # no request once the packs a run reads are read
                for pack in bsky.starter_packs(q, budget):
                    if budget <= 0 or pack["uri"] in seen:
                        continue
                    seen.add(pack["uri"])
                    budget -= 1
                    for m in bsky.list_members(pack["list"], int(sp["max_members"])):
                        out.append(("bluesky", m["did"], m.get("handle"), "starter_pack",
                                    pack["uri"], "bluesky", pack["creator"], [d]))
    else:
        for (platform, did), domains in confirmed.items():
            if platform != "bluesky" or budget <= 0:
                continue
            for lst in bsky.curated_lists(did):
                if budget <= 0:
                    break
                budget -= 1
                for m in bsky.list_members(lst, int(sp["max_members"])):
                    if m["did"] != did:
                        out.append(("bluesky", m["did"], m.get("handle"), "list", lst,
                                    "bluesky", did, domains))
    log.event("curated", lists=int(sp["max_packs"]) - budget, members=len(out),
              from_confirmed=confirmed is not None)
    return out


def mark_same_person(conn, log: RunLog) -> int:
    """ONE PERSON ON TWO PLATFORMS COUNTS ONCE (2026-12-11): among QUALIFIED accounts (it
    runs BEFORE the judge, rework fix 12, so the other account costs no call), the one
    with more real work is kept; each other one is labelled `same_person` (with
    `inputs.same_as`), never sent to the judge and never published. Returns how many
    were labelled."""
    rows = conn.execute(
        "SELECT platform, account_id, handle, inputs->'profile'->>'bio', inputs->'domains' "
        "FROM iai_candidate WHERE status IN ('looked_up', 'approved') "
        "AND inputs ? 'qualified'").fetchall()
    accts = [{"platform": r[0], "account_id": r[1], "handle": r[2], "bio": r[3],
              "real_work": sum(int((v or {}).get("real_work") or 0)
                               for v in (r[4] or {}).values())} for r in rows]
    dup = disc.same_person(accts)
    conn.execute("UPDATE iai_candidate SET labels = array_remove(labels, 'same_person'), "
                 "inputs = inputs - 'same_as' WHERE 'same_person' = ANY(labels)")
    for (p, a), (kp, ka) in dup.items():
        conn.execute(
            "UPDATE iai_candidate SET labels = (SELECT array_agg(DISTINCT l ORDER BY l) FROM "
            "unnest(labels || '{same_person}'::text[]) l), inputs = inputs || %s::jsonb "
            "WHERE platform = %s AND account_id = %s",
            (json.dumps({"same_as": {"platform": kp, "account_id": ka}}), p, a))
        log.event("same_person", platform=p, account_id=a, kept_platform=kp, kept_id=ka)
    return len(dup)


# ── publishing: only the best accounts reach the shared database ─────────────────────

#: The columns copied, named in full: two databases' column ORDER can differ, so a
#: positional copy would put values in the wrong columns.
CANDIDATE_COLS = ("platform", "account_id", "handle", "domains", "status", "labels",
                  "inputs", "account_created_at", "first_seen_run", "first_seen_at",
                  "last_seen_run", "last_seen_at", "looked_up_at", "lookup_run",
                  "lookup_status", "sample_links", "points")
#: Never overwritten in the shared database: a person decides there.
CANDIDATE_KEEP = ("platform", "account_id", "status", "first_seen_run", "first_seen_at")
WEEK_COLS = ("run_id", "platform", "account_id", "domain", "week", "returned", "kept",
             "priority", "first_hand", "real_work", "strong")
#: The quality judge's answer per account (`iai_discovery_rating`), copied with it.
RATING_COLS = ("platform", "account_id", "run_id", "state", "rating", "category",
               "category_2", "quotes", "reason", "model", "usd", "detail", "rated_at")
RUN_COLS = ("id", "started_at", "finished_at", "status", "pipeline_version", "requests",
            "queries", "counts", "detail")
JSON_COLS = {"inputs", "requests", "queries", "counts", "detail"}
#: The rating table's JSON column (its `detail` is text).
RATING_JSON = {"quotes"}


def shared_dsn(dcfg: dict) -> str:
    """The shared database's connection string, from the environment variable the
    contract names (`publish.database_env`), else the repo's .env. Never printed."""
    env = dcfg["publish"]["database_env"]
    dsn = os.environ.get(env)
    if not dsn:
        try:
            from dotenv import dotenv_values

            dsn = dotenv_values(ROOT / ".env").get(env)
        except ImportError:
            dsn = None
    if not dsn:
        raise SystemExit(f"publish: {env} is not set. Nothing was copied.")
    from judge.writeguard import is_local

    if is_local(dsn):
        raise SystemExit(f"publish: {env} points at this machine, not the shared "
                         "database. Nothing was copied.")
    return dsn


def _vals(row, cols, json_cols=frozenset(JSON_COLS)) -> list:
    from psycopg.types.json import Jsonb

    return [Jsonb(v) if c in json_cols and v is not None else v
            for c, v in zip(cols, row, strict=True)]


def publish(local, dcfg: dict, say) -> dict:
    """COPY THE BEST ACCOUNTS TO THE SHARED DATABASE (Parvathi, 2026-12-11: "the
    pipeline should pass the best accounts to the shared db only"). One transaction
    there, in this order:

      1. read back the decisions people made there (verified, rejected, withdrawn, and
         a reconsider) onto the local rows, so a rejected account is never looked up
         or copied again;
      2. remove from it every undecided account THIS machine published that is no
         longer among its best (set aside, expired, the other account of one person,
         awaiting the judge again) - never another machine's, never one reconsidered there;
      3. copy every account that passed every gate (qualified and kept by the judge,
         not the other account of one person), with its week rows, the judge's rating and
         the runs those name. An existing row's status is never overwritten, except
         that a verification made here reaches a row still undecided there.
    Then mark the copied accounts `published_at` here."""
    import psycopg

    dsn = shared_dsn(dcfg)
    try:
        # AUTOCOMMIT (review, 2026-12-11): with it off, the first SELECT opened a
        # transaction, `transaction()` below became a savepoint inside it, and close()
        # threw every write away. With it on, the block is one real transaction.
        shared = psycopg.connect(dsn, connect_timeout=20, autocommit=True)
    except Exception as e:  # noqa: BLE001 - the message must not carry the DSN
        raise SystemExit(f"publish: could not connect to the shared database "
                         f"({type(e).__name__}). Nothing was copied.") from None
    out = {}
    try:
        missing = missing_tables(shared)
        if missing:
            raise SystemExit("publish: the shared database lacks " + ", ".join(missing)
                             + ": the six account discovery migrations must be applied "
                             "there first (by whoever merges the PR). Nothing was copied.")
        with shared.transaction():
            # 1. READ BACK what people decided there: a decision (verified, rejected,
            # withdrawn), and a RECONSIDER - back to `looked_up` with `reconsider` as its
            # latest event. A plain shared `looked_up` is never read as a reconsider
            # (review, 2026-12-11): it may be a row copied before a decision made here.
            decided = shared.execute(
                "SELECT c.platform, c.account_id, c.status, (SELECT e.action FROM "
                "iai_source_event e WHERE e.platform = c.platform AND e.account_id = "
                "c.account_id ORDER BY e.at DESC LIMIT 1) FROM iai_candidate c WHERE "
                "c.status IN ('approved', 'rejected', 'retired', 'looked_up')").fetchall()
            n = 0
            for platform, aid, status, last in decided:
                if status == "looked_up" and last != "reconsider":
                    continue
                n += local.execute(
                    "UPDATE iai_candidate SET status = %s WHERE platform = %s AND "
                    "account_id = %s AND status <> %s AND (%s <> 'looked_up' OR status IN "
                    "('approved', 'rejected', 'retired'))",
                    (status, platform, aid, status, status)).rowcount
            out["decisions_read_back"] = n
            best = local.execute(
                f"SELECT {', '.join(CANDIDATE_COLS)} FROM iai_candidate WHERE status IN "
                "('looked_up', 'approved') AND NOT 'same_person' = ANY(labels) "
                # A VERIFIED account always; otherwise kept by the judge and not moved to
                # Needs recheck (`went_quiet`), which leaves the shared database until a
                # recheck keeps it again.
                "AND (status = 'approved' OR (coalesce((inputs->'judge'->>'kept')::boolean, "
                "false) AND NOT 'went_quiet' = ANY(labels)))").fetchall()
            keys = ([b[0] for b in best], [b[1] for b in best])
            pick = "(platform, account_id) IN (SELECT * FROM unnest(%s::text[], %s::text[]))"
            # 2. ONLY THE BEST STAY - AND ONLY THIS MACHINE'S COPIES ARE TOUCHED (review,
            # 2026-12-11). Removed: an account THIS machine published that is no longer
            # among its best (still here, but the other account of one person, awaiting
            # the judge again...), or that it has since set aside or let expire (`counts.
            # published` on its set-aside row). Never a row another machine published,
            # never one a person decided on, never one a person reconsidered there.
            best_keys = set(zip(*keys, strict=True)) if best else set()
            mine = {tuple(r) for r in local.execute(
                "SELECT platform, account_id FROM iai_candidate WHERE published_at IS NOT NULL "
                "UNION SELECT platform, account_id FROM iai_set_aside WHERE "
                "coalesce((counts->>'published')::boolean, false)").fetchall()}
            gone = sorted(mine - best_keys)
            out["removed"] = shared.execute(
                "DELETE FROM iai_candidate c WHERE c.status IN ('seen', 'looked_up') AND "
                "(c.platform, c.account_id) IN (SELECT * FROM unnest(%s::text[], %s::text[])) "
                "AND coalesce((SELECT e.action FROM iai_source_event e WHERE e.platform = "
                "c.platform AND e.account_id = c.account_id ORDER BY e.at DESC LIMIT 1), '') "
                "<> 'reconsider'",
                ([g[0] for g in gone], [g[1] for g in gone])).rowcount if gone else 0
            # Its rating goes with it (no foreign key cascades it since 20261216T1200).
            shared.execute(
                "DELETE FROM iai_discovery_rating d WHERE NOT EXISTS (SELECT 1 FROM "
                "iai_candidate c WHERE c.platform = d.platform AND c.account_id = d.account_id)")
            if gone:
                # No longer published from here: never asked to be removed again.
                local.execute(
                    "UPDATE iai_candidate SET published_at = NULL WHERE (platform, account_id) "
                    "IN (SELECT * FROM unnest(%s::text[], %s::text[]))",
                    ([g[0] for g in gone], [g[1] for g in gone]))
                local.execute(
                    "UPDATE iai_set_aside SET counts = counts - 'published' WHERE "
                    "(platform, account_id) IN (SELECT * FROM unnest(%s::text[], %s::text[]))",
                    ([g[0] for g in gone], [g[1] for g in gone]))
            weeks = local.execute(f"SELECT {', '.join(WEEK_COLS)} FROM iai_candidate_week "
                                  f"WHERE {pick}", keys).fetchall() if best else []
            ratings = local.execute(f"SELECT {', '.join(RATING_COLS)} FROM "
                                    f"iai_discovery_rating WHERE {pick}",
                                    keys).fetchall() if best else []
            run_ids = sorted({w[0] for w in weeks})
            runs = local.execute(f"SELECT {', '.join(RUN_COLS)} FROM iai_discovery_run "
                                 "WHERE id = ANY(%s)", (run_ids,)).fetchall() if run_ids else []
            for r in runs:
                shared.execute(
                    f"INSERT INTO iai_discovery_run ({', '.join(RUN_COLS)}) VALUES "
                    f"({', '.join(['%s'] * len(RUN_COLS))}) ON CONFLICT (id) DO UPDATE SET "
                    + ", ".join(f"{c} = EXCLUDED.{c}" for c in RUN_COLS if c != "id"),
                    _vals(r, RUN_COLS))
            upd = [c for c in CANDIDATE_COLS if c not in CANDIDATE_KEEP]
            for b in best:
                # A row new to the shared database keeps its status here (`looked_up`,
                # or `approved` when a person verified it on this machine; review
                # 2026-12-11). An existing row's status is never overwritten here.
                vals = _vals(b, CANDIDATE_COLS)
                shared.execute(
                    f"INSERT INTO iai_candidate ({', '.join(CANDIDATE_COLS)}, published_at) "
                    f"VALUES ({', '.join(['%s'] * len(CANDIDATE_COLS))}, now()) "
                    "ON CONFLICT (platform, account_id) DO UPDATE SET "
                    + ", ".join(f"{c} = EXCLUDED.{c}" for c in upd)
                    + ", published_at = now()", vals)
            for w in weeks:
                shared.execute(f"INSERT INTO iai_candidate_week ({', '.join(WEEK_COLS)}) "
                               f"VALUES ({', '.join(['%s'] * len(WEEK_COLS))}) "
                               "ON CONFLICT DO NOTHING", list(w))
            for k in ratings:
                shared.execute(
                    f"INSERT INTO iai_discovery_rating ({', '.join(RATING_COLS)}) VALUES "
                    f"({', '.join(['%s'] * len(RATING_COLS))}) ON CONFLICT (platform, "
                    "account_id) DO UPDATE SET "
                    + ", ".join(f"{c} = EXCLUDED.{c}" for c in RATING_COLS[2:]),
                    _vals(k, RATING_COLS, RATING_JSON))
            # A VERIFICATION MADE HERE reaches a shared row still undecided there, unless
            # a person there reconsidered it (review, 2026-12-11).
            approved = [(b[0], b[1]) for b in best
                        if b[CANDIDATE_COLS.index("status")] == "approved"]
            out["approvals_sent"] = shared.execute(
                "UPDATE iai_candidate c SET status = 'approved' WHERE c.status = 'looked_up' "
                "AND (c.platform, c.account_id) IN (SELECT * FROM unnest(%s::text[], "
                "%s::text[])) AND coalesce((SELECT e.action FROM iai_source_event e WHERE "
                "e.platform = c.platform AND e.account_id = c.account_id ORDER BY e.at DESC "
                "LIMIT 1), '') <> 'reconsider'",
                ([a[0] for a in approved], [a[1] for a in approved])).rowcount if approved else 0
            out.update(published=len(best), week_rows=len(weeks), judge_ratings=len(ratings),
                       runs=len(runs))
        if best:
            local.execute(f"UPDATE iai_candidate SET published_at = now() WHERE {pick}", keys)
        local.commit()
    finally:
        shared.close()
    say(f"\nPublish (shared database): {out.get('published', 0)} account(s) copied, "
        f"{out.get('removed', 0)} removed (no longer among the best), "
        f"{out.get('approvals_sent', 0)} verification(s) sent, "
        f"{out.get('decisions_read_back', 0)} decision(s) read back")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="queries, caps and budget; no network")
    mode.add_argument("--dry-run", action="store_true",
                      help="searches and counts only; no database write, no lookup, no judge call")
    mode.add_argument("--publish-only", action="store_true",
                      help="no searches: copy the accounts that passed every gate to the "
                           "shared database")
    ap.add_argument("--publish", action="store_true",
                    help="after the run, copy the accounts that passed every gate to the "
                         "shared database")
    ap.add_argument("--platforms", nargs="+", choices=disc.PLATFORMS, help="default: both")
    ap.add_argument("--no-judge", action="store_true",
                    help="skip the quality judge this run (no model call)")
    args = ap.parse_args(argv)

    cfg = iai_config.load()
    dcfg = disc.load(cfg)
    # Reddit communities are on hold: a run searches `search.default_platforms` unless
    # `--platforms` names others.
    platforms = tuple(args.platforms or dcfg["search"]["default_platforms"])
    if args.plan:
        say_plan(dcfg, cfg, platforms, print)
        say_budget(dcfg, platforms, print)
        return 0

    import psycopg

    from collect.http import build_client
    from collect.registry.sources import load_sources
    from scripts.run_industry_ai import _bot_check, _registry_names

    dsn = local_dsn()
    if args.publish_only:
        conn = psycopg.connect(dsn, connect_timeout=20)
        try:
            publish(conn, dcfg, print)
        finally:
            conn.close()
        return 0
    run_id = f"disc-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    log = RunLog(run_id)
    say = log.say
    now = datetime.now(UTC)
    t0 = time.monotonic()
    say(f"Account discovery | run {run_id} | pipeline {dcfg['pipeline_version']} | "
        f"{'DRY RUN' if args.dry_run else 'run'} | platforms {', '.join(platforms)}")
    say(f"  log {log.text_path} | events {log.events_path}")
    say_budget(dcfg, platforms, say)

    try:
        conn = psycopg.connect(dsn, connect_timeout=20)
    except Exception:
        say("could not connect to the local database. Nothing was requested.")
        log.close()
        raise
    try:
        missing = missing_tables(conn)
        if missing:
            raise SystemExit(f"table(s) {', '.join(missing)} missing: apply the account "
                             "discovery migrations (20261216T1100, 20261216T1110, "
                             "20261216T1120, 20261216T1130, 20261216T1140, 20261216T1150, "
                             "20261216T1200) to "
                             "this database "
                             "(python -m collect.cli db migrate). Nothing was requested.")
        if not args.dry_run:
            conn.execute("INSERT INTO iai_discovery_run (id, status, pipeline_version, detail) "
                         "VALUES (%s, 'running', %s, %s)",
                         (run_id, dcfg["pipeline_version"],
                          json.dumps({"log": log.text_path.name})))
            conn.commit()
        cfg = dataclasses.replace(cfg, extra_ai_terms=_registry_names(dsn))
        is_bot = _bot_check()
        contract = load_sources()
        rows = {p.get("id"): p for p in contract.platforms}
        # NOTHING THE SEARCHES READ IS KEPT (D1): not in the database, not on disk.
        store = disc.DiscardStore()

        say("\nA  Searches")
        since_by = search_since(conn, dcfg, now, run_id, platforms)
        say("  window: posts since " + ", ".join(
            f"{p} {t:%Y-%m-%d %H:%M}" for p, t in since_by.items()) + " UTC")
        retired = retired_queries(conn, dcfg, run_id)
        if retired:
            say(f"  {len(retired)} search(es) retired: no kept account in their last "
                f"{dcfg['search']['retire_after_runs']} runs (listed in the events file)")
            log.event("retired", keys=sorted(retired))
        found = disc.search(dcfg, cfg, platforms=platforms, rows=rows, contract=contract,
                            store=store, client_factory=build_client, since=since_by, log=say,
                            retired=retired)
        h = found.harvest
        for n in h.notes:
            say(f"  {n}")
        for q in h.queries:
            log.event("query", **q.__dict__)
        say("  requests: " + ", ".join(f"{k} {v}" for k, v in h.requests.items() if v)
            + f" | posts returned {len(h.items)}")
        # EACH PLATFORM's posts against ITS OWN window (`search_since`): one platform's
        # older window never lets another platform's already-read posts count again.
        results, counts, dropped = {}, Counter(), Counter()
        for p in platforms:
            got, n = disc.evaluate_per_account(
                [it for it in h.items.values() if it.platform == p], cfg,
                since=since_by[p], is_bot=is_bot, now=now)
            results.update(got)
            dropped.update(n.pop("dropped"))
            counts.update(n)
        counts = {**counts, "dropped": dict(sorted(dropped.items()))}
        say(f"  board rules: kept {counts.get('kept')} of {counts.get('items')}")
        for k, n in (counts.get("dropped") or {}).items():
            say(f"    dropped {k:<30} {n}")

        say("\nB  Accounts")
        known, handles, aside_before, unqualified = known_accounts(conn, cfg, dcfg, now)
        known |= watched_ids(h.items, found.authors, handles)
        authors_now = {disc.author_of(it) for it in h.items.values()}
        seen_aside = authors_now & aside_before
        known |= aside_before
        # ALREADY QUALIFIED accounts are only labelled by this week's search sample, never
        # set aside by it (review, 2026-12-11).
        qualified_before = {tuple(r) for r in conn.execute(
            "SELECT platform, account_id FROM iai_candidate WHERE status IN "
            "('looked_up', 'approved') AND inputs ? 'qualified'").fetchall()}
        cands, aside, ccounts, sighted = disc.sightings(h.items, results, found.authors,
                                                       known=known, dcfg=dcfg, now=now,
                                                       protected=qualified_before)
        # AN ACCOUNT ALREADY QUEUED by an earlier run stays queued when it is seen again,
        # with or without real work this week.
        queued_before = {tuple(r) for r in conn.execute(
            "SELECT platform, account_id FROM iai_candidate WHERE status IN "
            "('seen', 'looked_up')").fetchall()}
        for who in [w for w in sighted if w in queued_before]:
            cands[who] = sighted.pop(who)
        # STAGE 2, EVIDENCE OVER WEEKS (the rework, 2026-12-11): a watched author is
        # queued once its points reach its platform's `evidence.lookup_threshold` - this
        # run's points, plus earlier weeks' at `evidence.carry_factor`, plus
        # `evidence.points.referral` for each confirmed account pointing to it.
        week = disc.week_of(now)
        ev = dcfg["evidence"]
        everyone = list(cands) + list(sighted)
        carry, this_week = carried_points(conn, everyone, week, dcfg)
        counted = week_post_ids(conn, everyone, week)
        refs_n = referral_counts(conn, everyone)
        for who, c in [*cands.items(), *sighted.items()]:
            # THE WEEK's points: this run's NEW posts (each post counts once a week,
            # `evidence_since`) plus the week's earlier runs', capped.
            seen = counted.get(who, set())
            new = disc.evidence_since(c["evidence_ids"], seen, dcfg)
            c["week_post_ids"] = seen | set(c["evidence_ids"]["kept"])
            c["evidence"]["this_run"] = new["points"]
            c["evidence"]["points"] = min(float(ev["weekly_cap"]), new["points"]
                                          + this_week.get(who, 0.0))
            c["evidence"]["carried"] = carry.get(who, 0.0)
            c["evidence"]["referrals"] = refs_n.get(who, 0)
            c["evidence"]["total"] = round(c["evidence"]["points"] + carry.get(who, 0.0)
                                           + refs_n.get(who, 0)
                                           * float(ev["points"]["referral"]), 2)
        # QUEUED BY THIS RUN'S POINTS ALONE, but those posts were counted already this
        # week: back to watched unless the week's total reaches the threshold.
        for who in [w for w, c in cands.items() if w not in queued_before
                    and c["evidence"]["total"] < float(ev["lookup_threshold"][w[0]])]:
            sighted[who] = cands.pop(who)
        promoted = [w for w, c in sighted.items()
                    if c["evidence"]["total"] >= float(ev["lookup_threshold"][w[0]])]
        for who in promoted:
            cands[who] = sighted.pop(who)
        # DID NOT QUALIFY BEFORE: skipped, unless seen again with real work after
        # `lookup.recheck_days` (2026-12-11).
        recheck = now - timedelta(days=int(dcfg["lookup"]["recheck_days"]))
        skipped_unq = 0
        for who in [w for w in list(cands) + list(sighted) if w in unqualified]:
            c = cands.get(who)
            if c is not None and c.get("useful") and unqualified[who] < recheck:
                continue
            cands.pop(who, None)
            sighted.pop(who, None)
            skipped_unq += 1
        b_labels = Counter(lab for c in cands.values() for lab in c["labels"])
        say(f"  {ccounts.get('authors', 0)} author(s) returned; "
            f"{ccounts.get('no_kept_post', 0)} with no kept post in a searched domain (counted "
            f"only); {ccounts.get('known_posts', 0)} post(s) by known accounts skipped; "
            f"{ccounts.get('no_author', 0)} post(s) with no author")
        say(f"  QUEUED for a lookup: {len(cands)} - this run's evidence points reached the "
            f"threshold {ccounts.get('candidates', 0)}, with earlier weeks or referrals "
            f"{len(promoted)} (thresholds: "
            + ", ".join(f"{p} {v}" for p, v in ev["lookup_threshold"].items()) + ")")
        say(f"  WATCHED, not queued (points under the threshold; a row a week): "
            f"{len(sighted)}")
        say(f"  SET ASIDE before any lookup or judge call: {len(aside)} account(s) - "
            + (", ".join(f"{k.split(':', 1)[1]} {v}" for k, v in sorted(ccounts.items())
                         if k.startswith("set_aside:")) or "none")
            + f"; {len(seen_aside)} set aside by an earlier run and {skipped_unq} that did "
            "not qualify before, skipped")
        say("  queued accounts' labels (information only): "
            + (", ".join(f"{k} {v}" for k, v in b_labels.items()) or "none"))
        by_dom = Counter(d for c in cands.values() for d, dd in c["domains"].items()
                         if dd["kept"])
        for d, n in by_dom.most_common():
            say(f"    {d:<24} {n} queued account(s)")
        summary = {"search": dict(counts), "accounts": ccounts, "stage_b": dict(b_labels),
                   "accounts_by_domain": dict(by_dom), "queued": len(cands),
                   "promoted": len(promoted), "sighted": len(sighted),
                   "set_aside_before": len(seen_aside), "not_qualified_before": skipped_unq,
                   # Retired searches, carried forward by `retired_queries`.
                   "retired": sorted(retired),
                   # The platforms whose searches ran (at least one answered, never
                   # stopped): only these move their window on (`search_since`).
                   "searched": sorted({q.platform.split("_")[0] for q in h.queries
                                       if q.status == "ok"
                                       and not q.platform.endswith("_lookup")}
                                      - set(found.stopped))}
        if "x" in found.stopped:
            # THE X SEARCHES DID NOT RUN (a provider outage): said, with the way to run
            # them alone once the provider is back (2026-12-11).
            say(f"  X searches stopped ({found.stopped['x']}): run them again alone with "
                "--platforms x once the provider answers")
            summary["x_stopped"] = found.stopped["x"]

        if args.dry_run:
            say("\nDRY RUN: nothing written, no lookup, no judge call.")
            log.event("summary", requests=h.requests, **summary)
            say(f"\nrun {run_id} dry run done in {time.monotonic() - t0:.0f}s")
            return 0

        write_sightings(conn, run_id, cands, week)
        write_sighted(conn, run_id, sighted, week)
        for (platform, aid), c in aside.items():
            write_set_aside(conn, run_id, "search", platform, aid, handle=c["handle"],
                            domains=c["domains"], reasons=c["set_aside"],
                            counts={k: c[k] for k in (
                                "returned", "read", "kept_all", "selling", "non_english",
                                "copies", "link_only", "filler", "busiest_day", "domains",
                                "labels")})
            log.event("set_aside", stage="search", platform=platform, account_id=aid,
                      handle=c["handle"], reasons=c["set_aside"])
        conn.commit()

        # BLUESKY STARTER PACKS (2026-12-11, free): members of packs named for an
        # industry join the queue as referrals, before this run's lookups.
        bsky = None
        # New referred accounts left this run (`snowball.max_new_per_run`), shared by the
        # starter packs here and the snowball after the judge.
        ref_left = int(dcfg["snowball"]["max_new_per_run"])
        # ...of which pack and list members alone may take at most this many.
        curated_left = int(dcfg["snowball"]["max_curated_per_run"])
        if "bluesky" in platforms:
            say("\nA2 Bluesky starter packs")
            try:
                bsky = disc._open("bluesky", cfg, rows, contract, store, build_client,
                                  since_by["bluesky"], pages=1)
            except Exception as e:  # noqa: BLE001 - a refused platform must not stop the run
                say(f"  skipped - {' '.join(str(e).split())[:200]}")
            if bsky is not None:
                skip = known | set(unqualified)
                refs = curated_rows(bsky, dcfg, confirmed=None, log=log)
                n_new = write_referrals(conn, run_id, refs)
                promoted_refs = promote_referred(conn, run_id, dcfg, skip, bsky, log,
                                                 watched=handles, limit=ref_left,
                                                 curated_limit=curated_left)
                ref_left -= sum(v for k, v in promoted_refs.items() if k.startswith("queued:"))
                curated_left -= promoted_refs["curated_queued"]
                conn.commit()
                summary["starter_packs"] = {"members": len(refs), "new_referrals": n_new,
                                            **dict(promoted_refs)}
                say(f"  {len(refs)} member(s) of starter packs read ({n_new} new); queued: "
                    + (", ".join(f"{k.split(':', 1)[1]} {v}" for k, v in promoted_refs.items()
                                 if k.startswith("queued:")) or "none")
                    + f" | {bsky.graph_requests} request(s), {bsky.graph_failed} failed")

        say("\nC  Lookups and the QUALIFY gate")
        requeued = requeue_floor_failures(conn, dcfg, run_id)
        if requeued:
            say(f"  queued again: {requeued} account(s) that failed only the old floors "
                "(qualify.judge_decides: they are judged now)")
            summary["requeued"] = requeued
        queue = lookup_queue(conn, dcfg, now)
        # STAGE 3, THE PROFILE STEP (Bluesky, free): profiles before posts.
        if bsky is not None:
            queue, prof_n = profile_step(conn, run_id, queue, bsky, dcfg, now, log)
            summary["profile_step"] = dict(prof_n)
            say(f"  profile step (Bluesky): {prof_n.get('read', 0)} profile(s) read, "
                f"{prof_n.get('labelled', 0)} labelled and looked up last, "
                f"{prof_n.get('set_aside', 0)} set aside before any post was read")
        # NO TRANSACTION STAYS OPEN through the lookups' network calls (minutes): a
        # database with an idle-in-transaction timeout would drop the connection.
        conn.commit()
        picked = disc.lookup_order(queue, dcfg, seed=run_id)
        picked = {p: v for p, v in picked.items() if p in platforms}
        say(f"  queue {len(queue)}; looking up "
            + ", ".join(f"{p} {len(v)}" for p, v in picked.items()))
        looked = disc.lookup(picked, dcfg, cfg, rows=rows, contract=contract, store=store,
                             client_factory=build_client, now=now, out=h, log=say)
        items = {it.id: it for got in looked.values() for it in got["items"]}
        lsince = now - timedelta(days=int(dcfg["lookup"]["lookback_days"]))
        # A LOOKUP's own posts with an AI term count for the industries the account was
        # found in (`qualify.account_ai_posts`, Parvathi 2026-12-11).
        lresults, lcounts = disc.evaluate_per_account(
            list(items.values()), cfg, since=lsince, is_bot=is_bot, now=now,
            ai_term_suffices=bool(dcfg["qualify"]["account_ai_posts"]))
        # THE INDUSTRIES ITS OWN POSTS NAME (2026-12-11): an industry the account's own
        # kept posts name at least `qualify.judge_min_on_topic` times is added to the
        # ones its searches found it in, and its posts are read again with it, so its
        # counts, the judge and its category see that industry too.
        widened = 0
        for p, rows_p in picked.items():
            for r in rows_p:
                got = looked.get((p, r["account_id"]))
                if not got or not got["items"]:
                    continue
                extra = disc.own_post_industries(got["items"], lresults, r["domains"],
                                                 int(dcfg["qualify"]["judge_min_on_topic"]))
                if not extra:
                    continue
                r["domains"] = sorted(set(r["domains"]) | set(extra))
                for it in got["items"]:
                    it.domain_hints.update(extra)
                again, _ = disc.evaluate_per_account(
                    got["items"], cfg, since=lsince, is_bot=is_bot, now=now,
                    ai_term_suffices=bool(dcfg["qualify"]["account_ai_posts"]))
                lresults.update(again)
                widened += 1
                log.event("industries_widened", platform=p, account_id=r["account_id"],
                          added=extra)
        if widened:
            say(f"  industries its own posts name: {widened} account(s) read under more "
                "industries than their searches found")
        judge_accounts, c_labels, statuses, qualified, not_why = write_lookups(
            conn, run_id, picked, looked, lresults, dcfg, now, log, cfg=cfg, is_bot=is_bot)
        # THE AI TERMS each kept original post matched (2026-12-11), in the events file:
        # terms only, never the text. Jev read 66 of 299 kept posts in the first run as
        # not about AI; joined with Jev's answers by post id they show which terms
        # match posts that are not about AI, to fix in the board's term list.
        post_terms = {(p, it.external_id): list(lresults[it.id].ai_terms)
                      for (p, _), got in looked.items() for it in got["items"]
                      if lresults[it.id].verdict == "kept" and not it.reply_to}
        log.event("ai_terms", posts=[{"platform": p, "post_id": pid, "terms": t}
                                     for (p, pid), t in post_terms.items()])
        conn.commit()
        say("  lookups: " + ", ".join(f"{k} {v}" for k, v in statuses.items()
                                      if k not in ("set_aside", "qualified", "not_qualified",
                                                   "weeks_unread", "went_quiet"))
            + f" | posts {len(items)}, kept {lcounts.get('kept')}"
            + (" | not_run = no request made; those accounts stay queued for the next run"
               if statuses.get("not_run") else ""))
        say(f"  SET ASIDE after lookup as junk (judge not asked): {statuses.get('set_aside', 0)} | "
            "labels: " + (", ".join(f"{k} {v}" for k, v in c_labels.most_common()) or "none"))
        routes_n = Counter(rt for by in qualified.values() for rt in set(by.values()))
        say(f"  QUALIFIED (stored): {statuses.get('qualified', 0)}"
            + (f" (by {', '.join(f'{k} {v}' for k, v in sorted(routes_n.items()))})"
               if routes_n else "")
            + f" | kept, asked again later: weeks unread {statuses.get('weeks_unread', 0)}, "
            f"went quiet {statuses.get('went_quiet', 0)}"
            + f" | did not qualify or under the score gate (not stored, never judged): "
            f"{statuses.get('not_qualified', 0)}"
            + (" - " + ", ".join(f"{k} {v}" for k, v in not_why.most_common()) if not_why
               else ""))
        # EACH QUERY'S YIELD (2026-12-11): the accounts it found that were queued, and
        # that qualified, so a query that finds no genuine account can be dropped.
        found_by = {}
        for it in h.items.values():
            who = disc.author_of(it)
            for k in it.query_keys:
                if who and k.startswith(disc.SEARCH_KEY) and not k.startswith(disc.LOOKUP_KEY):
                    found_by.setdefault(k, set()).add(who)
        summary.update(lookups=dict(statuses), lookup_posts=dict(lcounts),
                       stage_c=dict(c_labels), not_qualified=dict(not_why),
                       qualified=len(qualified))

        # ONE PERSON ON TWO PLATFORMS COUNTS ONCE, BEFORE THE JUDGE (rework fix 12): the
        # other account of one person is labelled and never sent, so it costs no call.
        same = mark_same_person(conn, log)
        conn.commit()
        dupes = {tuple(r) for r in conn.execute(
            "SELECT platform, account_id FROM iai_candidate WHERE 'same_person' = ANY(labels)"
        ).fetchall()}
        to_judge = [a for a in judge_accounts if (a["platform"], a["account_id"]) not in dupes]
        # Best first: under `judge.max_calls` the rest wait for the next run.
        to_judge.sort(key=lambda a: a.get("order", (0, 0)), reverse=True)

        say("\nJ  The quality judge (DeepSeek V4 Flash), one call per account that passed "
            "every code check and the score gate")
        results_j = {}
        judge_ran = not args.no_judge and bool(dcfg["judge"]["enabled"])
        if args.no_judge:
            judged = {"stopped": "--no-judge"}
            say(f"  skipped (--no-judge): {len(to_judge)} account(s) wait, asked after "
                f"{dcfg['lookup']['recheck_days']} days")
        else:
            from judge.industry_ai import discovery_judge

            judged, results_j = discovery_judge.run_accounts(conn, to_judge, dcfg["judge"],
                                                             run_id=run_id, log=say)
            conn.commit()
            say(f"  {judged['asked']} call(s): ratings "
                + (", ".join(f"{k}: {v}" for k, v in sorted(judged["ratings"].items()))
                   or "none")
                + " | " + ", ".join(f"{k} {v}" for k, v in judged["states"].items())
                + f" | ${judged['usd']:.6f} as OpenRouter reported"
                + (f" ({judged['unpriced']} unpriced)" if judged["unpriced"] else "")
                + (f" | stopped: {judged['stopped']}, {judged['not_asked']} not asked"
                   if judged["stopped"] else ""))
        summary["judge"] = judged
        decided = confirm_with_judge(conn, run_id, to_judge, results_j, dcfg, log,
                                     judge_ran=judge_ran)
        conn.commit()
        summary["judge_decided"] = dict(decided)
        say(f"  KEPT (rated {dcfg['judge']['keep_min_rating']}+): {decided.get('kept', 0)}"
            + (" (" + ", ".join(f"{k.split(':', 1)[1]} {v}" for k, v in sorted(decided.items())
                                if k.startswith("category:")) + ")"
               if decided.get("kept") else "")
            + f" | set aside under the bar: {decided.get('set_aside', 0)}"
            + f" | kept, dipped once: {decided.get('judge_dip', 0)}"
            + f" | moved to Needs recheck: {decided.get('went_quiet', 0)}"
            + f" | awaiting the judge: {decided.get('awaiting_judge', 0)}"
            + f" | same person, not sent: {len(judge_accounts) - len(to_judge)}")

        # EACH QUERY'S YIELD: the accounts it found that were queued, that qualified, that
        # are KEPT by the judge (in this run or any earlier one), and that are earning
        # evidence points (queued or watched) - kept and watched are what keep a search
        # from being retired (the feedback loop).
        kept_now = {tuple(r) for r in conn.execute(
            "SELECT platform, account_id FROM iai_candidate WHERE "
            "(inputs->'judge'->>'kept')::boolean OR status = 'approved'").fetchall()}
        earning = set(cands) | set(sighted)
        query_rows = [{**q.__dict__,
                       "queued": len(found_by.get(q.key, set()) & set(cands)),
                       "qualified": len(found_by.get(q.key, set()) & set(qualified)),
                       "kept": len(found_by.get(q.key, set()) & kept_now),
                       "watched": len(found_by.get(q.key, set()) & earning)}
                      for q in h.queries]

        # THE SNOWBALL (2026-12-11): whom the confirmed accounts point to, and the
        # curated lists the confirmed Bluesky accounts made; looked up from next run.
        now_confirmed = {(r[0], r[1]): list(r[2] or []) for r in conn.execute(
            "SELECT platform, account_id, inputs->'qualified' FROM iai_candidate WHERE "
            "inputs->'judge'->>'run' = %s AND (inputs->'judge'->>'kept')::boolean",
            (run_id,)).fetchall()}
        refs = snowball_rows(now_confirmed, looked)
        if bsky is not None and now_confirmed:
            refs += curated_rows(bsky, dcfg, confirmed=now_confirmed, log=log)
        n_new = write_referrals(conn, run_id, refs)
        known_now, watched_now, aside_now, unq_now = known_accounts(conn, cfg, dcfg, now)
        # ONE CAP A RUN (review, 2026-12-11): what the starter packs left of it.
        snow = promote_referred(conn, run_id, dcfg, known_now | aside_now | set(unq_now),
                                bsky, log, watched=watched_now, limit=ref_left,
                                curated_limit=curated_left)
        conn.commit()
        summary["snowball"] = {"referrals": len(refs), "new": n_new, **dict(snow),
                               "same_person": same}
        say(f"\nS  Snowball: {len(refs)} referral(s) from {len(now_confirmed)} confirmed "
            f"account(s) ({n_new} new); queued for next run: "
            + (", ".join(f"{k.split(':', 1)[1]} {v}" for k, v in snow.items()
                         if k.startswith("queued:")) or "none")
            + f" | same person on two platforms: {same} (the other one kept)")
        if bsky is not None:
            bsky.close()
            bsky = None

        kept_rows = retention(conn, dcfg, now)
        summary["retention"] = kept_rows
        say(f"\nRetention: removed {kept_rows['sighting_rows']} old sighting row(s), "
            f"{kept_rows['candidates']} stale candidate(s), {kept_rows['set_aside']} expired "
            "set-aside row(s)")
        conn.execute(
            "UPDATE iai_discovery_run SET status = 'finished', finished_at = now(), "
            "requests = %s, queries = %s, counts = %s, detail = detail || %s WHERE id = %s",
            (json.dumps(h.requests), disc.as_json(query_rows),
             disc.as_json(summary),
             disc.as_json({"notes": h.notes, "quota": h.quota,
                           "seconds": round(time.monotonic() - t0)}), run_id))
        conn.commit()
        log.event("summary", requests=h.requests, **summary)
        if args.publish:
            # A PUBLISH THAT FAILS leaves the finished run as it is: the funnel's work is
            # done locally, and `--publish-only` copies it later.
            try:
                pub = publish(conn, dcfg, say)
                conn.execute("UPDATE iai_discovery_run SET detail = detail || %s WHERE id = %s",
                             (json.dumps({"publish": pub}), run_id))
                conn.commit()
            except SystemExit as e:
                say(f"\n{e}")
            except Exception as e:  # noqa: BLE001 - the run itself has finished
                conn.rollback()
                say(f"\npublish failed ({type(e).__name__}); nothing was copied. The run "
                    "itself finished; --publish-only copies it later.")
        say(f"\nrun {run_id} finished in {time.monotonic() - t0:.0f}s | requests: "
            + ", ".join(f"{k} {v}" for k, v in h.requests.items() if v))
        return 0
    except BaseException as e:
        if not args.dry_run and not isinstance(e, SystemExit):
            say(f"\nrun {run_id} FAILED: {type(e).__name__}: {e}")
            # Marking the run failed must never hide the error itself: on a broken
            # connection this update fails too, and the run row then stays `running`,
            # which the log above explains (review, 2026-12-10).
            try:
                conn.rollback()
                conn.execute("UPDATE iai_discovery_run SET status = 'failed', "
                             "finished_at = now(), detail = detail || %s WHERE id = %s",
                             (json.dumps({"error": f"{type(e).__name__}: {e}"[:500]}),
                              run_id))
                conn.commit()
            except Exception as mark:  # noqa: BLE001
                say(f"  (the run row could not be marked failed: {type(mark).__name__})")
        raise
    finally:
        conn.close()
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())

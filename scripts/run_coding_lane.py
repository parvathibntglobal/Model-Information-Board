"""Run the AI coding ecosystem lane's fetch (contract/coding_lane.yaml `run:`).

    python scripts/run_coding_lane.py --topic agent_instructions --plan
    python scripts/run_coding_lane.py --topic agent_instructions --dsn <local> --init
    python scripts/run_coding_lane.py --topic agent_instructions --dsn <local> \\
        --env-file <checkout>/.env [--platforms reddit,x] [--dry-run]
    python scripts/run_coding_lane.py --topic agent_instructions --shared   # the workflow
    python scripts/run_coding_lane.py --topic team_ai_work --shared         # its second run

ONE TOPIC A RUN. The workflow runs each topic in turn. A topic whose contract
`search` is `run` uses the queries under `run:` on every platform; a topic with its
own searches fetches only the platforms they name (2026-12-17, `team_ai_work`).

TWO WAYS TO NAME THE DATABASE, AND NEITHER HAS A DEFAULT (rule 12).
`--dsn` must name a database on localhost; any other host is refused. That is a
local run, and DATABASE_URL is never read there: on a developer machine it names the
shared database. `--shared` (anooj, 2026-12-14: the lane is a daily GitHub Actions
run, .github/workflows/coding-lane.yml) writes to DATABASE_URL, and only when
ENVIRONMENT is exactly `staging` - as Industry AI's workflow sets it - and the
repository's write guard (judge/writeguard) passes. `--shared` never creates tables:
the migration is applied by `python -m collect.cli db migrate`, by whoever merges it.

`--plan` prints every query and its request cost against the caps and requests
nothing. `--dry-run` fetches and counts and writes nothing. `--init` creates the
lane's two tables from the migration file on a database that has neither; it is
for a dedicated local database (coding_lane_dev), not one run by `db migrate`.

What is not stored is counted: every query's record says how many posts it read,
how many were outside the window, how many the matcher did not file, and how many
were kept, and the record is written to `coding_run.queries`.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

MIGRATION = REPO / "contract" / "migrations" / "20261211T1500_coding_lane.sql"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def local_only(dsn: str) -> str:
    """The DSN, if its host is this machine; otherwise refuse (shared-DB writes are
    coordinated, and this lane is not reviewed yet)."""
    host = urlparse(dsn).hostname
    if host not in LOCAL_HOSTS:
        raise SystemExit(f"refused: --dsn host {host!r} is not local. This lane writes "
                         "to a local database only until it is reviewed.")
    return dsn


def shared_dsn() -> str:
    """DATABASE_URL, for a run that writes to the shared staging database.

    Refuses unless ENVIRONMENT is exactly `staging`. There is no fallback: an unset
    variable reads as `development`, which also switches off the build-fixture guard.
    The workflow sets it, as Industry AI's does; a developer machine whose .env says
    `development` is refused here, which is the point."""
    from judge.writeguard import environment

    if environment() != "staging":
        raise SystemExit(f"refused: --shared writes to the shared database and needs "
                         f"ENVIRONMENT=staging, not {environment()!r}. Nothing was requested.")
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        raise SystemExit("refused: --shared needs DATABASE_URL (the workflow sets it from the "
                         "STAGING_DATABASE_URL secret). Nothing was requested.")
    return dsn


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--topic", required=True)
    ap.add_argument("--platforms", help="comma-separated; all fetch platforms when omitted")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--dsn", help="a LOCAL database (refused when its host is not this machine)")
    ap.add_argument("--shared", action="store_true",
                    help="write to DATABASE_URL (needs ENVIRONMENT=staging); never creates tables")
    ap.add_argument("--env-file", help="a .env holding the provider keys (RAPIDAPI_KEY...)")
    args = ap.parse_args(argv)

    from collect.coding_lane.config import FETCH_PLATFORMS, load
    from collect.coding_lane.harvest import plan

    cfg = load()
    if args.topic not in cfg.topics:
        raise SystemExit(f"no topic {args.topic!r}; the contract has {sorted(cfg.topics)}")
    topic = cfg.topics[args.topic]
    platforms = args.platforms.split(",") if args.platforms else list(topic.platforms())
    bad = set(platforms) - set(FETCH_PLATFORMS)
    if bad:
        raise SystemExit(f"no fetch for {sorted(bad)}; fetch platforms are {FETCH_PLATFORMS}")
    # A topic with its own searches (contract `topics.<key>.search`) fetches only
    # the platforms it names. `--platforms` from the workflow is one list for every
    # topic, so a platform this topic has no searches for is NAMED and left out of
    # its run, never run with another topic's queries; none left is a refusal.
    if topic.search is not None:
        outside = [p for p in platforms if p not in topic.search]
        platforms = [p for p in platforms if p in topic.search]
        if outside:
            print(f"topic {args.topic}: no searches for {outside}, left out of this run")
        if not platforms:
            raise SystemExit(f"refused: topic {args.topic!r} fetches "
                             f"{list(topic.platforms())} only. Nothing was requested.")

    if args.plan:
        return print_plan(cfg, platforms, plan, scheduled=args.shared, topic=args.topic)

    if args.shared and args.dsn:
        raise SystemExit("--dsn and --shared name two databases; give one")
    if args.shared:
        if args.init:
            raise SystemExit("refused: --init creates tables on a local database only; the "
                             "shared one gets the migration from "
                             "`python -m collect.cli db migrate`")
        dsn = shared_dsn()
    else:
        if not args.dsn:
            raise SystemExit("--dsn (a local database) or --shared is required; "
                             "there is no default")
        dsn = local_only(args.dsn)
    # The repository's write guard too, so this script is a write path like any other
    # (tests/test_every_write_path_takes_the_gate.py); local_only is the narrower rule.
    from judge.writeguard import check as writeguard_check

    writeguard_check(dsn, command="run_coding_lane")

    import psycopg

    from collect.coding_lane import store

    if args.init:
        with psycopg.connect(dsn) as conn:
            have = store.tables_present(conn)
            if have:
                raise SystemExit(f"refused: {have} already exist; --init creates, never alters")
            conn.execute(MIGRATION.read_text(encoding="utf-8"))
        print(f"created {store.TABLES} from {MIGRATION.name}")
        return 0

    if args.env_file:
        from dotenv import load_dotenv

        load_dotenv(args.env_file, override=False)
    # --shared is the workflow's run on GitHub's runner: a scheduled run, which leaves
    # the feeds harvested by hand out (collect/coding_lane/harvest.py `by_hand`).
    return run(cfg, args.topic, platforms, dsn, dry_run=args.dry_run, scheduled=args.shared)


def print_plan(cfg, platforms, plan, *, scheduled: bool, topic: str) -> int:
    from collect.coding_lane.harvest import _cost, by_hand

    for p in platforms:
        cap = int(cfg.run["max_requests"][p])
        rows = [(q, _cost(cfg, p, q))
                for _, q in plan(cfg, [p], scheduled=scheduled, topic=topic)]
        if p == "feeds" and by_hand(cfg, scheduled=scheduled):
            print(f"feeds: {len(by_hand(cfg, scheduled=scheduled))} feed(s) harvested by hand, "
                  "left out of a scheduled run")
        total = sum(c for _, c in rows)
        extra = ""
        if p == "devto":
            n = int(cfg.run["devto"]["max_fetch_per_query"])
            extra = f" + up to {n} article fetch(es) per query"
        print(f"{p}: {len(rows)} quer(ies), {total} request(s){extra}, cap {cap}")
        for q, c in rows:
            print(f"    {c:>2}  {q}")
    return 0


def run(cfg, topic: str, platforms: list[str], dsn: str, *, dry_run: bool,
        scheduled: bool) -> int:
    import psycopg

    from collect.coding_lane import store
    from collect.coding_lane.harvest import harvest
    from collect.config import settings
    from collect.http import build_client
    from collect.rawstore import RawStore
    from collect.registry.sources import load_sources

    with psycopg.connect(dsn) as conn:
        missing = set(store.TABLES) - set(store.tables_present(conn))
    if missing:
        raise SystemExit(f"{sorted(missing)} missing on this database: on a local database run "
                         "--init; on the shared one the migration 20261211T1500_coding_lane.sql "
                         "has not been applied (`python -m collect.cli db migrate`). "
                         "Nothing was requested.")

    print(f"harvest: topic {topic}, platforms {platforms}")
    got = harvest(cfg, topic=topic, platforms=platforms, contract=load_sources(),
                  store=RawStore(Path(settings().raw_store_path), remote=None),
                  client_factory=build_client, scheduled=scheduled)
    for n in got.notes:
        print(f"  {n}")
    print(f"\n{'platform':<11}{'req':>4}{'read':>6}{'old':>5}{'unfiled':>8}{'kept':>6}  "
          "status  query")
    for s in got.queries:
        print(f"{s.platform:<11}{s.requests:>4}{s.got:>6}{s.outside_window:>5}"
              f"{s.not_filed:>8}{s.kept:>6}  {s.status:<7} {s.query}"
              + (f"  [{s.detail}]" if s.detail else ""))
    items = list(got.items.values())
    by = Counter(i.platform for i in items)
    print(f"\n{len(items)} distinct post(s) kept: {dict(by)}; requests {got.requests}")
    print(timing(got))
    if got.quota:
        print(f"quota: {got.quota}")
    status, detail = outcome(got)
    if dry_run:
        if detail:
            print(f"  {detail}")
        print("dry run: nothing written")
        return 0

    run_id = f"coding-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    with psycopg.connect(dsn) as conn:
        store.start_run(conn, run_id, topic=topic, platforms=platforms, cfg=cfg)
        new, other_topic = store.upsert_items(conn, items, cfg=cfg, topic=topic,
                                              run_id=run_id)
        # Retention (contract run.delete_unseen_after_days), after the writes, so a
        # post this run saw again is never deleted.
        gone = store.delete_unseen(conn, cfg)
        days = cfg.run["delete_unseen_after_days"]
        # A post another topic stored first keeps that topic's row (store.py, the
        # note above `_UPSERT`); it is counted here, never silently merged.
        shared = (f"{other_topic} post(s) already stored under another topic, left as "
                  "they were") if other_topic else None
        detail = "; ".join(x for x in (
            detail, shared, f"retention: {gone} post(s) unseen for {days}+ days deleted")
            if x)
        store.finish_run(conn, run_id, status=status, requests=got.requests, quota=got.quota,
                         queries=got.queries, detail=detail)
    print(f"run {run_id}: {len(items) - other_topic} written, {new} new to this database; "
          f"status {status}")
    if detail:
        print(f"  {detail}")
    # A run in which no query succeeded fails the workflow too, after it is recorded.
    return 0 if status == "ok" else 1


def timing(got) -> str:
    """Each platform's wall-clock time and the fetch's total, on one line near the end
    of the log, so the workflow summary (the log's last 80 lines) carries it (#755)."""
    from collect.coding_lane.harvest import duration

    total = sum(got.seconds.values())
    return ("time per platform: "
            + ", ".join(f"{p} {duration(s)}" for p, s in got.seconds.items())
            + f"; fetch total {duration(total)}")


def outcome(got) -> tuple[str, str | None]:
    """(coding_run.status, coding_run.detail) from what the queries did.

    A platform that was SKIPPED (its terms ruling expired, a key missing) or whose
    queries failed is NAMED in the detail with its reason, never dropped from the
    record (rules 4 and 6); the rest of the run stands. A query a platform throttled
    past its retries is named as rate-limited and truncated, so its short count
    never reads as a quiet day. `error` only when no query
    anywhere succeeded: a run that asked nothing is not a quiet day."""
    by: dict[str, list] = {}
    for q in got.queries:
        by.setdefault(q.platform, []).append(q)
    parts = []
    for platform, qs in by.items():
        skipped = [q for q in qs if q.status == "skipped"]
        failed = [q for q in qs if q.status == "error"]
        throttled = [q for q in qs if q.status == "rate_limited"]
        if skipped:
            parts.append(f"{platform} skipped ({skipped[0].detail})")
            continue
        if failed:
            parts.append(f"{platform}: {len(failed)} of {len(qs)} quer(ies) failed")
        if throttled:
            parts.append(f"{platform}: {len(throttled)} of {len(qs)} quer(ies) rate-limited, "
                         "results truncated")
    # Feeds a scheduled run left out (`harvest: manual`) are named, never counted as
    # refused or failed: the run did not try them.
    if got.left_out:
        parts.append(f"feeds: {len(got.left_out)} harvested by hand, left out of this run")
    detail = "; ".join(parts) or None
    # A throttled query that still returned posts answered, in part: its run is
    # truncated, which the detail says, not failed (Parvathi, #751 re-check).
    if not any(q.status in ("ok", "capped") or (q.status == "rate_limited" and q.got)
               for q in got.queries):
        return "error", "no query succeeded" + (f": {detail}" if detail else "")
    return "ok", detail


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    raise SystemExit(main())

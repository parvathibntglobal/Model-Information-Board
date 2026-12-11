"""Run the AI coding ecosystem lane's fetch (contract/coding_lane.yaml `run:`).

    python scripts/run_coding_lane.py --topic agent_instructions --plan
    python scripts/run_coding_lane.py --topic agent_instructions --dsn <local> --init
    python scripts/run_coding_lane.py --topic agent_instructions --dsn <local> \\
        --env-file <checkout>/.env [--platforms reddit,x] [--dry-run]

LOCAL ONLY WHILE THE LANE IS PROPOSED (anooj, 2026-12-11): `--dsn` must name a
database on localhost, and the script refuses any other host. There is no default
DSN, and DATABASE_URL is never read: on this project it names the shared database.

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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--topic", required=True)
    ap.add_argument("--platforms", help="comma-separated; all fetch platforms when omitted")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--dsn")
    ap.add_argument("--env-file", help="a .env holding the provider keys (RAPIDAPI_KEY...)")
    args = ap.parse_args(argv)

    from collect.coding_lane.config import FETCH_PLATFORMS, load
    from collect.coding_lane.harvest import plan

    cfg = load()
    if args.topic not in cfg.topics:
        raise SystemExit(f"no topic {args.topic!r}; the contract has {sorted(cfg.topics)}")
    platforms = args.platforms.split(",") if args.platforms else list(FETCH_PLATFORMS)
    bad = set(platforms) - set(FETCH_PLATFORMS)
    if bad:
        raise SystemExit(f"no fetch for {sorted(bad)}; fetch platforms are {FETCH_PLATFORMS}")

    if args.plan:
        return print_plan(cfg, platforms, plan)

    if not args.dsn:
        raise SystemExit("--dsn is required (a local database; there is no default)")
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
    return run(cfg, args.topic, platforms, dsn, dry_run=args.dry_run)


def print_plan(cfg, platforms, plan) -> int:
    from collect.coding_lane.harvest import _cost

    for p in platforms:
        cap = int(cfg.run["max_requests"][p])
        rows = [(q, _cost(cfg, p, q)) for _, q in plan(cfg, [p])]
        total = sum(c for _, c in rows)
        extra = ""
        if p == "devto":
            n = int(cfg.run["devto"]["max_fetch_per_query"])
            extra = f" + up to {n} article fetch(es) per query"
        print(f"{p}: {len(rows)} quer(ies), {total} request(s){extra}, cap {cap}")
        for q, c in rows:
            print(f"    {c:>2}  {q}")
    return 0


def run(cfg, topic: str, platforms: list[str], dsn: str, *, dry_run: bool) -> int:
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
        raise SystemExit(f"{sorted(missing)} missing on this database: run --init first. "
                         "Nothing was requested.")

    print(f"harvest: topic {topic}, platforms {platforms}")
    got = harvest(cfg, topic=topic, platforms=platforms, contract=load_sources(),
                  store=RawStore(Path(settings().raw_store_path), remote=None),
                  client_factory=build_client)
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
    if got.quota:
        print(f"quota: {got.quota}")
    if dry_run:
        print("dry run: nothing written")
        return 0

    run_id = f"coding-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    with psycopg.connect(dsn) as conn:
        store.start_run(conn, run_id, topic=topic, platforms=platforms, cfg=cfg)
        new = store.upsert_items(conn, items, cfg=cfg, topic=topic, run_id=run_id)
        errors = [s for s in got.queries if s.status == "error"]
        store.finish_run(conn, run_id, status="ok", requests=got.requests, quota=got.quota,
                         queries=got.queries,
                         detail=f"{len(errors)} quer(ies) failed" if errors else None)
    print(f"run {run_id}: {len(items)} written, {new} new to this database")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    raise SystemExit(main())

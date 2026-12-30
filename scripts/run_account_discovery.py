"""Account discovery: find genuine accounts that post their own use of AI in an industry
(PROPOSED, feat/iai-account-discovery, Parvathi; rebuilt 2026-12-16).

    python scripts/run_account_discovery.py --plan
        the searches, the caps and the most a run spends; no network, no database
    python scripts/run_account_discovery.py --dry-run
        the searches and the step 1-2 counts only: no account is written, no lookup,
        no model call. X quota IS spent, and the run is recorded as a dry run.
    python scripts/run_account_discovery.py
        the run: searches, junk checks, lookups, counts, the account model
    python scripts/run_account_discovery.py --no-model
        the run without the account model (no OpenRouter call). X's metered lookups
        are not made either: an account that is looked up and then not asked has to
        be looked up again. Bluesky's free lookups still run
    python scripts/run_account_discovery.py --accounts x:handle bluesky:handle ...
        ONLY THESE ACCOUNTS, through steps 4 to 7 again (no search): to see how
        accounts already looked up fare under changed checks. Each must have been
        found before. A low rating in this mode is never final
    python scripts/run_account_discovery.py --archive [--dry-run]
        THE KEPT KEYWORD POSTS in place of the searches, one platform a run: the
        industry AI lane's kept posts that a keyword query found (never an AI Watch
        post), read from `ARCHIVE_SOURCE_ENV`'s database in a READ-ONLY session (Bluesky's
        engagement read again free; X's stored figure kept as a lower bound, no
        request), then steps 2 to 7 as usual. It writes to its own
        schema on this machine (`disc.ARCHIVE_SCHEMA`), never beside the search runs'
        accounts. The posts are read once a pipeline version: a later --archive run
        works through the queue the first one left

THE STEPS (contract/account_discovery.yaml; collect/industry_ai/discovery.py):
  1 search  2 known and junk accounts  3 the lookup queue  4 lookups
  5 account junk  6 enough to read  7 the account model  8 a person (the page)

A RUN BY HAND WRITES THIS MACHINE'S DATABASE ONLY (Parvathi, 2026-12-16): with no
DATABASE_URL set, a run uses this machine's database (`LOCAL_DSN`, the one
`run-backend.py --local` uses) and says so; a DATABASE_URL that is not this machine
is refused. Only the weekly run (`--scheduled`, below) writes the shared database,
migrated 2026-12-25 (#854). No post is stored: posts are read in memory, and only accounts,
counts, labels and (for an account the model rated) the openings of at most three
listed posts are written. The stored backlog is never read.

RUN BY HAND. It refuses to start while a nightly run that shares the RapidAPI key is
going (`WAITS_FOR`), and it holds X to `search.x_daily_requests` a day over every
run recorded that day. Every request it makes is on the record: a dry run and a run
that failed both leave a row in `iai_discovery_run` with the requests they made.

THE WEEKLY RUN (`--scheduled`, .github/workflows/account-discovery.yml, Parvathi
2026-12-25) writes the SHARED database from GitHub's runner. Its console is a public
log: counts only (`RunLog.say_item`), no database address, a database error by its
type only. Its two files below are on the runner and are lost when the job ends; the
run row in the shared database keeps the summary.

THE LOG. Each run writes two files on this machine, both outside git (`logs/` and
`var/` are ignored), and names them in its first lines:
  logs/discovery-<run_id>.log     everything printed, each line timed: the budget,
                                  every step's counts, every stop and failure with its
                                  traceback. Admin -> Account discovery opens it.
  var/discovery/<run_id>.jsonl    one JSON line per event: the run's start and end,
                                  every query with its status, every step's counts,
                                  every account set aside (step and reasons) and every
                                  rating. It names accounts, so it stays local.
The database keeps the summary (`iai_discovery_run`: requests, every query's status,
the counts). A dry run and a failed run are logged and recorded the same way.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import random
import re
import sys
import time
import traceback
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect.config import settings  # noqa: E402
from collect.db import KEEPALIVE_PARAMS  # noqa: E402
from collect.industry_ai import community_discovery as cd  # noqa: E402
from collect.industry_ai import config as iai_config  # noqa: E402
from collect.industry_ai import discovery as disc  # noqa: E402
from scripts.community_branch import idle  # noqa: E402,F401 - used by main()

#: Where each run's JSON lines go, beside the model fetch's var/fetch/.
EVENTS_DIR = ROOT / "var" / "discovery"
TABLES = ("iai_discovery_run", "iai_candidate", "iai_set_aside", "iai_discovery_rating",
          "iai_decision")
#: The nightly workflows that use the RapidAPI key X is read with (the list
#: contract/browser_feeds.yaml used for its own search). A run waits for them.
WAITS_FOR = ("scheduled-fetches.yml", "agent-fetches.yml", "industry-ai-harvest.yml",
             "coding-lane.yml")
#: This machine's discovery database, as `run-backend.py --local` fixes it (the
#: portable cluster on 5433, trust auth, no password). Used when DATABASE_URL is unset
#: and .env names no LOCAL_DATABASE_URL (`local_dsn`).
LOCAL_DSN = "postgresql://postgres@localhost:5433/modelboard_parvathi_01"
#: The arms whose requests are X quota units.
X_ARMS = ("x", "x_voice", "x_lookup")
#: Where --archive reads the kept keyword posts: the shared database's address, read
#: from the environment or .env and never printed. The session is read-only.
ARCHIVE_SOURCE_ENV = "RAILWAY_DATABASE_URL"
#: The kept posts a keyword query found: kept, with text, and never found by an AI
#: Watch key (those are AI Watch's posts, which discovery does not read).
ARCHIVE_WHERE = ("verdict = 'kept' AND platform = ANY(%s) AND body IS NOT NULL "
                 "AND author_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM "
                 "unnest(query_keys) k WHERE k LIKE 'watch:%%')")


class RunLog:
    """The transcript (printed and written to logs/discovery-<run_id>.log) and the
    event file (var/discovery/<run_id>.jsonl). A character the console cannot encode
    is escaped, never fatal."""

    def __init__(self, run_id: str | None, *, private: bool = False,
                 scrub: tuple[str, ...] = ()):
        self.run_id = run_id
        self.text = self.events = None
        # A SCHEDULED RUN'S CONSOLE IS PUBLIC (a public repository's Action log, #861
        # review): `say_item` lines - one account or community each, with its handle,
        # its labels and code's rating - go to the log file only, and every line is
        # scrubbed of the database address (`scrub`) before it is printed or written.
        self.private = private
        self.scrub = tuple(s for s in scrub if s)
        if run_id:
            from logging_setup import logs_dir

            d = logs_dir()
            d.mkdir(parents=True, exist_ok=True)
            self.text_path = d / f"discovery-{run_id}.log"
            EVENTS_DIR.mkdir(parents=True, exist_ok=True)
            self.events_path = EVENTS_DIR / f"{run_id}.jsonl"
            self.text = self.text_path.open("a", encoding="utf-8")
            self.events = self.events_path.open("a", encoding="utf-8")

    def _clean(self, line: str) -> str:
        for s in self.scrub:
            line = line.replace(s, "<the shared database>")
        return line

    def say_item(self, line: str = "") -> None:
        """One account's or community's line: in a scheduled run, the log file only."""
        if self.private:
            self._file(self._clean(line))
        else:
            self.say(line)

    def _file(self, line: str) -> None:
        if self.text:
            self.text.write(f"{datetime.now(UTC):%H:%M:%S} {line}\n")
            self.text.flush()

    def say(self, line: str = "") -> None:
        line = self._clean(line)
        try:
            print(line, flush=True)
        except UnicodeEncodeError:
            enc = sys.stdout.encoding or "ascii"
            print(line.encode(enc, "backslashreplace").decode(enc), flush=True)
        self._file(line)

    def event(self, kind: str, **data) -> None:
        if self.events:
            self.events.write(disc.as_json({"at": datetime.now(UTC), "event": kind, **data})
                              + "\n")
            self.events.flush()

    def capture_logging(self) -> None:
        """EVERY LIBRARY WARNING TO THE LOG FILE, NONE TO THE PUBLIC LOG (#861 review):
        Python's `logging` bypasses `say`, and with no handler it prints WARNING and
        above to stderr - the Action's log. The spend mirror's warning carries the
        database connection's error (host and address), and the Reddit adapter's
        names the subreddit. In a scheduled run the root logger writes, scrubbed, to
        this run's log file only."""
        import logging

        run_log = self

        class _ToFile(logging.Handler):
            def emit(self, record):
                # A log line must never end a run.
                with contextlib.suppress(Exception):
                    run_log._file(run_log._clean(
                        f"[{record.levelname} {record.name}] {record.getMessage()}"))

        root = logging.getLogger()
        for h in list(root.handlers):
            root.removeHandler(h)
        root.addHandler(_ToFile())
        root.setLevel(logging.WARNING)
        for name in list(logging.root.manager.loggerDict):
            lg = logging.getLogger(name)
            for h in list(lg.handlers):
                lg.removeHandler(h)
            lg.propagate = True

    def close(self) -> None:
        for f in (self.text, self.events):
            if f:
                f.close()


# ── what a run may spend ─────────────────────────────────────────────────────────────


def x_used_today(conn, now: datetime) -> int:
    """X requests every run recorded today has made (UTC day), dry and failed runs
    included: the day's cap is counted over all of them."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # OVER BOTH SOURCES' RUNS (2026-12-17): a kept-posts run and a search run spend
    # the same RapidAPI key, so neither may read only its own tables.
    total = 0
    for schema in ("public", disc.ARCHIVE_SCHEMA):
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL",
                            (f"{schema}.iai_discovery_run",)).fetchone()[0]:
            continue
        rows = conn.execute(f"SELECT requests FROM {schema}.iai_discovery_run "
                            "WHERE started_at >= %s", (start,)).fetchall()
        total += sum(int((r[0] or {}).get(arm) or 0) for r in rows for arm in X_ARMS)
    return total


def run_caps(dcfg: dict, platforms: tuple[str, ...], x_used: int, *,
             archive: bool = False) -> dict:
    """The requests this run may make: {search: {arm: n}, lookup: {platform: n},
    x_left: n}. Each arm's own cap, and for X no more than the day's cap leaves
    (`search.x_daily_requests` less what today's runs already made), given to the
    first-person searches first, then the other searches, then the lookups."""
    s, lk = dcfg["search"], dcfg["lookup"]
    left = max(int(s["x_daily_requests"]) - int(x_used), 0)
    # A kept-posts run makes no search, so it keeps none of the day's X units for one.
    search = {arm: int(s["max_requests"][arm])
              if arm.split("_")[0] in platforms and not archive else 0
              for arm in disc.ARMS}
    x_left = left
    for arm in ("x_voice", "x"):
        search[arm] = min(search[arm], x_left)
        x_left -= search[arm]
    lookup = {"x": min(int(lk["max_accounts"]["x"]) * int(lk["x_pages"]), x_left)
              if "x" in platforms else 0,
              "bluesky": int(lk["max_accounts"]["bluesky"]) * int(lk["bluesky_pages"])
              if "bluesky" in platforms else 0}
    return {"search": search, "lookup": lookup, "x_left": left}


def say_budget(dcfg: dict, caps: dict, platforms: tuple[str, ...], say, *,
               archive: bool = False) -> None:
    """THE MOST THIS RUN CAN SPEND, from the caps (each is checked before a request).
    A kept-posts run makes no search: its first step reads each kept post's engagement
    again instead, 25 posts a request."""
    j = dcfg["judge"]
    say("\nBudget: the most this run can spend")
    if archive and "bluesky" in platforms:
        say(f"  {'bluesky kept posts':<24} one request per {disc.PROFILES_PER_REQUEST} kept "
            "posts, to read their engagement again (free); no search")
    if archive and "x" in platforms:
        say(f"  {'x kept posts':<24} no request: the stored engagement is read as a lower "
            "bound; no search")
    for arm, n in caps["search"].items():
        if arm.split("_")[0] in platforms and not archive:
            say(f"  {arm + ' search':<24} at most {n} request(s)"
                + ("" if arm.startswith("x") else " (free)"))
    for p, n in caps["lookup"].items():
        if p in platforms:
            say(f"  {p + ' lookups':<24} at most {n} request(s)" + ("" if p == "x" else " (free)"))
    if "x" in platforms:
        x = caps["search"]["x"] + caps["search"]["x_voice"] + caps["lookup"]["x"]
        say(f"  X in all                 at most {x} RapidAPI quota unit(s); "
            f"{caps['x_left']} left of today's {dcfg['search']['x_daily_requests']}")
    if j["enabled"]:
        say(f"  Account model            {j['model']} on OpenRouter, one call per account "
            f"that passed every code step, at most {j['max_calls']} call(s), stopped at "
            f"${j['daily_budget_usd']} a day")
        from judge.industry_ai import discovery_judge

        say(f"  {'':<24} the day's spend is read from {discovery_judge.spend_read_from()}")
    else:
        say("  Account model            off (judge.enabled is false): $0")


def say_plan(dcfg: dict, cfg, platforms: tuple[str, ...], say) -> None:
    planned = disc.plan(dcfg, cfg, platforms=platforms)
    s, lk = dcfg["search"], dcfg["lookup"]
    say(f"\nSearches (plan only; nothing is requested): {len(planned)}")
    for arm in disc.ARMS:
        qs = disc.in_turn([p for p in planned if p.arm == arm], {})
        if not qs:
            continue
        say(f"  {arm}: {len(qs)} quer(ies), cap {s['max_requests'][arm]} request(s)")
        for p in qs:
            say(f"    {p.domain:<24} {p.query}")
    say(f"\nLookups: up to {lk['max_accounts']} account(s) a run "
        f"({int(float(lk['random_share']) * 100)}% drawn at random), each account's own "
        f"posts back {lk['lookback_days']} days; X {lk['x_pages']} timeline page(s), "
        f"Bluesky {lk['bluesky_pages']} page(s) an account, plus Bluesky profiles")


# ── the database: LOCAL ONLY ─────────────────────────────────────────────────────────


def _address_parts(dsn: str) -> tuple[str, ...]:
    """The pieces of a database address a log line must never show: the whole
    address, and its host and host:port (#861 review, 2)."""
    from urllib.parse import urlparse

    u = urlparse(dsn)
    parts = [dsn]
    if u.hostname:
        parts += [f"{u.hostname}:{u.port}" if u.port else u.hostname, u.hostname]
    return tuple(parts)


def done_this_week(conn, platforms: tuple[str, ...], now: datetime) -> str | None:
    """THE RUN OF THIS PART THAT ALREADY FINISHED THIS WEEK (since Sunday 00:00 UTC),
    or None (#861 review, 5): the workflow has three Sunday slots, because GitHub starts
    scheduled runs late and a slot can meet another RapidAPI run and refuse; the first
    to finish does the week's run and the later slots stand down. A dry, failed or
    refused run does not count, so the next slot tries again; nor does a finished run
    whose searches STOPPED on a platform (`counts.search.stopped`: skipped, or provider
    failures in a row), which found little or nothing there (#861 review). Its status
    stays `finished`, which `last_answered` reads. A Reddit run says the same another
    way: `counts.communities.search.not_asked`, the keywords left when three in a row
    failed."""
    start = (now - timedelta(days=(now.weekday() + 1) % 7)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    row = conn.execute(
        "SELECT id FROM iai_discovery_run WHERE status = 'finished' AND mode = 'run' "
        "AND started_at >= %s AND detail->'platforms' @> %s::jsonb "
        "AND coalesce(counts->'search'->'stopped', '{}'::jsonb) IN ('{}'::jsonb, "
        "'[]'::jsonb, 'null'::jsonb) "
        "AND coalesce((counts->'communities'->'search'->>'not_asked')::int, 0) = 0 "
        "ORDER BY started_at DESC LIMIT 1", (start, json.dumps(list(platforms)))).fetchone()
    conn.commit()
    return row[0] if row else None


def scheduled_refusal(env=os.environ) -> str | None:
    """WHY `--scheduled` IS REFUSED HERE, or None (Parvathi, 2026-12-25): the weekly
    run writes the SHARED database, and only the weekly workflow may do that - on
    GitHub's runner (`GITHUB_ACTIONS=true`), under `ENVIRONMENT=staging`, which is
    what lets `judge.writeguard` pass a remote database. A run from a laptop stays
    on the local database, whatever its environment says."""
    if env.get("GITHUB_ACTIONS") != "true":
        return "--scheduled runs only in the weekly GitHub workflow"
    if env.get("ENVIRONMENT") != "staging":
        return "--scheduled needs ENVIRONMENT=staging"
    if not (env.get("DATABASE_URL") or "").strip():
        return "--scheduled needs DATABASE_URL (the shared database): not set"
    return None


def local_dsn(*, scheduled: bool = False) -> str:
    from judge.writeguard import check as writeguard_check
    from judge.writeguard import is_local

    if scheduled:
        why = scheduled_refusal()
        if why:
            raise SystemExit(f"refusing: {why}. Nothing was requested.")
        dsn = os.environ["DATABASE_URL"].strip()
        writeguard_check(dsn, command="run_account_discovery --scheduled")
        return dsn
    dsn = (os.environ.get("DATABASE_URL") or settings().database_url or "").strip()
    if not dsn:
        # settings() has read .env by now. LOCAL_DATABASE_URL there is this machine's
        # cluster where it is not on 5433 (as run-backend.py --local reads it).
        dsn = os.environ.get("LOCAL_DATABASE_URL", "").strip() or LOCAL_DSN
    if not is_local(dsn):
        raise SystemExit("refusing: DATABASE_URL is not this machine. A run by hand "
                         "writes the local database only; the shared one is written by "
                         "the weekly workflow (--scheduled). Nothing was requested.")
    writeguard_check(dsn, command="run_account_discovery")
    # The spend ledger and the registry read DATABASE_URL themselves: they must see
    # the same local database, never another one.
    os.environ["DATABASE_URL"] = dsn
    return dsn


def missing_tables(conn, tables: tuple[str, ...] = TABLES) -> list[str]:
    """The discovery tables missing from the schema this run writes to (public, or the
    archive schema under --archive)."""
    have = {r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = "
        "current_schema() AND table_name = ANY(%s)", (list(tables),)).fetchall()}
    return [t for t in tables if t not in have]


def say_community_plan(ccfg: dict, cfg, say) -> None:
    """The community branch's searches and caps; no network, no database."""
    planned = cd.plan(ccfg)
    by = Counter(d for p in planned for d in p["industries"])
    s = ccfg["community_search"]
    r = ccfg["reads"]
    say(f"\nReddit communities ({ccfg['pipeline_version']}): {len(planned)} keyword(s), "
        f"{s['keywords_per_run']} asked a run (longest ago first), {s['pages_per_keyword']} "
        "page(s) each; discovery only, nothing added to any list")
    for d, n in sorted(by.items()):
        say(f"  {cfg.domains[d].name:<34} {n}")
    say(f"  caps: searches {s['max_requests']} (retries included, {s['retries']} after "
        f"{s['retry_wait_seconds']} s), listings {r['max_per_run']} x {r['pages']} page(s) "
        f"(tiers {r['read_tiers']}, {r['sample_share']:.0%} drawn from tiers "
        f"{r['sample_tiers']}), {s['per_minute']} a minute, day "
        f"{ccfg['reddit_daily_requests']} Reddit requests; no model call")


def use_archive_schema(conn) -> str:
    """THE ARCHIVE RUN'S OWN SCHEMA, made on first use as a copy of the five tables'
    shape (`LIKE ... INCLUDING ALL`), then put first on the search path for the whole
    session: every discovery table this run reads or writes is the archive's, and every
    other table (the spend ledger, the registry) is still public's. Returns a note."""
    s = disc.ARCHIVE_SCHEMA
    made = conn.execute("SELECT to_regnamespace(%s) IS NULL", (s,)).fetchone()[0]
    missing = [t for t in TABLES if conn.execute(
        "SELECT to_regclass(%s) IS NULL", (f"{s}.{t}",)).fetchone()[0]]
    if missing and missing_tables_public(conn):
        raise SystemExit("the discovery tables are missing from public too: apply "
                         "migration 20261216T1100 first. Nothing was requested.")
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {s}")
    for t in missing:
        conn.execute(f"CREATE TABLE IF NOT EXISTS {s}.{t} (LIKE public.{t} INCLUDING ALL)")
    conn.execute(f"SET search_path TO {s}, public")
    conn.commit()
    return (f"schema {s}: " + ("made now" if made else
                               f"{len(missing)} table(s) added" if missing else "in place"))


def missing_tables_public(conn) -> list[str]:
    return [t for t in TABLES if conn.execute(
        "SELECT to_regclass(%s) IS NULL", (f"public.{t}",)).fetchone()[0]]


def archive_read_by(conn, version: str, platforms: tuple[str, ...]) -> str | None:
    """The finished archive run of this pipeline version that already read the kept
    posts of EVERY platform asked, if one did: they are read once, and later runs work
    through its queue. The first run (2026-12-17) recorded no platforms; it read
    Bluesky only."""
    read: dict[str, str] = {}
    for rid, plats in conn.execute(
            "SELECT id, detail->'platforms' FROM iai_discovery_run WHERE status = "
            "'finished' AND mode = 'run' AND pipeline_version = %s AND detail->>'source' "
            "= 'kept_posts' AND (counts->'search'->>'posts')::int > 0 ORDER BY started_at",
            (version,)).fetchall():
        for p in (plats or ["bluesky"]):
            read.setdefault(p, rid)
    if all(p in read for p in platforms):
        return read[platforms[0]]
    if any(p in read for p in platforms):
        raise SystemExit("--archive: the kept posts of " + ", ".join(
            p for p in platforms if p in read) + " were read already; run each platform "
            "on its own. Nothing was requested.")
    return None


def archive_handles(rows: list[dict]) -> dict[tuple[str, str], dict]:
    """Each X author's handle from its kept post's link (x.com/<handle>/status/<id>).
    Bluesky's links name the DID; its handles come from the free bio read."""
    out: dict[tuple[str, str], dict] = {}
    for r in rows:
        parts = (r["url"] or "").split("/")
        if r["platform"] == "x" and len(parts) > 4 and parts[4] == "status":
            out.setdefault(("x", str(r["author_id"])), {"handle": parts[3]})
    return out


def read_archive(platforms: tuple[str, ...]) -> list[dict]:
    """THE KEPT KEYWORD POSTS, from `ARCHIVE_SOURCE_ENV`'s database in a session that
    is READ-ONLY (checked, not assumed). The address is never printed."""
    import psycopg
    from dotenv import dotenv_values
    from psycopg.rows import dict_row

    dsn = (os.environ.get(ARCHIVE_SOURCE_ENV)
           or dotenv_values(ROOT / ".env").get(ARCHIVE_SOURCE_ENV) or "").strip()
    if not dsn:
        raise SystemExit(f"--archive: {ARCHIVE_SOURCE_ENV} is not set. Nothing was "
                         "requested.")
    with psycopg.connect(dsn, options="-c default_transaction_read_only=on",
                         connect_timeout=20, row_factory=dict_row) as src:
        if src.execute("SHOW default_transaction_read_only").fetchone()[
                "default_transaction_read_only"] != "on":
            raise SystemExit("--archive: the source session is not read-only. Nothing "
                             "was requested.")
        return src.execute(
            "SELECT id, platform, external_id, url, title, body, created_at, author_id, "
            "lang, engagement, link, reply_to, query_keys, first_seen_at, media_kind, "
            f"media_text, media_text_from FROM iai_item WHERE {ARCHIVE_WHERE} "
            "ORDER BY id", (list(platforms),)).fetchall()


def last_answered(conn, version: str) -> dict[str, datetime]:
    """Each query's key -> when it last ANSWERED: the start of the newest FINISHED run
    (never a dry run, never a failed one) OF THIS PIPELINE VERSION in which its status
    was `ok`. A failed run's searches move no window: what they found was never
    written. Another version's run moves none either (2026-12-17): disc-6 reads the
    most-engaged posts old enough to judge, and the windows earlier versions read
    newest-first were never read that way."""
    rows = conn.execute(
        "SELECT q->>'key', max(r.started_at) FROM iai_discovery_run r, "
        "jsonb_array_elements(r.queries) q WHERE r.status = 'finished' AND r.mode = 'run' "
        "AND r.pipeline_version = %s AND q->>'status' = 'ok' AND q->>'key' LIKE %s "
        "GROUP BY 1", (version, disc.SEARCH_KEY + "%")).fetchall()
    return {k: at for k, at in rows if not k.startswith(disc.LOOKUP_KEY)}


def kept_posts_accounts(conn) -> set[tuple[str, str]]:
    """Every account the kept posts' runs hold (candidates and set-asides), when this
    run is a SEARCH run and those tables exist; else none."""
    s = disc.ARCHIVE_SCHEMA
    if (conn.execute("SELECT current_schema()").fetchone()[0] == s
            or not conn.execute("SELECT to_regclass(%s) IS NOT NULL",
                                (f"{s}.iai_candidate",)).fetchone()[0]):
        return set()
    return {tuple(r) for r in conn.execute(
        f"SELECT platform, account_id FROM {s}.iai_candidate UNION "
        f"SELECT platform, account_id FROM {s}.iai_set_aside").fetchall()}


def known_accounts(conn, cfg, now: datetime) -> tuple[dict[tuple[str, str], str],
                                                    dict[str, set[str]]]:
    """(account -> why a search finding it again changes nothing, watched handles per
    platform). Skipped: on an AI Watch list (by its stored X id here, by handle through
    `watched`); already decided by a person; waiting for a person; set aside for good;
    set aside with its recheck not yet due. A set-aside whose recheck IS due is not
    here: the search queues it again.

    AND, ON A SEARCH RUN, EVERY ACCOUNT THE KEPT POSTS ALREADY HANDLED (2026-12-17,
    Parvathi: "skip it in every case, rated or set aside too"): any account in the
    kept posts' schema, queued, set aside, rated, on To review or decided, as
    `found_in_kept_posts`. Read first, so a reason of its own below takes over."""
    skip: dict[tuple[str, str], str] = dict.fromkeys(kept_posts_accounts(conn),
                                                     "found_in_kept_posts")
    for platform, aid, status in conn.execute(
            "SELECT platform, account_id, status FROM iai_candidate "
            "WHERE status IN ('to_review', 'verified', 'rejected')").fetchall():
        skip[(platform, aid)] = f"already_{status}"
    for platform, aid, final, recheck in conn.execute(
            "SELECT platform, account_id, final, recheck_after FROM iai_set_aside").fetchall():
        if final:
            skip[(platform, aid)] = "dropped_for_good"
        elif recheck is not None and recheck > now:
            skip[(platform, aid)] = "recheck_not_due"
    if conn.execute("SELECT to_regclass('public.iai_x_account')").fetchone()[0]:
        for (uid,) in conn.execute("SELECT user_id FROM iai_x_account").fetchall():
            skip[("x", str(uid))] = "on_a_watch_list"
    watched = {"x": {h.lower() for h in cfg.watch.get("x", [])},
               "bluesky": {h.lower() for h in cfg.watch.get("bluesky", [])}}
    return skip, watched


def set_aside(conn, run_id: str, step: str, who: tuple[str, str], *, handle: str | None,
              reasons: list[str], counts: dict, final: bool,
              recheck_after: datetime | None) -> None:
    """One account SET ASIDE: its row with the step, the reasons and the counts they
    were read from, and its candidate row (when it has one) marked so. `final`: never
    looked at again. A person's decision is never overwritten."""
    conn.execute(
        "INSERT INTO iai_set_aside (platform, account_id, handle, step, reasons, counts, "
        "run_id, final, recheck_after) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (platform, account_id) DO UPDATE SET handle = coalesce(EXCLUDED.handle, "
        "iai_set_aside.handle), step = EXCLUDED.step, reasons = EXCLUDED.reasons, "
        "counts = EXCLUDED.counts, run_id = EXCLUDED.run_id, set_aside_at = now(), "
        "final = EXCLUDED.final, recheck_after = EXCLUDED.recheck_after, audit = false",
        (*who, handle, step, reasons, disc.as_json(counts), run_id, final, recheck_after))
    conn.execute(
        "UPDATE iai_candidate SET status = 'set_aside' WHERE platform = %s AND "
        "account_id = %s AND status IN ('queued', 'set_aside')", who)


def queue_found(conn, run_id: str, machine: str, who: tuple[str, str], a: dict) -> None:
    """One author the searches found that is neither known nor junk: queued for a
    lookup, or its row refreshed with how this run found it. An account set aside
    whose recheck is due is queued again, its set-aside row removed."""
    conn.execute("DELETE FROM iai_set_aside WHERE platform = %s AND account_id = %s "
                 "AND NOT final", who)
    conn.execute(
        "INSERT INTO iai_candidate (platform, account_id, handle, status, guessed, found, "
        "first_seen_run, last_seen_run, machine) VALUES (%s,%s,%s,'queued',%s,%s,%s,%s,%s) "
        "ON CONFLICT (platform, account_id) DO UPDATE SET "
        "handle = coalesce(EXCLUDED.handle, iai_candidate.handle), "
        "guessed = (SELECT coalesce(array_agg(DISTINCT g ORDER BY g), '{}') FROM "
        "unnest(iai_candidate.guessed || EXCLUDED.guessed) g), "
        # How search found it adds up over runs: first-person once is first-person;
        # the queries are every query that ever found it.
        "found = jsonb_build_object("
        "'first_person', coalesce((iai_candidate.found->>'first_person')::boolean, false) "
        "OR (EXCLUDED.found->>'first_person')::boolean, "
        "'queries', (SELECT coalesce(jsonb_agg(DISTINCT q), '[]'::jsonb) FROM "
        "jsonb_array_elements(coalesce(iai_candidate.found->'queries', '[]'::jsonb) "
        "|| (EXCLUDED.found->'queries')) q), "
        "'posts', coalesce((iai_candidate.found->>'posts')::int, 0) "
        "+ (EXCLUDED.found->>'posts')::int, "
        # The industries the engaged found posts named in their own words (disc-6).
        "'named', (SELECT coalesce(jsonb_agg(DISTINCT n), '[]'::jsonb) FROM "
        "jsonb_array_elements(coalesce(iai_candidate.found->'named', '[]'::jsonb) "
        "|| coalesce(EXCLUDED.found->'named', '[]'::jsonb)) n), "
        # The queue order's two signals (2026-12-17): engaged posts naming an industry
        # add up; the bio's job words are the newest read, else the last known.
        "'named_posts', coalesce((iai_candidate.found->>'named_posts')::int, 0) "
        "+ coalesce((EXCLUDED.found->>'named_posts')::int, 0), "
        # The days those posts were written add up too (the queue's first group),
        # and so do the engaged found posts that were replies.
        "'named_days', (SELECT coalesce(jsonb_agg(DISTINCT d ORDER BY d), '[]'::jsonb) "
        "FROM jsonb_array_elements(coalesce(iai_candidate.found->'named_days', '[]'::jsonb) "
        "|| coalesce(EXCLUDED.found->'named_days', '[]'::jsonb)) d), "
        "'replies', coalesce((iai_candidate.found->>'replies')::int, 0) "
        "+ coalesce((EXCLUDED.found->>'replies')::int, 0), "
        "'roles', coalesce(EXCLUDED.found->'roles', iai_candidate.found->'roles')), "
        "status = CASE WHEN iai_candidate.status = 'set_aside' THEN 'queued' "
        "ELSE iai_candidate.status END, "
        "last_seen_run = EXCLUDED.last_seen_run, last_seen_at = now()",
        (*who, a["handle"], a["guessed"], disc.as_json(a["found"]), run_id, run_id, machine))


def queued(conn, platforms: tuple[str, ...], version: str) -> dict[str, list[dict]]:
    """Every account waiting for a lookup, by platform, that a search OF THIS PIPELINE
    VERSION last found (2026-12-17): an account an earlier version queued never passed
    `search.post_engagement`, so it waits until a search finds an engaged post of its
    own, and `retention.candidate_days` removes it otherwise. No stored backlog is read."""
    out: dict[str, list[dict]] = {p: [] for p in platforms}
    for r in conn.execute(
            "SELECT c.platform, c.account_id, c.handle, c.guessed, c.found, c.last_seen_at, "
            "c.lookup_failures, c.asks FROM iai_candidate c JOIN iai_discovery_run r "
            "ON r.id = c.last_seen_run WHERE c.status = 'queued' "
            "AND c.platform = ANY(%s) AND r.pipeline_version = %s",
            (list(platforms), version)).fetchall():
        out[r[0]].append({"platform": r[0], "account_id": r[1], "handle": r[2],
                          "guessed": list(r[3] or []), "found": r[4] or {},
                          "last_seen_at": r[5], "lookup_failures": r[6], "asks": r[7]})
    return out


def run_detail(log_name: str, asked, archive: bool, dcfg: dict) -> dict:
    """The run row's `detail`: what was asked for, and THE LOOKUP PAGES IN FORCE, so runs
    either side of a change of `lookup.*_pages` are not compared as one (the version
    stays the same). A platform not asked, and Reddit, have no page figure."""
    pages = {f"{p}_pages": int(dcfg["lookup"][f"{p}_pages"])
             for p in ("x", "bluesky") if p in asked}
    return {"log": log_name, "platforms": list(asked),
            "source": "kept_posts" if archive else "search", **pages}


def found_step(who: tuple[str, str], a: dict, skip: dict, watched: dict,
               waiting: set) -> str:
    """STEP 2 FOR ONE FOUND AUTHOR, as the run log counts it: a known account's reason,
    `junk`, `no_post_kept`, `low_post_engagement` (set aside), `queued_already`,
    `posts_not_judged_yet` or `queued`.

    AN ACCOUNT ALREADY WAITING FOR ITS LOOKUP KEEPS ITS PLACE (`waiting`): one engaged
    post brought it in, and a later search that finds only a low post of its own takes
    nothing back. Until 2026-12-30 that search set it aside."""
    handle = (a["handle"] or "").lower()
    if handle and handle in watched.get(who[0], set()):
        return "on_a_watch_list"
    if who in skip:
        return skip[who]
    if a["junk_reasons"]:
        return "junk"
    if not a["kept"]:
        return "no_post_kept"
    if a["engaged"]:
        return "queued"
    if a["post_engagement"]["low"]:
        # Kept posts were judged and none had the engagement (`search.post_engagement`):
        # set aside, with no wait.
        return "queued_already" if who in waiting else "low_post_engagement"
    # Its kept posts are all too young (or their engagement unreported): nothing
    # written; the next run's overlap finds them again, older.
    return "posts_not_judged_yet"


def low_ratings_before(conn, who: tuple[str, str], keep: int) -> int:
    """How many answered ratings under `keep` the account already has."""
    return conn.execute(
        "SELECT count(*) FROM iai_discovery_rating WHERE platform = %s AND account_id = %s "
        "AND state = 'answered' AND rating < %s", (*who, keep)).fetchone()[0]


def parse_named(names: list[str]) -> list[tuple[str, str]]:
    """`--accounts` as (platform, handle or id), each checked: a platform discovery
    reads, then a colon, then the account."""
    out = []
    for x in names:
        platform, _, who = x.partition(":")
        if platform not in disc.PLATFORMS or not who.strip():
            raise SystemExit(f"--accounts: {x!r} is not PLATFORM:HANDLE with a platform "
                             f"of {', '.join(disc.PLATFORMS)}. Nothing was requested.")
        out.append((platform, who.strip().lstrip("@")))
    return out


def named_rows(conn, named: list[tuple[str, str]], platforms: tuple[str, ...]
               ) -> tuple[dict[str, list[dict]], dict[str, list[dict]], list[str]]:
    """THE NAMED ACCOUNTS as queue rows (`pick` = named), found by handle (case
    ignored) or account id among the accounts discovery has found. An account a person
    decided on is left out (their decision stands), and so is one not found.
    Returns (queue, picked, the names left out)."""
    picked: dict[str, list[dict]] = {p: [] for p in platforms}
    missing = []
    for platform, who in named:
        r = conn.execute(
            "SELECT platform, account_id, handle, guessed, found, last_seen_at, "
            "lookup_failures, asks FROM iai_candidate WHERE platform = %s AND "
            "(lower(handle) = lower(%s) OR account_id = %s) AND status NOT IN "
            "('verified', 'rejected') LIMIT 1", (platform, who, who)).fetchone()
        if r is None or platform not in platforms:
            missing.append(f"{platform}:{who}")
            continue
        picked[platform].append({
            "platform": r[0], "account_id": r[1], "handle": r[2],
            "guessed": list(r[3] or []), "found": r[4] or {}, "last_seen_at": r[5],
            "lookup_failures": r[6], "asks": r[7], "pick": "named"})
    return {p: list(v) for p, v in picked.items()}, picked, missing


def draw_audit(conn, run_id: str, per_step: int, rng: random.Random) -> dict[str, int]:
    """THE AUDIT LIST (rule 8): up to `per_step` of this run's set-asides at each of
    junk (steps 2 and 5 together), post engagement (step 2), enough and model, drawn
    at equal chance - except that `few_industry_posts`, the unmeasured check, is drawn
    first at step 6. Marked `audit`; the page lists them apart from "To review".
    Returns the draws by step."""
    drawn = {}
    pe = disc.POST_ENGAGEMENT_REASON
    for name, steps in (("junk", ["search", "junk"]), ("post_engagement", ["search"]),
                        ("enough", ["enough"]), ("model", ["model"])):
        rows = conn.execute(
            "SELECT platform, account_id, reasons FROM iai_set_aside WHERE run_id = %s "
            "AND step = ANY(%s) ORDER BY platform, account_id", (run_id, steps)).fetchall()
        # The post-engagement hold-backs are their own draw, not junk.
        rows = [r for r in rows if (pe in r[2]) == (name == "post_engagement")
                or name not in ("junk", "post_engagement")]
        first = ([r for r in rows if "few_industry_posts" in r[2]] if name == "enough"
                 else [])
        rest = [r for r in rows if r not in first]
        rng.shuffle(first)
        rng.shuffle(rest)
        picks = (first + rest)[:per_step]
        for platform, aid, _ in picks:
            conn.execute("UPDATE iai_set_aside SET audit = true WHERE platform = %s "
                         "AND account_id = %s", (platform, aid))
        drawn[name] = len(picks)
    return drawn


def retention(conn, dcfg: dict, now: datetime) -> dict[str, int]:
    """A queued candidate no search has seen for `retention.candidate_days` is removed
    (with its ratings); a set-aside row older than `retention.set_aside_days` keeps
    only its id, step, reasons and date - which is what keeps a dropped account from
    being looked up again. The stored text is cleared apart, by `clear_text`, at the
    start of every run that is not a dry run."""
    r = dcfg["retention"]
    gone = conn.execute(
        "DELETE FROM iai_candidate WHERE status = 'queued' AND last_seen_at < %s "
        "RETURNING platform, account_id",
        (now - timedelta(days=int(r["candidate_days"])),)).fetchall()
    for who in gone:
        conn.execute("DELETE FROM iai_discovery_rating WHERE platform = %s AND "
                     "account_id = %s", tuple(who))
    cut = conn.execute(
        "UPDATE iai_set_aside SET counts = '{}'::jsonb, handle = NULL, audit = false "
        "WHERE set_aside_at < %s AND counts <> '{}'::jsonb",
        (now - timedelta(days=int(r["set_aside_days"])),)).rowcount
    return {"candidates_removed": len(gone), "set_asides_cut_down": cut}


def clear_text(conn, now: datetime, text_days: int) -> dict[str, int]:
    """THE TEXT DISCOVERY KEEPS IS CLEARED after `text_days`, the Industry AI lane's
    `retention.clear_text_after_days` (#854 review, 5), whatever the account's status:
    a rating's post openings (the links, industries and kinds stay, each marked
    `text_cleared`) and the stored profile bio (`profile.bio_cleared`). A cleared
    opening is never shown as an empty one (rule 6).

    RUN AT THE START OF EVERY RUN THAT IS NOT A DRY RUN, FOR BOTH SOURCES (#854
    review, 30): a communities-only or a failed run still clears, and a search run
    clears the kept-posts schema too. Commits."""
    text_cut = now - timedelta(days=int(text_days))
    openings = bios = 0
    for schema in ("public", disc.ARCHIVE_SCHEMA):
        if not conn.execute("SELECT to_regclass(%s) IS NOT NULL",
                            (f"{schema}.iai_discovery_rating",)).fetchone()[0]:
            continue
        o, b = _clear_text_in(conn, schema, text_cut)
        openings, bios = openings + o, bios + b
    conn.commit()
    return {"openings_cleared": openings, "bios_cleared": bios}


def _clear_text_in(conn, schema: str, text_cut: datetime) -> tuple[int, int]:
    openings = conn.execute(
        f"UPDATE {schema}.iai_discovery_rating SET evidence = (SELECT coalesce(jsonb_agg("
        "(e - 'text'::text) || '{\"text_cleared\": true}'::jsonb), '[]'::jsonb) "
        "FROM jsonb_array_elements(evidence) e) WHERE rated_at < %s AND EXISTS "
        "(SELECT 1 FROM jsonb_array_elements(evidence) e WHERE e ? 'text')",
        (text_cut,)).rowcount
    bios = conn.execute(
        f"UPDATE {schema}.iai_candidate SET counts = jsonb_set(counts, '{{profile}}', "
        "((counts->'profile') - 'bio'::text) || '{\"bio_cleared\": true}'::jsonb) "
        "WHERE looked_up_at < %s AND jsonb_typeof(counts->'profile') = 'object' "
        "AND counts->'profile' ? 'bio'", (text_cut,)).rowcount
    return openings, bios


def to_ai_experts(conn, who: tuple[str, str]) -> int:
    """PUT AN ACCOUNT ON TO REVIEW, AI EXPERTS LIST (2026-12-18): code alone, no model
    call and no rating (`disc.ai_expert_short`). Its step-6 set-aside, if any, is
    removed; a person verifies or rejects it on the page as on the industry lists."""
    n = conn.execute(
        "UPDATE iai_candidate SET status = 'to_review', on_list = 'ai_experts', "
        "industry = NULL, industry_from = NULL WHERE platform = %s AND account_id = %s "
        "AND status IN ('queued', 'set_aside')", who).rowcount
    conn.execute("DELETE FROM iai_set_aside WHERE platform = %s AND account_id = %s "
                 "AND NOT final", who)
    return n


def ai_experts_from_set_asides(conn, dcfg: dict, say, log) -> Counter:
    """THE SET-ASIDES ALREADY MADE, checked once against `enough.ai_experts` from their
    stored counts (no request, no model call): each account set aside at step 6 for
    `few_industry_posts` alone that meets the list's bar goes to To review, AI experts
    list. Accounts a person decided, or whose set-aside is final, are not touched."""
    got = Counter()
    rows = conn.execute(
        "SELECT s.platform, s.account_id, s.handle, s.counts FROM iai_set_aside s "
        "JOIN iai_candidate c USING (platform, account_id) WHERE s.step = 'enough' "
        "AND NOT s.final AND s.reasons = %s AND c.status = 'set_aside' "
        "ORDER BY s.platform, s.handle", (list(disc.AI_EXPERT_FROM),)).fetchall()
    for platform, aid, handle, c in rows:
        got["checked"] += 1
        if not (c or {}).get("facts"):
            got["no_counts_stored"] += 1
            continue
        short = disc.ai_expert_short(c, dcfg)
        if short:
            got.update(f"short:{r}" for r in short)
            continue
        if to_ai_experts(conn, (platform, aid)):
            got["to_ai_experts"] += 1
            say(f"  {platform} {handle or aid}: AI EXPERT (picked by code, no model call) | "
                f"{_glance(c)}")
            log.event("ai_expert", account=[platform, aid], handle=handle, source="set_aside")
    conn.commit()
    return got


def found_by(conn, who) -> str:
    """The keywords that found an account (`found.queries`), for its To review line."""
    row = conn.execute("SELECT found->'queries' FROM iai_candidate WHERE platform = %s "
                       "AND account_id = %s", who).fetchone()
    qs = [q.split(":", 3)[-1] for q in ((row or [None])[0] or [])]
    return "found by: " + ("; ".join(qs) if qs else "no keyword stored (kept posts or named)")


def say_closing(say, *, status, run_id, platforms, requests, counts, quota, record) -> None:
    """THE CLOSING BLOCK, as the model fetch log ends (Parvathi, 2026-12-22): status,
    requests, quota, model, tokens in and out, cost, results, duration. The cost is the
    tokens at OpenRouter's reported price, not an invoice."""
    m = counts.get("model") or {}
    t = m.get("tokens") or {}
    say("\n" + "=" * 64)
    say(f"RUN {status.upper()}  {run_id}  platforms {', '.join(platforms) or 'none'}")
    say("  requests   " + (", ".join(f"{k} {v}" for k, v in requests.items() if v) or "none"))
    for plat, q in (quota or {}).items():
        if isinstance(q, dict):
            say(f"  quota      {plat}: remaining {q.get('quota_remaining')}, "
                f"limit {q.get('quota_limit')}")
    if m:
        say(f"  model      asked {m.get('asked', 0)}, not asked {m.get('not_asked', 0)}; "
            f"to review {m.get('kept', 0)}, rated low {m.get('rated_low', 0)}")
        say(f"  tokens     in {t.get('in', 0)} (cached {t.get('cached', 0)}) "
            f"out {t.get('out', 0)}")
        say(f"  cost       ${m.get('usd', 0)} OpenRouter's reported cost per call, "
            "not an invoice")
    else:
        say("  model      none asked this run: tokens in 0 out 0, cost $0")
    lk = counts.get("lookup") or {}
    if lk:
        say("  lookups    " + ", ".join(f"{k} {n}" for k, n in sorted(lk.items())
                                      if isinstance(n, int)))
    say(f"  duration   {counts.get('seconds', 0)} s")
    say(f"  record     {record}")
    say("=" * 64)


def say_x_pace(say) -> None:
    """THE X PACING SO FAR (2026-12-18): how long the run waited between X requests and
    how many requests met a 429 (each attempt is charged)."""
    p = disc._X_PACE
    if p["min_seconds"] or p["cooldown"]:
        say(f"  X pacing: waited {p['waited']:.0f} s in all ({p['min_seconds']:.0f} s between "
            f"requests); {p['rate_limited']} request(s) met HTTP 429, each followed by a "
            f"{p['cooldown']:.0f} s pause")


def nightly_wait(say, *, still_running=None) -> None:
    """Refuse while a nightly run of a `WAITS_FOR` workflow is going: X is read with
    the RapidAPI key those runs use. Asked through GitHub's API, as
    scripts/nightly_guard.py asks; a question that cannot be asked refuses rather than
    reading as "not running"."""
    if still_running is None:
        from scripts.browser_feeds import _nightly_checker

        # THE CHECK USES THE `gh` LOGIN, NOT .env's GITHUB_TOKEN (2026-12-17): the run
        # reads .env into its environment when it picks the database, and `gh auth
        # token` prefers a GITHUB_TOKEN variable over its own login. An expired one in
        # .env then refused every run with a 401. A GH_TOKEN set on purpose still wins.
        hidden = os.environ.pop("GITHUB_TOKEN", None)
        try:
            still_running = _nightly_checker()
        except Exception as e:  # noqa: BLE001 - an unanswered question is not "not running"
            raise SystemExit(f"refusing: could not ask GitHub whether a nightly run is "
                             f"going ({e}). Nothing was requested.") from e
        finally:
            if hidden is not None:
                os.environ["GITHUB_TOKEN"] = hidden
    for name in WAITS_FOR:
        try:
            busy, why = still_running(name)
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"refusing: could not ask GitHub whether {name} is running "
                             f"({type(e).__name__}: {e}). Nothing was requested.") from e
        if busy:
            raise SystemExit(f"refusing: {why}; discovery shares its RapidAPI key, so it "
                             "waits. Try again later. Nothing was requested.")
    say(f"  no nightly run of {', '.join(WAITS_FOR)} is going")


# ── the run ──────────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true",
                      help="the searches, caps and budget; no network, no database")
    mode.add_argument("--dry-run", action="store_true",
                      help="searches and the step 1-2 counts only; no account written, no "
                           "lookup, no model call (X quota IS spent; the run is recorded)")
    ap.add_argument("--platforms", nargs="+", choices=(*disc.PLATFORMS, "reddit"),
                    help="default: x and bluesky. reddit runs the community branch "
                         "(subreddits, not accounts; no model call)")
    ap.add_argument("--scheduled", action="store_true",
                    help="the weekly GitHub workflow's run: writes the SHARED database "
                         "(DATABASE_URL); refused anywhere else (scheduled_refusal)")
    ap.add_argument("--skip-if-done-this-week", action="store_true",
                    help="with --scheduled: stand down when this part already finished "
                         "a run this week (the workflow's later Sunday slots)")
    ap.add_argument("--no-model", action="store_true",
                    help="skip the account model this run (no OpenRouter call); X's "
                         "metered lookups are then not made either")
    ap.add_argument("--accounts", nargs="+", metavar="PLATFORM:HANDLE",
                    help="re-run only these already-found accounts through steps 4-7 "
                         "(no search); a handle or an account id")
    ap.add_argument("--communities", nargs="+", metavar="NAME",
                    help="with --platforms reddit: read only these already-found communities"
                         " newest posts again (no community search), whatever their status; "
                         "their status is not changed, only their listing counts and labels")
    ap.add_argument("--read-found-by", metavar="RUN_ID",
                    help="with --platforms reddit: no community search; read, gate and grade "
                         "what that earlier run's search found (new or found again, never "
                         "read or due), under the current rules; statuses change as in any "
                         "read")
    ap.add_argument("--archive", action="store_true",
                    help="the kept keyword posts in place of the searches (one platform a run), "
                         f"written to the local schema {disc.ARCHIVE_SCHEMA}; with "
                         "--accounts, re-runs that schema's accounts")
    ap.add_argument("--ai-experts-from-set-asides", action="store_true",
                    help="check the step-6 set-asides already made against the AI experts "
                         "list's bar, from their stored counts (no request, no model "
                         "call); with --archive, the kept posts' schema")
    args = ap.parse_args(argv)
    if args.ai_experts_from_set_asides and (args.plan or args.dry_run or args.accounts
                                            or args.platforms or args.no_model):
        ap.error("--ai-experts-from-set-asides takes only --archive")
    if args.accounts and (args.plan or args.dry_run):
        ap.error("--accounts runs the lookups and the model; not with --plan or --dry-run")
    if args.scheduled and (args.plan or args.archive or args.accounts or args.communities
                           or args.read_found_by or args.ai_experts_from_set_asides):
        ap.error("--scheduled is the weekly search run: not with --plan, --archive, "
                 "--accounts, --communities, --read-found-by or "
                 "--ai-experts-from-set-asides")
    if args.skip_if_done_this_week and not args.scheduled:
        ap.error("--skip-if-done-this-week is for the weekly run (--scheduled) only")
    if args.archive and args.plan:
        ap.error("--archive reads the kept posts; --plan reads nothing")
    if args.communities and (args.platforms != ["reddit"] or args.plan or args.dry_run
                             or args.archive or args.accounts):
        ap.error("--communities needs --platforms reddit alone, and not --plan, "
                 "--dry-run, --archive or --accounts")
    if args.read_found_by and (args.platforms != ["reddit"] or args.plan or args.dry_run
                               or args.archive or args.accounts or args.communities):
        ap.error("--read-found-by needs --platforms reddit alone, and not --plan, "
                 "--dry-run, --archive, --accounts or --communities")
    if args.read_found_by and not re.fullmatch(r"disc-\d{8}T\d{6}-[0-9a-f]{6}",
                                               args.read_found_by):
        ap.error("--read-found-by takes a discovery run id, disc-YYYYMMDDTHHMMSS-xxxxxx")
    if "reddit" in (args.platforms or ()) and (args.archive or args.accounts
                                               or args.dry_run):
        ap.error("reddit (the community branch) runs only as a search run: not with "
                 "--archive, --accounts or --dry-run (use --plan to see its searches)")
    if args.archive and set(args.platforms or ()) - set(disc.ARCHIVE_PLATFORMS):
        ap.error(f"--archive reads {', '.join(disc.ARCHIVE_PLATFORMS)} only for now")
    if args.archive and not args.platforms and not args.accounts \
            and not args.ai_experts_from_set_asides:
        ap.error("--archive needs --platforms (one platform a run: each platform's kept "
                 "posts are read once)")

    cfg = iai_config.load()
    dcfg = disc.load(cfg)
    disc.set_x_pace(dcfg)
    named = parse_named(args.accounts) if args.accounts else None
    asked = tuple(args.platforms or (sorted({p for p, _ in named}) if named
                                     else disc.PLATFORMS))
    # ONE RUN, TWO BRANCHES (Parvathi, 2026-12-18): reddit goes to the community
    # branch, x and bluesky to the account steps; one run row, log and schedule.
    communities = "reddit" in asked
    ccfg = cd.load(cfg=cfg) if communities else None
    platforms = tuple(p for p in asked if p != "reddit")
    if args.plan:
        if platforms:
            say_plan(dcfg, cfg, platforms, print)
            say_budget(dcfg, run_caps(dcfg, platforms, 0), platforms, print)
            print("  (the X figures assume no X request was made today)")
        if communities:
            say_community_plan(ccfg, cfg, print)
        return 0

    import psycopg

    from collect.http import build_client
    from collect.registry.sources import load_sources
    from judge.industry_ai import discovery_view
    from judge.writeguard import describe
    from scripts.run_industry_ai import _bot_check, _registry_names

    dsn = local_dsn(scheduled=args.scheduled)
    run_id = f"disc-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    log = RunLog(run_id, private=args.scheduled,
                 scrub=_address_parts(dsn) if args.scheduled else ())
    say, say_item = log.say, log.say_item
    if args.scheduled:
        log.capture_logging()
    now = datetime.now(UTC)
    t0 = time.monotonic()
    machine = discovery_view.machine_id()
    run_mode = "dry_run" if args.dry_run else "run"
    # The mode in words (2026-12-18: the set-aside check read as a normal run).
    what = ("AI experts check of the set-asides (no request, no model call, no run row)"
            if args.ai_experts_from_set_asides else
            f"{'DRY RUN' if args.dry_run else 'run'} | platforms {', '.join(asked)}")
    say(f"Account discovery | run {run_id} | pipeline {dcfg['pipeline_version']} | {what}"
        + (" | KEPT POSTS (archive)" if args.archive else ""))
    say(f"  log {log.text_path} | events {log.events_path}")
    if args.scheduled:
        say("  database: the shared database (the weekly run). One account's or "
            "community's line goes to the runner's log file only, never this public "
            "log: counts only here.")
    else:
        say(f"  database: {describe(dsn)} (this machine)")
    log.event("run_start", run_id=run_id, mode=run_mode, platforms=list(asked),
              pipeline_version=dcfg["pipeline_version"])

    try:
        # KEEPALIVES, as run_industry_ai.py opens its connection: a run sits on one
        # connection for an hour and more, most of it waiting on the network.
        conn = psycopg.connect(dsn, connect_timeout=20, **KEEPALIVE_PARAMS)
    except Exception as e:
        if args.scheduled:
            # psycopg's own message names the host (#861 review): its type only.
            say(f"could not connect to the shared database ({type(e).__name__}). "
                "Nothing was requested.")
            log.close()
            raise SystemExit(1) from None
        say("could not connect to the local database. Nothing was requested.")
        log.close()
        raise
    requests: dict = {}
    queries: list = []
    counts: dict = {}
    started = False
    try:
        if args.archive:
            say(f"  {use_archive_schema(conn)} (the kept posts' accounts, apart from the "
                "search runs')")
        missing = missing_tables(conn)
        if missing:
            raise SystemExit(f"table(s) {', '.join(missing)} missing: apply migration "
                             "20261216T1100_iai_account_discovery.sql to this database "
                             "(python -m collect.cli db migrate). Nothing was requested.")
        if args.ai_experts_from_set_asides:
            say("\nAI experts, from the set-asides already made (stored counts; no request, "
                "no model call)")
            got = ai_experts_from_set_asides(conn, dcfg, say, log)
            say(f"  checked {got['checked']}, to the AI experts list {got['to_ai_experts']}"
                + (f", no counts stored {got['no_counts_stored']}"
                   if got["no_counts_stored"] else ""))
            for k, v in sorted((k, v) for k, v in got.items() if k.startswith("short:")):
                say(f"    short of {k[6:]:<26} {v}")
            log.event("ai_experts_from_set_asides", **dict(got))
            return 0
        # A KEPT-POSTS DRY RUN MAKES NO X REQUEST (it stops before the lookups, and the
        # kept posts' engagement is the stored one), so it does not wait for a nightly
        # run (Parvathi, 2026-12-17). A search dry run still searches X, so it waits.
        if communities and "iai_community" in missing_tables(conn, ("iai_community",)):
            raise SystemExit("table iai_community missing: apply migration "
                             "20261216T1100_iai_account_discovery.sql to this database. "
                             "Nothing was requested.")
        if args.skip_if_done_this_week:
            done = done_this_week(conn, asked, now)
            if done:
                say(f"  this part already finished a run this week ({done}): this slot "
                    "stands down. Nothing was requested.")
                return 0
        if "x" in platforms and args.archive and args.dry_run:
            say("  kept-posts dry run: no X request, so no wait for a nightly run")
        elif "x" in platforms or communities:
            # The community branch spends the same RapidAPI key (#854 review, 12).
            nightly_wait(say)
        if platforms:
            caps = run_caps(dcfg, platforms, x_used_today(conn, now), archive=args.archive)
            say_budget(dcfg, caps, platforms, say, archive=args.archive)
            log.event("caps", **caps)
        # THE RUN ROW IS WRITTEN BEFORE THE FIRST REQUEST, dry runs included, so
        # every request a run makes is on the record whatever happens after.
        conn.execute(
            "INSERT INTO iai_discovery_run (id, status, mode, pipeline_version, machine, "
            "detail) VALUES (%s, 'running', %s, %s, %s, %s)",
            (run_id, run_mode, dcfg["pipeline_version"], machine,
             json.dumps(run_detail(log.text_path.name, asked, args.archive, dcfg))))
        conn.commit()
        started = True
        if not args.dry_run:
            # Before the first request, for both sources (#854 review, 30).
            counts["text_cleared"] = clear_text(conn, now,
                                                cfg.retention["clear_text_after_days"])
            say(f"  stored text past {cfg.retention['clear_text_after_days']} days cleared: "
                f"{counts['text_cleared']['openings_cleared']} rating(s)' openings, "
                f"{counts['text_cleared']['bios_cleared']} bio(s)")
        cfg = dataclasses.replace(cfg, extra_ai_terms=_registry_names(dsn))
        is_bot = _bot_check()
        contract = load_sources()
        rows = {p.get("id"): p for p in contract.platforms}
        store = disc.DiscardStore()   # nothing the searches read is kept

        if communities:
            # THE COMMUNITY BRANCH IS ISOLATED: a failure there is logged and recorded
            # on the run row, and the account steps still run.
            from scripts import community_branch

            counts["communities"] = {"pipeline_version": ccfg["pipeline_version"]}
            try:
                community_branch.run(conn, ccfg, cfg, run_id=run_id, rows=rows,
                                     contract=contract, store=store,
                                     client_factory=build_client, now=now, is_bot=is_bot,
                                     say=say, say_item=say_item, log=log,
                                     share=counts["communities"],
                                     named=args.communities,
                                     read_found_by=args.read_found_by)
            except Exception as e:  # noqa: BLE001 - the account branch still runs
                conn.rollback()
                counts["communities"]["error"] = f"{type(e).__name__}: {str(e)[:300]}"
                # As the outer handler: a database error by its type only in a
                # scheduled run, and the traceback to the log file only (#861 review).
                public_err = (type(e).__name__
                              if args.scheduled and isinstance(e, psycopg.Error)
                              else f"{type(e).__name__}: {str(e)[:300]}")
                say(f"\nReddit communities FAILED: {public_err}")
                for line in traceback.format_exc().splitlines():
                    say_item(f"  {line}")
            if not platforms:
                counts["seconds"] = round(time.monotonic() - t0)
                status = ("failed" if {"error", "failed"} & set(counts["communities"])
                          else "finished")
                _finish(conn, run_id, status, requests, queries, counts, None)
                log.event("run_end", status=status, counts=counts)
                say(f"Done in {counts['seconds']} s. Communities are in the "
                    f"{'shared' if args.scheduled else 'local'} database's iai_community "
                    "table.")
                return 0 if status == "finished" else 1

        read_by = (archive_read_by(conn, dcfg["pipeline_version"], platforms)
                   if args.archive and named is None and not args.dry_run else None)
        if named is None and read_by is None:
            # The tally exists before the first request: a search that fails part-way
            # still leaves its requests on the run row.
            h = disc.new_harvest()
            requests, queries = h.requests, h.queries
            if args.archive:
                say("\n1  The kept keyword posts, in place of the searches")
                kept_rows = read_archive(platforms)
                for row in kept_rows:
                    it = disc.archive_item(row)
                    h.items[it.id] = it
                say(f"  {len(kept_rows)} kept post(s) by "
                    f"{len({(r['platform'], r['author_id']) for r in kept_rows})} "
                    "author(s), read from the shared database (read-only)")
                if "bluesky" in platforms:
                    h.notes += disc.archive_engagement(h.items, cfg, rows=rows,
                                                       contract=contract, store=store,
                                                       client_factory=build_client,
                                                       now=now, out=h)
                if "x" in platforms:
                    h.notes += disc.archive_x_posts(h.items, dcfg)
                # The board's rules read each post against the oldest kept post's day.
                dated = [it.created_at for it in h.items.values() if it.created_at]
                found = disc.Found(harvest=h, authors=archive_handles(kept_rows), since={
                    p: (min(dated) if dated else now) - timedelta(days=1)
                    for p in platforms})
            else:
                say("\n1  Searches")
                last_ok = last_answered(conn, dcfg["pipeline_version"])
                idle(conn)
                found = disc.search(dcfg, cfg, platforms=platforms, rows=rows,
                                    contract=contract, store=store,
                                    client_factory=build_client, now=now, last_ok=last_ok,
                                    caps=caps["search"], out=h, log=say)
            for n in h.notes:
                say(f"  {n}")
            for q in h.queries:
                log.event("query", **q.__dict__)
            say("  requests: " + (", ".join(f"{k} {v}" for k, v in h.requests.items() if v)
                                  or "none") + f" | posts returned {len(h.items)}")
            say_x_pace(say)
            results, rule_counts, dropped = {}, Counter(), Counter()
            dropped_by: dict[str, dict] = {}
            for p in platforms:
                got, n = disc.evaluate_per_account(
                    [it for it in h.items.values() if it.platform == p], cfg,
                    since=found.since.get(p, now), is_bot=is_bot, now=now, progress=say)
                results.update(got)
                # PER PLATFORM too (#861: 971 posts dropped for no AI term, and the
                # summary could not say which platform's searches brought them).
                dropped_by[p] = dict(sorted(n["dropped"].items()))
                dropped.update(n.pop("dropped"))
                rule_counts.update(n)
            counts["search"] = {
                "posts": len(h.items), "kept": rule_counts.get("kept", 0),
                "dropped": dict(sorted(dropped.items())), "dropped_by_platform": dropped_by,
                "stopped": found.stopped,
                "queries": dict(Counter(q.status for q in h.queries
                                        if q.platform in disc.ARMS))}
            say(f"  post rules: kept {rule_counts.get('kept', 0)} of {len(h.items)}")
            for k, n in sorted(dropped.items()):
                say(f"    dropped {k:<30} {n}"
                    + (" (" + ", ".join(f"{p} {dropped_by[p].get(k, 0)}" for p in dropped_by)
                       + ")" if len(dropped_by) > 1 else ""))
            log.event("step", step="search", requests=dict(h.requests), **counts["search"])

            say("\n2  Known and junk accounts")
            authors = disc.authors_found(h.items, results, found.authors, dcfg, cfg, now=now,
                                         progress=say)
            skip, watched = known_accounts(conn, cfg, now)
            step2 = Counter()
            new: dict[tuple[str, str], dict] = {}
            junk: dict[tuple[str, str], dict] = {}
            held: dict[tuple[str, str], dict] = {}
            waiting = {(r["platform"], r["account_id"]) for rs in
                       queued(conn, platforms, dcfg["pipeline_version"]).values() for r in rs}
            for who, a in authors.items():
                step = found_step(who, a, skip, watched, waiting)
                step2[step] += 1
                if step == "junk":
                    junk[who] = a
                elif step == "low_post_engagement":
                    held[who] = a
                elif step == "queued":
                    new[who] = a
            junk_why = Counter(r for a in junk.values() for r in a["junk_reasons"])
            # The found posts' engagement, over every author with a kept post.
            pe = Counter()
            for a in authors.values():
                pe.update({k: v for k, v in a["post_engagement"].items() if k != "best"})
            counts["accounts"] = {"authors": len(authors), **dict(step2),
                                  "junk_reasons": dict(sorted(junk_why.items())),
                                  "kept_posts_by_engagement": dict(sorted(pe.items()))}
            say(f"  {len(authors)} author(s): " + ", ".join(
                f"{k.replace('_', ' ')} {n}" for k, n in sorted(step2.items())))
            for k, n in sorted(junk_why.items()):
                say(f"    junk {k:<30} {n}")
            # In kept-posts mode no later run reads these posts again, and "young" there
            # is a post with no date (2026-12-18: the line said "judged next run").
            say("  kept posts found, by engagement: " + ", ".join(
                f"{k} {n}" for k, n in sorted(pe.items())) + (
                " (young: no date stored; kept posts are read once, so never judged)"
                if args.archive else
                f" (young: under {dcfg['search']['post_engagement']['min_age_hours']} h, "
                "judged next run)"))
            log.event("step", step="accounts", **counts["accounts"])

            if args.dry_run:
                say("\nDry run: no account written, no lookup, no model call.")
                counts["seconds"] = round(time.monotonic() - t0)
                _finish(conn, run_id, "finished", requests, queries, counts, h)
                log.event("run_end", status="finished", requests=dict(requests), counts=counts)
                say("Requests made: " + (", ".join(f"{k} {v}" for k, v in requests.items() if v)
                                          or "none"))
                return 0

            say(f"  writing: {len(junk)} junk and {len(held)} low post engagement set "
                f"aside, then {len(new)} new author(s) checked for audience and queued")
            for who, a in junk.items():
                set_aside(conn, run_id, "search", who, handle=a["handle"],
                          reasons=a["junk_reasons"], counts=a["counts"], final=True,
                          recheck_after=None)
                log.event("set_aside", step="search", account=who, handle=a["handle"],
                          reasons=a["junk_reasons"], final=True)
            for who, a in held.items():
                set_aside(conn, run_id, "search", who, handle=a["handle"],
                          reasons=[disc.POST_ENGAGEMENT_REASON],
                          counts={"kept": a["kept"], "post_engagement": a["post_engagement"]},
                          final=False, recheck_after=now)
                log.event("set_aside", step="search", account=who, handle=a["handle"],
                          reasons=[disc.POST_ENGAGEMENT_REASON], final=False,
                          post_engagement=a["post_engagement"])
            # The bios of the new Bluesky authors, for the queue order (free; X's
            # search results carry theirs).
            for n in disc.bios_found(new, dcfg, cfg, rows=rows, contract=contract,
                                     store=store, client_factory=build_client, now=now,
                                     out=h):
                say(f"  {n}")
            # THE AUDIENCE CHECK BEFORE THE LOOKUP (2026-12-17): step 6's follower and
            # posts-in-all floors, on what the search or the bio read already says, so
            # an account under them costs no lookup. Set aside at step `enough` as
            # step 6 would, with the same recheck.
            short_n = Counter()
            # What the check could read: X kept posts carry no follower count, so there
            # it reads nothing and passes no one on purpose (2026-12-18: the line read as
            # if every author had passed).
            unknown_f = sum(1 for a in new.values()
                            if not isinstance((a.get("audience") or {}).get("followers"), int))
            lk_recheck = now + timedelta(days=int(dcfg["lookup"]["recheck_days"]))
            for done, (who, a) in enumerate(new.items(), 1):
                if done % disc.PROGRESS_EVERY_AUTHORS == 0:
                    say(f"    new authors: {done} of {len(new)}; set aside for audience "
                        f"{short_n['accounts']}, queued {done - 1 - short_n['accounts']}")
                short = disc.audience_short(who[0], a.get("audience"), dcfg)
                if short:
                    set_aside(conn, run_id, "enough", who, handle=a["handle"],
                              reasons=short,
                              counts={"before_lookup": True, "audience": a.get("audience"),
                                      "found": a["found"], "guessed": a["guessed"]},
                              final=False, recheck_after=lk_recheck)
                    log.event("set_aside", step="enough", before_lookup=True, account=who,
                              handle=a["handle"], reasons=short, audience=a.get("audience"))
                    short_n.update(short)
                    short_n["accounts"] += 1
                    continue
                queue_found(conn, run_id, machine, who, a)
            conn.commit()
            counts["accounts"]["audience_before_lookup"] = dict(short_n)
            say(f"  audience before the lookup: {short_n['accounts']} of {len(new)} set aside "
                f"(few followers {short_n['few_followers']}, few posts {short_n['few_posts']});"
                f" {len(new) - short_n['accounts']} queued"
                + (f"; followers unknown for {unknown_f}, checked after the lookup instead"
                   if unknown_f else ""))
            reply_named = sum(1 for a in new.values() if a["found"].get("replies"))
            repeat = sum(1 for a in new.values() if len(a["found"].get("named_days") or [])
                         >= int(dcfg["lookup"]["repeat_days"]))
            say(f"  of the new authors: {repeat} with industry posts on "
                f"{dcfg['lookup']['repeat_days']}+ days; {reply_named} found by replies "
                "(a reply names no industry for the queue)")

        elif named is None:
            # THE KEPT POSTS WERE ALREADY READ under this version: this run works
            # through the queue that read left, and reads nothing again.
            say(f"\n1-2  The kept posts were read by run {read_by}: working through "
                "its queue")
            h = disc.new_harvest()
            requests, queries = h.requests, h.queries
            counts["archive"] = {"read_by": read_by}
        else:
            # ONLY THE NAMED ACCOUNTS, through steps 4 to 7: no search, so no window
            # moves and nothing is found.
            say("\n1-2  No search: only the named accounts")
            h = disc.new_harvest()
            requests, queries = h.requests, h.queries
            counts["named"] = {"asked": len(named)}

        say("\n3  The lookup queue")
        lk = dcfg["lookup"]
        rng = random.Random(run_id)
        if named is None:
            queue = queued(conn, platforms, dcfg["pipeline_version"])
            # A search run never looks up an account the kept posts handled.
            in_kept = kept_posts_accounts(conn)
            if in_kept:
                for p in platforms:
                    before = len(queue[p])
                    queue[p] = [r for r in queue[p]
                                if (r["platform"], r["account_id"]) not in in_kept]
                    if before - len(queue[p]):
                        say(f"  {p}: {before - len(queue[p])} queued account(s) left out: "
                            "the kept posts already handled them")
            picked = {p: disc.queue_order(queue[p], min(int(lk["max_accounts"][p]),
                                                        caps["lookup"][p]
                                                        // int(lk[f"{p}_pages"])),
                                          float(lk["random_share"]), rng,
                                          repeat_days=int(lk["repeat_days"]),
                                          signal_only=bool(lk["signal_only"][p]))
                      for p in platforms}
        else:
            queue, picked, missing_named = named_rows(conn, named, platforms)
            counts["named"]["not_found"] = missing_named
            for x in missing_named:
                say(f"  {x}: not an account discovery has found (or a person decided "
                    "on it): left out")
        pick_of = {(r["platform"], r["account_id"]): r for p in picked.values() for r in p}
        counts["queue"] = {p: {"queued": len(queue[p]), "picked": len(picked[p]),
                               "random": sum(r["pick"] == "random" for r in picked[p]),
                               "first_person": sum(bool((r["found"] or {}).get("first_person"))
                                                   for r in picked[p])}
                           for p in platforms}
        for p in platforms:
            c = counts["queue"][p]
            say(f"  {p}: {c['queued']} queued, {c['picked']} picked ({c['random']} at "
                f"random, {c['first_person']} found by a first-person search)")
            c["groups"] = queue_groups(picked[p], int(lk["repeat_days"]))
            say(f"  {p}: picked by group: " + ", ".join(
                f"{k.replace('_', ' ')} {n}" for k, n in sorted(c["groups"].items())))
        # AN ACCOUNT THAT PASSES THE CODE STEPS AND IS NOT ASKED IS LOOKED UP AGAIN
        # (its posts are stored nowhere). So when the model will not be asked this
        # run, X's metered lookups are not made: those accounts stay queued as they
        # were. Bluesky's are free and still run, and still set junk aside.
        from judge.industry_ai import discovery_judge as judge

        jd = dcfg["judge"]
        model_off = "--no-model was given" if args.no_model else judge.not_ready(jd)
        if model_off and picked.get("x"):
            counts["queue"]["x"]["held"] = len(picked["x"])
            say(f"  x: {len(picked['x'])} lookup(s) NOT made - the model will not be "
                f"asked this run ({model_off}), and an account not asked would be "
                "looked up again. They stay queued.")
            picked["x"] = []
        log.event("step", step="queue", **counts["queue"])

        say("\n4  Lookups")
        idle(conn)
        looked = disc.lookup(picked, dcfg, cfg, rows=rows, contract=contract, store=store,
                             client_factory=build_client, now=now, out=h,
                             caps=caps["lookup"], log=say, log_item=say_item)
        requests, queries = h.requests, h.queries
        for q in h.queries:
            if q.key.startswith(disc.LOOKUP_KEY):
                log.event("query", **q.__dict__)
        since = now - timedelta(days=int(lk["lookback_days"]))
        status = Counter(v["status"] for v in looked.values())
        say("  " + (", ".join(f"{k} {n}" for k, n in sorted(status.items())) or "none"))

        say("\n5-6  Account junk, and enough to read")
        steps = Counter()
        why5, why6 = Counter(), Counter()
        to_model: list[dict] = []
        recheck = now + timedelta(days=int(lk["recheck_days"]))
        for who, v in looked.items():
            # EACH ACCOUNT'S DECISION IS SAVED BEFORE THE NEXT IS HANDLED, so one that
            # fails the run no longer undoes those set aside or picked as AI experts
            # before it. NOT SAVED: an account that passed to the model (its posts are in
            # memory only) and every account after the failing one. Those stay queued and
            # are looked up, and paid for, again.
            conn.commit()
            r = pick_of[who]
            if v["status"] == "not_run":
                steps["not_looked_up"] += 1
                continue
            handle = v.get("handle") or r["handle"]
            if v["status"] == "failed":
                fails = r["lookup_failures"] + 1
                conn.execute("UPDATE iai_candidate SET lookup_failures = %s, "
                             "lookup_run = %s WHERE platform = %s AND account_id = %s",
                             (fails, run_id, *who))
                if fails >= int(lk["max_failures"]):
                    set_aside(conn, run_id, "lookup", who, handle=handle,
                              reasons=["lookup_failed"],
                              counts={"failures": fails, "last_answer": v["detail"][:300]},
                              final=False, recheck_after=recheck)
                    log.event("set_aside", step="lookup", account=who, handle=handle,
                              reasons=["lookup_failed"], final=False)
                    steps["lookup_failed_set_aside"] += 1
                else:
                    steps["lookup_failed_retry"] += 1
                continue
            res, _ = disc.evaluate_per_account(v["items"], cfg, since=since, is_bot=is_bot,
                                               now=now)
            c, junk_why5, labels = disc.account_counts(
                v["items"], res, dcfg=dcfg, cfg=cfg, platform=who[0], handle=handle,
                profile=v.get("profile"), created_at=v.get("created_at"),
                truncated=v.get("truncated"), replies_to_others=v.get("replies_to_others"),
                now=now)
            c["pick"] = r["pick"]
            conn.execute(
                "UPDATE iai_candidate SET handle = coalesce(%s, handle), counts = %s, "
                "labels = %s, looked_up_at = now(), lookup_run = %s, lookup_failures = 0 "
                "WHERE platform = %s AND account_id = %s",
                (handle, disc.as_json(c), labels, run_id, *who))
            if junk_why5:
                set_aside(conn, run_id, "junk", who, handle=handle, reasons=junk_why5,
                          counts=c, final=True, recheck_after=None)
                say_item(f"  {who[0]} {handle or who[1]}: junk ({', '.join(junk_why5)})")
                log.event("set_aside", step="junk", account=who, handle=handle,
                          reasons=junk_why5, final=True)
                steps["junk"] += 1
                why5.update(junk_why5)
                continue
            short = disc.enough(c, dcfg)
            # THE AI EXPERTS LIST (2026-12-18): too few posts in one industry and
            # nothing else, and the list's own bar met: To review by code, no model.
            expert_short = (disc.ai_expert_short(c, dcfg)
                            if tuple(short) == disc.AI_EXPERT_FROM else None)
            if expert_short == []:
                to_ai_experts(conn, who)
                say_item(f"  {who[0]} {handle or who[1]}: AI EXPERT (picked by code, no model "
                    f"call) | {_glance(c)}")
                say_item(f"    {found_by(conn, who)}")
                log.event("ai_expert", account=who, handle=handle, source="lookup")
                steps["ai_experts"] += 1
                continue
            if short:
                set_aside(conn, run_id, "enough", who, handle=handle, reasons=short,
                          counts=c, final=False, recheck_after=recheck)
                say_item(f"  {who[0]} {handle or who[1]}: not enough ({', '.join(short)}) | "
                    f"{_glance(c)}")
                log.event("set_aside", step="enough", account=who, handle=handle,
                          reasons=short, final=False)
                steps["not_enough"] += 1
                why6.update(short)
                continue
            steps["to_the_model"] += 1
            say_item(f"  {who[0]} {handle or who[1]}: TO THE MODEL | {_glance(c)}")
            to_model.append({
                "platform": who[0], "account_id": who[1], "handle": handle,
                "guessed": r["guessed"], "facts": c["facts"], "labels": labels,
                "also_mentions": c["also_mentions"],
                "industry_counts": c["industry_counts"], "code_main": c["main_industry"],
                "bio": (c.get("profile") or {}).get("bio"),
                "posts": disc.judge_posts(v["items"], res, dcfg, cfg, seed=f"{run_id}:{who[1]}",
                                          main=c["main_industry"]),
                "asks": r["asks"], "pick": r["pick"]})
        conn.commit()
        counts["lookup"] = {**dict(status), **dict(steps),
                            "junk_reasons": dict(sorted(why5.items())),
                            "not_enough_reasons": dict(sorted(why6.items()))}
        say("  " + (", ".join(f"{k.replace('_', ' ')} {n}" for k, n in sorted(steps.items()))
                    or "none"))
        for k, n in sorted(why5.items()):
            say(f"    junk {k:<30} {n}")
        for k, n in sorted(why6.items()):
            say(f"    not enough {k:<24} {n}")
        log.event("step", step="lookup", **counts["lookup"])

        say_x_pace(say)
        say("\n7  The account model")
        keep = int(jd["keep_min_rating"])
        if args.no_model:
            say(f"  skipped (--no-model): {len(to_model)} account(s) passed the code "
                "steps and stay queued; they are looked up again next run")
            counts["model"] = {"skipped": len(to_model)}
        else:
            industries = list(dcfg["search"]["domains"])
            summary, answers = judge.run_accounts(conn, to_model, jd, industries,
                                                  run_id=run_id, log=say, log_item=say_item)
            kept = low = 0
            by_pick = Counter()
            for a in to_model:
                who = (a["platform"], a["account_id"])
                res = answers.get(who)
                if res is None:
                    continue   # not asked: stays queued
                log.event("rating", account=who, handle=a["handle"], pick=a["pick"],
                          state=res["state"], rating=res.get("rating"),
                          rated_by="code", caps=res.get("caps"),
                          capped=res.get("capped"), category=res.get("category"),
                          listed=len(res.get("listed") or []), usd=res.get("usd"),
                          found_by=a["guessed"], code_main=a["code_main"],
                          model_main=res.get("main_industry"),
                          breaks=judge.mismatches(a["guessed"], a["code_main"],
                                                  res.get("main_industry")),
                          reads_as_generated=res.get("reads_as_generated"),
                          tokens=res.get("tokens"), provider=res.get("provider"),
                          detail=res.get("detail"))
                if res["state"] != "answered":
                    asks = a["asks"] + (1 if res.get("called") else 0)
                    conn.execute("UPDATE iai_candidate SET asks = %s WHERE platform = %s "
                                 "AND account_id = %s", (asks, *who))
                    if asks >= int(jd["max_asks"]):
                        set_aside(conn, run_id, "model", who, handle=a["handle"],
                                  reasons=["no_valid_answer"],
                                  counts={"asks": asks, "state": res["state"],
                                          "detail": res.get("detail")},
                                  final=False, recheck_after=recheck)
                    continue
                by_pick[(a["pick"], res["rating"] >= keep)] += 1
                if res["rating"] >= keep:
                    kept += 1
                    conn.execute(
                        "UPDATE iai_candidate SET status = 'to_review', industry = %s, "
                        "industry_from = 'model', industries = %s, asks = 0 "
                        "WHERE platform = %s AND account_id = %s AND status IN "
                        "('queued', 'set_aside')",
                        (res["main_industry"], json.dumps(res["industries"]), *who))
                    # A named re-run can lift an account out of a set-aside.
                    conn.execute("DELETE FROM iai_set_aside WHERE platform = %s AND "
                                 "account_id = %s AND NOT final", who)
                    say_item(f"    TO REVIEW {who[0]} {a['handle'] or who[1]} | "
                             f"{found_by(conn, who)}")
                else:
                    low += 1
                    # A named re-run is a check of the checks: never final.
                    again = (named is not None
                             or low_ratings_before(conn, who, keep) <= 1)  # this one too
                    set_aside(conn, run_id, "model", who, handle=a["handle"],
                              # ONE REASON, NO RATING (#854 review, 27): code's rating
                              # orders lists and reaches no page, so neither the reason
                              # nor the counts carry it. Older rows' `rated_N` read as
                              # this reason (discovery_view).
                              reasons=["under_keep_rating"],
                              counts={"category": res["category"],
                                      "reason": res["reason"], "listed": len(res["listed"]),
                                      "capped": res.get("capped", False),
                                      "caps": res.get("caps") or [],
                                      # The trace, keyword -> code -> model (disc-6).
                                      "found_by": a["guessed"], "code_main": a["code_main"],
                                      "industry_counts": a["industry_counts"],
                                      "model_main": res["main_industry"],
                                      "breaks": judge.mismatches(a["guessed"], a["code_main"],
                                                                 res["main_industry"]),
                                      "reads_as_generated": res["reads_as_generated"]},
                              final=not again,
                              recheck_after=(now + timedelta(
                                  days=int(lk["low_rating_recheck_days"])) if again else None))
            conn.commit()
            counts["model"] = {**summary, "kept": kept, "rated_low": low,
                               # The queue's order against the random draws (§5): kept
                               # and not kept, by how the account was picked.
                               "by_pick": {f"{p}_{'kept' if k else 'not_kept'}": n
                                           for (p, k), n in sorted(by_pick.items())}}
            say(f"  asked {summary['asked']}, not asked {summary['not_asked']}; states "
                f"{summary['states'] or 'none'}; ratings {summary['ratings'] or 'none'}; "
                f"to review {kept}, rated low {low}; ${summary['usd']}"
                + (f"; stopped: {summary['stopped']}" if summary["stopped"] else ""))
            t = summary["tokens"]
            if t["in"]:
                say(f"  tokens: {t['in']} in, of which {t['cached']} read from the prompt "
                    f"cache ({100 * t['cached'] / t['in']:.0f}%), {t['out']} out"
                    + (f"; {t['cache_unreported']} call(s) reported no cache figure"
                       if t["cache_unreported"] else ""))
            if summary["providers"]:
                say("  providers: " + ", ".join(
                    f"{k} {n}" for k, n in sorted(summary["providers"].items())))
            if summary["not_asked"]:
                say(f"  {summary['not_asked']} account(s) passed the code steps and were "
                    "not asked: they stay queued and are looked up again next run")
        log.event("step", step="model", **counts["model"])

        counts["audit"] = draw_audit(conn, run_id, int(dcfg["audit"]["per_step"]), rng)
        counts["retention"] = {**counts.get("text_cleared", {}),
                               **retention(conn, dcfg, now)}
        counts["seconds"] = round(time.monotonic() - t0)
        say(f"\nAudit list: {counts['audit']} | retention: {counts['retention']}")
        say("\nWhat each keyword query has brought (this version, every run so far)")
        qy = query_yield(conn, dcfg["pipeline_version"])
        say_query_yield(qy, say)
        log.event("query_yield", rows=qy)
        _finish(conn, run_id, "finished", requests, queries, counts, h)
        log.event("run_end", status="finished", requests=dict(requests), counts=counts)
        say("Requests made: " + (", ".join(f"{k} {v}" for k, v in requests.items() if v)
                                  or "none"))
        say(f"Done in {counts['seconds']} s. Review on the Discovered accounts page.")
        say_closing(say, status="ok", run_id=run_id, platforms=platforms, requests=requests,
                    counts=counts, quota=getattr(h, "quota", None),
                    record=f"var/discovery/{run_id}.jsonl")
        return 0
    except BaseException as e:
        # A RUN THAT FAILED STILL RECORDS WHAT IT REQUESTED: its requests count
        # towards the day's X cap, and its searches move no window.
        # A SCHEDULED RUN'S CONSOLE IS PUBLIC: a database error's message can name
        # the server (#861 review, 2), so it is printed by its type only there, and the
        # traceback goes to the runner's log file only.
        public_err = (type(e).__name__ if args.scheduled and isinstance(e, psycopg.Error)
                      else f"{type(e).__name__}: {str(e)[:300]}")
        say(f"\nFAILED: {public_err}")
        counts["seconds"] = round(time.monotonic() - t0)
        say_closing(say, status="failed", run_id=run_id, platforms=platforms,
                    requests=requests, counts=counts, quota=None,
                    record=f"var/discovery/{run_id}.jsonl")
        if not isinstance(e, SystemExit):
            # The traceback goes to the log file: the terminal may be gone by then.
            for line in traceback.format_exc().splitlines():
                say_item(f"  {line}")
        log.event("run_end", status="failed", error=f"{type(e).__name__}: {str(e)[:300]}",
                  requests=dict(requests))
        if started:
            try:
                conn.rollback()
                counts["error"] = f"{type(e).__name__}: {str(e)[:300]}"
                _finish(conn, run_id, "failed", requests, queries, counts, None)
            except Exception as e2:  # noqa: BLE001 - the first error is the one to raise
                say(f"  the run row could not be written: {type(e2).__name__}")
        if args.scheduled and not isinstance(e, SystemExit):
            # Python would print the error and its traceback to the public log.
            raise SystemExit(1) from None
        raise
    finally:
        # SPEND ROWS A SLOW CONNECTION LEFT BEHIND go to the shared table once more
        # (#854 review); what still cannot be sent stays in the file, and says so.
        from judge import spend_ledger
        from judge.industry_ai import discovery_judge

        m = discovery_judge.flush_spend()
        if m.status != spend_ledger.MIRROR_NOTHING_TO_SEND:
            # The reason is the connection's error, which names the server and its
            # address (#861 review): the status only in a scheduled run.
            say(f"Spend rows sent at the end: {m.written} of {m.sent} ({m.status}"
                + (f": {m.reason}" if m.reason and not args.scheduled else "") + ")"
                + ("; the rest wait in this machine's file for "
                   "scripts/backfill_telemetry.py --apply" if m.written < m.sent else ""))
        conn.close()
        log.close()


def query_yield(conn, version: str) -> list[dict]:
    """WHAT EACH KEYWORD QUERY HAS BROUGHT, over every queued author of this pipeline
    version in this run's tables (2026-12-17, so weak queries can be cut): authors
    queued, looked up, set aside for too few industry posts, rated by the model, and
    on To review or verified. Authors a query found that never queued (junk, low post
    engagement) are not here: the run log counts those by step."""
    rows = conn.execute(
        "SELECT q, count(*), count(*) FILTER (WHERE c.looked_up_at IS NOT NULL), "
        "count(*) FILTER (WHERE 'few_industry_posts' = ANY(s.reasons)), "
        "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM iai_discovery_rating g WHERE "
        "g.platform = c.platform AND g.account_id = c.account_id AND g.state = 'answered')), "
        "count(*) FILTER (WHERE c.status IN ('to_review', 'verified')) "
        "FROM iai_candidate c JOIN iai_discovery_run r ON r.id = c.last_seen_run "
        "LEFT JOIN iai_set_aside s ON s.platform = c.platform AND s.account_id = c.account_id, "
        "jsonb_array_elements_text(coalesce(c.found->'queries', '[]'::jsonb)) q "
        "WHERE r.pipeline_version = %s GROUP BY q", (version,)).fetchall()
    return [{"query": q, "queued": a, "looked_up": lk, "few_industry_posts": few,
             "rated": rated, "kept": kept} for q, a, lk, few, rated, kept in rows]


def say_query_yield(rows: list[dict], say, *, weak_after: int = 5) -> None:
    """The log's summary of `query_yield`: the queries that brought accounts the
    model rated, best first, and how many were looked up often with nothing rated."""
    if not rows:
        say("  no queued author yet")
        return
    good = sorted((r for r in rows if r["rated"]), key=lambda r: (-r["kept"], -r["rated"],
                                                                  -r["looked_up"]))
    weak = [r for r in rows if r["looked_up"] >= weak_after and not r["rated"]]
    say(f"  {len(rows)} quer(ies) brought queued authors; {len(good)} brought one the "
        f"model rated; {len(weak)} had {weak_after}+ looked up and none rated")
    for r in good[:15]:
        say(f"    {r['query']}: queued {r['queued']}, looked up {r['looked_up']}, too few "
            f"industry posts {r['few_industry_posts']}, rated {r['rated']}, kept {r['kept']}")


def queue_groups(rows: list[dict], repeat_days: int) -> dict[str, int]:
    """The picked accounts by queue group (`discovery.queue_order`), for the log."""
    out = Counter()
    for r in rows:
        f = r.get("found") or {}
        roles = set(f.get("roles") or [])
        again = len(f.get("named_days") or []) >= repeat_days
        n = int(f.get("named_posts") or 0)
        out["random" if r.get("pick") == "random"
            else "industry_days_and_role" if again and roles & set(f.get("named") or [])
            else "industry_days" if again
            else "industry_post_and_role" if n and roles & set(f.get("named") or [])
            else "industry_post" if n
            else "role_of_searched_industry" if roles & set(r.get("guessed") or [])
            else "rest"] += 1
    return dict(out)


def _glance(c: dict) -> str:
    """One account's step 5-6 counts in one line, for the log."""
    f = c.get("facts") or {}
    main = c.get("main_industry")
    return (f"main {main or 'none'} ({(c.get('industry_counts') or {}).get(main, 0)} posts) | "
            f"own {c.get('own_posts')}, AI {c.get('valid_ai_posts')}, industry "
            f"{c.get('industry_posts')} | followers {f.get('followers')}, median "
            f"engagement {f.get('engagement_median')}")


def _finish(conn, run_id: str, status: str, requests: dict, queries: list, counts: dict,
            harvest) -> None:
    detail = {}
    if harvest is not None:
        detail = {"notes": harvest.notes, "quota": harvest.quota}
    # The community branch's requests and searches go on the same run row as the
    # account steps' (its arms reddit_search, reddit_listing); its counts keep the rest.
    comm = counts.get("communities")
    if comm:
        requests = {**requests, **(comm.get("requests") or {})}
        rows = comm.get("query_rows") or []
        counts = {**counts, "communities": {k: v for k, v in comm.items()
                                            if k not in ("requests", "query_rows")}}
    else:
        rows = []
    conn.execute(
        "UPDATE iai_discovery_run SET status = %s, finished_at = now(), requests = %s, "
        "queries = %s, counts = %s, detail = detail || %s WHERE id = %s",
        (status, json.dumps(requests),
         disc.as_json([{"key": q.key, "arm": q.platform, "domain": q.domain,
                        "status": q.status, "requests": q.requests, "items": q.items,
                        "detail": q.detail} for q in queries] + rows),
         disc.as_json(counts), disc.as_json(detail), run_id))
    conn.commit()


if __name__ == "__main__":
    raise SystemExit(main())

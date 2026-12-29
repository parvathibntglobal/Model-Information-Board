#!/usr/bin/env python
"""Run AI Watch (in code, the Industry AI agent): harvest posts, label them, store them.

    python scripts/run_industry_ai.py --plan        # list queries and caps; no network
    python scripts/run_industry_ai.py --dry-run     # harvest and count; write nothing
    python scripts/run_industry_ai.py --watch-only  # the AI Watch run: harvest, label,
                                                    # store (the scheduled run)
    python scripts/run_industry_ai.py --no-watch    # a keyword run (off since 2026-12-13);
                                                    # a writing run that does both arms
                                                    # is refused (#760)
    python scripts/run_industry_ai.py --relabel     # re-apply the rules to stored AI Watch
                                                    # posts (not the keyword archive);
                                                    # no network
    python scripts/run_industry_ai.py --relabel-dry-run
                                # what --relabel WOULD change (verdicts, flags, the
                                # public pages' hide lists, filing); writes nothing
    python scripts/run_industry_ai.py --kind-read RUN_ID
                                # stage 7 only, for a harvest run that saved posts but
                                # never reached it: that run's new kept AI Watch posts
    ... --domains finance healthcare --platforms hackernews devto

Everything tunable lives in contract/industry_ai.yaml. A separate lane: this
writes `iai_item` and `iai_run` only, and calls no language model.

STAGES, IN RUN ORDER (the numbers ARE the order):
  1 Harvest   the contract's queries per domain and platform, each platform
              through its own gated entry point, within `run.max_requests`
  2 Sieve     posted inside `run.window_days` (an undated item is kept), and
              an AI term and a domain term outside the excluded phrases
  3 Dedupe    a shared article link, a repeated post, near-duplicate text
  4 Filter    too short, bot, language, spam, promo, hiring, sign-up ad
  5 Label     confirmed domain(s), content type, a use case's stage
  6 Store     every item with its verdict; counts for the page and the log

SPEND: Reddit and X are metered (RapidAPI). Every platform has a request cap
per run, checked before each query. `--plan` and `--relabel` make no request.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect.config import settings  # noqa: E402
from collect.industry_ai import config as iai_config  # noqa: E402
from collect.industry_ai.config import PLATFORMS, WATCH_PLATFORMS  # noqa: E402

#: Every platform a run can touch: the keyword platforms, then any the observer
#: alone reads (Instagram, 2026-11-25), which get watch lists and no keyword queries.
ALL_PLATFORMS = (*PLATFORMS, *(p for p in WATCH_PLATFORMS if p not in PLATFORMS))

#: The bot list's source name per platform (contract/bots.yaml).
BOT_SOURCES = {
    "reddit": "reddit",
    "x": "x",
    "github": "github",
    "hackernews": "hackernews",
    "devto": "devto",
    "bluesky": "bluesky",
}


#: THIS RUN'S PRINTED LOG, line by line (#769, Parvathi and anooj, 2026-12-15): saved on
#: the run's record (`iai_run.log`) by `finish_run`, so what a run did can be read after
#: GitHub deletes its Actions log (90 days). Cleared at the start of `main`.
_LOG: list[str] = []
#: An address carrying a user name or password (`scheme://user:pass@host`). Nothing
#: prints one today; a database error could, so it is withheld before the log is stored.
_ADDRESS_WITH_CREDENTIALS = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/@]+@\S+", re.I)


def run_log(cfg) -> str:
    """The lines `say` printed this run, as stored on the run's record: an address with
    credentials withheld, and cut at `run.log_max_chars`, the cut said at the end."""
    text = _ADDRESS_WITH_CREDENTIALS.sub("[an address with credentials, withheld]",
                                         "\n".join(_LOG))
    cap = int(cfg.run["log_max_chars"])
    if len(text) > cap:
        text = (text[:cap] + f"\n[log cut at run.log_max_chars ({cap}): "
                f"{len(text)} characters in all]")
    return text


def say(line: str = "") -> None:
    """Print one log line, and keep it for the run's record (`run_log`). A CHARACTER THE
    OUTPUT CANNOT ENCODE IS ESCAPED, NEVER FATAL (2026-12-09, the first local AI Watch
    run): a subreddit flair's emoji reached a Windows file whose encoding has no emoji,
    and the run died before committing its labels. Log lines carry third-party text
    (flairs, handles, query errors)."""
    _LOG.append(line)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "ascii"
        print(line.encode(enc, "backslashreplace").decode(enc), flush=True)


def _say_kind_read(kinds: dict) -> None:
    """Stage 7's summary, as a harvest run and `--kind-read` print it."""
    if kinds["status"] == "off":
        say("\nKind of post (Jev): off (kind_read.enabled is false), so nothing is hidden")
        return
    if kinds["status"] == "no_table":
        say("\nKind of post (Jev): NOT RUN - table iai_kind_read is missing; "
            "apply migration 20261209T1300_iai_kind_read.sql")
        return
    if kinds["status"] == "error":
        say(f"\nKind of post (Jev): FAILED, the harvest goes on - {kinds['error']}")
        return
    states = ", ".join(f"{k} {v}" for k, v in kinds["states"].items())
    tokens = kinds["input_tokens"]
    say(f"\nKind of post (Jev; its answer decides what AI Watch's list shows): "
        f"{kinds['candidates']} to ask ({kinds['retried']} asked before without an "
        f"answer), {kinds['calls']} call(s) to "
        f"{kinds['model']}: {states or 'nothing asked'}")
    say(f"  spend ${kinds['usd']:.6f} as OpenRouter reported"
        + (f" ({kinds['unpriced_calls']} call(s) unpriced, so a floor)"
           if kinds["unpriced_calls"] else "")
        + f"; input tokens {tokens if tokens is not None else 'not reported'}"
        + (f", {kinds['cached_tokens']} from a cache" if kinds["cached_tokens"] else "")
        + (f"; stopped: {kinds['stopped']}" if kinds["stopped"] else ""))
    # What the hide rule names among this run's own answers: where to look in Admin.
    if kinds.get("hidden") is not None:
        say(f"  {'hid' if kinds.get('decides') else 'would hide'} {kinds['hidden']} of this "
            f"run's {kinds['answered']} answered post(s) from AI Watch's list"
            + (" (Admin -> AI Watch lists them)" if kinds["hidden"] else ""))


def _kind_read_only(cfg, source_run: str) -> int:
    """`--kind-read RUN_ID` (2026-12-09): stage 7 alone, for ONE finished harvest run that
    saved posts but never reached stage 7 (the first local AI Watch run crashed so), over
    the kept AI Watch posts THAT run stored first - `first_seen_at` in its window,
    `started_at` to `finished_at` - without harvesting (and paying for) the lists again.
    Never the backlog (Parvathi, 2026-12-09). Recorded as an `iai_run` row of mode `kind_read`
    (migration 20261209T1400_iai_run_kind_read_mode.sql), so the Info view lists it."""
    import psycopg

    from collect.config import settings
    from collect.industry_ai import store as iai_store
    from judge.writeguard import check as writeguard_check

    dsn = settings().database_url
    if not dsn:
        raise SystemExit("DATABASE_URL is not set; nothing to read or write")
    writeguard_check(dsn, command="run_industry_ai.py --kind-read")
    run_id = f"iai-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    with psycopg.connect(dsn, connect_timeout=20) as conn:
        row = conn.execute("SELECT mode, started_at, finished_at FROM iai_run WHERE id = %s",
                           (source_run,)).fetchone()
        if row is None:
            raise SystemExit(f"no run {source_run!r} in iai_run; nothing asked")
        mode, since, until = row
        if mode != "harvest" or until is None:
            raise SystemExit(f"run {source_run!r} is a {mode} run"
                             + ("" if until else " that has not finished")
                             + ": --kind-read reads a finished harvest run's posts; "
                               "nothing asked")
        # ONE WRITING RUN AT A TIME (relabel fix 3, #760): checked and claimed in one
        # locked step, as a harvest or a relabel (#766 review, point 1).
        _, live = iai_store.claim_run(conn, run_id, mode="kind_read", domains=[], platforms=[],
                                      pipeline_version=cfg.pipeline_version,
                                      live_hours=int(cfg.run["live_run_hours"]))
        conn.commit()
        if live:
            raise SystemExit(f"refused: run(s) {', '.join(live)} are still running; "
                             "nothing asked")
        say(f"AI Watch | run {run_id} | stage 7 only (--kind-read) for run "
            f"{source_run} | pipeline {cfg.pipeline_version}")
        # ONE RUN'S POSTS ONLY: no retries of other runs' posts (`retry=False`); the
        # scheduled runs ask those.
        kinds = _run_stage7(conn, run_id, cfg, since=since, until=until, retry=False)
        kinds["for_run"] = source_run
        _say_kind_read(kinds)
        failed = kinds["status"] == "error"
        iai_store.finish_run(
            conn, run_id, status="error" if failed else "ok", requests={}, quota={},
            queries=[], counts={"kind_read": kinds},
            # Only the exception's TYPE is stored (`_run_stage7`): the Info view shows this.
            detail=(f"stage 7 only, for run {source_run}: {kinds['error']}" if failed else
                    f"stage 7 only, for run {source_run}: {kinds.get('calls', 0)} call(s), "
                    f"${kinds.get('usd') or 0:.6f}; {kinds['status']}"),
            log=run_log(cfg),
        )
        conn.commit()
    say(f"\nrun {run_id} {'error' if failed else 'ok'}")
    return 1 if failed else 0


def _run_stage7(conn, run_id: str, cfg, *, since, until=None, retry: bool = True) -> dict:
    """STAGE 7 (contract `kind_read`; decides since 2026-12-21), for both callers: the
    harvest run and `--kind-read`. IT CANNOT FAIL ITS CALLER: an error rolls back what was not
    committed and is returned as the summary, with ONLY THE EXCEPTION'S TYPE (review
    2026-12-11 and 2026-12-13): the run's counts and detail are shown on the Info view,
    and an exception's text can carry a database host or a failing row. The full text
    goes to this machine's log file only."""
    from judge.industry_ai import kind_read

    try:
        return kind_read.run(conn, run_id=run_id, pipeline_version=cfg.pipeline_version,
                             since=since, until=until, retry=retry)
    except Exception as e:  # noqa: BLE001 - this stage never fails its caller; see above
        conn.rollback()
        kinds = {"run_id": run_id, "status": "error", "states": {},
                 "since": since.isoformat(), "error": type(e).__name__}
        kind_read.write_log({**kinds, "finished_at": datetime.now(UTC).isoformat(),
                             "error_text": f"{type(e).__name__}: {e}"[:500]})
        return kinds


def _registry_names(dsn: str | None) -> tuple[str, ...]:
    """Registry model names as extra AI terms, read-only. Empty when the
    database cannot be read - the contract's own terms still apply."""
    if not dsn:
        return ()
    import psycopg

    try:
        with psycopg.connect(
            dsn, connect_timeout=10, options="-c default_transaction_read_only=on"
        ) as conn:
            rows = conn.execute(
                "SELECT display_name FROM model_version WHERE display_name IS NOT NULL"
            ).fetchall()
    except Exception as e:  # noqa: BLE001 - the contract's terms still apply
        say(f"  registry names not read ({type(e).__name__}); contract ai_terms only")
        return ()
    names = set()
    for (name,) in rows:
        short = name.split(": ", 1)[-1].strip()
        if len(short) >= 4 and any(ch.isdigit() for ch in short):
            names.add(short)
    return tuple(sorted(names))


def _bot_check():
    from collect.triage.bots import load_bot_list

    bots = load_bot_list()
    if bots is None:
        return lambda item: False

    # ONLY WHERE THE LIST DECLARES THE PLATFORM: elsewhere "is this a bot" is
    # unanswered, not "no" (collect/triage/bots.py), and the item is kept.
    def is_bot(item) -> bool:
        source = BOT_SOURCES.get(item.platform)
        return bool(
            item.author_id
            and source
            and bots.declares(source)
            and bots.contains(source, item.author_id)
        )

    return is_bot


def raw_store():
    """This lane's raw store: LOCAL ONLY, never mirrored to the shared database.

    A harvested search page carries the full text of every post it returned -
    Personal posts and spam included - and the shared store (`raw_blob`, with
    RAW_STORE_REMOTE=postgres) keeps it for good. Text retention clears that text
    from `iai_item` after 30 days, which would mean nothing if the same words sat
    in `raw_blob` (#656 review; anooj chose this, 2026-11-24). So `remote=None`,
    whatever the environment says: on a GitHub runner the pages go when the run
    ends. Nothing reads them - every run labels from `iai_item`.
    """
    from collect.rawstore import RawStore

    return RawStore(Path(settings().raw_store_path), remote=None)


#: The two no-domain buckets are different absences (rule 4) and are named apart:
#: "general" = a watched post naming no industry; "unconfirmed" = a keyword query's
#: own domain not confirmed.
BUCKETS = {"general": "General AI", "unconfirmed": "Domain unconfirmed"}


def bucket_name(d: str, cfg) -> str:
    """A domain's name, or one of the two named buckets. ONE lookup for the run log
    AND the issue summary: the summary had its own, which called General AI
    "Unconfirmed" (found 2026-11-24, before the first real run). An unknown bucket
    raises rather than being relabelled (rule 12)."""
    if d in cfg.domains:
        return cfg.domains[d].name
    if d in BUCKETS:
        return BUCKETS[d]
    raise ValueError(f"counts name an unknown bucket {d!r}")


def print_counts(counts: dict, cfg) -> None:
    say(f"  items {counts['items']}, kept {counts['kept']}")
    if counts["dropped"]:
        say("  dropped, by stage and reason:")
        for k, n in counts["dropped"].items():
            say(f"    {k:<32} {n}")
    # AI WATCH FIRST (iai-21, #760's relabel fix 4): what AI Watch kept - General AI,
    # and the posts filed under each industry by their own terms (`from_watch`). A
    # keyword bucket with nothing kept is left out: since 2026-12-14 the keyword search
    # saves no posts, so on an AI Watch run or a relabel every one of them read
    # "kept 0", twenty lines ahead of the figures that mattered.
    filed = sorted(((bucket_name(d, cfg), c["from_watch"]) for d, c in counts["domains"].items()
                    if c.get("from_watch")), key=lambda x: -x[1])
    general = (counts["domains"].get("general") or {}).get("kept", 0)
    no_ai = counts.get("kept_no_ai_term", 0)
    say(f"  AI Watch: General AI {general}"
        + (f" (of which {no_ai} name no AI term: kept on the no_ai_term flag)" if no_ai else "")
        + "; filed under an industry by its own terms: "
        + (", ".join(f"{name} {n}" for name, n in filed) or "none"))
    for d, c in counts["domains"].items():
        if not c["kept"]:
            continue
        name = bucket_name(d, cfg)
        types =", ".join(f"{t} {n}" for t, n in sorted(c["by_type"].items(), key=lambda x: -x[1]))
        plats = ", ".join(
            f"{p} {n}" for p, n in sorted(c["by_platform"].items(), key=lambda x: -x[1])
        )
        watch_note = (f"  (+ {c['from_watch']} from watch lists, counted apart)"
                      if c.get("from_watch") else "")
        say(f"  {name:<20} kept {c['kept']:<5} authors {c['authors']:<5} reach {c['reach']}"
            + watch_note)
        say(f"    types: {types or '-'}")
        if c.get("by_group"):
            groups = ", ".join(
                f"{g} {n}" for g, n in sorted(c["by_group"].items(), key=lambda x: -x[1])
            )
            say(f"    groups: {groups}")
        say(f"    platforms: {plats or '-'}")
    unlisted = counts.get("flairs_unlisted") or {}
    if unlisted:
        # Flairs on kept posts that contract `flair_labels` does not list (iai-17), so
        # the list grows from what runs see. Flair texts only.
        say("  Reddit flairs on kept posts not in flair_labels (most frequent first): "
            + ", ".join(f"{f} {n}" for f, n in unlisted.items()))
    ws = counts.get("watch_sources") or {}
    if ws:
        # EACH WATCH SOURCE'S KEPT POSTS AND FLAGGED SHARE (2026-11-27, AI Watch review,
        # item 8), busiest first: a busy source that is mostly flagged is the one to cut
        # pages from. Every source is printed; none is hidden for being small.
        say("  watch sources, kept and flagged for review (busiest first):")
        for k, c in ws.items():
            flags = ", ".join(
                f"{f} {n}" for f, n in sorted(c["flags"].items(), key=lambda x: -x[1]))
            share = f"{c['flagged'] / c['kept']:.0%}" if c["kept"] else "-"
            say(f"    {c['kept']:>4} kept  {c['flagged']:>4} flagged ({share:>4})  {k}"
                + (f"  [{flags}]" if flags else ""))


def _summary(run_id: str, mode: str, requests: dict, counts: dict, queries: list, cfg) -> str:
    """The issue comment: counts only, no text, no author, no host."""
    lines = [
        f"**AI Watch run `{run_id}` ({mode})**",
        "",
        f"Items {counts['items']}, kept {counts['kept']}. "
        + (f"Filtered-out rows deleted: "
           f"{sum(sum(by.values()) for by in counts['deleted'].values())}. "
           if "deleted" in counts else "")
        + f"Requests: {', '.join(f'{p} {n}' for p, n in requests.items() if n) or 'none'}.",
        "",
        "| Domain | Kept | Use cases | How-to | Tools | Research | News | Discussion | Authors "
        "| From watch lists |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for d, c in counts["domains"].items():
        t = c["by_type"]
        # `From watch lists`: posts a watch list filed here by their terms, counted
        # APART from the domain's own kept posts (anooj, 2026-11-20, option (a)).
        lines.append(
            f"| {bucket_name(d, cfg)} | {c['kept']} | {t.get('use_case', 0)} | "
            f"{t.get('how_to', 0)} | {t.get('tool_or_product', 0)} | {t.get('research', 0)} | "
            f"{t.get('news', 0)} | {t.get('discussion', 0)} | {c['authors']} | "
            f"{c.get('from_watch', 0)} |"
        )
    capped = [q for q in queries if q["status"] == "capped"]
    failed = [q for q in queries if q["status"] == "error"]
    # NOT ASKED (2026-11-27): a platform refused before it started, or a watch list
    # stopped after `watch.stop_after_failures` failures in a row. Said here, never
    # left to read as accounts that posted nothing (rule 4).
    skipped = [q for q in queries if q["status"] == "skipped"]
    prune = [q for q in queries if q["status"] == "ok" and q["items"] == 0]
    if capped:
        lines += ["", f"{len(capped)} query(ies) not run: request cap reached."]
    if failed:
        # A failed search is not a prune candidate, so without this line it would
        # appear nowhere in the issue (rule 4; #648 review).
        lines += ["", f"{len(failed)} query(ies) failed - see the run log."]
    if skipped:
        by = sorted({q.get("platform") or "?" for q in skipped})
        lines += ["", f"{len(skipped)} query(ies) not asked ({', '.join(by)}): the platform "
                  "was refused, or its provider failed several in a row - see the run log."]
    if prune:
        lines += ["", f"{len(prune)} query(ies) returned nothing - prune?"]
    return "\n".join(lines) + "\n"


def post_summary(body: str) -> None:
    issue = os.getenv("INDUSTRY_AI_ISSUE")
    if not issue:
        say("INDUSTRY_AI_ISSUE not set; summary not posted")
        return
    subprocess.run(["gh", "issue", "comment", issue, "--body", body], cwd=ROOT, check=False)


def read_picture_text(conn, cfg, fresh, items, results, say) -> str:
    """STEP 6b: the text in the first picture of THIS run's "not readable" posts, in
    shadow mode (#679 step 3; CLAUDE.md's fourth fetch exception, #683). Only this
    run's posts carry a picture link (`Item.picture_url`, never stored). The labels are
    committed before this is called; the connection holds no transaction while the
    pictures are fetched. Returns one line for the run's detail."""
    from collections import Counter

    from collect.adapters.blog.robots import RobotsGate
    from collect.http import build_client
    from collect.industry_ai import ocr
    from collect.industry_ai import store as iai_store
    from collect.industry_ai.rules import (
        PICTURE_TEXT_AI_ONLY_FLAG,
        PICTURE_TEXT_FLAG,
        picture_text_flags,
    )

    t0 = time.perf_counter()
    linked = [it for it in fresh if it.picture_url]
    stored = iai_store.ocr_status_of(conn, [it.id for it in linked]) if linked else {}
    conn.commit()  # the status read is done; nothing is held across the downloads
    # A post first stored before the retention cutoff would be read and then cleared
    # in this same run (#687 review), so it is not a candidate.
    loaded = {it.id: it for it in items}
    not_before = datetime.now(UTC) - timedelta(days=int(cfg.retention["clear_text_after_days"]))
    wanted = ocr.candidates(
        linked, results, stored, not_before=not_before,
        first_seen={i: (loaded[i].first_seen_at if i in loaded else None)
                    for i in (it.id for it in linked)})
    with build_client(timeout=float(cfg.ocr["timeout_seconds"])) as client:
        gate = RobotsGate(client, user_agent=settings().user_agent)
        reads = ocr.read_pictures(wanted, cfg.ocr, client=client, gate=gate)
    # THE SHADOW FLAGS, computed on the stored item (its media text and labels) with the
    # text just read - the same function `evaluate` uses on every later run.
    by_id = {it.id: it for it in items}
    flags = {}
    for item_id, read in reads.items():
        base = by_id.get(item_id)
        if read.status == "ok" and base is not None:
            flags[item_id] = picture_text_flags(
                dataclasses.replace(base, ocr_text=read.text, ocr_confidence=read.confidence),
                cfg)
    iai_store.write_picture_reads(conn, reads, flags)
    secs = time.perf_counter() - t0
    status = Counter(r.status for r in reads.values())
    by_platform = Counter(i.split(":", 1)[0] for i, r in reads.items() if r.status == "ok")
    would = sum(PICTURE_TEXT_FLAG in f for f in flags.values())
    ai_only = sum(PICTURE_TEXT_AI_ONLY_FLAG in f for f in flags.values())
    # EVERY STATUS SAID, including refused and over the cap (rules 4 and 7): the shadow
    # week's counts come from these lines.
    say(f"\n6b Picture text (shadow mode, decides no label): {len(wanted)} not-readable "
        f"picture post(s) of this run with a link, of {len(linked)} with one; "
        + (", ".join(f"{k} {n}" for k, n in sorted(status.items())) or "none read")
        + f"; read by platform: {dict(sorted(by_platform.items())) or '-'}; "
        f"would pass {would} (of which `ai` alone {ai_only}); "
        f"min confidence {cfg.ocr['min_confidence']}; {secs:.1f}s")
    failed = Counter(r.detail.split(":")[0] for r in reads.values() if r.status == "failed")
    if failed:
        say(f"  failed, by cause: {dict(failed.most_common(8))}")
    return (f"picture text: {len(wanted)} candidate(s), "
            + ", ".join(f"{k} {n}" for k, n in sorted(status.items()))
            + f", would pass {would} (ai alone {ai_only}), {secs:.0f}s")


def _hide_lists() -> dict[str, list[str]]:
    """The public pages' flag hide lists, from their own contracts. Absent raises
    (rule 12): a report that silently compared against no list would say nothing
    changes on the pages."""
    import yaml

    root = Path(__file__).resolve().parents[1] / "contract"
    out = {}
    for page, name, path in (("Community trends", "community_trends.yaml", ("show", "hide_flags")),
                             ("News", "news_sources.yaml",
                              ("stories", "community", "exclude_flags"))):
        node = yaml.safe_load((root / name).read_text(encoding="utf-8"))
        for key in path:
            node = (node or {}).get(key)
        if not isinstance(node, list) or not node:
            raise SystemExit(f"contract/{name} has no {'.'.join(path)} list.")
        out[page] = [str(f) for f in node]
    return out


def _relabel_dry_run(cfg, dsn, since) -> int:
    """What `--relabel` would change, over the same rows and rules; writes nothing
    (#747, ask 4). Read in ONE REPEATABLE READ, read-only transaction, so a harvest
    writing meanwhile cannot make the three reads disagree."""
    import psycopg

    from collect.industry_ai import relabel_preview as rp
    from collect.industry_ai import store as iai_store
    from collect.industry_ai.pipeline import evaluate

    if not dsn:
        raise SystemExit("DATABASE_URL is not set; nothing to read")
    hide = _hide_lists()
    with psycopg.connect(dsn, connect_timeout=20) as conn:
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        missing = iai_store.missing_columns(conn)
        if missing:
            raise SystemExit(
                f"iai_item has no column(s) {', '.join(missing)}: the rules this would "
                "preview cannot run here until the migrations are applied.")
        # AI WATCH POSTS ONLY (iai-20, #760), as `--relabel` reads them: the keyword
        # archive is hidden and is neither relabelled nor compared against.
        items = iai_store.load_items(conn, ai_watch_only=True)
        stored = {k: v for k, v in rp.stored_labels(conn).items()
                  if rp.found_by(v["query_keys"]) == rp.WATCH}
        cleared = rp.not_rechecked(conn)
    cfg = dataclasses.replace(cfg, extra_ai_terms=cfg.registry_terms(_registry_names(dsn)))
    t = time.perf_counter()
    results, _ = evaluate(items, cfg, since=since, is_bot=_bot_check())
    report = rp.compare(stored, results, hide)
    say(f"\nRelabel DRY RUN | pipeline {cfg.pipeline_version} | nothing written "
        f"(labelled in {time.perf_counter() - t:.1f}s)")
    say(f"  {report['read']} stored post(s) with their text read; "
        f"{report['would_change']} would change verdict, reason, flags or filing"
        + (f"; {report['unmatched']} NOT RETURNED by the rules" if report["unmatched"]
           else ""))
    for title, key in (("Verdicts (where it is listed / change / reason)", "verdicts"),
                       ("Not labelled yet: their first label (where / verdict / reason)",
                        "first_label"),
                       ("Flags gained, posts kept before and after", "flags_gained"),
                       ("Flags lost, posts kept before and after", "flags_lost"),
                       ("Newly HIDDEN on a public page by its flag list", "newly_hidden"),
                       ("Newly SHOWN on a public page (a hidden flag lost)", "newly_shown"),
                       ("Industry filing changed, posts kept before and after", "filing")):
        rows = report[key]
        say(f"\n  {title}: {sum(rows.values())}")
        for k, n in rows.items():
            say(f"    {n:>7}  {k}")
    say(f"\n  NOT RE-CHECKED (text already cleared by retention; --relabel leaves their "
        f"labels as they are): {cleared['rows']} post(s), first seen "
        f"{cleared['first_seen'][0]} to {cleared['first_seen'][1]}")
    for k, n in cleared["by"].items():
        say(f"    {n:>7}  {k}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _LOG.clear()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="list queries and caps; no network")
    mode.add_argument("--dry-run", action="store_true", help="harvest and count; write nothing")
    mode.add_argument(
        "--relabel", action="store_true",
        help="re-apply the rules to every stored AI Watch post (the keyword archive is left as "
             "it is); no network"
    )
    mode.add_argument(
        "--relabel-dry-run", action="store_true",
        help="report what --relabel would change; read-only, no network",
    )
    mode.add_argument(
        "--kind-read", metavar="RUN_ID",
        help="stage 7 only, for one finished harvest run: ask Jev about the kept AI Watch "
             "posts that run harvested and nobody answered; no harvest",
    )
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--domains", nargs="+", help="default: every active domain in the contract")
    # THE ROTATION (2026-11-25): a scheduled run harvests one of `run.rotation`'s two
    # groups, chosen by the UTC day (`auto`), so twenty domains run ten a day.
    which.add_argument(
        "--group", choices=("auto", *iai_config.ROTATION_GROUPS),
        help="one rotation group's active domains; `auto` = today's group (UTC)",
    )
    ap.add_argument("--platforms", nargs="+", choices=ALL_PLATFORMS, help="default: all")
    ap.add_argument(
        "--post-summary",
        action="store_true",
        help="comment the run's counts on INDUSTRY_AI_ISSUE (the workflow)",
    )
    watch = ap.add_mutually_exclusive_group()
    watch.add_argument(
        "--watch",
        action="store_true",
        help="with --dry-run only: add the AI Watch watch lists to a keyword run, even while "
             "`watch.enabled` is false (a writing run of both arms is refused, #760; use "
             "--watch-only for the AI Watch run)",
    )
    watch.add_argument(
        "--watch-only",
        action="store_true",
        help="run ONLY the AI Watch watch lists (the scheduled run), no keyword queries",
    )
    # THE OBSERVER IN ITS OWN RUN (2026-11-25): with `watch.enabled` true, a keyword
    # run would also read the watch lists; the daily schedule runs the keyword group
    # with --no-watch and the observer after it with --watch-only, each its own
    # `iai_run` row and summary.
    watch.add_argument(
        "--no-watch", action="store_true",
        help="keyword queries only, even while `watch.enabled` is true",
    )
    args = ap.parse_args(argv)

    cfg = iai_config.load()
    # THE CONTRACT CHOOSES WHICH DOMAINS RUN (`active`, #644 review, point 6);
    # --domains and --group narrow within them and never widen past them.
    active = cfg.active_domains
    group = None
    if args.group:
        group = cfg.group_for(datetime.now(UTC).date()) if args.group == "auto" else args.group
        # A group's `active: false` domain is skipped and SAID, not harvested: the
        # switch stays a domain's own, inside or outside the rotation.
        off = [d for d in cfg.group_domains(group) if d not in active]
        if off:
            say(f"  group {group}: {', '.join(off)} `active: false`, skipped")
    domains = (args.domains or ([d for d in cfg.group_domains(group) if d in active]
                                if group else active))
    if group and not domains:
        say(f"group {group}: no active domain - no keyword query runs.")
    unknown = [d for d in domains if d not in cfg.domains]
    if unknown:
        raise SystemExit(f"unknown domain(s) {unknown}; the contract has {list(cfg.domains)}")
    inactive = [d for d in domains if d not in active]
    if inactive:
        raise SystemExit(
            f"domain(s) {inactive} are `active: false` in contract/industry_ai.yaml; "
            f"active: {active}"
        )
    if args.kind_read:
        return _kind_read_only(cfg, args.kind_read)
    # `run.enabled: false` REFUSES A HARVEST (#644 review, point 9). Plan, dry
    # run and relabel make no stored request, so they still run.
    harvesting = not (args.plan or args.dry_run or args.relabel or args.relabel_dry_run)
    if harvesting and not cfg.run["enabled"]:
        say(
            "run.enabled is false in contract/industry_ai.yaml - nothing harvested. "
            "This is the switch, not a failure."
        )
        return 0
    platforms = args.platforms or list(ALL_PLATFORMS)
    run_id = f"iai-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    since = datetime.now(UTC) - timedelta(days=int(cfg.run["window_days"]))
    # THE OBSERVER'S WATCH LISTS run when the contract switches them on, or by hand
    # (`--watch`, `--watch-only`) for their own dry runs; never otherwise.
    watching = bool(args.watch or args.watch_only or (cfg.watch["enabled"] and not args.no_watch))
    watch_since = (datetime.now(UTC) - timedelta(days=int(cfg.watch["lookback_days"]))
                   if watching else None)
    keyword_domains = [] if args.watch_only else domains
    # ONE ARM PER RUN THAT WRITES (#760 re-review, point 1). The keyword search saves no
    # posts since 2026-12-14, and a run that harvested the watch lists AND keyword
    # queries would label its new AI Watch posts against the keyword archive (the
    # whole collection), where one can be folded into a post no page shows. So a
    # harvest that writes is the AI Watch run (`--watch-only`) or a keyword run
    # (`--no-watch`), never both; a dry run writes nothing and may still do both.
    if harvesting and watching and keyword_domains:
        raise SystemExit(
            "refused: this run would harvest the watch lists AND keyword queries. The "
            "keyword search saves no posts since 2026-12-14, and labelling AI Watch posts "
            "beside the keyword archive can fold one into a post no page shows. Run "
            "--watch-only for AI Watch, or --no-watch for a keyword run (--dry-run may do "
            "both: it writes nothing).")

    say(f"AI Watch | run {run_id} | pipeline {cfg.pipeline_version}"
        + (f" | group {group}" if group else ""))
    say(
        f"  domains: {', '.join(keyword_domains) or '(none: watch lists only)'} | "
        f"platforms: {', '.join(platforms)} | window {cfg.run['window_days']} days"
        + (f" | watch lists back {cfg.watch['lookback_days']} days" if watching else "")
    )

    from collect.industry_ai.harvest import plan, round_robin

    if args.plan:
        kw_platforms = [p for p in platforms if p in PLATFORMS]
        planned = plan(cfg, domains=keyword_domains, platforms=kw_platforms)
        say(f"\n1 Harvest (plan only; nothing is requested): {len(planned)} query(ies)")
        for p in kw_platforms:
            qs = [(d, q) for d, pp, q in planned if pp == p]
            qs = round_robin(qs)
            if not qs:
                continue
            say(f"  {p}: {len(qs)} query(ies), cap {cfg.run['max_requests'][p]} request(s)")
            for d, q in qs:
                extra = f"  [{cfg.x_pages(q)} page(s)]" if p == "x" else ""
                say(f"    {d:<24} {q}{extra}")
        if watching:
            wq = [(p, q) for p, q in cfg.watch_queries() if p in platforms]
            say(f"\n  WATCH LISTS (AI Watch): {len(wq)} source(s)")
            for p in sorted({p for p, _ in wq}):
                qs = [q for pp, q in wq if pp == p]
                cap = cfg.watch["max_requests"][p]
                say(f"  watch {p}: {len(qs)} source(s), cap {cap} request(s)")
                for q in qs:
                    extra = f"  [{cfg.x_pages(q)} page(s)]" if p == "x" else ""
                    say(f"    {q}{extra}")
        return 0

    import psycopg

    from collect.industry_ai import store as iai_store
    from collect.industry_ai.pipeline import evaluate

    dsn = settings().database_url
    if args.relabel_dry_run:
        return _relabel_dry_run(cfg, dsn, since)
    # BEFORE THE CLAIM (#766 re-review, point 1): what can fail before the harvest - a
    # malformed bot list - fails here, before this run's record exists, so it never
    # leaves a `running` record to refuse every run for `run.live_run_hours`.
    # The registry's names and their brand-less forms (iai-23, `Config.registry_terms`).
    cfg = dataclasses.replace(cfg, extra_ai_terms=cfg.registry_terms(_registry_names(dsn)))
    is_bot = _bot_check()
    if not args.dry_run:
        if not dsn:
            raise SystemExit("DATABASE_URL is not set; nothing to write to")
        from judge.writeguard import check as writeguard_check

        writeguard_check(dsn, command="run_industry_ai.py")
        # BEFORE ANY REQUEST (#676 review): a database missing a column this
        # writer stores refuses here, not after the harvest has spent its caps.
        with psycopg.connect(dsn, connect_timeout=20) as conn:
            missing = iai_store.missing_columns(conn)
            # ONE WRITING RUN AT A TIME (relabel fix 3, #760; #766 review, point 1): a dead
            # run's record is closed, and THIS RUN'S RECORD IS CLAIMED in the same locked
            # step, before any request - so a relabel started while a harvest fetches sees
            # the harvest's record, and two runs starting together cannot both pass.
            if not missing:
                marked, live = iai_store.claim_run(
                    conn, run_id, mode="relabel" if args.relabel else "harvest",
                    domains=domains, platforms=platforms,
                    pipeline_version=cfg.pipeline_version,
                    live_hours=int(cfg.run["live_run_hours"]))
                conn.commit()
                if marked:
                    say(f"  {marked} run record(s) still 'running' after "
                        f"{cfg.run['live_run_hours']} hours marked 'error' (their process ended).")
        if missing:
            raise SystemExit(
                f"iai_item has no column(s) {', '.join(missing)}: a migration has not been "
                "applied to this database. Run `python -m collect.cli db migrate` first. "
                "Nothing was requested."
            )
        if live:
            raise SystemExit(
                f"refused: run(s) {', '.join(live)} started under {cfg.run['live_run_hours']} "
                "hours ago and are still running. Two runs writing the same rows can "
                "overwrite each other's labels; wait for it to finish. Nothing was requested.")
    requests: dict = {}
    quota: dict = {}
    queries: list[dict] = []
    #: An adapter's schema-move detectors, where one fired (#717 review, point 1):
    #: printed with the harvest notes and stored in `iai_run.counts`.
    adapter_counts: dict = {}
    fresh = []
    if not args.relabel:
        from collect.http import build_client
        from collect.industry_ai.harvest import harvest
        from collect.registry.sources import load_sources

        say("\n1 Harvest")
        # THE STORED X USER IDS (#768): an account whose id is stored costs no lookup.
        # A dry run reads them too (read only); a database without the table (a dry run
        # before the migration) gives none, and every account is looked up.
        x_ids: dict[str, str] = {}
        if dsn and watch_since is not None and "x" in platforms:
            try:
                with psycopg.connect(dsn, connect_timeout=20) as conn:
                    x_ids = iai_store.x_accounts(conn)
            except psycopg.errors.UndefinedTable:
                say("  no iai_x_account table on this database: every X account is "
                    "looked up this run (migration 20261215T1500 not applied)")
        try:
            got = harvest(
                cfg,
                domains=keyword_domains,
                platforms=platforms,
                contract=load_sources(),
                store=raw_store(),
                client_factory=build_client,
                since=since,
                log=say,
                watch_since=watch_since,
                x_ids=x_ids,
            )
        except BaseException as e:
            # THE RECORD WAS CLAIMED BEFORE THE FETCH (#766 review, point 1), so a fetch
            # that fails closes it - never left `running` to block the next run for
            # `run.live_run_hours`. A dry run claimed nothing.
            if not args.dry_run:
                with psycopg.connect(dsn, connect_timeout=20) as conn:
                    iai_store.finish_run(conn, run_id, status="error", requests={}, quota={},
                                         queries=[], counts={},
                                         detail=f"the harvest failed before anything was "
                                                f"stored: {type(e).__name__}: {e}"[:500],
                                         log=run_log(cfg))
                    conn.commit()
            raise
        for n in got.notes:
            say(f"  {n}")
        requests, quota = got.requests, got.quota
        adapter_counts = got.adapter_counts
        queries = [q.__dict__ for q in got.queries]
        fresh = list(got.items.values())
        # ONE LINE PER REFUSED PLATFORM, NOT PER QUERY (2026-12-09): a platform the
        # terms gate refused printed the same reason once for each of its 200
        # accounts. Same-reason skips are folded into a count; the queries are still
        # each in `iai_run.queries`. Errors stay one line each: their details differ.
        folded: dict[tuple, int] = {}
        for s in got.queries:
            if s.status == "skipped":
                folded[(s.domain, s.platform, s.detail)] = (
                    folded.get((s.domain, s.platform, s.detail), 0) + 1)
            elif s.status != "ok":
                say(f"    [{s.status}] {s.domain}/{s.platform}: {s.query} - {s.detail}")
        for (dom, plat, detail), count in folded.items():
            say(f"    [skipped] {dom}/{plat}: {count} query(ies) - {detail}")
        watched = [s for s in got.queries if s.domain == "watch" and s.status == "ok"]
        if watched:
            # EVERY WATCH SOURCE'S YIELD, so a community or account that brings nothing
            # is seen on the first run, not after weeks (prune by yield, never by guess).
            say("  watch sources, items returned (before any rule):")
            for s in sorted(watched, key=lambda s: (s.platform, -s.items)):
                say(f"    {s.platform:<11} {s.items:>4}  {s.query}")
        say(f"  {len(fresh)} distinct item(s) from {sum(requests.values())} request(s)")
        if quota:
            say(f"  quota: {quota}")

    if not args.dry_run and not args.relabel and getattr(got, "x_ids_found", None):
        # SAVED AS SOON AS THE HARVEST ENDS (#768): the lookups are spent, so a later
        # failure must not lose them and make the next run pay again.
        with psycopg.connect(dsn, connect_timeout=20) as conn:
            n = iai_store.save_x_accounts(conn, got.x_ids_found)
            conn.commit()
        say(f"  {n} X user id(s) looked up and stored for later runs")
    if args.dry_run:
        results, counts = evaluate(fresh, cfg, since=since, is_bot=is_bot)
        say("\n2-5 Sieve | Dedupe | Filter | Label (this run's items only; nothing written)")
        print_counts(counts, cfg)
        return 0

    # TCP KEEPALIVES (2026-11-29): the connection sits unused for the whole labelling,
    # ~24 minutes on 27-28 Nov. Outside a transaction the database keeps it, but a
    # network hop between the runner and the database may drop a connection that
    # sends nothing; a keepalive every minute keeps it in use. Belt and braces: the
    # failure measured on 27-28 Nov was the idle-in-transaction limit (see below).
    with psycopg.connect(dsn, connect_timeout=20, keepalives=1, keepalives_idle=60,
                         keepalives_interval=15, keepalives_count=4) as conn:
        # THE RUN'S RECORD IS ALREADY `running`: claimed before any request, under the
        # lock (`iai_store.claim_run`, #766 review, point 1).
        # STAGE 7 READS THE POSTS THIS RUN STORED FIRST (2026-12-09; 2026-12-14): those
        # whose `first_seen_at` (now() at insert, never moved by a re-sighting) is at or
        # after this moment, read from the database's own clock before anything is
        # stored. An older post found again is not asked (kind_read.candidates).
        kind_since = conn.execute("SELECT now()").fetchone()[0]
        conn.commit()
        saved = None  # new items COMMITTED before labelling; None until then
        labelled = False  # labels COMMITTED before the picture text is read
        try:
            t_store = time.perf_counter()
            # WHAT THIS READ CHANGES ON ROWS ALREADY STORED (#747 re-review, point 1):
            # read before and after the upsert, so those rows are labelled too.
            seen_ids = [it.id for it in fresh]
            floor = int(cfg.run["low_engagement_max"])
            before = iai_store.refreshed_fields(conn, seen_ids, low_engagement_max=floor)
            new = iai_store.upsert_items(conn, fresh, run_id=run_id) if fresh else 0
            changed = iai_store.changed_by_read(
                before, iai_store.refreshed_fields(conn, list(before),
                                                   low_engagement_max=floor))
            # THE HARVEST IS SAVED BEFORE ANYTHING IS LABELLED (#659 review): the
            # requests are spent by now, so a labelling failure must not roll the posts
            # back with it. A new row waits as verdict 'dropped' / drop_stage 'pending'
            # (store._UPSERT) until the next run or a --relabel labels it.
            # THE LOG SO FAR GOES WITH IT (#769 review, point 1): a run cancelled or
            # stopped at the job's time limit never reaches `finish_run`, and those are
            # the runs whose log is most needed (26 Nov: stopped at 180 minutes before
            # labelling). Saved again once the labels are in; `finish_run` writes it whole.
            iai_store.save_log(conn, run_id, run_log(cfg))
            conn.commit()
            saved = new
            store_s = time.perf_counter() - t_store
            # AI WATCH POSTS ONLY (iai-20, #760; Parvathi and anooj, 2026-12-15): on
            # --relabel and on the AI Watch run, the old keyword search's posts - a
            # hidden archive - are neither labelled nor compared against, so no AI
            # Watch post is folded into a post no page shows. A keyword run (off since
            # 2026-12-13, `--no-watch`) still reads every row.
            ai_watch_only = bool(args.relabel or args.watch_only)
            items = iai_store.load_items(conn, ai_watch_only=ai_watch_only)
            # ONLY THIS RUN'S NEW POSTS ARE LABELLED (2026-12-14, Parvathi), with the
            # older rows this run's read changed (`changed`); the rest are read to
            # compare against, as stored, never re-judged. `--relabel` labels every
            # AI Watch post.
            fresh_ids = (None if args.relabel
                         else iai_store.to_label(conn, kind_since) | changed)
            stored = (None if args.relabel
                      else iai_store.labels_of(conn, ai_watch_only=ai_watch_only))
            # NOTHING IS HELD ACROSS THE LABELLING (2026-11-29): `load_items` opened a
            # read transaction, and labelling the whole collection takes many minutes.
            # The shared database ends a session idle in a transaction after 15 minutes
            # (`idle_in_transaction_session_timeout`, set 2026-11-26), so from 27 Nov,
            # when labelling passed that (~24 min for 37,784 rows; 868.7 s on 26 Nov),
            # every run lost its connection at `write_labels` and saved no label.
            conn.commit()
            # `items` leaves out rows whose text retention cleared: they keep their
            # labels and are not re-judged, so they are not "stored in all".
            say(f"\n6 Store: {new} new item(s), saved in {store_s:.1f}s; {len(items)} stored "
                "with their text (rows whose text was cleared keep their labels)"
                + ("" if fresh_ids is None else
                   f"; labelling {len(fresh_ids)} new, pending or changed by this read "
                   f"({len(changed)} changed), the rest only compared against as stored"))
            # READ OVER THE WHOLE COLLECTION, so dedupe sees every copy; LABELLED over
            # this run's new posts only (2026-12-14), or over all on --relabel, which
            # is how a rule change reaches older posts.
            t_label = time.perf_counter()
            results, counts = evaluate(items, cfg, since=since, is_bot=is_bot,
                                       fresh=fresh_ids, stored=stored)
            if adapter_counts:
                counts["adapter_counts"] = adapter_counts
            iai_store.write_labels(conn, results, pipeline_version=cfg.pipeline_version)
            # THE LABELS ARE COMMITTED BEFORE ANYTHING IS PRINTED (2026-12-09): a log
            # line that failed to print rolled back 2,138 posts' labels on the first
            # local AI Watch run. Printing is not part of the job.
            conn.commit()
            labelled = True
            label_s = time.perf_counter() - t_label
            # OVER ROWS WITH THEIR TEXT (#656 review): cleared rows are not loaded,
            # so these counts shrink as rows age while the page counts every row.
            say("\n2-5 Sieve | Dedupe | Filter | Label ("
                + ("over rows with their text" if fresh_ids is None else
                   "over this run's new or pending rows; older rows keep their labels")
                + "; rows whose text was cleared keep their labels and are counted on the "
                "page, not here)")
            print_counts(counts, cfg)
            # THE TIMES, so a slowdown shows in the log before it reaches the job's
            # limit (#659 review, rule 11: measured on every run, never written down).
            say(f"  labelled {len(results)} item(s) in {label_s:.1f}s")
            # THE LABELS ARE COMMITTED BEFORE ANY PICTURE IS FETCHED: the downloads are
            # network work, and the shared database closes a transaction left idle for
            # 15 minutes (2026-11-26, #678); a picture failure must not cost the labels.
            # The log so far, with the label counts, goes in the same commit (#769).
            iai_store.save_log(conn, run_id, run_log(cfg))
            conn.commit()
            labelled = True
            pictures = ""
            if cfg.ocr["enabled"] and not args.relabel:
                pictures = read_picture_text(conn, cfg, fresh, items, results, say)
                conn.commit()
            # STAGE 7 (iai-17, contract `kind_read`): a decision model's "what
            # kind of post" for kept AI Watch posts, stored in iai_kind_read. Since
            # 2026-12-21 AI Watch's list leaves out the posts it reads as selling and is
            # sure of (view.py); nothing else depends on it. Only on the observer's run,
            # never on --relabel, and after the labels are committed: its calls are
            # network work.
            if watching and not args.relabel:
                # STAGE 7 CANNOT FAIL THE HARVEST (2026-12-10): the harvest's posts and
                # labels are committed by now. An error in it is recorded in
                # this run's counts and log, and the run goes on to retention and its
                # own record; answers it committed before the error are kept, and the
                # posts it did not reach are asked by the next run.
                kinds = _run_stage7(conn, run_id, cfg, since=kind_since)
                # THE RUN LOG (2026-12-09): the summary rides in this run's counts, which
                # the Info view lists; kind_read.run also appends it to the log file.
                counts = {**counts, "kind_read": kinds}
                _say_kind_read(kinds)
            r = cfg.retention
            # FILTERED-OUT ROWS ARE DELETED (contract `retention.delete_dropped`, anooj
            # 2026-12-05): after the labels (they decide what goes) and the picture text
            # (it reads this run's not-readable rows); in the same transaction as the
            # run's record, so what was deleted and the record of it commit together.
            # NEVER ON --relabel (#720 review, Parvathi, 2026-12-07): a relabel tests a
            # rules change against what is stored, so a contract typo that over-drops
            # must not delete posts in the same step. Only a harvest deletes.
            deleted = None if args.relabel else iai_store.delete_dropped(conn, r)
            if args.relabel and r["delete_dropped"]:
                say("\n7 Filtered-out rows: none deleted (--relabel never deletes; the next "
                    "harvest deletes the rows still dropped then)")
            elif deleted is None:
                say("\n7 Filtered-out rows: kept (retention.delete_dropped is false)")
            else:
                gone = {arm: sum(by.values()) for arm, by in deleted.items()}
                say(f"\n7 Filtered-out rows deleted: {sum(gone.values())} "
                    f"({', '.join(f'{a} {n}' for a, n in gone.items()) or 'none'}); kept: "
                    f"{', '.join(r['keep_dropped_stages']) or 'no stage'} and rows not "
                    "labelled yet. A post filtered out before is stored as new if a search "
                    "finds it again, so 'new item(s)' counts it again.")
                for arm, by in deleted.items():
                    say(f"  {arm}: " + ", ".join(f"{k} {n}" for k, n in by.items()))
                # In the run's counts, where the pages read them: the rows are gone.
                counts = {**counts, "deleted": deleted}
            # TEXT RETENTION (contract `retention:`, anooj 2026-11-24): after the
            # labels, so a row is cleared with the labels its text earned.
            cleared = iai_store.clear_text(conn, r)
            # Picture text is cleared at the same age WHATEVER the post's label (CLAUDE.md
            # fourth fetch exception, condition 3; #683).
            cleared_pictures = iai_store.clear_picture_text(conn, r)
            say(f"  Retention: text cleared on {cleared} row(s) first stored over "
                f"{r['clear_text_after_days']} days ago ("
                + ("dropped, and " if r["dropped"] else "")
                + f"kept under {', '.join(r['kept_domains']) or 'no domain'}); those rows "
                f"stay. Picture text cleared on {cleared_pictures} row(s), whatever their "
                "label")
            n_deleted = sum(sum(by.values()) for by in (deleted or {}).values())
            iai_store.finish_run(
                conn,
                run_id,
                status="ok",
                requests=requests,
                quota=quota,
                queries=queries,
                counts=counts,
                detail=(f"{new} new item(s); "
                        + (f"{n_deleted} filtered-out row(s) deleted; "
                           if deleted is not None else "")
                        + f"text cleared on {cleared} row(s), picture "
                        f"text on {cleared_pictures}; store {store_s:.1f}s, label "
                        f"{label_s:.1f}s" + (f"; {pictures}" if pictures else "")),
                log=run_log(cfg),
            )
            conn.commit()
        except BaseException as e:
            # BASEEXCEPTION, NOT EXCEPTION (#769 review, point 1): a cancelled job's
            # interrupt (KeyboardInterrupt) is not an Exception, and it skipped this
            # record's close and its log; the harvest's handler already caught it.
            conn.rollback()
            # Rolled back: the labels, the deletion of filtered-out rows and the text
            # clearing. NOT the harvest, if it was saved - so the run says which, and how
            # to finish the job.
            kept = (
                f"{saved} new item(s) and their labels SAVED before the error (it came "
                "while reading picture text, deleting filtered-out rows or clearing "
                "text; nothing was deleted). "
                if labelled else
                f"{saved} new item(s) SAVED before the error; labels not written (new rows "
                "wait as 'pending' for the next run or --relabel). "
                if saved is not None else "nothing saved. "
            )
            iai_store.finish_run(
                conn,
                run_id,
                status="error",
                requests=requests,
                quota=quota,
                queries=queries,
                counts={"adapter_counts": adapter_counts} if adapter_counts else {},
                detail=(kept + f"{type(e).__name__}: {e}")[:500],
                log=run_log(cfg),
            )
            conn.commit()
            raise
    if args.post_summary:
        post_summary(
            _summary(
                run_id, "relabel" if args.relabel else "harvest", requests, counts, queries, cfg
            )
        )
    say(f"\nrun {run_id} ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())

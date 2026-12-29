"""Copy the YouTube lane's admin (YouTube and the browser feeds) to the board, so the
deployed Admin -> YouTube lane can show it (PROPOSED 2026-12-14, anooj; judge/
lane_admin_copy.py says what is stored and how the board serves it).

Run on the machine that runs the lane, by a person or at the end of a hand-run job:

    .venv/Scripts/python.exe scripts/sync_lane_admin.py            # dry run
    .venv/Scripts/python.exe scripts/sync_lane_admin.py --write
    .venv/Scripts/python.exe scripts/sync_lane_admin.py --write --after-run

It calls the lane's OWN admin reads (youtube_lane/port/lane_admin.py: the
dashboard, videos, channels, trusted-channel list, articles, the shared browser,
and each browser feed's posts) in this process, so the board's copy is exactly
what the lane's admin shows, with no second set of queries to drift. Each answer
is stored unfiltered, one row per section, replacing the last copy.

Without --write it is a dry run: the same reads and writes inside a transaction
that is rolled back, so what it prints is what --write would store.

--after-run is for the lane's job runner (youtube_lane/port/run_job.py) and the
browser feeds' runner: a failed copy prints why and exits 0, so a copy never
fails the run it follows. Run by hand without it, a failure exits 1.

THE LANE IS READ, AND WRITTEN IN TWO WAYS ONLY. lane_admin opens every query
READ ONLY. Its address is DATABASE_URL in youtube_lane/.env, and the feeds'
folder is BROWSER_FEEDS_DIR there; neither is ever printed.

The first write (PROPOSED 2026-12-15, anooj, feat/lane-article-approvals): a
person's Approve or Reject of an article, made in the deployed Admin and stored
on the board in lane_article_decision, is applied here BEFORE the copy is read,
by running the lane's own youtube_lane/port/article_review.py approve|reject
<id> --note "<who>: <note>" - the same command a person runs on this machine,
through the team's admin route, appending to var/article_review/decisions.jsonl.
Each decision is then closed on the board with the article's new status, or
with the error that stopped it (shown on the page; the person decides again).
The board never calls the lane: the lane collects the decisions. A dry run lists
the open decisions and applies none.

The second write (PROPOSED 2026-12-16, anooj, feat/channel-trust-suggestions): a
person's Trust / Remove trust on a YouTube channel, suggested on To do and stored
in lane_trust_decision, is applied the same way, by running the lane's own
youtube_lane/port/channel_trust.py set <channel> <tag> --expect <tag seen>, which
sets channels.trust_tag in one transaction and appends to
var/channel_trust/decisions.jsonl.

THE BOARD'S DATABASE is VIDEO_ARTICLES_DATABASE_URL, from the environment or the
`.env` beside this repository: the one address every lane copy writes to
(scripts/sync_yt_video_articles.py names why it is never DATABASE_URL or a
command-line argument). Never printed.

THE WRITE GUARD (anooj, 2026-12-15, #756): --write calls judge/writeguard.check,
as every database script here does (tests/test_every_write_path_takes_the_gate.py),
so ENVIRONMENT=development pointed at a database that is not this machine is
refused. The copy after a run reports that refusal and the run carries on: a
machine whose runs should copy needs a non-development ENVIRONMENT in the
environment those runs start with, or in this repository's .env, which main()
reads first (never over the environment) so a hand run sees what a run does.

A SECTION THAT CANNOT BE READ IS NOT COPIED, and the board keeps its last copy,
whose time the page shows (rule 4). The browser and feed sections need
BROWSER_FEEDS_DIR; without it they are skipped and named.

THE LATEST DISCUSSIONS PAGE (PROPOSED 2026-12-21, anooj, feat/public-discussions):
after the copy, the feeds' sessions and their candidates for /ai-discussions are
written to `feed_discussion_session` and `feed_discussion`
(collect/browser_feeds/discussions.py builds them, fetching each Substack,
GitHub and daily.dev post's official source; judge/feed_discussions.py writes
them and never overwrites a post a person decided on). A board without the
tables yet (migration 20261221T1600) is named, and the copy is unaffected.
daily.dev (PROPOSED 2026-12-21, feat/discussions-dailydev) needs
DAILYDEV_API_TOKEN in this machine's environment and migration 20261221T1900
on the board; each post is asked once, its answer kept in
<BROWSER_FEEDS_DIR>/state/dailydev-api.json.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from datetime import UTC, datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LANE_ENV = ROOT / "youtube_lane" / ".env"
LANE_PORT = ROOT / "youtube_lane" / "port"

#: What the lane's admin reads need from youtube_lane/.env, and nothing else.
LANE_KEYS = ("DATABASE_URL", "BROWSER_FEEDS_DIR", "PLAYWRIGHT_PERSISTENT_CONTEXT_DIR")

#: Large enough for every row the lane holds; the lane's own routes page by 25-300.
ALL = 1_000_000

#: The lane's own interpreter, which article_review.py needs (it imports the
#: team's app). No fallback to this process's Python: that one cannot import
#: the team's code, and would fail on every decision for a reason the page
#: could not explain (rule 12).
LANE_PYTHON = ROOT / "youtube_lane" / ".venv" / ("Scripts/python.exe" if os.name == "nt"
                                                 else "bin/python")

#: Board addresses this process holds that the lane's command must not inherit.
BOARD_KEYS = ("VIDEO_ARTICLES_DATABASE_URL", "STAGING_DATABASE_URL")

#: One article_review.py call; the team's app import is the slow part.
APPLY_TIMEOUT_S = 180


def _review(cmd: list[str]) -> tuple[int, str, str]:
    """Run article_review.py in the lane's folder. (exit code, stdout, stderr)."""
    import subprocess

    env = {k: v for k, v in os.environ.items() if k not in BOARD_KEYS}
    p = subprocess.run([str(LANE_PYTHON), "port/article_review.py", *cmd],
                       cwd=ROOT / "youtube_lane", env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=APPLY_TIMEOUT_S, check=False)
    return p.returncode, p.stdout, p.stderr


def _record(stdout: str) -> dict | None:
    """article_review.py prints its decision record as the last JSON line."""
    for line in reversed(stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                return None
    return None


def apply_decisions(conn, *, run=_review) -> list[dict]:
    """Apply every open board decision to the lane and close it on the board.

    One decision at a time, each committed as it closes, so a failure part way
    leaves the applied ones closed and the rest open for the next copy. Returns
    one line per decision: {decision_id, article_id, decision, status | error}.

    Each row is LOCKED for the length of its apply and re-read under the lock
    (lane_admin_copy.lock_open): a decision changed since the list was read is
    applied as it now reads, one taken back is skipped, and a person who changes
    or takes it back DURING the apply is refused (409) rather than recorded as
    something the lane did not do (Parvathi, #759 review)."""
    from judge import lane_admin_copy as copy

    if not LANE_PYTHON.is_file():
        raise SystemExit(f"{LANE_PYTHON.relative_to(ROOT)} is missing: the lane's "
                         "decisions need its own interpreter")
    ids = [d["decision_id"] for d in copy.open_decisions(conn)]
    conn.commit()
    done = []
    for decision_id in ids:
        d = copy.lock_open(conn, decision_id)
        if d is None:            # taken back, or closed by another copy, meanwhile
            conn.commit()
            continue
        note = f"{d['decided_by']} (board Admin): {d['note'] or ''}".strip()
        try:
            code, out, err = run([d["decision"], str(d["article_id"]), "--note", note])
        except Exception as e:  # noqa: BLE001 - a timeout or a missing file is this decision's error
            code, out, err = -1, "", f"{type(e).__name__}: {e}"
        rec = _record(out) if code == 0 else None
        want = copy.DECISION_STATUS[d["decision"]]
        if rec and rec.get("status_after") == want:
            copy.mark_applied(conn, d["decision_id"], status=rec["status_after"])
            done.append({**_short(d), "status": rec["status_after"]})
        else:
            why = (err.strip().splitlines() or [""])[-1] if code != 0 else (
                f"the lane answered status {rec.get('status_after')!r}, not {want!r}"
                if rec else "the lane printed no decision record")
            why = (why or f"exit {code}")[:500]
            copy.mark_applied(conn, d["decision_id"], error=why)
            done.append({**_short(d), "error": why})
        conn.commit()
    return done


def _short(d: dict) -> dict:
    return {k: d[k] for k in ("decision_id", "article_id", "decision")}


# ── every other decision (lane_decision, PROPOSED 2026-12-15, feat/browser-sources-admin) ──


def _apply_post_verdict(root: pathlib.Path, d: dict) -> str:
    """Record one board verdict in the feed's own verdicts file, through
    collect/browser_feeds/verdicts.py record(via="board"), as `judge` records one
    typed on this machine. Returns the verdict written. Refuses, by raising, a
    session this machine has no record of and a post id the record does not hold
    exactly once: the board's copy may be older than the folder."""
    from collect.browser_feeds import verdicts
    from collect.browser_feeds.state import StateError, session_record_paths
    from judge import lane_admin_copy as copy

    session_id, post_id = copy.split_target(d["target"])
    paths = [p for p in session_record_paths(root, d["platform"]) if p.stem == session_id]
    if len(paths) != 1:
        raise StateError(f"{len(paths)} session records named {session_id} on this machine")
    rec = json.loads(paths[0].read_text(encoding="utf-8"))
    at = [p["position"] for p in rec.get("posts") or [] if str(p.get("post_id")) == post_id]
    if len(at) != 1:
        raise StateError(f"{session_id} holds post {post_id} {len(at)} times, not once")
    who = f"{d['decided_by']} (board Admin)"
    note = f"{who}: {d['note']}" if d.get("note") else who
    entries = verdicts.record(root, d["platform"], rec, at, d["decision"], note, via="board")
    return entries[0]["verdict"]


def _apply_account(root: pathlib.Path, d: dict) -> str:
    """Record a board follow / unfollow in the feed's account decisions
    (collect/browser_feeds/accounts.py record, via "board"). Following is still a
    person's act in the signed-in browser: the status says so, and the board
    shows the account as waiting until the copied seed list agrees."""
    from collect.browser_feeds import accounts

    who = f"{d['decided_by']} (board Admin)"
    note = f"{who}: {d['note']}" if d.get("note") else who
    e = accounts.record(root, d["platform"], d["target"], d["decision"], note, via="board",
                        board_decision_id=d["decision_id"])
    return f"to {e['decision']} by hand"


#: kind -> how the lane applies it. One entry per kind in
#: judge/lane_admin_copy.py ITEM_DECISIONS (tests/test_lane_decision.py pins that).
APPLIERS = {"post_verdict": _apply_post_verdict, "account": _apply_account}


def apply_item_decisions(conn, root: pathlib.Path, *, appliers=None) -> list[dict]:
    """Apply every open lane_decision row and close it on the board: with what the
    lane recorded, or with the error that stopped it (the page shows it and a
    person decides again). Committed one at a time, as apply_decisions is."""
    from judge import lane_admin_copy as copy

    appliers = APPLIERS if appliers is None else appliers
    ids = [d["decision_id"] for d in copy.open_items(conn)]
    conn.commit()
    done = []
    for decision_id in ids:
        # locked for the length of its apply and re-read, as apply_decisions does
        d = copy.lock_open_item(conn, decision_id)
        if d is None:
            conn.commit()
            continue
        short = {k: d[k] for k in ("decision_id", "kind", "platform", "target", "decision")}
        try:
            status = appliers[d["kind"]](root, d)
        except Exception as e:  # noqa: BLE001 - recorded on the row, shown on the page
            why = f"{type(e).__name__}: {e}"[:500]
            copy.mark_item_applied(conn, d["decision_id"], error=why)
            done.append({**short, "error": why})
        else:
            copy.mark_item_applied(conn, d["decision_id"], status=status)
            done.append({**short, "status": status})
        conn.commit()
    return done


# ── a channel's trust (lane_trust_decision, PROPOSED 2026-12-16, feat/channel-trust-suggestions) ──


def _trust_cmd(cmd: list[str]) -> tuple[int, str, str]:
    """Run port/channel_trust.py in the lane's folder, as _review runs article_review.py."""
    import subprocess

    env = {k: v for k, v in os.environ.items() if k not in BOARD_KEYS}
    p = subprocess.run([str(LANE_PYTHON), "port/channel_trust.py", *cmd],
                       cwd=ROOT / "youtube_lane", env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=APPLY_TIMEOUT_S, check=False)
    return p.returncode, p.stdout, p.stderr


def apply_trust_decisions(conn, *, run=_trust_cmd) -> list[dict]:
    """Apply every open trust / untrust to the lane's channels.trust_tag and close it
    on the board with the tag written, or the error (the page shows it; the
    suggestion returns). Locked, re-read and committed one at a time, as
    apply_decisions is. channel_trust.py refuses when the channel's tag is no
    longer the one the person saw (`--expect`)."""
    from judge import lane_trust

    if not LANE_PYTHON.is_file():
        raise SystemExit(f"{LANE_PYTHON.relative_to(ROOT)} is missing: the lane's "
                         "decisions need its own interpreter")
    r = lane_trust.rule()
    ids = [d["decision_id"] for d in lane_trust.open_decisions(conn)]
    conn.commit()
    done = []
    for decision_id in ids:
        d = lane_trust.lock_open(conn, decision_id)
        if d is None:
            conn.commit()
            continue
        short = {k: d[k] for k in ("decision_id", "target", "decision")}
        tag = lane_trust.tag_for(d["decision"], r)
        note = f"{d['decided_by']} (board Admin): {d['note'] or ''}".strip()
        try:
            code, out, err = run(["set", d["target"], tag, "--expect", d["tag_before"],
                                  "--note", note, "--board-decision", str(d["decision_id"])])
        except Exception as e:  # noqa: BLE001 - a timeout or a missing file is this decision's error
            code, out, err = -1, "", f"{type(e).__name__}: {e}"
        rec = _record(out) if code == 0 else None
        if rec and rec.get("tag_after") == tag:
            lane_trust.mark_applied(conn, d["decision_id"], status=tag)
            done.append({**short, "status": tag})
        else:
            why = (err.strip().splitlines() or [""])[-1] if code != 0 else (
                f"the lane answered tag {rec.get('tag_after')!r}, not {tag!r}"
                if rec else "the lane printed no decision record")
            why = (why or f"exit {code}")[:500]
            lane_trust.mark_applied(conn, d["decision_id"], error=why)
            done.append({**short, "error": why})
        conn.commit()
    return done


def _trust_decisions(board: str, write: bool) -> tuple[list[dict], list[dict]]:
    """(applied, waiting) for lane_trust_decision, as _decisions is for articles."""
    import psycopg

    from judge import lane_trust

    with psycopg.connect(board, connect_timeout=15) as conn:
        try:
            if write:
                return apply_trust_decisions(conn), []
            return [], lane_trust.open_decisions(conn)
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            print("decision    none: no lane_trust_decision table on the board yet")
            return [], []


def _lane_env() -> None:
    """Point this process's lane reads at the lane: its DATABASE_URL and feeds
    folder from youtube_lane/.env, whatever this shell has."""
    from scripts.sync_yt_video_articles import _env_value

    if not LANE_ENV.is_file():
        raise SystemExit(f"{LANE_ENV.relative_to(ROOT)} is missing: run this on the lane's machine")
    for key in LANE_KEYS:
        val = _env_value(LANE_ENV, key)
        if val:
            os.environ[key] = val
        else:
            os.environ.pop(key, None)
    if not os.environ.get("DATABASE_URL"):
        raise SystemExit(f"{LANE_ENV.relative_to(ROOT)} has no DATABASE_URL")


def _lane_admin():
    sys.path.insert(0, str(LANE_PORT))
    import lane_admin  # youtube_lane/port/lane_admin.py

    return lane_admin


def read_sections(la) -> tuple[dict[str, dict], dict[str, str]]:
    """({section: payload}, {section: why it was not read})."""
    from fastapi import HTTPException

    got: dict[str, dict] = {}
    skipped: dict[str, str] = {}
    got["overview"] = la.overview()
    got["videos"] = la.videos(status=None, source=None, q=None, limit=ALL, offset=0)
    trust = la.trust_list()
    got["trust_list"] = trust
    news_ids = [c["channel_id"] for c in trust.get("channels", []) if c.get("kind") == "news"]
    ch = la.channels(q=None, subscribed=None, with_selected=False, hide_news=False,
                     limit=ALL, offset=0)
    got["channels"] = {"items": ch["items"], "trust_tags": ch["trust_tags"], "news_ids": news_ids}
    # the texts ride with the list, so the board can show one article to read
    # before Approve / Reject; the board's list route leaves them out
    got["articles"] = {**la.articles(status=None), "texts": la.article_texts()}
    try:
        root = la._feeds_root()
    except HTTPException as e:
        for s in ("browser", "feeds", "feed_posts", "feed_accounts"):
            skipped[s] = str(e.detail)
        return got, skipped
    browser = la.browser_status(root, os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR"))
    browser.pop("root", None)          # a folder on the lane's machine, not the board's business
    got["browser"] = browser
    feeds = la.feeds()
    feeds.pop("root", None)
    got["feeds"] = feeds
    got["feed_posts"] = {
        p: {k: v for k, v in la.feed_posts(platform=p, status=None, session=None, q=None,
                                         limit=ALL, offset=0).items()
            if k in ("items", "sessions")}
        for p in la.FEED_PLATFORMS
    }
    feed_quota(root, got["feed_posts"])
    got["feed_accounts"] = feed_accounts(root)
    return got, skipped


def feed_quota(root: pathlib.Path, feed_posts: dict) -> None:
    """Mark each copied post `in_quota` (true / false) and give each feed's block
    its `quota` rule, IN PLACE, with the feeds' own code
    (collect/browser_feeds/sample.py quota_members over the session records,
    the set `verdicts` measures). The board's To do reads the mark: judge/ never
    imports collect/, so the set is computed once, here (#764 review)."""
    from collect.browser_feeds import config as feeds_config
    from collect.browser_feeds import review, sample

    rule = feeds_config.load().review.quota
    for p, block in feed_posts.items():
        members = sample.quota_members(p, sample.quota_rows(review.records(root, p)), rule)
        for it in block.get("items") or []:
            it["in_quota"] = (it.get("session_id"), str(it.get("post_id"))) in members
        block["quota"] = {"method": sample.QUOTA_METHOD, "selected": rule.selected,
                          "skipped": rule.skipped}


def feed_accounts(root: pathlib.Path) -> dict:
    """Each feed's followed accounts, every account with evidence and what the
    trust rule says of it, and the follow / unfollow decisions this machine holds
    (collect/browser_feeds/accounts.py board_payload). Computed here by the feeds'
    own code: the lane's admin has no such read."""
    from collect.browser_feeds import accounts
    from collect.browser_feeds import config as feeds_config
    from judge import lane_admin_copy as copy

    cfg = feeds_config.load()
    return {p: accounts.board_payload(cfg, cfg.platforms[p], root)
            for p in copy.FEED_PLATFORMS}


#: The .env a feed run has already read when it starts this script
#: (collect.config.settings, from scripts/browser_feeds.py).
REPO_ENV = ROOT / ".env"


def _load_repo_env() -> None:
    """This repository's .env into the environment, never over a value already
    there: what a feed run has done before it starts this script. The write
    guard reads ENVIRONMENT from the environment, so without this a hand run saw
    "development" on a machine whose .env says otherwise and was refused, where
    the same copy started by a run was not (2026-12-22). An ENVIRONMENT set in
    the shell still wins. It changes no database this script reads: _lane_env
    sets the lane's keys from the lane's .env over whatever is here, and
    _board_dsn reads this same .env. Absent python-dotenv is not an error, as in
    collect.config: the environment is then the only source."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(REPO_ENV, override=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="store the copy; without it, a dry run")
    ap.add_argument("--after-run", action="store_true",
                    help="called after a run: report a failure and exit 0")
    ap.add_argument("--clear-old-text", action="store_true",
                    help="only blank old feed-post text in the board's stored copy (nightly)")
    args = ap.parse_args(argv)
    _load_repo_env()
    try:
        if args.clear_old_text:
            return _clear_old_text()
        return _copy(args.write)
    except (SystemExit, Exception) as e:   # noqa: BLE001 - reported, then decided below
        if isinstance(e, SystemExit) and e.code in (0, None):
            return 0
        msg = e.code if isinstance(e, SystemExit) else f"{type(e).__name__}: {e}"
        print(f"lane admin copy FAILED: {msg}", file=sys.stderr)
        if args.after_run:
            print("lane admin copy: not copied; the run itself is unaffected. "
                  "The board keeps its last copy.", file=sys.stderr)
            return 0
        return 1


def _clear_old_text() -> int:
    """Blank, in the board's stored copy, the text of feed posts past retention.
    Needs nothing from the lane; run nightly (.github/workflows/scheduled-fetches.yml)."""
    import psycopg

    from judge import lane_admin_copy as copy
    from judge import writeguard
    from scripts.sync_yt_video_articles import _board_dsn

    board = _board_dsn()
    writeguard.check(board, command="sync_lane_admin --clear-old-text")
    with psycopg.connect(board, connect_timeout=15) as conn:
        try:
            n = copy.clear_old_text(conn)
        except psycopg.errors.UndefinedTable:
            print("lane admin copy: no lane_admin_copy table on this database; nothing to clear")
            return 0
    print(f"lane admin copy: old text cleared from {n} stored post(s) "
          f"(past {copy.retention_days()} days)")
    from judge import feed_discussions
    with psycopg.connect(board, connect_timeout=15) as conn:
        try:
            m = feed_discussions.clear_old_text(conn, days=copy.retention_days())
        except psycopg.errors.UndefinedTable:
            print("discussions: no feed_discussion table on this database; nothing to clear")
            return 0
    print(f"discussions: old reason and excerpt cleared from {m} candidate(s)")
    # daily.dev's terms forbid a standing copy of its API's data: blank it once
    # a row is past the page's window (#823 review).
    cfg = feed_discussions.load()
    with psycopg.connect(board, connect_timeout=15) as conn:
        try:
            d = feed_discussions.clear_dailydev_copy(conn, days=cfg.window_days)
        except psycopg.errors.UndefinedColumn:
            print("discussions: migration 20261221T1900 has not run on this database; "
                  "no daily.dev row can exist yet, so nothing to blank")
            return 0
    print(f"discussions: daily.dev's title, source and links blanked on {d} row(s) "
          f"(past the page's {cfg.window_days} days)")
    return 0


def _copy(write: bool) -> int:
    import psycopg

    from judge import lane_admin_copy as copy
    from judge import writeguard
    from scripts.sync_yt_video_articles import _board_dsn

    board = _board_dsn()
    if write:
        writeguard.check(board, command="sync_lane_admin --write")
    _lane_env()
    applied, waiting = _decisions(board, write)
    items_applied, items_waiting = _item_decisions(board, write)
    trust_applied, trust_waiting = _trust_decisions(board, write)
    la = _lane_admin()
    read_at = datetime.now(UTC)
    sections, skipped = read_sections(la)
    for a in applied:
        verdict = f"-> {a['status']}" if "status" in a else f"NOT APPLIED: {a['error']}"
        print(f"decision    {a['decision']} article {a['article_id']} {verdict}")
    for d in waiting:
        print(f"decision    {d['decision']} article {d['article_id']} by {d['decided_by']}: "
              "would apply (dry run)")
    for a in items_applied:
        verdict = f"-> {a['status']}" if "status" in a else f"NOT APPLIED: {a['error']}"
        print(f"decision    {a['kind']} {a['decision']} {a['platform']} {a['target']} {verdict}")
    for d in items_waiting:
        print(f"decision    {d['kind']} {d['decision']} {d['platform']} {d['target']} "
              f"by {d['decided_by']}: would apply (dry run)")
    for a in trust_applied:
        verdict = f"-> {a['status']}" if "status" in a else f"NOT APPLIED: {a['error']}"
        print(f"decision    channel {a['decision']} {a['target']} {verdict}")
    for d in trust_waiting:
        print(f"decision    channel {d['decision']} {d['target']} by {d['decided_by']}: "
              "would apply (dry run)")
    with psycopg.connect(board, connect_timeout=15) as conn:
        for name, payload in list(sections.items()):
            try:
                with conn.transaction():  # a savepoint: one refused section, not the copy
                    copy.store(conn, name, payload, read_at)
            except psycopg.errors.CheckViolation:
                # a section newer than the board's schema (feed_accounts until
                # migration 20261215T1700 runs there): not copied, and named
                sections.pop(name)
                skipped[name] = "the board's lane_admin_copy does not take this section yet"
        picks = _discussions(conn, read_at)
        if not write:
            conn.rollback()
    for name, payload in sections.items():
        size = len(json.dumps(payload, default=str))
        print(f"{name:11} {size:>9,} bytes  {_what(name, payload)}")
    for name, why in skipped.items():
        print(f"{name:11} NOT COPIED: {why}; the board keeps its last copy")
    print(f"discussions {picks}")
    print("written" if write else "dry run: nothing written (add --write)")
    return 0


def _decisions(board: str, write: bool) -> tuple[list[dict], list[dict]]:
    """(applied, waiting): with --write, apply the board's open decisions; on a
    dry run, list them. A board without the decision table has none to apply."""
    import psycopg

    from judge import lane_admin_copy as copy

    with psycopg.connect(board, connect_timeout=15) as conn:
        try:
            if write:
                return apply_decisions(conn), []
            return [], copy.open_decisions(conn)
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            print("decision    none: no lane_article_decision table on the board yet")
            return [], []


def _item_decisions(board: str, write: bool) -> tuple[list[dict], list[dict]]:
    """(applied, waiting) for lane_decision, as _decisions is for articles. The
    feed decisions need the feeds' folder; without BROWSER_FEEDS_DIR they are not
    applied, stay open, and the run says so."""
    import psycopg

    from judge import lane_admin_copy as copy

    raw = os.environ.get("BROWSER_FEEDS_DIR", "").strip()
    with psycopg.connect(board, connect_timeout=15) as conn:
        try:
            if not write:
                return [], copy.open_items(conn)
            if not raw:
                print("decision    feed decisions NOT APPLIED: youtube_lane/.env has no "
                      "BROWSER_FEEDS_DIR; they stay open for the next copy")
                return [], []
            return apply_item_decisions(conn, pathlib.Path(raw)), []
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            print("decision    none: no lane_decision table on the board yet")
            return [], []


def discussions(conn, root: pathlib.Path, *, now: datetime, sources) -> dict:
    """Write the feeds' sessions and the page's candidates; the counts written.
    One transaction (a savepoint inside the copy's): all of it, or none."""
    from collect.browser_feeds import discussions as feed_discussions
    from collect.browser_feeds import review
    from judge import feed_discussions as fd

    cfg = fd.load()
    if sources is not None:
        # daily.dev's free plan is 200 requests a month: the contract's daily
        # budget, and the record of each answer, in the feeds' folder, kept no
        # longer than the page's window (its terms: no standing copy).
        sources.dailydev_budget(cfg.dailydev_requests_per_day,
                                feed_discussions.dailydev_store(root), cfg.window_days)
    sessions, rows = feed_discussions.build(root, cfg.platforms, max_age_days=cfg.max_age_days,
                                            now=now, sources=sources,
                                            records_of=review.records)
    with conn.transaction():
        fd.write_sessions(conn, sessions)
        got = fd.write_candidates(conn, rows)
    no_source: dict[str, int] = {}
    for r in rows:
        if r["state"] == "no_official_source":
            no_source[r["platform"]] = no_source.get(r["platform"], 0) + 1
    return {"sessions": len(sessions), "candidates": len(rows), **got,
            "no_official_source": no_source}


def _discussions(conn, now: datetime) -> str:
    """The discussions step of a copy, as one line: what was written, or why not.
    Never fails the copy (a board without the tables, no feeds folder)."""
    import psycopg

    from collect.adapters.blog.robots import RobotsGate
    from collect.browser_feeds import discussions as feed_discussions
    from collect.http import build_client

    raw = os.getenv("BROWSER_FEEDS_DIR", "").strip()
    if not raw:
        return "NOT WRITTEN: BROWSER_FEEDS_DIR is not set"
    try:
        with build_client(timeout=20.0) as client:
            gate = RobotsGate(client, user_agent=client.headers["User-Agent"])
            sources = feed_discussions.Sources(
                client, gate, github_token=feed_discussions.github_token(),
                dailydev_token=feed_discussions.dailydev_token())
            with conn.transaction():
                got = discussions(conn, pathlib.Path(raw), now=now, sources=sources)
    except psycopg.errors.UndefinedTable:
        return ("NOT WRITTEN: the board has no feed_discussion table yet "
                "(migration 20261221T1600 has not run there)")
    except ValueError as exc:  # judge.feed_discussions.NotConfigured: said, never guessed
        return f"NOT WRITTEN: {exc}"
    return ", ".join(f"{k} {v}" for k, v in got.items())


def _what(name: str, p: dict) -> str:
    if name == "videos":
        return f"{len(p.get('items') or [])} videos"
    if name == "channels":
        return f"{len(p.get('items') or [])} channels"
    if name == "articles":
        return f"{len(p.get('items') or [])} articles"
    if name == "feed_posts":
        return ", ".join(f"{k} {len(v.get('items') or [])}" for k, v in p.items()) + " posts"
    if name == "browser":
        return f"{len(p.get('platforms') or [])} platforms"
    if name == "feed_accounts":
        return ", ".join(f"{k} {len(v.get('rows') or [])}" for k, v in p.items()) + " accounts"
    return ""


if __name__ == "__main__":
    raise SystemExit(main())

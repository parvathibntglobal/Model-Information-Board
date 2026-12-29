"""Logged-in browser feeds, by hand. LOCAL TRIAL - see contract/browser_feeds.yaml.

    python scripts/browser_feeds.py status
    python scripts/browser_feeds.py login  x        # a person signs in; close the window when done
    python scripts/browser_feeds.py run    x [--feed following]   # one session, if the guard
        # allows it; the feed whose last session is oldest unless one is named
    python scripts/browser_feeds.py capture substack [--feed notes]   # a platform with no
        # parser yet: save the signed-in pages for one to be written from (same guard)
    python scripts/browser_feeds.py resume x --note "<what you checked>"   # your words;
        # a note still holding a <placeholder> is refused (resume, judge, acted, maker)
    python scripts/browser_feeds.py reparse <session.json>   # re-read posts and select again
    python scripts/browser_feeds.py review x [--session <session.json>]   # rebuild the review page
    python scripts/browser_feeds.py hand   x        # the latest review, with verdict buttons,
        # IN THE ACCOUNT'S Chrome; judge the random sample there
    python scripts/browser_feeds.py maker  x @handle   # rule an account a tool's/company's own
    python scripts/browser_feeds.py judge  x useful <#> [<#> ...]   # YOUR verdict, # on the page
    python scripts/browser_feeds.py judge  x not_useful <#> [<#> ...] [--note "<why>"]
    python scripts/browser_feeds.py judge  x clear <#> [<#> ...]    # take a verdict back
    python scripts/browser_feeds.py verdicts x      # the random sample: useful by SELECTED /
        # SKIPPED; then which recorded signals go with useful
    python scripts/browser_feeds.py model-names     # re-read registry model names (read-only)
    python scripts/browser_feeds.py trend  x        # the SELECTED share session by session (D)
    python scripts/browser_feeds.py pictures x [--session <session.json>]
        # read the text in an earlier session's pictures (a new session reads its own)
    python scripts/browser_feeds.py jev x [--session <session.json>]
        # ask Jev (shadow) about an earlier session's posts (a new session asks its own)
    python scripts/browser_feeds.py spend          # Jev's calls -> spend_ledger rows
        # (run and jev do this themselves; stage browser_feed, never twice)
    python scripts/browser_feeds.py jev-scores x   # Jev against your verdicts; AFTER judging
    python scripts/browser_feeds.py virality x     # velocity tiers vs your verdicts; AFTER judging
    python scripts/browser_feeds.py junk x         # junk flags vs your verdicts; AFTER judging
    python scripts/browser_feeds.py categories x   # the team's 17 categories vs your verdicts
    python scripts/browser_feeds.py select x|all [--session <session.json>]
        # run selection on kept sessions: writes the Round 3 requests with no reply yet,
        # reads the replies there are (a new session selects its own)
    python scripts/browser_feeds.py lane-inputs    # re-read the YouTube lane's interests and
        # keywords (read-only) into the state file selection reads
    python scripts/browser_feeds.py trust x [--min-evaluated <n>]
        # account trust: follow / unfollow suggestions from verdicts and Jev (a person acts)
    python scripts/browser_feeds.py acted  x --bookmarked <n> --not-interested <n> --note "<what>"
        # record what a person did after the review; a count not given is not recorded
    python scripts/browser_feeds.py seed-move x "day 2" --draft <draft.txt>
        # after following a draft group BY HAND: move it into the seed list (safe to re-run)
    python scripts/browser_feeds.py accounts x     # follow / unfollow decisions (here or from
        # the deployed Admin) the seed list does not reflect yet: do these by hand
    python scripts/browser_feeds.py search-accounts x   # REFUSED while the contract's
        # account_search.enabled is false: keyword searches for accounts are the account
        # discovery agent's (separate from AI Watch).
        # `trust x` lists what the feed itself suggests (selected posts, quoted accounts)
    python scripts/browser_feeds.py follow   x @handle [--note "<why>"]   # decide here
    python scripts/browser_feeds.py unfollow x @handle [--note "<why>"]
    python scripts/browser_feeds.py seed-add    x @handle [--note "<why>"]   # AFTER following
        # it by hand: the seed list names it
    python scripts/browser_feeds.py seed-remove x @handle   # AFTER unfollowing it by hand

Needs BROWSER_FEEDS_DIR (a folder outside any repository) and USER_AGENT.
`run` is also started by the machine's own scheduler (scripts/
browser_feeds_scheduled.cmd); the guard decides each run either way, and every
act that changes the account - sign-in, resume, follow, like - is a person's.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect.browser_feeds import (  # noqa: E402
    account_search,
    accounts,
    feeds,
    guard,
    jev,
    judge_page,
    junk,
    model_names,
    online,
    pictures,
    review,
    sample,
    selection,
    session,
    tiers,
    trend,
    trust,
    verdicts,
    virality,
)
from collect.browser_feeds import config as feeds_config  # noqa: E402
from collect.browser_feeds.reparse import reparse  # noqa: E402
from collect.browser_feeds.seeds import SeedError, move_group  # noqa: E402
from collect.browser_feeds.state import (  # noqa: E402
    StateError,
    data_dir,
    load_state,
    save_state,
    session_record_paths,
    write_session_record,
)
from collect.config import settings  # noqa: E402


def _platform(cfg, key: str):
    if key not in cfg.platforms:
        raise StateError(f"unknown platform {key!r}; have {sorted(cfg.platforms)}")
    return cfg.platforms[key]


def cmd_status(cfg, root: Path) -> None:
    now = datetime.now().astimezone()
    print(
        f"master switch: {'on' if cfg.enabled else 'OFF'}   robots on disallow: "
        f"{cfg.robots_on_disallow}   dir: {root}"
    )
    for key, plat in cfg.platforms.items():
        st = load_state(key, root)
        last = st.sessions[-1] if st.sessions else None
        recent = st.stops_since(now - timedelta(days=cfg.halt_window_days))
        print(
            f"\n{key}: {'enabled' if plat.enabled else 'disabled'}, account "
            f"{plat.account_label or '(not named)'}"
        )
        if plat.capture_only:
            print(f"  capture only: no parser yet; `capture {key}`, not `run`")
        print(
            f"  sessions today {len(st.sessions_on(now.date()))}/{plat.sessions_per_day}; "
            f"all time {len(st.sessions)}; stops in {cfg.halt_window_days} days "
            f"{len(recent)}/{cfg.halt_after_stops}"
        )
        if last:
            print(f"  last: {last['id']} {last['outcome']}")
        if plat.feeds and len(plat.feeds) > 1:
            last_at = feeds.last_started(root, plat)
            nxt = feeds.pick(root, plat).name
            print(
                "  feeds: "
                + ", ".join(f"{n} (last {last_at.get(n, 'never')[:16]})" for n in plat.feeds)
                + f"; next run reads {nxt}"
            )
        reasons = guard.refusals(cfg, plat, st, now)
        print("  may run now" if not reasons else "  may NOT run now:")
        for r in reasons:
            print(f"    - {r}")


def cmd_resume(cfg, root: Path, key: str, note: str, after_halt: bool) -> None:
    _platform(cfg, key)
    st = load_state(key, root)
    st.resume(
        note,
        datetime.now().astimezone(),
        halt_after=cfg.halt_after_stops,
        halt_window_days=cfg.halt_window_days,
        after_halt=after_halt,
        objections_cleared=cfg.objections_cleared,
    )
    save_state(key, root, st)
    print(f"{key}: resumed")


def _session(root: Path, key: str, record_path: Path | None) -> dict:
    if record_path is None:
        return review.latest_session(root, key)
    rec = json.loads(record_path.read_text(encoding="utf-8"))
    if rec.get("platform") != key or not rec.get("selection"):
        raise StateError(f"{record_path} is not a selected {key} session; run `select` on it")
    return rec


def cmd_review(cfg, root: Path, key: str, record_path: Path | None) -> Path:
    plat = _platform(cfg, key)
    rec = _session(root, key, record_path)
    rv = review.build(cfg, plat, root, rec)
    path = review.write(root, rec, rv)
    print(f"{rec['session_id']}:", *selection.report_lines(rec["selection"]), sep="\n")
    print(*review.summary_lines(rv), sep="\n")
    print(f"  {path}")
    return path


def _sample_lines(cfg, root: Path, key: str, judged: dict) -> list[str]:
    recs = review.records(root, key)
    m = sample.measure(sample.samples(root, key), judged, recs)
    q = sample.quota_measure(key, recs, judged, cfg.review.quota)
    return sample.report_lines(m) + sample.quota_lines(q)


def cmd_hand(cfg, root: Path, key: str) -> None:
    # Rebuilt first, so the follow lists reflect the seed list as it is now.
    cmd_review(cfg, root, key, None)
    plat = _platform(cfg, key)
    rec = review.latest_session(root, key)
    # Served on this machine while the window is open, so the verdict buttons work.
    with judge_page.serve(cfg, plat, root, rec) as url:
        session.login(cfg, plat, root, url=url)
    print(*_sample_lines(cfg, root, key, verdicts.load(root, key)), sep="\n")
    print(f'record what you did: browser_feeds.py acted {key} --bookmarked <n> ... --note "<what>"')


def cmd_acted(root: Path, key: str, args) -> None:
    rec = review.latest_session(root, key)
    counts = {a: getattr(args, a) for a in review.ACTIONS}
    entry = review.record_actions(root, key, rec["session_id"], counts, args.note)
    done = ", ".join(f"{k} {v}" for k, v in entry.items() if k in review.ACTIONS)
    print(f"{key}: recorded after {rec['session_id']}: {done}")
    if entry.get("followed") or entry.get("unfollowed"):
        print("  and update the seed list to match (seed-move, or edit it by hand)")


def cmd_accounts(cfg, root: Path, key: str) -> None:
    """Decisions the seed list does not reflect yet; the person acts by hand."""
    plat = _platform(cfg, key)
    seeds = guard.seed_accounts(plat)
    followed = None if seeds is None else {accounts.fold(a) for a in seeds}
    todo = accounts.waiting(accounts.load(root, key), followed)
    if followed is None:
        print(f"{key}: no seed list, so every decision is listed")
    if not todo:
        print(f"{key}: nothing to follow or unfollow by hand")
    for e in todo:
        why = f" ({e['note']})" if e.get("note") else ""
        print(f"  {e['decision']:<9} {e['account']}  decided {e['at'][:10]} via {e['via']}{why}")
    if todo:
        print(f"after each, by hand: browser_feeds.py seed-add|seed-remove {key} <account>")


def cmd_search_accounts(cfg, root: Path, key: str) -> None:
    """Search the lane's keywords on one platform's API and record the accounts
    found (collect/browser_feeds/account_search.py). A person decides on the
    Accounts tab; nothing is followed here."""
    from collect.http import build_client
    from collect.rawstore import RawStore

    _platform(cfg, key)
    sp = (cfg.account_search.platforms if cfg.account_search else {}).get(key)
    if sp is None:
        raise StateError(f"{key}: not in account_search.platforms, so it is not searched")
    if not cfg.account_search.enabled:
        # Refused before the keywords are read or anything is asked: no call is
        # made on a key the search shares (contract/browser_feeds.yaml says why).
        raise StateError(f"{key}: account_search.enabled is false in contract/browser_feeds.yaml, "
                         "so no keyword search for accounts runs; `browser_feeds.py trust "
                         f"{key}` lists the accounts the feed itself suggests")
    keywords = selection.load_lane_inputs(cfg.selection)["keywords"]
    now = datetime.now().astimezone()
    for line in account_search.retention(cfg, root, now):
        print(line)
    asked, left = account_search.plan(keywords, account_search.load(root, key),
                                      pages=sp.pages, max_calls=sp.max_calls_per_run)
    # THE PLAN BEFORE ANY CALL (#761 review, point 2).
    print(f"{key}: {len(asked) + len(left)} keyword(s); searching {len(asked)}, up to "
          f"{len(asked) * sp.pages} call(s) (cap {sp.max_calls_per_run})"
          + (f"; {len(left)} left out by the cap, recorded as not searched" if left else ""))
    nightly_wait(sp.waits_for, key)
    if key in ("x", "reddit") and not os.environ.get(account_search.BOARD_DB_ENV):
        print(f"{key}: {account_search.BOARD_DB_ENV} is not set, so the quota readings go to "
              "this machine's file only, not to Admin -> API usage")
    store = RawStore(account_search.raw_root(root), remote=None)
    with build_client() as client:
        searcher = account_search.searcher_for(key, sp, client=client, store=store)
        lines = account_search.search(root, key, keywords, searcher, source=sp.source,
                                      pages=sp.pages, max_calls=sp.max_calls_per_run)
    for e in lines:
        if e["not_searched"]:
            print(f"  {e['keyword']!r}: not searched ({e['not_searched']})")
        elif e["error"]:
            print(f"  {e['keyword']!r}: FAILED {e['error']}")
        else:
            accts = {f["account"] for f in e["finds"]}
            cut = f"; CUT SHORT: {e['truncated']}" if e["truncated"] else ""
            print(f"  {e['keyword']!r}: {len(e['finds'])} posts, {len(accts)} accounts, "
                  f"{e['calls']} call(s){cut}")
    found = account_search.found(account_search.load(root, key))
    print(f"{key}: {len(found)} accounts found in the last {cfg.account_search.keep_days} "
          "days; decide on the Accounts tab")


def nightly_wait(waits_for: tuple[str, ...], key: str, *, still_running=None) -> None:
    """Refuse while a nightly run of a `waits_for` workflow is going (#761 review,
    point 2): X and Reddit share the RapidAPI keys and their per-minute limits with
    those runs. Asked through GitHub's API, as scripts/nightly_guard.py asks; a
    question that cannot be asked refuses rather than reading as "not running"."""
    if not waits_for:
        return
    if still_running is None:
        still_running = _nightly_checker()
    for name in waits_for:
        try:
            busy, why = still_running(name)
        except Exception as e:  # noqa: BLE001 - an unanswered question is not "not running"
            raise StateError(f"{key}: could not ask GitHub whether {name} is running "
                             f"({type(e).__name__}: {e}); refusing rather than guessing") from e
        if busy:
            raise StateError(f"{key}: {why}; the search shares its RapidAPI key, so it "
                             "waits (account_search.platforms.<p>.waits_for). Try again later.")
    print(f"{key}: no nightly run of {', '.join(waits_for)} is going")


def _nightly_checker():
    import subprocess

    from scripts import nightly_guard

    token = os.environ.get("GH_TOKEN")
    if not token:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=False)
        token = r.stdout.strip()
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        r = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"],
                           capture_output=True, text=True, check=False)
        url = r.stdout.strip().removesuffix(".git")
        repo = "/".join(url.replace(":", "/").split("/")[-2:]) if url else ""
    if not token or "/" not in repo:
        raise StateError("could not ask GitHub whether a nightly run is going (no GH_TOKEN "
                         "or `gh auth token`, or no origin remote); refusing rather than "
                         "guessing that none is")
    gh = nightly_guard.GitHub(token, repo)
    return nightly_guard.running_checker(
        gh, nightly_guard.load_contract(),
        stale_queued_hours=nightly_guard.load_stale_queued_hours(),
    )


#: Exit codes for `run` and `capture`, read by scripts/browser_feeds_scheduled.cmd
#: and so by Task Scheduler's "Last Run Result" (2026-12-23). Until then both
#: commands exited 0 whatever the session did: on 2026-12-23 four sessions that
#: ended `error` (the machine had no internet) and two later slots the guard
#: refused (the platforms were halted) all showed 0x0, the same as a good run.
EXIT_OK = 0  # the session ran and ended `ok`, or the guard said only "not now"
EXIT_FAILED = 1  # the session ran and ended anything else (error, challenge, no posts, ...)
EXIT_REFUSED = 2  # no session, and none until a person acts: halted, paused, switched
#                   off, a setting missing, or the platform has no parser
EXIT_OFFLINE = 4  # no session: the machine had no internet (2026-12-29). Not 0, because
#                   the slot's posts were missed; not 2, because no person need act. 3 is
#                   the YouTube tasks' "local Postgres did not start"


#: The one outcome that is a success, per command: a `run` ends `ok`, a
#: `capture` ends `captured` (collect/browser_feeds/session.py). Read per
#: command, since `captured` from a run or `ok` from a capture is neither's.
SUCCESS_OUTCOME = {"run": "ok", "capture": "captured"}


def no_internet(cfg, plat, root: Path, *, command: str) -> bool:
    """True when the guard would allow this session but the machine is offline, so
    it must not start (collect/browser_feeds/online.py says why). A session the
    guard refuses is not asked: its own reasons are printed as before."""
    if command == "run" and plat.capture_only:
        return False
    if guard.refusals(cfg, plat, load_state(plat.key, root), datetime.now().astimezone()):
        return False
    if online.wait_until_online(cfg.network_hosts, cfg.network_wait_seconds):
        return False
    print(f"{plat.key}: not run - no internet. No session is recorded and nothing counts "
          "toward a halt; the next slot tries again.")
    return True


def session_exit_code(record: dict | None, *, command: str) -> int:
    """The exit code for one `run` or `capture`. No record is a refusal, never a
    pass; a record with no `outcome` is a failure, never a pass (rule 12)."""
    if command not in SUCCESS_OUTCOME:
        raise ValueError(f"session_exit_code: unknown command {command!r}")
    if record is None:
        return EXIT_REFUSED
    return EXIT_OK if record.get("outcome") == SUCCESS_OUTCOME[command] else EXIT_FAILED


def refusal_exit_code(cfg, plat, root: Path, now: datetime, *, command: str) -> int:
    """The exit code when `run` or `capture` gave no record, read from the guard
    at the same `now` the session was refused at.

    0 only when EVERY reason is a wait (`guard.waits`: quiet hours, the day's
    sessions run, the minimum gap), which lifts by itself; a nightly 0x2 for
    those would teach whoever reads Task Scheduler to ignore 0x2 (#841 review,
    point 1). Anything else is 2: `run` on a capture-only platform (no parser;
    `capture` is what such a platform is for), a reason that waits on a person,
    and NO readable reason at all - an unexplained refusal is not a pass
    (rule 12)."""
    if command not in SUCCESS_OUTCOME:
        raise ValueError(f"refusal_exit_code: unknown command {command!r}")
    if command == "run" and plat.capture_only:
        return EXIT_REFUSED
    st = load_state(plat.key, root)
    reasons = guard.refusals(cfg, plat, st, now)
    if reasons and set(reasons) <= set(guard.waits(plat, st, now)):
        return EXIT_OK
    return EXIT_REFUSED


def session_or_refusal_code(record: dict | None, cfg, plat, root: Path, now: datetime, *,
                            command: str) -> int:
    """`session_exit_code` for a record, `refusal_exit_code` for none."""
    if record is None:
        return refusal_exit_code(cfg, plat, root, now, command=command)
    return session_exit_code(record, command=command)


def search_after_run(cfg, root: Path, key: str) -> None:
    """`account_search.after_each_run`: search after a run of a searched platform.
    A failure is reported and never fails the run."""
    if not (cfg.account_search and cfg.account_search.enabled
            and cfg.account_search.after_each_run
            and key in cfg.account_search.platforms):
        return
    try:
        cmd_search_accounts(cfg, root, key)
    except Exception as e:  # noqa: BLE001 - the run itself has finished; say why, go on
        print(f"{key}: account search after the run did not run: {type(e).__name__}: {e}",
              file=sys.stderr)


def cmd_maker(cfg, root: Path, key: str, handle: str, note: str | None) -> None:
    plat = _platform(cfg, key)
    added = review.add_maker(plat, handle, note)
    print(f"{key}: {handle} {'added to' if added else 'already in'} {plat.maker_list}")
    # Select again every session that still has its words: a maker's posts are
    # read as promotional, so the statuses follow the ruling.
    inputs = selection.load_inputs(cfg)
    for p in session_record_paths(root, key):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("text_cleared_at"):
            print(f"  {rec['session_id']}: words cleared, labels left as they were")
            continue
        r = reparse(cfg, root, p, inputs)
        s = r["selection"]
        print(f"  {r['session_id']}: SELECTED {s['selected']} of {s['organic']} organic posts")
    cmd_review(cfg, root, key, None)


def cmd_judge(cfg, root: Path, key: str, verdict: str, positions, note, record_path) -> None:
    _platform(cfg, key)
    rec = _session(root, key, record_path)
    entries = verdicts.record(root, key, rec, positions, verdict, note, via="command")
    print(f"{key}: {len(entries)} judged {verdict} in {rec['session_id']}: {positions}")
    path = review.write(root, rec, review.build(cfg, _platform(cfg, key), root, rec))
    print(f"  review page updated: {path}")


def cmd_pictures(cfg, root: Path, key: str, record_path: Path | None) -> None:
    """Read the pictures of a session already run (a new session reads its own)."""
    plat = _platform(cfg, key)
    rec = _session(root, key, record_path)
    if rec.get("text_cleared_at"):
        raise StateError(f"{rec['session_id']}: words cleared; pictures are not read for it")
    pictures.read_with_board_client(
        cfg,
        plat,
        rec,
        user_agent=session.board_user_agent(),
        keywords=selection.round1_terms(selection.load_inputs(cfg)),
    )
    write_session_record(root, rec)
    print(f"{rec['session_id']}:", *pictures.report_lines(rec["pictures"]), sep="\n")
    path = review.write(root, rec, review.build(cfg, plat, root, rec))
    print(f"  review page updated: {path}")


def cmd_jev(cfg, root: Path, key: str, record_path: Path | None) -> None:
    """Ask Jev about an earlier session's posts (a new session asks its own). Posts
    already answered are not asked again; failed and capped ones are."""
    _platform(cfg, key)
    if not cfg.jev.enabled:
        raise StateError("jev.enabled is false in the contract")
    rec = _session(root, key, record_path)
    if rec.get("text_cleared_at"):
        raise StateError(f"{rec['session_id']}: words cleared; Jev cannot be asked about it")
    jev.ask_with_client(cfg, rec, user_agent=session.board_user_agent())
    write_session_record(root, rec)
    lines = [
        line
        for f in jev.fields_asked(cfg.jev)
        for line in jev.report_lines(rec[f], "Jev" if f == "jev" else "Jev categories")
    ]
    print(f"{rec['session_id']}:", *lines, sep="\n")


#: Jev answers that are a call OpenRouter answered, so one it billed. A `failed`
#: entry got no answer; `over_cap` and `over_budget` were never sent.
_BILLED = ("ok", "invalid")


def _run_id(session_id: str, entry: dict) -> str:
    """`<session id>/<OpenRouter's generation id>`: the session groups a run's
    rows, the generation id keeps two calls apart. A row's id hashes the time,
    the tokens and the run, and an answer from before 2026-12-11 carries no
    time or tokens of its own - so 34 answers of one session would hash to one
    id, and ON CONFLICT DO NOTHING would keep one of them (seen on the first
    backfill: 680 rows, 21 ids)."""
    gen = entry.get("id")
    return f"{session_id}/{gen}" if gen else session_id


class JevSpend(NamedTuple):
    rows: int
    usd: float
    unpriced: int
    mirrored: Any  # judge.spend_ledger.Mirrored: what the shared table got


def record_jev_spend(root: Path, paths: list[Path] | None = None) -> JevSpend:
    """Write a spend_ledger row, stage `browser_feed`, for every answered Jev call
    in the session records that has none yet; mark each with `ledger_id`.

    The local ledger file first, then the whole batch to the shared table in one
    `append_to_database` (migration 20261211T1200, applied 2026-12-11, lets the
    table take the stage). That reads `DATABASE_URL` like every other stage's
    mirror and never raises: where it is unset or the database does not answer,
    `mirrored` says so and the rows stay in the file, where
    `python scripts/backfill_telemetry.py --apply` from this folder sends them
    (content ids, so nothing is counted twice). Returns the rows written, their
    usd, the rows with no reported cost, and what the table got.

    The cost is OpenRouter's figure on the answer; an answer that carried none is
    `unpriced`, never $0 (rule 6). A post asked again (a re-read cleared its
    answer) keeps only the newest answer, so a call replaced before this ran is
    not here: the ledger is a floor for those sessions, and they are named in
    the #743 thread.
    """
    from judge import spend_ledger

    # record() swallows a failed file write (telemetry must not kill a run), and
    # an entry marked `ledger_id` is never sent again: so prove the file takes
    # writes before marking anything.
    target = spend_ledger.ledger_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8"):
            pass
    except OSError as exc:
        raise StateError(f"the spend ledger {target} cannot be written: {exc}") from exc
    rows, usd, unpriced = 0, 0.0, 0
    calls: list = []
    for p in paths if paths is not None else session_record_paths(root):
        rec = json.loads(p.read_text(encoding="utf-8"))
        changed = False
        for post in rec.get("posts", []):
            for f in jev.FIELDS:
                e = post.get(f)
                if not e or e.get("status") not in _BILLED or e.get("ledger_id"):
                    continue
                summary = rec.get(f) or {}
                # Answers before 2026-12-11 carry no time of their own: the
                # session's last ask is the nearest recorded one.
                at = e.get("at") or summary.get("asked_at") or rec["started_at"]
                call = spend_ledger.record(
                    stage=spend_ledger.STAGE_BROWSER_FEED,
                    model=e.get("build") or summary.get("model") or "unknown",
                    input_tokens=e.get("input_tokens") or 0,
                    output_tokens=e.get("output_tokens") or 0,
                    reported=True,
                    reported_usd=e.get("cost_usd"),
                    at=datetime.fromisoformat(at),
                    run_id=_run_id(rec["session_id"], e),
                    to_database=False,  # sent below, as one batch
                )
                calls.append(call)
                e["ledger_id"] = call.id
                changed = True
                rows += 1
                usd += call.usd
                unpriced += call.unpriced
        if changed:
            write_session_record(root, rec)
    return JevSpend(rows, usd, unpriced, _mirror(calls))


def _mirror(calls: list):
    """The batch to the shared table, behind the write gate
    (tests/test_every_write_path_takes_the_gate.py), as backfill_blog_spend.py
    does before the same call. A refusal is reported, not raised: the money is
    already spent and the rows are in the file, so it ends nothing."""
    from judge import spend_ledger
    from judge.writeguard import UnsafeWriteRefused
    from judge.writeguard import check as writeguard_check

    if calls:
        try:
            writeguard_check(os.environ.get("DATABASE_URL"), command="browser_feeds.py spend")
        except UnsafeWriteRefused as exc:
            return spend_ledger.Mirrored(spend_ledger.MIRROR_FAILED, len(calls), 0,
                                         "write gate: " + str(exc).split("\n")[0])
    return spend_ledger.append_to_database(calls)


def cmd_spend(root: Path) -> None:
    from judge import spend_ledger

    spent = record_jev_spend(root)
    line = f"Jev spend: {spent.rows} new spend_ledger row(s), ${spent.usd:.4f}"
    if spent.unpriced:
        line += f", {spent.unpriced} with no reported cost (unpriced, not free)"
    print(f"{line} -> {spend_ledger.ledger_path().resolve()}")
    m = spent.mirrored
    if m.status == spend_ledger.MIRROR_WRITTEN:
        print(f"  shared spend_ledger: {m.written} of {m.sent} written or already there")
    elif m.status != spend_ledger.MIRROR_NOTHING_TO_SEND:
        why = "DATABASE_URL is not set" if m.status == spend_ledger.MIRROR_NOT_CONFIGURED else (
            f"{m.status}: {m.reason or 'no reason given'}")
        print(f"  shared spend_ledger: NOT sent ({why}). The rows are in the file; "
              "`python scripts/backfill_telemetry.py --apply` from this folder sends them.")


def cmd_jev_scores(root: Path, key: str) -> None:
    """Jev's shadow answers against the verdicts; run it AFTER judging, never before."""
    drawn = {s["session_id"]: {d["post_id"] for d in s["drawn"]} for s in sample.samples(root, key)}
    groups = jev.scores(review.records(root, key), verdicts.load(root, key), drawn)
    print(f"{key}:", *jev.score_lines(groups), sep="\n")


def cmd_lane_inputs(cfg) -> None:
    """The YouTube lane's interests and keyword library -> the state file (read-only)."""
    got = selection.read_lane_inputs(cfg.selection)
    print(
        f"lane inputs: {len(got['interests'])} interests, {len(got['keywords'])} keywords "
        f"-> {cfg.selection.lane_inputs_file}"
    )


def cmd_select(cfg, root: Path, key: str, record_path: Path | None) -> None:
    """The YouTube lane's selection on kept sessions: writes the Round 3 requests
    that have no reply, reads the replies there are, then lane rule 3 over all."""
    inputs = selection.load_inputs(cfg)
    if record_path:
        paths = [record_path]
    else:
        keys = sorted(cfg.platforms) if key == "all" else [_platform(cfg, key).key]
        paths = [p for k in keys for p in session_record_paths(root, k)]
    done = []
    for path in paths:
        rec = json.loads(path.read_text(encoding="utf-8"))
        if not rec.get("posts") or rec.get("text_cleared_at"):
            continue
        done.append(rec)
    # Every session, then lane rule 3 once over all of them.
    others = selection.select_records(cfg, root, done, inputs)
    for rec in done:
        write_session_record(root, rec)
        print(rec["session_id"], *selection.report_lines(rec["selection"]), sep="\n")
        print(tiers.report_line(rec.get("industry_tiers")))
    for rec in others:  # an earlier session whose post lost a duplicate group
        write_session_record(root, rec)
    print(f"{len(done)} session(s) selected; requests and replies in {cfg.selection.exchange_dir}")


def cmd_categories(root: Path, key: str) -> None:
    """The team's 17 categories, as Jev read them, against the verdicts."""
    drawn = {s["session_id"]: {d["post_id"] for d in s["drawn"]} for s in sample.samples(root, key)}
    groups = jev.category_scores(review.records(root, key), verdicts.load(root, key), drawn)
    print(f"{key}:", *jev.category_lines(groups), sep="\n")


def cmd_virality(root: Path, key: str) -> None:
    """Velocity tiers against the verdicts; run it AFTER judging, never before."""
    drawn = {s["session_id"]: {d["post_id"] for d in s["drawn"]} for s in sample.samples(root, key)}
    recs = review.records(root, key)
    for rec in recs:
        print(f"{rec['session_id']}:", *virality.report_lines(rec.get("virality")))
    groups = virality.scores(recs, verdicts.load(root, key), drawn)
    print(f"{key}:", *virality.score_lines(groups), sep="\n")


def cmd_trust(cfg, root: Path, key: str, min_evaluated: int | None) -> None:
    """Account trust from every kept session; it changes nothing."""
    plat = _platform(cfg, key)
    ev = trust.gather(
        key, review.records(root, key), verdicts.load(root, key), review.followed(plat), cfg.trust
    )
    rows, used = trust.table(ev, cfg.trust, min_evaluated)
    if min_evaluated is not None:
        bar = cfg.trust.min_evaluated
        print(f"(min_evaluated {min_evaluated} for this look; the contract says {bar})")
    print(f"{key}:", *trust.table_lines(rows, used), sep="\n")
    print(*trust.prior_lines(trust.prior_scores(ev, used)), sep="\n")


def cmd_junk(root: Path, key: str) -> None:
    """Junk flags against the verdicts; run it AFTER judging, never before."""
    drawn = {s["session_id"]: {d["post_id"] for d in s["drawn"]} for s in sample.samples(root, key)}
    recs = review.records(root, key)
    judged = verdicts.load(root, key)
    for rec in recs:
        print(f"{rec['session_id']}:", *junk.report_lines(rec.get("junk")))
    print(f"{key}:", *junk.score_lines(junk.scores(recs, judged, drawn)), sep="\n")
    hits = junk.term_hits(recs, judged)
    if hits:
        print("  negative terms on judged posts (all judged):")
        for t, rows in sorted(hits.items(), key=lambda kv: -len(kv[1])):
            print(f"    {t:<20} {sum(rows)} useful of {len(rows)}")


def cmd_trend(root: Path, key: str) -> None:
    print(
        f"{key}: SELECTED by session (D)", *trend.report_lines(trend.rows(root, key)), sep="\n"
    )


def cmd_model_names(cfg) -> None:
    if not cfg.selection.model_names_file:
        raise StateError("selection.model_names_file is empty; name a file to write")
    path = Path(cfg.selection.model_names_file)
    before = set(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else set()
    try:
        names = model_names.refresh(settings().database_url, path)
    except model_names.ModelNamesError as e:
        raise StateError(str(e)) from e
    added = sorted(set(names) - before)
    print(f"{len(names)} registry model names -> {path} (read-only; {len(added)} new)")
    if added:
        print("  new:", ", ".join(added[:20]) + (" ..." if len(added) > 20 else ""))


def cmd_verdicts(cfg, root: Path, key: str) -> None:
    judged = verdicts.load(root, key)
    print(f"{key}:", *_sample_lines(cfg, root, key, judged), sep="\n")
    m = verdicts.measure(review.records(root, key), judged)
    print("every verdict, sampled or picked by a person (not a fair measure of selection):")
    print(*verdicts.report_lines(m), sep="\n")


def cmd_reparse(cfg, root: Path, record_path: Path) -> None:
    r = reparse(cfg, root, record_path, selection.load_inputs(cfg))
    b = r["before"]
    print(
        f"{r['session_id']}: {b['posts']} posts at {b['parser_version']}, "
        f"{r['posts']} at {r['parser_version']}"
    )
    if r["converted"]:
        print(
            f"  converted from the raw store: kept copy is {r['posts_bytes']:,} bytes; "
            "this record no longer reads raw/"
        )
    print(*selection.report_lines(r["selection"]), sep="\n")
    if r["duplicates_in_other_sessions"]:
        print(
            "  duplicates SKIPPED in earlier sessions: "
            + ", ".join(r["duplicates_in_other_sessions"])
        )


def copy_lane_admin() -> None:
    """THE ADMIN COPY (2026-12-14, PROPOSED; scripts/sync_lane_admin.py): after a
    run or a selection, copy the lane's admin, these feeds included, to the board,
    so the deployed Admin -> YouTube lane shows it. In its own process; a copy
    that fails says why and never fails this command (`--after-run`)."""
    import subprocess

    subprocess.run([sys.executable, str(Path(__file__).with_name("sync_lane_admin.py")),
                    "--write", "--after-run"], check=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sp = sub.add_parser("login")
    sp.add_argument("platform")
    sp = sub.add_parser("run")
    sp.add_argument("platform")
    sp.add_argument("--feed", help="a feed by name; left out, the one whose last session is oldest")
    sp = sub.add_parser("capture")
    sp.add_argument("platform")
    sp.add_argument("--feed", help="a feed by name; left out, the one whose last session is oldest")
    sp = sub.add_parser("resume")
    sp.add_argument("platform")
    sp.add_argument("--note", required=True, help="what the person saw and did")
    sp.add_argument("--after-halt", action="store_true")
    sp = sub.add_parser("reparse")
    sp.add_argument("record", type=Path)
    sp = sub.add_parser("review")
    sp.add_argument("platform")
    sp.add_argument("--session", type=Path, help="a session .json; the latest when left out")
    sp = sub.add_parser("hand")
    sp.add_argument("platform")
    sp = sub.add_parser("acted")
    sp.add_argument("platform")
    for a in review.ACTIONS:
        sp.add_argument(f"--{a.replace('_', '-')}", dest=a, type=int, default=None)
    sp.add_argument("--note")
    sp = sub.add_parser("judge")
    sp.add_argument("platform")
    sp.add_argument("verdict", choices=(*verdicts.VERDICTS, verdicts.CLEAR))
    sp.add_argument("positions", nargs="+", type=int, help="the # of each post on the review page")
    sp.add_argument("--note")
    sp.add_argument("--session", type=Path, help="a session .json; the latest when left out")
    sp = sub.add_parser("verdicts")
    sp.add_argument("platform")
    sub.add_parser("model-names")
    sp = sub.add_parser("trend")
    sp.add_argument("platform")
    sp = sub.add_parser("pictures")
    sp.add_argument("platform")
    sp.add_argument("--session", type=Path, help="a session .json; the latest when left out")
    sp = sub.add_parser("jev")
    sp.add_argument("platform")
    sp.add_argument("--session", type=Path, help="a session .json; the latest when left out")
    sub.add_parser("spend")
    sp = sub.add_parser("jev-scores")
    sp.add_argument("platform")
    sp = sub.add_parser("virality")
    sp.add_argument("platform")
    sp = sub.add_parser("junk")
    sp.add_argument("platform")
    sp = sub.add_parser("categories")
    sp.add_argument("platform")
    sp = sub.add_parser("select")
    sp.add_argument("platform", help="a platform, or all")
    sp.add_argument("--session", type=Path)
    sub.add_parser("lane-inputs")
    sp = sub.add_parser("trust")
    sp.add_argument("platform")
    sp.add_argument("--min-evaluated", type=int, help="look below the contract's bar")
    sp = sub.add_parser("maker")
    sp.add_argument("platform")
    sp.add_argument("handle", help="the account a person ruled a tool's or company's own")
    sp.add_argument("--note")
    for name in ("follow", "unfollow", "seed-add"):
        sp = sub.add_parser(name)
        sp.add_argument("platform")
        sp.add_argument("account")
        sp.add_argument("--note")
    sp = sub.add_parser("seed-remove")
    sp.add_argument("platform")
    sp.add_argument("account")
    sp = sub.add_parser("accounts")
    sp.add_argument("platform")
    sp = sub.add_parser("search-accounts")
    sp.add_argument("platform")
    sp = sub.add_parser("seed-move")
    sp.add_argument("platform")
    sp.add_argument("group", help='the group header without "# ", e.g. "day 2"')
    sp.add_argument("--draft", type=Path, required=True)
    args = ap.parse_args(argv)

    code = 0  # `run` and `capture` set their own (session_exit_code)
    try:
        cfg = feeds_config.load()
        root = data_dir()
        if args.cmd == "status":
            cmd_status(cfg, root)
        elif args.cmd == "login":
            session.login(cfg, _platform(cfg, args.platform), root)
        elif args.cmd in ("run", "capture") and no_internet(
            cfg, _platform(cfg, args.platform), root, command=args.cmd
        ):
            code = EXIT_OFFLINE
        elif args.cmd == "run":
            try:
                plat, now = _platform(cfg, args.platform), datetime.now().astimezone()
                code = session_or_refusal_code(
                    session.run(cfg, plat, root, feed_name=args.feed, now=now),
                    cfg, plat, root, now, command="run",
                )
                search_after_run(cfg, root, args.platform)
            finally:  # a run that asked Jev and then failed still spent
                cmd_spend(root)
                copy_lane_admin()  # a failed run's pause is worth showing too
        elif args.cmd == "spend":
            cmd_spend(root)
        elif args.cmd == "capture":
            plat, now = _platform(cfg, args.platform), datetime.now().astimezone()
            code = session_or_refusal_code(
                session.capture(cfg, plat, root, feed_name=args.feed, now=now),
                cfg, plat, root, now, command="capture",
            )
        elif args.cmd == "resume":
            cmd_resume(cfg, root, args.platform, args.note, args.after_halt)
        elif args.cmd == "reparse":
            cmd_reparse(cfg, root, args.record)
        elif args.cmd == "review":
            cmd_review(cfg, root, args.platform, args.session)
        elif args.cmd == "hand":
            cmd_hand(cfg, root, args.platform)
        elif args.cmd == "judge":
            cmd_judge(
                cfg, root, args.platform, args.verdict, args.positions, args.note, args.session
            )
        elif args.cmd == "pictures":
            cmd_pictures(cfg, root, args.platform, args.session)
        elif args.cmd == "jev":
            try:
                cmd_jev(cfg, root, args.platform, args.session)
            finally:
                cmd_spend(root)
        elif args.cmd == "jev-scores":
            _platform(cfg, args.platform)
            cmd_jev_scores(root, args.platform)
        elif args.cmd == "virality":
            _platform(cfg, args.platform)
            cmd_virality(root, args.platform)
        elif args.cmd == "junk":
            _platform(cfg, args.platform)
            cmd_junk(root, args.platform)
        elif args.cmd == "select":
            cmd_select(cfg, root, args.platform, args.session)
            copy_lane_admin()
        elif args.cmd == "lane-inputs":
            cmd_lane_inputs(cfg)
        elif args.cmd == "categories":
            _platform(cfg, args.platform)
            cmd_categories(root, args.platform)
        elif args.cmd == "trust":
            cmd_trust(cfg, root, args.platform, args.min_evaluated)
        elif args.cmd == "model-names":
            cmd_model_names(cfg)
        elif args.cmd == "trend":
            _platform(cfg, args.platform)
            cmd_trend(root, args.platform)
        elif args.cmd == "verdicts":
            _platform(cfg, args.platform)
            cmd_verdicts(cfg, root, args.platform)
        elif args.cmd == "maker":
            cmd_maker(cfg, root, args.platform, args.handle, args.note)
        elif args.cmd == "acted":
            _platform(cfg, args.platform)
            cmd_acted(root, args.platform, args)
        elif args.cmd == "accounts":
            cmd_accounts(cfg, root, args.platform)
        elif args.cmd == "search-accounts":
            cmd_search_accounts(cfg, root, args.platform)
            copy_lane_admin()
        elif args.cmd in ("follow", "unfollow"):
            _platform(cfg, args.platform)
            e = accounts.record(root, args.platform, args.account, args.cmd, args.note,
                                via="command")
            then = "seed-add" if args.cmd == "follow" else "seed-remove"
            print(f"{args.platform}: {e['decision']} {e['account']} recorded; "
                  f"do it by hand, then {then}")
        elif args.cmd == "seed-add":
            plat = _platform(cfg, args.platform)
            added = accounts.seed_add(plat, args.account, args.note)
            print(f"{args.platform}: {accounts.fold(args.account)} "
                  f"{'added to' if added else 'already on'} {plat.seed_list}")
        elif args.cmd == "seed-remove":
            plat = _platform(cfg, args.platform)
            n = accounts.seed_remove(plat, args.account)
            print(f"{args.platform}: {accounts.fold(args.account)} taken off {plat.seed_list} "
                  f"({n} line{'s' if n != 1 else ''})")
        elif args.cmd == "seed-move":
            plat = _platform(cfg, args.platform)
            if not plat.seed_list:
                raise StateError(f"platforms.{plat.key}.seed_list is empty")
            moved = move_group(args.draft, Path(plat.seed_list), args.group)
            print(f"added {len(moved.added)} to {plat.seed_list}: {' '.join(moved.added) or '-'}")
            if moved.already:
                print(f"already there, not added again: {' '.join(moved.already)}")
            print(f"seed list now names {len(guard.seed_accounts(plat) or [])} accounts")
    except SeedError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except feeds_config.ConfigError as e:
        print(
            "contract/browser_feeds.yaml has problems:", *e.problems, sep="\n  - ", file=sys.stderr
        )
        return 2
    except (StateError, selection.LaneInputsMissing) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())

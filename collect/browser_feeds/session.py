"""The browser: one lock, one saved profile per platform, read-only.

The browser is the installed Chrome, in a visible window, launched by
Playwright exactly as Playwright launches it. Playwright's own
`--enable-automation` stays on, so `navigator.webdriver` is true and Chrome
shows its "controlled by automated test software" bar: this collector does
not hide what it is. The only inputs it sends are one mouse move to the
middle of the window (so wheel events reach the feed), wheel scrolls, and -
where `platforms.<p>.expand` allows it - a click on a cut post's "Show more"
button, which expands the post in place (no page load), capped per session.

Anything other than a clean session PAUSES the platform until a person
resumes it: a login wall, a page with no posts, an error.
Stopping wrongly costs one manual resume; going on wrongly can cost the
account, because platforms escalate from a challenge to a lock to a ban.

A PLATFORM'S OBJECTION SWITCHES IT OFF (#743 review, condition 5): a block,
suspension or verification page, a rate-limit message, or a 403 or 429 from the
feed's own address (guard.objection). `resume` cannot lift that; only the team
can, by listing the session in the contract's `stops.objections_cleared`.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import json
import os
import random
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from collect.browser_feeds import (
    account_search,
    feeds,
    guard,
    jev,
    junk,
    pictures,
    review,
    robots,
    selection,
    tiers,
    virality,
)
from collect.browser_feeds.config import Config, FeedSpec, Platform
from collect.browser_feeds.parse import PARSER_VERSION, SELECTORS, SHOW_MORE, Feed
from collect.browser_feeds.state import (
    StateError,
    clear_old_text,
    load_state,
    save_state,
    write_session_file,
    write_session_record,
)
from collect.config import settings

VIEWPORT = {"width": 1280, "height": 900}


# ── lock ─────────────────────────────────────────────────────────────────


@contextlib.contextmanager
def browser_lock(root: Path, holder: str, wait_seconds: int):
    """One browser at a time across every platform and command."""
    path = root / "browser.lock"
    root.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                held = path.read_text(encoding="utf-8", errors="replace") if path.exists() else "?"
                raise StateError(
                    f"the browser lock is held: {held}. If no browser from this tool is open, "
                    f"the last run died holding it; delete {path} by hand."
                ) from None
            time.sleep(5)
    try:
        os.write(
            fd,
            json.dumps(
                {
                    "holder": holder,
                    "pid": os.getpid(),
                    "at": datetime.now().astimezone().isoformat(),
                }
            ).encode(),
        )
        os.close(fd)
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


# ── browser ──────────────────────────────────────────────────────────────


class _Refused(Exception):
    """The feed's own address answered 403 or 429: the platform refused us."""


def _refused(record: dict[str, Any]) -> None:
    status = record.get("http_status")
    if status in guard.OBJECTION_HTTP:
        raise _Refused(f"the feed address answered HTTP {status}")


_STOPPED = {False: "PAUSED", True: "SWITCHED OFF (the platform objected)"}


def _stop(cfg: Config, st, record: dict[str, Any], hit, outcome: str, ended: datetime) -> bool:
    """Pause the platform, or switch it off when the platform objected. True if off."""
    objected = outcome in ("challenge", "refused") and guard.objection(
        cfg, hit, record.get("http_status")
    )
    record["objection"] = objected
    st.stop(record["stop_reason"], record["session_id"], ended, objection=objected)
    return objected


def board_user_agent() -> str:
    ua = settings().user_agent.strip()
    if not ua:
        raise StateError(
            "USER_AGENT is not set (.env): the board's identifying User-Agent is required"
        )
    return ua


def _launch(p, cfg: Config, profile: Path, user_agent: str | None):
    profile.mkdir(parents=True, exist_ok=True)
    return p.chromium.launch_persistent_context(
        user_data_dir=str(profile),
        channel="chrome",
        headless=False,
        user_agent=user_agent,
        viewport=VIEWPORT,
        # Where the machine and the account really are (contract: browser.*).
        locale=cfg.locale,
        timezone_id=cfg.timezone_id,
        accept_downloads=False,
        # Scheduled sessions run while the screen may be locked or the window
        # covered; Chrome then stops drawing and slows timers, and a feed that
        # loads more posts as they scroll into view stops loading. These keep
        # it drawing. They change nothing a site sees about who the browser is.
        args=[
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling",
        ],
    )


def open_context(p, cfg: Config, profile: Path):
    """Launch the platform's profile, with the identifying user agent if asked.

    The browser's own user agent is read from the installed Chrome (one short
    launch), never typed in, and the board's is appended to it.
    """
    if not cfg.identify_user_agent:
        return _launch(p, cfg, profile, None), None
    probe = _launch(p, cfg, profile, None)
    try:
        page = probe.pages[0] if probe.pages else probe.new_page()
        base = page.evaluate("navigator.userAgent")
    finally:
        probe.close()
    ua = f"{base} {board_user_agent()}"
    return _launch(p, cfg, profile, ua), ua


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise StateError(
            "playwright is not installed: pip install '.[benchmarks-browser]' "
            "(the installed Chrome is used, so no browser download is needed)"
        ) from None
    return sync_playwright()


# ── commands ─────────────────────────────────────────────────────────────


def login(cfg: Config, plat: Platform, root: Path, url: str | None = None) -> None:
    """Open the platform's profile at its login page for a PERSON to sign in.

    With `url`, opens that instead: `hand` passes the session's review page,
    so every link a person follows from it opens in the trial account, not in
    their own browser.

    This is plain Chrome started as a program, NOT through Playwright: no
    automation flag, no driver, nothing scripted. A person is the only thing
    acting in it, which is what a login is. Found 2026-12-09: through
    Playwright, X answered "we have restricted your login" and Google sign-in
    "this browser is not secure", both because the window was automated -
    true, and the right answer to an automated login.

    Sessions (`run`) still go through Playwright with its automation flag on;
    they reuse the login this saved in the profile.

    The tool never sees or stores a password. Close the window when done.
    Also how a person answers a challenge after a pause: open, look, fix by
    hand, close, then `resume`.
    """
    import subprocess

    profile = root / "profiles" / plat.key
    profile.mkdir(parents=True, exist_ok=True)
    if not Path(cfg.chrome_path).is_file():
        raise StateError(f"browser.chrome_path {cfg.chrome_path!r} is not a file")
    with browser_lock(root, f"login {plat.key}", cfg.lock_wait_seconds):
        print(
            f"Opening plain Chrome on the {plat.key} profile. Do what you came to do by hand "
            "(log in, check the account, work through the review), then close that Chrome "
            "window. This waits until you do."
        )
        # A separate --user-data-dir starts its own Chrome process, apart from
        # any Chrome already open, so waiting on it waits for this window.
        proc = subprocess.Popen(
            [cfg.chrome_path, f"--user-data-dir={profile}", "--no-first-run", url or plat.login_url]
        )
        proc.wait()
        print(f"{plat.key}: window closed")


def _select_tab(page, plat: Platform, spec: FeedSpec) -> None:
    """Click the feed's timeline tab and check it is selected; raise if not, so a
    session never reads the other tab while its record names this one (rule 12).

    WAITS for the tab to be visible, up to the feed's `tab_wait_seconds` (2026-12-16):
    the lookup used to count once, at once, and stopped a signed-in X session with
    "tab 'Following' not found" though the page held both tabs at load. The tab is
    still found only by its role and its name as shown; a tab that does not appear in
    time still stops the session, and the error says what the page had instead
    (`_tabs_seen`), because the page kept for a person is the one at the stop."""
    tab = spec.tab
    loc = page.get_by_role("tab", name=tab, exact=True)
    try:
        loc.first.wait_for(state="visible", timeout=int(1000 * spec.tab_wait_seconds))
    except Exception as exc:  # noqa: BLE001 - Playwright's TimeoutError; said, then stopped
        raise RuntimeError(
            f"tab {tab!r} not visible within {spec.tab_wait_seconds:g} s "
            f"({type(exc).__name__}); {_tabs_seen(page)}"
        ) from None
    loc.first.click()
    page.wait_for_timeout(_draw_ms(plat))
    if loc.first.get_attribute("aria-selected") != "true":
        raise RuntimeError(f"tab {tab!r} clicked but not selected")


def _tabs_seen(page) -> str:
    """What the page had when a tab was not found, for the session's stop reason: the
    tab names the accessibility tree offers, the tab elements in the markup (a dialog
    that hides the page from the tree leaves them in the markup only), and any dialog
    open. Each part that cannot be read says so rather than reading as none (rule 4)."""

    def part(label, read):
        try:
            return f"{label} {read()}"
        except Exception as exc:  # noqa: BLE001 - a closed page; said, never fatal
            return f"{label} unreadable ({type(exc).__name__})"

    return "; ".join([
        part("tabs offered:", lambda: page.get_by_role("tab").all_inner_texts()),
        part("tab elements in the markup:", lambda: page.locator('[role="tab"]').count()),
        part("dialogs open:", lambda: page.locator('[role="dialog"]').count()),
    ])


def run(
    cfg: Config,
    plat: Platform,
    root: Path,
    *,
    now: datetime | None = None,
    feed_name: str | None = None,
) -> dict[str, Any] | None:
    """One session. Returns its record, or None when the guard refused.

    Before anything else, sessions older than `retention.clear_text_after_days`
    lose their words (state.clear_old_text), and old account searches and their
    pages go (account_search.retention), so retention runs whenever the command
    does, refused or not.
    """
    now = now or datetime.now().astimezone()
    for sid in clear_old_text(
        root, cfg.clear_text_after_days, now, exchange_dir=cfg.selection.exchange_dir
    ):
        print(f"retention: cleared the words of {sid}")
    for line in account_search.retention(cfg, root, now):
        print(line)
    if plat.capture_only:
        print(
            f"{plat.key}: not run - capture_only: there is no parser yet. "
            f"`capture {plat.key}` saves the signed-in page for one to be written from."
        )
        return None
    st = load_state(plat.key, root)
    reasons = guard.refusals(cfg, plat, st, now)
    if reasons:
        print(f"{plat.key}: not run")
        for r in reasons:
            print(f"  - {r}")
        return None
    # Loaded before the browser opens, so a missing lane-inputs or model-names
    # file costs no session (selection.load_inputs refuses loudly).
    inputs = selection.load_inputs(cfg)
    keywords = selection.round1_terms(inputs)
    if plat.pictures.enabled:
        pictures.check_reader(cfg)  # likewise: no session whose pictures cannot be read
    jev.check(cfg)  # and none whose posts Jev could not be asked about (no key)
    # Which feed, and where: refused here, before the browser opens (feeds.py).
    spec = feeds.pick(root, plat, feed_name)
    feed_url = feeds.url_of(plat, spec)

    session_id = f"{plat.key}-{now:%Y%m%dT%H%M%S}"
    record: dict[str, Any] = {
        "session_id": session_id,
        "platform": plat.key,
        "account_label": plat.account_label,
        "seed_list": plat.seed_list,
        "seed_accounts": guard.seed_accounts(plat),
        "feed": spec.name,
        "feed_url": feed_url,
        "feed_tab": spec.tab,
        "started_at": now.isoformat(),
        "parser_version": PARSER_VERSION,
        "browser": {"locale": cfg.locale, "timezone_id": cfg.timezone_id},
        "limits": {
            "posts_per_session": plat.posts_per_session,
            "max_scrolls": plat.max_scrolls,
            "pause_seconds": [plat.pause_seconds.min, plat.pause_seconds.max],
            "expand": {
                "enabled": plat.expand.enabled,
                "when": "round 1 SELECTED",
                "max_per_session": plat.expand.max_per_session,
            },
        },
        "snapshots": [],
        "posts": [],
    }
    record["robots"] = robots.ask(feed_url, board_user_agent())
    if not record["robots"]["allowed"] and cfg.robots_on_disallow == "stop":
        record["outcome"] = "refused_by_robots"
        record["ended_at"] = datetime.now().astimezone().isoformat()
        print(f"{plat.key}: robots.txt disallows {feed_url} and on_disallow is stop; not run")
        write_session_record(root, record)
        return record

    feed = Feed(plat.key, plat.posts_per_session)
    outcome, stop_reason, last_html, hit = "ok", None, None, None
    expand_log = _ExpandLog()
    with browser_lock(root, f"run {session_id}", cfg.lock_wait_seconds), _playwright() as p:
        ctx, ua = open_context(p, cfg, root / "profiles" / plat.key)
        record["browser_user_agent"] = ua
        # Counted from the moment the browser opens, so a crash still uses a slot.
        st.add_session(session_id, now, "running")
        save_state(plat.key, root, st)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            resp = page.goto(feed_url, wait_until="domcontentloaded", timeout=60_000)
            record["http_status"] = resp.status if resp is not None else None
            last_html = page.content()
            _refused(record)
            page.wait_for_timeout(_draw_ms(plat))
            if spec.tab:
                _select_tab(page, plat, spec)
            page.mouse.move(VIEWPORT["width"] / 2, VIEWPORT["height"] / 2)
            for i in range(plat.max_scrolls + 1):
                last_html = page.content()
                text = page.inner_text("body")
                snap: dict[str, Any] = {
                    "index": i,
                    "url": page.url,
                    "at": datetime.now().astimezone().isoformat(),
                }
                record["snapshots"].append(snap)
                hit = guard.challenge(plat, page.url, text)
                if hit:
                    outcome, stop_reason = "challenge", hit[0]
                    break
                added = feed.add_snapshot(last_html, i)
                snap["posts_added"] = added
                if added and plat.expand.enabled:
                    _expand_new(
                        page,
                        plat,
                        feed,
                        feed.posts[-added:],
                        expand_log,
                        (keywords, cfg.selection),
                    )
                if feed.full or i == plat.max_scrolls:
                    break
                page.mouse.wheel(0, random.uniform(plat.scroll_pixels.min, plat.scroll_pixels.max))
                page.wait_for_timeout(_draw_ms(plat))
            if outcome == "ok" and not feed.posts:
                outcome = "no_posts"
                stop_reason = (
                    "no posts parsed: logged out, a changed page or a broken parser; "
                    "read the kept page"
                )
        except _Refused as exc:
            outcome, stop_reason = "refused", str(exc)
        except Exception as exc:  # noqa: BLE001 - any failure is recorded and pauses
            outcome = "error"
            stop_reason = f"error: {type(exc).__name__}: {exc}"[:500]
            # THE PAGE KEPT IS THE PAGE AT THE STOP (2026-12-16): it was the copy taken
            # straight after load, so a tab that vanished during the reading pause left
            # a kept page that still showed it. Kept as it was if the page cannot answer.
            with contextlib.suppress(Exception):
                last_html = page.content()
        finally:
            with contextlib.suppress(Exception):
                ctx.close()

    ended = datetime.now().astimezone()
    record["outcome"] = outcome
    record["stop_reason"] = stop_reason
    record["ended_at"] = ended.isoformat()
    record["posts"] = feed.posts
    record["expand"] = expand_log.as_dict()
    # Shadow, like Jev: on the posts, off the review page (virality.py). Selection
    # reads its velocity tier as the team's engagement tag, so it runs first.
    record["virality"] = virality.label_all(feed.posts, cfg.virality, plat.key, now)
    record["junk"] = junk.flag_all(feed.posts, cfg.junk)  # shadow too (junk.py)
    # SELECTED / SKIPPED, the YouTube lane's selection (selection.py): Round 3
    # requests are written for Claude Code to answer; until then the team's
    # code-only composite decides. Lane rule 3 may change an earlier session.
    duplicates_changed = selection.select_records(cfg, root, [record], inputs) if feed.posts else []
    if plat.pictures.enabled and feed.posts:
        # After the browser is closed: plain requests to the picture host only.
        if outcome != "ok":
            record["pictures"] = {"not_read": f"session ended {outcome}"}
        else:
            try:
                pictures.read_with_board_client(
                    cfg,
                    plat,
                    record,
                    user_agent=board_user_agent(),
                    keywords=keywords,
                )
            except Exception as exc:  # noqa: BLE001 - recorded; the session's posts stay
                record["pictures"] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    if cfg.jev.enabled and feed.posts:
        # Shadow: Jev's answers go on the posts and decide nothing (jev.py).
        try:
            jev.ask_with_client(cfg, record, user_agent=board_user_agent())
        except Exception as exc:  # noqa: BLE001 - recorded; the session's posts stay
            record["jev"] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    if feed.posts:
        _keep(root, record, "posts", ".posts.html.gz", feed.compact())
    if outcome != "ok" and last_html is not None:
        # The one page a person reads to see why the session stopped.
        page_gz = gzip.compress(last_html.encode("utf-8"), mtime=0)
        _keep(root, record, "page", ".page.html.gz", page_gz)
    st.sessions[-1]["outcome"] = outcome
    objected = outcome != "ok" and _stop(cfg, st, record, hit, outcome, ended)
    save_state(plat.key, root, st)
    path = write_session_record(root, record)
    for other in duplicates_changed:  # an earlier session whose post lost a duplicate group
        write_session_record(root, other)
    print(
        f"{plat.key} ({record['feed']} feed): {outcome}, {len(record['posts'])} posts, "
        f"{len(record['snapshots'])} "
        f"snapshots -> {path}"
    )
    print(*selection.report_lines(record.get("selection")), sep="\n")
    print(tiers.report_line(record.get("industry_tiers")))
    ex = record["expand"]
    print(
        f"  Show more: {ex['expanded']} expanded of {ex['clicked']} clicked; "
        f"cut posts not clicked: {ex['skipped']}"
    )
    pic = record.get("pictures")
    if pic and "status" in pic:
        print(*pictures.report_lines(pic), sep="\n")
    elif pic:
        print(f"  pictures: {pic}")
    for f, label in (("jev", "Jev"), ("jev_category", "Jev categories")):
        jv = record.get(f)
        if jv and "status" in jv:
            print(*jev.report_lines(jv, label), sep="\n")
        elif jv:
            print(f"  {label}: {jv}")
    print(*virality.report_lines(record.get("virality")), sep="\n")  # counts only
    print(*junk.report_lines(record.get("junk")), sep="\n")
    if record["posts"]:
        rv = review.build(cfg, plat, root, record)
        page_path = review.write(root, record, rv)
        print(*review.summary_lines(rv), sep="\n")
        print(f"  open it in the account's own Chrome: browser_feeds.py hand {plat.key}")
        print(f"  ({page_path})")
    if stop_reason:
        print(f"  {_STOPPED[objected]}: {stop_reason}")
    return record


#: Larger response bodies are listed in a capture but not kept.
CAPTURE_MAX_BODY_BYTES = 5_000_000


def same_page(url: str, feed_url: str) -> bool:
    """Is `url` the feed's own page? Scheme, host and path, a trailing / aside;
    the query and fragment may differ. Signed out, Substack sends /home to the
    landing page, so a page that is no longer here is not the feed."""
    a, b = urlsplit(url), urlsplit(feed_url)
    return (a.scheme, a.netloc.lower(), a.path.rstrip("/")) == (
        b.scheme,
        b.netloc.lower(),
        b.path.rstrip("/"),
    )


def _own_data(url: str, feed_url: str, resource_type: str, content_type: str) -> bool:
    """A response the page's own app fetched as data from the feed's site."""
    host, feed_host = urlsplit(url).netloc.lower(), urlsplit(feed_url).netloc.lower()
    return (
        resource_type in ("xhr", "fetch")
        and "json" in content_type.lower()
        and (host == feed_host or host.endswith("." + feed_host))
    )


def capture(
    cfg: Config,
    plat: Platform,
    root: Path,
    *,
    now: datetime | None = None,
    feed_name: str | None = None,
) -> dict[str, Any] | None:
    """Save what a signed-in feed IS, for a parser to be written from.

    For a platform whose page has not been seen (platforms.<p>.capture_only),
    so no parser is guessed at (rule 12). Exactly a session's discipline: the
    guard, robots.txt, the lock, a slot used, and a challenge or a page that
    leaves the feed pauses the platform. Its only inputs are a session's
    (one mouse move, wheel scrolls, a feed's tab). It parses nothing: it keeps
    each page as scrolled and the JSON the page's own app loaded from the
    feed's site, in `<session>.capture.json.gz`, cleared with the words of a
    session after retention.clear_text_after_days. A capture an error stopped
    also keeps the page at the stop, under `stop_page`, never among the pages
    (`_capture_file`).
    """
    now = now or datetime.now().astimezone()
    for sid in clear_old_text(
        root, cfg.clear_text_after_days, now, exchange_dir=cfg.selection.exchange_dir
    ):
        print(f"retention: cleared the words of {sid}")
    for line in account_search.retention(cfg, root, now):
        print(line)
    st = load_state(plat.key, root)
    reasons = guard.refusals(cfg, plat, st, now)
    if reasons:
        print(f"{plat.key}: not captured")
        for r in reasons:
            print(f"  - {r}")
        return None
    spec = feeds.pick(root, plat, feed_name)
    feed_url = feeds.url_of(plat, spec)
    session_id = f"{plat.key}-{now:%Y%m%dT%H%M%S}"
    record: dict[str, Any] = {
        "session_id": session_id,
        "kind": "capture",
        "platform": plat.key,
        "account_label": plat.account_label,
        "seed_list": plat.seed_list,
        "seed_accounts": guard.seed_accounts(plat),
        "feed": spec.name,
        "feed_url": feed_url,
        "feed_tab": spec.tab,
        "started_at": now.isoformat(),
        "browser": {"locale": cfg.locale, "timezone_id": cfg.timezone_id},
        "limits": {"max_scrolls": plat.max_scrolls},
        "snapshots": [],
        "posts": [],
    }
    record["robots"] = robots.ask(feed_url, board_user_agent())
    if not record["robots"]["allowed"] and cfg.robots_on_disallow == "stop":
        record["outcome"] = "refused_by_robots"
        record["ended_at"] = datetime.now().astimezone().isoformat()
        print(f"{plat.key}: robots.txt disallows {feed_url} and on_disallow is stop; not run")
        write_session_record(root, record)
        return record

    pages: list[str] = []
    stop_page: str | None = None
    kept: list[dict[str, Any]] = []
    outcome, stop_reason, hit = "captured", None, None
    with browser_lock(root, f"capture {session_id}", cfg.lock_wait_seconds), _playwright() as p:
        ctx, ua = open_context(p, cfg, root / "profiles" / plat.key)
        record["browser_user_agent"] = ua
        st.add_session(session_id, now, "running")
        save_state(plat.key, root, st)
        seen = []

        def _saw(response) -> None:
            # A plain function: Playwright tags its handler with an attribute,
            # which a built-in method such as `seen.append` cannot take.
            seen.append(response)

        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.on("response", _saw)
            resp = page.goto(feed_url, wait_until="domcontentloaded", timeout=60_000)
            record["http_status"] = resp.status if resp is not None else None
            if record["http_status"] in guard.OBJECTION_HTTP:
                pages.append(page.content())
            _refused(record)
            page.wait_for_timeout(_draw_ms(plat))
            if spec.tab:
                _select_tab(page, plat, spec)
            page.mouse.move(VIEWPORT["width"] / 2, VIEWPORT["height"] / 2)
            for i in range(plat.max_scrolls + 1):
                html = page.content()
                pages.append(html)
                snap: dict[str, Any] = {
                    "index": i,
                    "url": page.url,
                    "at": datetime.now().astimezone().isoformat(),
                    "bytes": len(html.encode("utf-8")),
                }
                record["snapshots"].append(snap)
                hit = guard.challenge(plat, page.url, page.inner_text("body"))
                if hit:
                    outcome, stop_reason = "challenge", hit[0]
                    break
                if not same_page(page.url, feed_url):
                    outcome = "left_feed"
                    stop_reason = (
                        f"the page is at {page.url}, not the feed {feed_url}: signed out, "
                        "or the feed moved; read the kept page"
                    )
                    break
                if i == plat.max_scrolls:
                    break
                page.mouse.wheel(0, random.uniform(plat.scroll_pixels.min, plat.scroll_pixels.max))
                page.wait_for_timeout(_draw_ms(plat))
            # Bodies are read while the page is still open, once scrolling is done.
            for r in seen:
                try:
                    ctype = r.headers.get("content-type", "")
                    if not _own_data(r.url, feed_url, r.request.resource_type, ctype):
                        continue
                    body = r.body()
                    entry: dict[str, Any] = {
                        "url": r.url,
                        "status": r.status,
                        "content_type": ctype,
                        "bytes": len(body),
                    }
                    if len(body) <= CAPTURE_MAX_BODY_BYTES:
                        entry["body"] = body.decode("utf-8", errors="replace")
                    kept.append(entry)
                except Exception as exc:  # noqa: BLE001 - listed, the capture goes on
                    kept.append({"url": r.url, "error": f"{type(exc).__name__}: {exc}"[:200]})
        except _Refused as exc:
            outcome, stop_reason = "refused", str(exc)
        except Exception as exc:  # noqa: BLE001 - any failure is recorded and pauses
            outcome = "error"
            stop_reason = f"error: {type(exc).__name__}: {exc}"[:500]
            # The page at the stop, kept APART from `pages` (#771 review): `pages` is the
            # feed as scrolled, for a parser to be written from, and an error page
            # (perhaps under a dialog) is not one more scroll of it.
            with contextlib.suppress(Exception):
                stop_page = page.content()
        finally:
            with contextlib.suppress(Exception):
                ctx.close()

    ended = datetime.now().astimezone()
    record["outcome"] = outcome
    record["stop_reason"] = stop_reason
    record["ended_at"] = ended.isoformat()
    record["responses"] = [
        {k: v for k, v in e.items() if k != "body"} | {"kept": "body" in e} for e in kept
    ]
    if pages or stop_page is not None:
        _keep(root, record, "capture", ".capture.json.gz", _capture_file(pages, stop_page, kept))
    st.sessions[-1]["outcome"] = outcome
    objected = outcome != "captured" and _stop(cfg, st, record, hit, outcome, ended)
    save_state(plat.key, root, st)
    path = write_session_record(root, record)
    print(
        f"{plat.key} ({spec.name} feed): {outcome}, {len(pages)} pages"
        f"{' and the page at the stop' if stop_page is not None else ''}, "
        f"{len(kept)} data responses from the feed's site -> {path}"
    )
    if stop_reason:
        print(f"  {_STOPPED[objected]}: {stop_reason}")
    return record


def _capture_file(pages: list[str], stop_page: str | None, responses: list[dict]) -> bytes:
    """`<session>.capture.json.gz`: `pages` is the feed as scrolled, for a parser to
    be written from; `stop_page` is the page when an error stopped the capture, or
    null when none did. Kept under its own key (#771 review), so a parser's author
    never reads an error page as one more scroll of the feed."""
    data = json.dumps(
        {"pages": pages, "stop_page": stop_page, "responses": responses}, ensure_ascii=False
    )
    return gzip.compress(data.encode(), mtime=0)


def _keep(root: Path, record: dict[str, Any], name: str, suffix: str, data: bytes) -> None:
    """Write one kept file and name it on the record with its hash and size."""
    p = write_session_file(root, record, suffix, data)
    record[f"{name}_file"] = p.name
    record[f"{name}_sha256"] = hashlib.sha256(data).hexdigest()
    record[f"{name}_bytes"] = len(data)


class _ExpandLog:
    """What the session did with "Show more", for the record (rule 7: every
    cut post is accounted for - expanded, failed, or skipped and why)."""

    def __init__(self) -> None:
        self.clicked = 0
        self.expanded: list[str] = []
        self.failed: list[dict[str, str]] = []
        self.skipped: Counter = Counter()
        self.stopped: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "clicked": self.clicked,
            "expanded": len(self.expanded),
            "expanded_ids": self.expanded,
            "failed": self.failed,
            "skipped": dict(self.skipped),
            "stopped": self.stopped,
        }


def _expand_new(page, plat: Platform, feed: Feed, new_posts, log: _ExpandLog, rules) -> None:
    """Click "Show more" on the new cut posts whose PREVIEW Round 1 SELECTs,
    up to `expand.max_per_session` clicks in the session.

    Round 1 reads the preview only to decide whether to click; the post's
    selection on the record reads the whole text, after the session.
    A click that leaves the feed (the page address changes) is gone back from
    once, and no further click is made this session.
    """
    keywords, sel = rules
    for post in new_posts:
        if not post.get("truncated"):
            continue
        if log.stopped:
            log.skipped["expanding stopped"] += 1
            continue
        if log.clicked >= plat.expand.max_per_session:
            log.skipped["over the cap"] += 1
            continue
        preview = selection.as_video(post, plat.key, sel, set(), set())
        if selection.round1(preview, keywords, sel)[1] != "SELECTED":
            log.skipped["round 1 SKIPPED"] += 1
            continue
        pid = post["post_id"]
        art = page.locator(f'{SELECTORS[plat.key]}:has(a[href$="/status/{pid}"])').first
        button = art.locator(SHOW_MORE[plat.key]).first
        try:
            if button.count() == 0:
                log.skipped["button gone"] += 1
                continue
            page.wait_for_timeout(_ms(plat.expand.pause_seconds))
            before = page.url
            log.clicked += 1
            button.click(timeout=5_000)
            page.wait_for_timeout(_ms(plat.expand.pause_seconds))
            if page.url != before:
                log.stopped = f"a click left the feed for {page.url}; went back"
                page.go_back(wait_until="domcontentloaded", timeout=30_000)
                continue
            new = feed.replace_expanded(pid, art.evaluate("el => el.outerHTML"))
            if new is None:
                log.failed.append({"post_id": pid, "why": "element after the click was not it"})
            elif len(new["text"] or "") <= len(post["text"] or ""):
                log.failed.append({"post_id": pid, "why": "text no longer after the click"})
            else:
                log.expanded.append(pid)
        except Exception as exc:  # noqa: BLE001 - a failed click is recorded, the session goes on
            log.failed.append({"post_id": pid, "why": f"{type(exc).__name__}: {exc}"[:200]})


def _ms(span) -> int:
    return int(1000 * random.uniform(span.min, span.max))


def _draw_ms(plat: Platform) -> int:
    """A reading pause. Never below the configured floor."""
    return int(1000 * random.uniform(plat.pause_seconds.min, plat.pause_seconds.max))

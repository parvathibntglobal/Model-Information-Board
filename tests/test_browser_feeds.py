"""Browser feeds: the config check, the guard, stops and halts, and the parsers.

No browser and no network: the guard and state are pure, and the parsers run
on small hand-written pages shaped like the real ones (no real posts).
"""

from __future__ import annotations

import copy
import dataclasses
import gzip
import hashlib
import json
import sys
import tempfile
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import (
    detail,
    feeds,
    guard,
    jev,
    judge_page,
    junk,
    makers,
    model_names,
    pictures,
    review,
    selection,
    session,
    trend,
    trust,
    verdicts,
    virality,
)
from collect.browser_feeds import sample as sample_mod
from collect.browser_feeds.parse import (
    PARSER_VERSION,
    Feed,
    parse_dailydev,
    parse_github,
    parse_reddit,
    parse_substack,
    parse_x,
)
from collect.browser_feeds.reparse import reparse
from collect.browser_feeds.seeds import SeedError, move_group
from collect.browser_feeds.state import (
    PlatformState,
    StateError,
    clear_old_text,
    data_dir,
    load_state,
    person_note,
    save_state,
    session_record_paths,
    write_session_file,
    write_session_record,
)
from collect.industry_ai.ocr import PictureRead

TZ = timezone(timedelta(hours=5, minutes=30))


#: Selection writes its Round 3 requests here in tests, never in the real folder.
_EXCHANGE = Path(tempfile.mkdtemp()) / "exchange"

#: The lane inputs, as selection.load_inputs gives them, without the database
#: or the state file (test_browser_feeds_selection.py pins selection itself).
INPUTS = {
    "interests": {"developers", "design"},
    "keywords": {"radiology triage"},
    "read_at": "t",
    "model_terms": set(),
    "model_names": {"names": 0, "terms": 0, "read": None},
}


def _raw() -> dict:
    """The contract, with no registry-names file: that file lives on one
    machine, and the tests run on the contract's own terms."""
    raw = yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))
    raw["selection"]["model_names_file"] = ""
    raw["selection"]["exchange_dir"] = str(_EXCHANGE)
    return raw


def test_the_contract_names_a_model_names_file():
    raw = yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert raw["selection"]["model_names_file"].endswith("model-names.txt")


_SEED = Path(tempfile.mkdtemp()) / "seed-x.txt"
_SEED.write_text("# follows\n@alpha\n@beta  # a comment\n\n", encoding="utf-8")


def _cfg(**platform_overrides):
    raw = _raw()
    raw["platforms"]["x"].update(
        {"account_label": "trial-x-1", "seed_list": str(_SEED), **platform_overrides}
    )
    return feeds_config.parse(raw)


def test_seed_accounts_are_read_without_comments_or_blanks():
    assert guard.seed_accounts(_cfg().platforms["x"]) == ["@alpha", "@beta"]


def test_a_missing_or_empty_seed_file_refuses(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("# nothing followed yet\n", encoding="utf-8")
    for path in (tmp_path / "absent.txt", empty):
        cfg = _cfg(seed_list=str(path))
        out = guard.refusals(cfg, cfg.platforms["x"], PlatformState(), _at(10))
        assert any("missing or names no account" in r for r in out)


# ── feeds: which of an account's feeds a session reads ───────────────────


def test_the_shipped_feeds_are_x_tabs_and_reddit_home_and_joined():
    cfg = feeds_config.parse(_raw())
    x, r = cfg.platforms["x"].feeds, cfg.platforms["reddit"].feeds
    assert list(x) == ["home", "following"]
    assert x["home"].tab == "For you" and x["following"].tab == "Following"
    assert x["following"].url == cfg.platforms["x"].feed_url  # same page, other tab
    assert list(r) == ["home", "joined"]
    assert r["home"].from_seed is None and "{communities}" in r["joined"].from_seed


def test_no_feeds_block_is_the_one_home_feed():
    raw = _raw()
    raw["platforms"]["x"].pop("feeds")
    p = feeds_config.parse(raw).platforms["x"]
    assert p.feeds == {"home": feeds_config.FeedSpec("home", p.feed_url)}


def test_a_feed_that_cannot_be_read_on_its_platform_is_refused():
    raw = _raw()
    raw["platforms"]["reddit"]["feeds"] = {
        "home": {"tab": "Best"},
        "joined": {"from_seed": "https://www.reddit.com/r/all/"},
        "Bad-Name": {"colour": "red"},
    }
    raw["platforms"]["x"]["feeds"] = {"lists": {"from_seed": "https://x.com/{communities}"}}
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "reddit.feeds.home.tab: tabs are not read for 'reddit'" in joined
    assert "reddit.feeds.joined.from_seed: must hold {communities}" in joined
    assert "feeds.Bad-Name: unknown keys ['colour']" in joined
    assert "feeds.Bad-Name: a feed name is lower_case letters" in joined
    assert "x.feeds.lists.from_seed: a seed-built page is not read for 'x'" in joined


def test_every_shipped_tab_says_how_long_to_wait_for_it():
    x = feeds_config.parse(_raw()).platforms["x"].feeds
    assert x["home"].tab_wait_seconds == 20 and x["following"].tab_wait_seconds == 20


@pytest.mark.parametrize(
    ("feed", "problem"),
    [
        ({"tab": "Following"}, "a tab needs how long to wait for it"),
        ({"tab": "Following", "tab_wait_seconds": 0}, "a tab needs how long to wait for it"),
        ({"tab": "Following", "tab_wait_seconds": 600}, "a tab needs how long to wait for it"),
        ({"tab": "Following", "tab_wait_seconds": True}, "a tab needs how long to wait for it"),
        ({"tab_wait_seconds": 20}, "only with a tab"),
    ],
)
def test_a_tab_wait_that_is_missing_or_out_of_range_is_refused(feed, problem):
    raw = _raw()
    raw["platforms"]["x"]["feeds"] = {"following": feed}
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert any(f"x.feeds.following.tab_wait_seconds: {problem}" in p for p in e.value.problems)


class _Tab:
    """A tab that becomes visible on a given wait_for call (None: never)."""

    def __init__(self, page, visible_on):
        self.page, self.visible_on, self.selected = page, visible_on, False

    @property
    def first(self):
        return self

    def wait_for(self, state, timeout):
        self.page.waits.append((state, timeout))
        if self.visible_on is None:
            raise TimeoutError(f"Timeout {timeout}ms exceeded.")

    def click(self):
        self.selected = True

    def get_attribute(self, name):
        return "true" if name == "aria-selected" and self.selected else "false"

    def all_inner_texts(self):
        return self.page.offered

    def count(self):
        return self.page.counts.get(self.page.last_css, 0)


class _Page:
    def __init__(self, visible_on=1, offered=(), counts=None, tree_fails=False):
        self.tab = _Tab(self, visible_on)
        self.offered, self.counts, self.tree_fails = list(offered), counts or {}, tree_fails
        self.waits, self.last_css = [], None

    def get_by_role(self, role, name=None, exact=None):
        if name is None and self.tree_fails:
            raise RuntimeError("Target page, context or browser has been closed")
        return self.tab

    def locator(self, css):
        self.last_css = css
        return self.tab

    def wait_for_timeout(self, ms):
        pass


def test_select_tab_waits_for_the_tab_and_checks_it_is_selected():
    cfg = feeds_config.parse(_raw())
    plat = cfg.platforms["x"]
    page = _Page(visible_on=1)
    session._select_tab(page, plat, plat.feeds["following"])
    assert page.waits == [("visible", 20_000)] and page.tab.selected


def test_a_tab_that_never_shows_stops_the_session_saying_what_the_page_had():
    cfg = feeds_config.parse(_raw())
    plat = cfg.platforms["x"]
    page = _Page(visible_on=None, offered=[],
                 counts={'[role="tab"]': 4, '[role="dialog"]': 1})
    with pytest.raises(RuntimeError) as e:
        session._select_tab(page, plat, plat.feeds["following"])
    msg = str(e.value)
    assert msg.startswith("tab 'Following' not visible within 20 s (TimeoutError)")
    assert "tabs offered: []" in msg
    assert "tab elements in the markup: 4" in msg and "dialogs open: 1" in msg
    assert not page.tab.selected  # never clicked: no other feed read under this name


def test_a_page_part_that_cannot_be_read_says_so_rather_than_none():
    page = _Page(tree_fails=True)
    assert "tabs offered: unreadable (RuntimeError)" in session._tabs_seen(page)


def _reddit(tmp_path, seeds):
    raw = _raw()
    seed = tmp_path / "seed-reddit.txt"
    seed.write_text(seeds, encoding="utf-8")
    raw["platforms"]["reddit"]["seed_list"] = str(seed)
    return feeds_config.parse(raw).platforms["reddit"]


def test_the_joined_page_names_every_community_in_the_seed_list(tmp_path):
    p = _reddit(tmp_path, "# joined\nr/LocalLLaMA\nMachineLearning  # bare name\n/r/ClaudeAI\n")
    assert feeds.url_of(p, p.feeds["home"]) == "https://www.reddit.com/"
    assert (
        feeds.url_of(p, p.feeds["joined"])
        == "https://www.reddit.com/r/LocalLLaMA+MachineLearning+ClaudeAI/"
    )


def test_a_seed_list_it_cannot_build_from_refuses_rather_than_reading_less(tmp_path):
    empty = _reddit(tmp_path, "# nothing joined yet\n")
    with pytest.raises(StateError, match="seed list, which is empty"):
        feeds.url_of(empty, empty.feeds["joined"])
    bad = _reddit(tmp_path, "r/LocalLLaMA\nr/a b\nhttps://reddit.com/r/x\n")
    with pytest.raises(StateError, match="not community names"):
        feeds.url_of(bad, bad.feeds["joined"])


def _ran(root, plat, started, feed=None):
    rec = {"session_id": f"{plat}-{started:%Y%m%dT%H%M%S}", "platform": plat}
    rec["started_at"] = started.isoformat()
    if feed:
        rec["feed"] = feed
    write_session_record(root, rec)


def test_pick_takes_the_feed_run_longest_ago_and_counts_old_sessions_as_home(tmp_path):
    x = _cfg().platforms["x"]
    assert feeds.pick(tmp_path, x).name == "home"  # nothing run: the first feed
    _ran(tmp_path, "x", datetime(2026, 12, 9, 10, tzinfo=TZ))  # before feeds existed
    assert feeds.pick(tmp_path, x).name == "following"  # never run beats any run
    _ran(tmp_path, "x", datetime(2026, 12, 9, 15, tzinfo=TZ), "following")
    assert feeds.pick(tmp_path, x).name == "home"
    _ran(tmp_path, "x", datetime(2026, 12, 10, 9, tzinfo=TZ), "home")
    assert feeds.pick(tmp_path, x).name == "following"
    assert feeds.last_started(tmp_path, x)["home"].startswith("2026-12-10T09")
    _ran(tmp_path, "reddit", datetime(2026, 12, 11, 9, tzinfo=TZ), "following")
    assert feeds.pick(tmp_path, x).name == "following"  # another platform's runs don't count


def test_a_named_feed_overrides_the_turn_and_an_unknown_one_refuses(tmp_path):
    x = _cfg().platforms["x"]
    assert feeds.pick(tmp_path, x, "following").tab == "Following"
    with pytest.raises(StateError, match="no feed 'joined'"):
        feeds.pick(tmp_path, x, "joined")


# ── capture: a platform with no parser yet ───────────────────────────────


def test_substack_runs_its_one_seen_feed():
    # /home and /notes were guessed; signed in, /notes went to / (2026-12-11).
    # Parsed since that day, so it runs; dev.to is the parserless example below.
    s = feeds_config.parse(_raw()).platforms["substack"]
    assert s.enabled and not s.capture_only
    assert {n: f.url for n, f in s.feeds.items()} == {"home": "https://substack.com/"}
    assert feeds_config.parse(_raw()).platforms["devto"].capture_only


def test_capture_only_is_required_and_is_what_lets_a_parserless_platform_be_enabled():
    raw = _raw()
    del raw["platforms"]["x"]["capture_only"]
    raw["platforms"]["devto"]["capture_only"] = False
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "platforms.x.capture_only: missing" in joined
    assert "no parser exists for 'devto'" in joined and "capture_only: true" in joined


def test_run_refuses_a_capture_only_platform_before_anything_else(tmp_path, capsys):
    cfg = feeds_config.parse(_raw())
    assert session.run(cfg, cfg.platforms["devto"], tmp_path) is None
    assert "no parser yet" in capsys.readouterr().out
    assert not (tmp_path / "state").exists()  # no slot used, no browser


def test_capture_uses_the_guard_like_a_session(tmp_path, capsys):
    raw = _raw()
    raw["platforms"]["devto"]["account_label"] = ""
    cfg = feeds_config.parse(raw)
    assert session.capture(cfg, cfg.platforms["devto"], tmp_path) is None
    out = capsys.readouterr().out
    assert "not captured" in out and "account_label is empty" in out


@pytest.mark.parametrize(
    ("url", "same"),
    [
        ("https://substack.com/home", True),
        ("https://substack.com/home/?utm=x#top", True),
        ("https://SUBSTACK.com/home", True),
        ("https://substack.com/", False),  # signed out: the landing page
        ("https://substack.com/sign-in?redirect=%2Fhome", False),
        ("https://substack.com/home/post/p-1", False),
        ("http://substack.com/home", False),
    ],
)
def test_a_page_that_left_the_feed_is_not_the_feed(url, same):
    assert session.same_page(url, "https://substack.com/home") is same


def test_only_the_apps_own_data_from_the_feeds_site_is_kept():
    feed = "https://substack.com/home"
    own = session._own_data
    assert own("https://substack.com/api/v1/reader/feed", feed, "fetch", "application/json")
    assert own("https://pub.substack.com/api/v1/x", feed, "xhr", "application/json; charset=utf-8")
    assert not own("https://substackcdn.com/a.json", feed, "fetch", "application/json")
    assert not own("https://evilsubstack.com/api", feed, "fetch", "application/json")
    assert not own("https://substack.com/img.png", feed, "fetch", "image/png")
    assert not own("https://substack.com/home", feed, "document", "application/json")


def test_a_captures_stop_page_is_kept_apart_from_the_feeds_pages():
    """#771 review: `pages` is the feed as scrolled, for a parser to be written
    from; the page at an error's stop is under its own key, never one more page."""
    stopped = json.loads(gzip.decompress(session._capture_file(["p1", "p2"], "at stop", [])))
    assert stopped == {"pages": ["p1", "p2"], "stop_page": "at stop", "responses": []}
    clean = json.loads(gzip.decompress(session._capture_file(["p1"], None, [])))
    assert clean["pages"] == ["p1"] and clean["stop_page"] is None  # said, not left out
    # the capture's error handler sets stop_page and never appends to pages
    src = Path(session.__file__).read_text(encoding="utf-8")
    body = src.split("def capture(", 1)[1].split("finally:", 1)[0]
    handler = body.rsplit("except Exception", 1)[1]
    assert "stop_page = page.content()" in handler and "pages.append" not in handler


def test_retention_clears_a_capture_too(tmp_path):
    now = datetime(2026, 12, 9, 12, tzinfo=TZ)
    rec = {"session_id": "substack-20261101T100000", "platform": "substack", "posts": []}
    rec["started_at"] = (now - timedelta(days=31)).isoformat()
    p = write_session_record(tmp_path, rec)
    cap = write_session_file(tmp_path, rec, ".capture.json.gz", b"pages")
    assert clear_old_text(tmp_path, 30, now, exchange_dir=str(_EXCHANGE)) == [p.stem]
    assert not cap.exists()


# ── config ───────────────────────────────────────────────────────────────


def test_the_shipped_contract_loads():
    cfg = feeds_config.load()
    assert set(cfg.platforms) == {
        "x",
        "reddit",
        "instagram",
        "substack",
        "medium",
        "github",
        "quora",
        "dailydev",
        "devto",
        "lesswrong",
    }
    assert cfg.robots_on_disallow in {"record", "stop"}


def test_the_new_platforms_capture_only_and_wait_for_a_named_account():
    # Medium and Quora have no parser, so `run` is refused; with no account
    # named, the guard refuses every capture too (rule 7). GitHub is parsed
    # since 2026-12-11, and runs.
    cfg = feeds_config.load()
    for key in ("medium", "quora"):
        assert cfg.platforms[key].capture_only is True
    assert cfg.platforms["github"].capture_only is False
    assert list(cfg.platforms["medium"].feeds) == ["home"]
    assert list(cfg.platforms["quora"].feeds) == ["home"]
    gh = cfg.platforms["github"]
    # Cloudflare's block page is a stop on every platform: Medium served it on
    # all 3 pages of its first capture and the session read on.
    block = "Attention Required! Sorry, you have been blocked You are unable to access"
    for plat in cfg.platforms.values():
        assert guard.challenge_reason(plat, plat.feed_url, block), plat.key
    # GitHub's / is a dashboard with no feed; the feed is its own page.
    assert list(gh.feeds) == ["feed"] and gh.feed_url == "https://github.com/feed"
    # Signed out, github.com/ stays at / and shows the landing page.
    assert guard.challenge_reason(gh, "https://github.com/", "... Sign up for GitHub ...")
    assert not guard.challenge_reason(gh, "https://github.com/", "a release of a model runtime")


def test_locale_and_time_zone_are_required_and_not_empty():
    raw = _raw()
    del raw["browser"]["timezone_id"]
    raw["browser"]["locale"] = "  "
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "browser.timezone_id: missing" in joined
    assert "browser.locale: must not be empty" in joined


def test_a_missing_key_is_an_error_not_a_default():
    raw = _raw()
    del raw["platforms"]["x"]["min_gap_minutes"]
    del raw["stops"]["halt_after_stops"]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "platforms.x.min_gap_minutes: missing" in joined
    assert "stops.halt_after_stops: missing" in joined


def test_a_pause_floor_of_zero_and_an_inverted_span_are_refused():
    raw = _raw()
    raw["platforms"]["x"]["pause_seconds"] = {"min": 0, "max": 5}
    raw["platforms"]["reddit"]["scroll_pixels"] = {"min": 900, "max": 500}
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "pause_seconds.min: must be above 0" in joined
    assert "scroll_pixels: max 500" in joined


def test_a_bool_is_not_a_number():
    raw = _raw()
    raw["platforms"]["x"]["sessions_per_day"] = True
    with pytest.raises(feeds_config.ConfigError, match="expected a number"):
        feeds_config.parse(raw)


def test_enabling_a_platform_with_no_parser_is_refused():
    raw = _raw()
    raw["platforms"]["instagram"]["enabled"] = True
    with pytest.raises(feeds_config.ConfigError, match="no parser exists for 'instagram'"):
        feeds_config.parse(raw)


def test_equal_quiet_hours_are_ambiguous():
    raw = _raw()
    raw["platforms"]["x"]["quiet_hours"] = {"start": 3, "end": 3}
    with pytest.raises(feeds_config.ConfigError, match="ambiguous"):
        feeds_config.parse(raw)


# ── guard ────────────────────────────────────────────────────────────────


def _at(h, m=0, day=10):
    return datetime(2026, 12, day, h, m, tzinfo=TZ)


def test_a_clean_platform_may_run():
    cfg = _cfg()
    assert guard.refusals(cfg, cfg.platforms["x"], PlatformState(), _at(10)) == []


def test_an_unnamed_account_refuses_rule_7():
    cfg = _cfg(account_label="", seed_list="")
    out = guard.refusals(cfg, cfg.platforms["x"], PlatformState(), _at(10))
    assert any("account_label is empty" in r for r in out)
    assert any("seed_list is empty" in r for r in out)


@pytest.mark.parametrize(
    "window,hour,quiet",
    [
        ((0, 7), 3, True),
        ((0, 7), 7, False),
        ((23, 6), 23, True),
        ((23, 6), 2, True),
        ((23, 6), 12, False),
    ],
)
def test_quiet_hours_including_across_midnight(window, hour, quiet):
    cfg = _cfg(quiet_hours={"start": window[0], "end": window[1]})
    out = guard.refusals(cfg, cfg.platforms["x"], PlatformState(), _at(hour))
    assert any("quiet hours" in r for r in out) is quiet


def test_daily_cap_and_min_gap():
    cfg = _cfg(sessions_per_day=2, min_gap_minutes=240)
    st = PlatformState()
    st.add_session("x-1", _at(8), "ok")
    out = guard.refusals(cfg, cfg.platforms["x"], st, _at(10))
    assert any("min gap" in r for r in out) and not any("already ran" in r for r in out)
    st.add_session("x-2", _at(12, 30), "ok")
    out = guard.refusals(cfg, cfg.platforms["x"], st, _at(18))
    assert any("2 of 2 sessions" in r for r in out)
    # Yesterday's sessions do not count against today.
    assert guard.refusals(cfg, cfg.platforms["x"], st, _at(9, day=11)) == []


def test_master_switch_off_refuses_everything():
    raw = _raw()
    raw["enabled"] = False
    raw["platforms"]["x"].update({"account_label": "a", "seed_list": "b"})
    cfg = feeds_config.parse(raw)
    assert any(
        "master switch" in r
        for r in guard.refusals(cfg, cfg.platforms["x"], PlatformState(), _at(10))
    )


# ── stops, resume, halt ──────────────────────────────────────────────────


def test_a_stop_pauses_until_a_person_resumes_never_a_timer():
    cfg = _cfg()
    st = PlatformState()
    st.add_session("x-1", _at(8), "challenge")
    st.stop("page says 'unusual activity'", "x-1", _at(8, 5))
    # A week later it is still paused: no timer clears it.
    out = guard.refusals(cfg, cfg.platforms["x"], st, _at(10, day=17))
    assert any(r.startswith("paused since") for r in out)
    with pytest.raises(StateError, match="needs a note"):
        st.resume("  ", _at(9, day=17), halt_after=2, halt_window_days=7, after_halt=False)
    st.resume(
        "logged in by hand, no warning shown",
        _at(9, day=17),
        halt_after=2,
        halt_window_days=7,
        after_halt=False,
    )
    assert st.paused is None


def test_two_stops_in_the_window_halt_and_need_after_halt():
    st = PlatformState()
    st.stop("challenge one", "x-1", _at(8))
    st.resume("ok", _at(9), halt_after=2, halt_window_days=7, after_halt=False)
    st.stop("challenge two", "x-2", _at(8, day=12))
    with pytest.raises(StateError, match="HALTED: 2 stops"):
        st.resume("ok", _at(9, day=12), halt_after=2, halt_window_days=7, after_halt=False)
    st.resume(
        "team decided to go on", _at(9, day=12), halt_after=2, halt_window_days=7, after_halt=True
    )
    assert st.resumes[-1]["after_halt"] is True


def test_challenge_detection_by_url_and_text():
    cfg = _cfg()
    x = cfg.platforms["x"]
    assert guard.challenge_reason(x, "https://x.com/account/access", "") is not None
    assert (
        guard.challenge_reason(x, "https://x.com/home", "We noticed UNUSUAL ACTIVITY") is not None
    )
    assert guard.challenge_reason(x, "https://x.com/home", "an ordinary timeline") is None


# ── a platform's objection ends it (#743 review, condition 5) ───────────


def test_an_objection_is_any_phrase_any_unlisted_address_or_a_403_and_a_sign_in_is_not():
    cfg = _cfg()
    x, gh = cfg.platforms["x"], cfg.platforms["github"]

    def objected(plat, url, text="", status=200):
        return guard.objection(cfg, guard.challenge(plat, url, text), status)

    assert objected(x, "https://x.com/account/suspended")
    assert objected(x, "https://x.com/account/access")
    assert objected(x, "https://x.com/home", "We noticed unusual activity")
    assert objected(x, "https://x.com/home", "", status=403)
    assert objected(x, "https://x.com/home", "", status=429)
    assert objected(gh, "https://github.com/sessions/verified-device")
    # Sign-in pages pause: a sign-in expires on its own.
    assert not objected(x, "https://x.com/i/flow/login")
    assert not objected(gh, "https://github.com/login?return_to=%2F")
    assert not objected(x, "https://x.com/home", "an ordinary timeline")
    # An address nobody classified fails closed.
    raw = _raw()
    raw["stops"]["sign_in_url_contains"] = []
    bare = feeds_config.parse(raw)
    assert guard.objection(bare, guard.challenge(x, "https://x.com/i/flow/login", ""), 200)


def test_every_sign_in_address_is_one_some_platform_watches_for():
    # A listed address no platform's challenge list holds can never match, so a
    # typo there would silently leave a real sign-in page counted as objecting.
    cfg = _cfg()
    watched = {u for p in cfg.platforms.values() for u in p.challenge_urls}
    for s in cfg.sign_in_url_contains:
        assert any(s in u for u in watched), s


def test_an_objection_switches_off_and_only_the_team_turns_it_back_on():
    cfg = _cfg()
    st = PlatformState()
    st.add_session("x-1", _at(8), "challenge")
    st.stop("page says 'your account is locked'", "x-1", _at(8, 5), objection=True)
    out = guard.refusals(cfg, cfg.platforms["x"], st, _at(10, day=17))
    assert any(r.startswith("SWITCHED OFF") for r in out)
    assert not any(r.startswith("paused") for r in out)
    with pytest.raises(StateError, match="resume cannot lift an objection"):
        st.resume("checked it", _at(9, day=17), halt_after=2, halt_window_days=7, after_halt=True)
    assert st.switched_off is not None and st.paused is not None

    raw = _raw()
    raw["stops"]["objections_cleared"] = ["x-1"]
    raw["platforms"]["x"].update({"account_label": "trial-x-1", "seed_list": str(_SEED)})
    agreed = feeds_config.parse(raw)
    out = guard.refusals(agreed, agreed.platforms["x"], st, _at(10, day=17))
    assert not any(r.startswith("SWITCHED OFF") for r in out)
    assert any(r.startswith("paused since") for r in out)  # still a person's resume
    st.resume(
        "team agreed in the contract",
        _at(9, day=17),
        halt_after=2,
        halt_window_days=7,
        after_halt=False,
        objections_cleared=agreed.objections_cleared,
    )
    assert st.switched_off is None and st.paused is None
    assert st.resumes[-1]["objection_cleared"] == "x-1"


def test_switched_off_survives_a_save_and_an_old_state_reads_as_never_objected(tmp_path):
    st = PlatformState()
    st.stop("the feed address answered HTTP 403", "x-1", _at(8), objection=True)
    save_state("x", tmp_path, st)
    assert load_state("x", tmp_path).switched_off["session_id"] == "x-1"
    old = {"sessions": [], "paused": None, "stops": [], "resumes": []}
    (tmp_path / "state" / "reddit.json").write_text(json.dumps(old), encoding="utf-8")
    assert load_state("reddit", tmp_path).switched_off is None


def test_the_stops_section_needs_its_sign_in_list_and_cleared_list():
    raw = _raw()
    del raw["stops"]["sign_in_url_contains"]
    raw["stops"]["objections_cleared"] = [""]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = "\n".join(e.value.problems)
    assert "stops.sign_in_url_contains: missing" in joined
    assert "stops.objections_cleared: must be a list of session ids" in joined


def test_data_dir_is_required_and_never_inside_a_repository(monkeypatch, tmp_path):
    # Not the real .env: a developer's BROWSER_FEEDS_DIR there must not decide this.
    monkeypatch.setattr("collect.config.settings", lambda: None)
    monkeypatch.delenv("BROWSER_FEEDS_DIR", raising=False)
    with pytest.raises(StateError, match="not set"):
        data_dir()
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("BROWSER_FEEDS_DIR", str(repo / "feeds"))
    with pytest.raises(StateError, match="inside the repository"):
        data_dir()
    monkeypatch.setenv("BROWSER_FEEDS_DIR", str(tmp_path / "outside"))
    assert data_dir() == (tmp_path / "outside").resolve()


# ── parsers ──────────────────────────────────────────────────────────────


def _x_post(handle, pid, *, ad=False, context=False, text=None, lang="en"):
    ts = (
        ""
        if ad
        else f'<a href="/{handle}/status/{pid}"><time datetime="2026-12-09T10:00:00Z">1h</time></a>'
    )
    other = f'<a href="/{handle}/status/{pid}/analytics">stats</a>' if ad else ""
    label = "<span>Ad</span>" if ad else ""
    ctx = '<div data-testid="socialContext">someone reposted</div>' if context else ""
    body = (
        f'<div data-testid="tweetText" lang="{lang}"><span>{text}</span></div>'
        if text is not None
        else ""
    )
    return (
        f'<article data-testid="tweet">{ctx}<a href="/{handle}">{handle}</a>'
        f"{ts}{other}{label}{body}<svg><path d='M0 0'/></svg></article>"
    )


def test_x_parser_reads_media_cut_text_and_quotes():
    head = '<a href="/a/status/{pid}"><time datetime="2026-12-09T10:00:00Z">1h</time></a>'
    name = '<div data-testid="User-Name">a</div>'
    photo = '<div data-testid="tweetPhoto"><img src="https://pbs.twimg.com/media/{n}"></div>'
    video = (
        '<div data-testid="tweetPhoto"><div data-testid="videoComponent">'
        '<img src="https://pbs.twimg.com/amplify_video_thumb/1"></div></div>'
    )
    card_video = '<div data-testid="card.wrapper"><div data-testid="videoComponent"></div></div>'
    more = '<button data-testid="tweet-text-show-more-link">Show more</button>'
    quote = '<div><div data-testid="User-Name">b</div><div data-testid="tweetText">q</div></div>'

    def art(pid, *parts):
        body = '<div data-testid="tweetText">words</div>'
        inner = name + head.format(pid=pid) + body + "".join(parts)
        return f'<article data-testid="tweet">{inner}</article>'

    html = (
        art("1", photo.format(n="p1"), photo.format(n="p2"), photo.format(n="p1"))
        + art("2", video, more)
        + art("3", card_video, quote)
        + art("4")
    )
    p1, p2, p3, p4 = parse_x(html)
    assert p1.media == {
        "photos": 2,
        # in the page's order: the first is the one pictures.py reads
        "photo_links": ["https://pbs.twimg.com/media/p1", "https://pbs.twimg.com/media/p2"],
        "videos": 0,
        "card": False,
        "x_article": False,
    }
    assert p2.media["photo_links"] == []  # a video's poster frame is not a picture
    assert p2.media["videos"] == 1 and p2.media["photos"] == 0 and p2.truncated is True
    assert p3.media["videos"] == 1 and p3.media["card"] is True and p3.quoted is True
    assert p4.truncated is False and p4.quoted is False
    assert detail.post_format(p4.as_dict()) == "text"
    assert [detail.post_format(p.as_dict()) for p in (p1, p2, p3)] == ["photo", "video", "video"]


def test_an_expanded_post_replaces_its_preview_and_stays_whole_on_re_read():
    more = '<button data-testid="tweet-text-show-more-link">Show more</button>'
    cut = _x_post("a", "1", text="the start").replace("</article>", more + "</article>")
    feed = Feed("x", 40)
    feed.add_snapshot(cut + _x_post("b", "2", text="other"), 0)
    assert feed.posts[0]["truncated"] is True and feed.posts[0]["expanded"] is False
    whole = _x_post("a", "1", text="the start and the whole rest of it")
    assert feed.replace_expanded("2", whole) is None  # not that post: nothing changes
    new = feed.replace_expanded("1", whole.replace("</article>", more + "</article>"))
    assert new["text"] == "the start and the whole rest of it"
    assert new["expanded"] is True and new["truncated"] is False  # even if the button stayed
    assert (new["position"], new["first_snapshot"]) == (1, 0)
    again = Feed.from_compact("x", feed.compact(), 40)
    assert again.posts == feed.posts


def test_expand_is_refused_where_show_more_is_not_read():
    raw = _raw()
    raw["platforms"]["reddit"]["expand"]["enabled"] = True
    raw["platforms"]["x"]["expand"]["tiers"] = ["1", "2"]  # removed with the tiers
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "reddit.expand.enabled" in joined and "x.expand.tiers: removed" in joined
    x = feeds_config.load().platforms["x"].expand
    assert x.enabled and x.pause_seconds.min > 0 and x.max_per_session >= 0


def test_x_parser_reads_text_time_and_language():
    html = _x_post("a", "1", text="Hello <b>there</b>") + _x_post("b", "2", text=":)", lang="zxx")
    html += _x_post("c", "3")  # a bare picture: no text element
    p1, p2, p3 = parse_x(html)
    assert p1.text == "Hello there" and p1.lang == "en"
    assert p1.created_at == "2026-12-09T10:00:00Z"
    assert p2.lang is None  # X's "no language" code is not a language
    assert p3.text == ""  # the page showed no words; None means "not read"


def test_x_parser_reads_ids_authors_ads_and_context():
    html = (
        "<main>"
        + _x_post("alpha", "111", context=True)
        + _x_post("brand", "222", ad=True)
        + "</main>"
    )
    posts = parse_x(html)
    assert [p.post_id for p in posts] == ["111", "222"]
    assert (
        posts[0].author == "alpha"
        and posts[0].promoted is False
        and posts[0].social_context is True
    )
    assert posts[1].promoted is True and posts[1].url == "https://x.com/brand/status/222"


def test_x_parser_says_unknown_rather_than_not_an_ad():
    # No timestamp and no "Ad" label: the page did not say, so neither do we (rule 6).
    html = '<article data-testid="tweet"><a href="/gamma/status/333/photo/1">p</a></article>'
    assert parse_x(html)[0].promoted is None


def test_x_quoted_post_does_not_replace_the_post_itself():
    # The timestamp link is the post's own; a quoted post's link comes later.
    html = (
        '<article data-testid="tweet"><a href="/outer/status/1"><time>1h</time></a>'
        '<div><a href="/inner/status/2">quoted</a></div></article>'
    )
    assert parse_x(html)[0].post_id == "1"


# X's second markup (2026-12-10): plain <article>s, time as text, nested
# articles for reposts and quotes, and ads with no status link. Built from the
# structure of that day's kept page, with invented words.


def _x2(handle, pid, *, text="words", when="7h", bar=None, extra="", inner=""):
    status = f'<a href="/{handle}/status/{pid}">{when}</a>' if pid else ""
    body = f'<div dir="auto" lang="en"><span>{text}</span>{extra}</div>' if text is not None else ""
    group = f'<div role="group" aria-label="{bar}"></div>' if bar else ""
    return (
        f'<article class="flex flex-col gap-1"><a href="/{handle}"><img alt="@{handle}" '
        f'src="https://pbs.twimg.com/profile_images/1/a_normal.jpg"></a>'
        f"{status}{body}{inner}{group}</article>"
    )


def test_x_second_markup_reads_a_post_its_time_text_and_no_machine_time():
    (p,) = parse_x(_x2("alpha", "11", text="Hello <b>there</b>", bar="2 replies, 30 likes"))
    assert (p.post_id, p.author, p.url) == ("11", "alpha", "https://x.com/alpha/status/11")
    assert p.text == "Hello there" and p.lang == "en"
    assert p.time_text == "7h" and p.created_at is None  # text only: no time is made up
    assert p.promoted is False and p.social_context is False and p.quoted is False
    # The label never names views in this markup: unknown, never 0.
    assert p.engagement == {"replies": 2, "reposts": 0, "likes": 30, "bookmarks": 0, "views": None}
    assert p.media["x_article"] is None  # its marker has not been seen


def test_x_second_markup_a_repost_is_the_post_it_holds_once():
    post = _x2("author", "22", bar="1 reply, 5 likes")
    wrapper = f'<article><div><a href="/someone">Someone reposted</a></div>{post}</article>'
    (p,) = parse_x(wrapper + _x2("other", "33"))[:1]
    assert (p.post_id, p.author, p.social_context) == ("22", "author", True)
    assert p.engagement["likes"] == 5
    assert [q.post_id for q in parse_x(wrapper)] == ["22"]  # the nested article is not read twice


def test_x_second_markup_a_quoted_post_is_marked_and_does_not_replace_the_post():
    quoted = _x2("q", "2", text="quoted words", when="Dec 9")
    html = _x2("outer", "1", bar="3 likes", inner=quoted)
    (p,) = parse_x(html)
    assert p.post_id == "1" and p.quoted is True and p.text == "words"
    assert p.time_text == "7h"
    # The quoted post's words are kept beside the post's own, and Jev sees both.
    assert p.quoted_post == {
        "author": "q",
        "url": "https://x.com/q/status/2",
        "text": "quoted words",
        "translated_from": None,
    }
    assert jev.state_of(p.as_dict())["quoted_post"] == {"author": "q", "text": "quoted words"}
    (plain,) = parse_x(_x2("solo", "3"))
    assert plain.quoted_post is None and "quoted_post" not in jev.state_of(plain.as_dict())


def _translated(handle, pid, words, language="French"):
    # 2026-12-11: X's translation sits in a div[dir=auto] with no lang, after
    # a "Translated from <language>" line; the name line is a bare div[dir=auto].
    return (
        f'<article><div dir="auto">Someone</div><a href="/{handle}">@{handle}</a>'
        f'<a href="/{handle}/status/{pid}">7h</a>'
        f"<div><span>Translated from {language}</span><button><span>Show original</span>"
        f'</button></div><div dir="auto"><span>{words}</span></div></article>'
    )


def test_x_second_markup_reads_a_translated_post_and_says_it_is_one():
    (p,) = parse_x(_translated("tr", "5", "Words X translated"))
    assert p.text == "Words X translated" and p.lang is None
    assert p.platform_labels == ["Translated from French"]
    assert parse_x(_x2("plain", "6"))[0].platform_labels == []
    # A translated quoted post is read the same way.
    outer = _x2(
        "outer", "7", text="my comment", inner=_translated("inner", "8", "Their words", "Japanese")
    )
    q = parse_x(outer)[0].quoted_post
    assert q["text"] == "Their words" and q["translated_from"] == "Translated from Japanese"


def test_x_first_markup_keeps_quoted_words_apart_from_the_post_own():
    def name(display, handle, link=True):
        a = f'<a href="/{handle}">@{handle}</a>' if link else f"<span>@{handle}</span>"
        return f'<div data-testid="User-Name"><span>{display}</span>{a}</div>'

    def words(t):
        return f'<div data-testid="tweetText" lang="en">{t}</div>'

    head = '<article data-testid="tweet"><a href="/me/status/1"><time datetime="x">1h</time></a>'
    both = head + name("Me", "me") + words("mine") + name("You", "you", False) + words("yours")
    p = parse_x(both + "</article>")[0]
    assert p.text == "mine" and p.quoted is True
    assert p.quoted_post == {
        "author": "you",
        "url": None,
        "text": "yours",
        "translated_from": None,
    }
    # A wordless post quoting one with words: the words are the quoted post's.
    bare = head + name("Me", "me") + name("You", "you", False) + words("yours")
    p = parse_x(bare + "</article>")[0]
    assert p.text == "" and p.quoted_post["text"] == "yours"


def test_x_second_markup_reads_show_more_media_and_the_seek_slider_is_not_counts():
    more = '<button type="button" lang="en">Show more</button>'
    media = (
        '<img src="https://pbs.twimg.com/media/A1?format=jpg">'
        '<img src="https://pbs.twimg.com/media/A1?format=jpg">'
        '<video poster="https://pbs.twimg.com/amplify_video_thumb/9/img/v.jpg"></video>'
        '<img alt="Video thumbnail" src="https://pbs.twimg.com/amplify_video_thumb/9/img/v.jpg">'
        '<a href="https://t.co/x"><img src="https://pbs.twimg.com/card_img/5/c?format=jpg"></a>'
        '<div role="group" aria-label="Seek slider"></div>'
    )
    (p,) = parse_x(_x2("a", "1", text="the start", extra=more, inner=media, bar="4 likes"))
    assert p.text == "the start"  # the button's words are not the post's
    assert p.truncated is True and p.expanded is False
    assert p.media == {
        "photos": 1,
        "photo_links": ["https://pbs.twimg.com/media/A1?format=jpg"],
        "videos": 1,
        "card": True,
        "x_article": None,
    }
    assert p.engagement["likes"] == 4
    (q,) = parse_x(_x2("a", "2", inner='<div role="group" aria-label="Seek slider"></div>'))
    assert q.engagement is None  # only a video's slider: no counts were read


def test_x_second_markup_keeps_an_ad_under_a_stable_id():
    label = '<a href="https://shop.example/p?utm_medium=paid"><div>Ad from shop.example</div></a>'
    ad = _x2("brand", None, text="Buy the thing", inner=label, bar="5 likes")
    (p,) = parse_x(ad)
    assert p.promoted is True and p.author == "brand" and p.url == "https://x.com/brand"
    assert p.post_id.startswith("ad-") and p.time_text is None
    assert parse_x(ad)[0].post_id == p.post_id  # the same ad gives the same id
    assert parse_x(_x2("brand", None, text="Another"))[:1] == []  # no link, no label: not a post


def test_x_second_markup_survives_the_kept_copy_and_an_expand():
    more = '<button type="button">Show more</button>'
    cut = _x2("a", "1", text="the start", extra=more)
    wrapper = f'<article><a href="/s">S reposted</a>{_x2("b", "2")}</article>'
    feed = Feed("x", 40)
    feed.add_snapshot(cut + wrapper, 0)
    assert [p["post_id"] for p in feed.posts] == ["1", "2"]
    new = feed.replace_expanded("1", _x2("a", "1", text="the start and the rest"))
    assert new["text"] == "the start and the rest" and new["expanded"] is True
    again = Feed.from_compact("x", feed.compact(), 40)
    assert again.posts == feed.posts


def test_reddit_parser_reads_posts_and_ad_posts():
    html = (
        '<shreddit-post id="t3_abc" permalink="/r/LocalLLaMA/comments/abc/x/" author="u1" '
        'subreddit-prefixed-name="r/LocalLLaMA" post-type="text"></shreddit-post>'
        '<shreddit-ad-post id="t3_ad1" content-href="https://example.com/landing"></shreddit-ad-post>'
        '<shreddit-post permalink="/r/x/comments/noid/"></shreddit-post>'
    )
    posts = parse_reddit(html)
    assert [p.post_id for p in posts] == ["t3_abc", "t3_ad1"]
    assert posts[0].text == ""
    assert posts[0].url == "https://www.reddit.com/r/LocalLLaMA/comments/abc/x/"
    assert posts[0].community == "r/LocalLLaMA" and posts[0].promoted is False
    assert posts[1].promoted is True


def _old_thing(fullname, *, domain="self.LocalLLaMA", promoted="false", body=None, gallery="false"):
    md = f'<div class="expando"><div class="md"><p>{body}</p></div></div>' if body else ""
    collapsed = '<div class="expando" style="display: none"></div>' if not body else ""
    return (
        f'<div class="thing link" data-fullname="{fullname}" data-type="link" '
        f'data-author="someone" data-subreddit-prefixed="r/LocalLLaMA" '
        f'data-permalink="/r/LocalLLaMA/comments/{fullname[3:]}/a_title/" '
        f'data-domain="{domain}" data-is-gallery="{gallery}" data-score="12" '
        f'data-comments-count="3" data-promoted="{promoted}">'
        f'<a class="title" href="/r/x">A made-up title</a>'
        f'<p class="tagline">submitted <time datetime="2026-12-10T02:06:53+00:00">8h</time></p>'
        f"{md}{collapsed}</div>"
    )


def test_reddit_old_layout_is_read_from_its_attributes():
    # Reddit serves its old page for r/a+b+c (2026-12-10: 25 posts there, read
    # as 0 by the new layout's selector, which halted Reddit).
    html = (
        _old_thing("t3_aa1")
        + _old_thing("t3_aa2", body="the whole body")
        + _old_thing("t3_aa3", domain="v.redd.it")
        + _old_thing("t3_aa4", domain="example.com", promoted="true")
        + _old_thing("t3_aa5", domain="reddit.com", gallery="true")
        + '<div class="thing" data-type="comment" data-fullname="t1_c1"></div>'
    )
    p1, p2, p3, p4, p5 = parse_reddit(html)
    assert (p1.post_id, p1.author, p1.community) == ("t3_aa1", "someone", "r/LocalLLaMA")
    assert p1.url == "https://www.reddit.com/r/LocalLLaMA/comments/aa1/a_title/"
    assert p1.created_at == "2026-12-10T02:06:53+00:00"
    assert p1.engagement == {"score": 12, "comments": 3}
    # A self post's body is behind the collapsed expando: title only, cut short.
    assert p1.text == "A made-up title" and p1.kind == "text" and p1.truncated is True
    assert p2.text == "A made-up title\nthe whole body" and p2.truncated is None
    assert [p.kind for p in (p3, p4, p5)] == ["video", "link", "gallery"]
    assert p4.promoted is True and p1.promoted is False
    assert p3.truncated is None  # not a self post: nothing was cut


def _dd_card(
    pid,
    *,
    action="Read post",
    by='<a href="https://daily.dev/sources/somepub"></a>',
    summary="",
    counts=("12", "3", "4.3K"),
):
    up, com, imp = counts

    def count(what, shown):
        lab = f'<label for="post-{pid}-{what}-btn"><span>{shown}</span></label>' if shown else ""
        return f'<button aria-label="x" id="post-{pid}-{what}-btn"></button>{lab}'

    return (
        '<article data-feed-item="true">'
        f'<a aria-label="A made-up title" href="/posts/a-title-{pid.lower()}"></a>'
        f'{by}<a href="https://api.daily.dev/r/{pid}"><span>{action}</span></a>'
        f"<h3>A made-up title</h3><div>#llm</div>"
        f'<time datetime="2026-12-05T07:55:02.986Z">Dec 05</time>'
        f"{f'<p>{summary}</p>' if summary else ''}"
        f"{count('upvote', up)}{count('comment', com)}{count('impressions', imp)}</article>"
    )


def _ss_buttons(like="", comment="", restack=""):
    return (
        f'<button aria-label="Like">{like}</button><button aria-label="Comment">{comment}</button>'
        f'<button aria-label="Restack">{restack}</button>'
    )


def test_substack_reads_notes_posts_and_chats_and_skips_suggestions():
    # Made-up items in the shape of substack-20261211T083937's page.
    note = (
        '<div role="article" aria-label="Note">'
        '<a href="https://substack.com/@someone">Some One</a>'
        '<a href="/@someone/note/c-123" title="25 Nov 2026, 9:43 am">25 Nov</a>'
        '<div class="feedCommentBody-AbC1"><p>First line</p><p>Second line</p>'
        "<a>See more</a></div>"
        '<img src="https://substackcdn.com/image/fetch/$s_!a!,w_36,h_36,c_fill,f_auto/x">'
        '<img src="https://substackcdn.com/image/fetch/$s_!b!,w_800,c_limit,f_auto/y">'
        + _ss_buttons("248", "10K", "")
        + "</div>"
    )
    post = (
        '<div role="article" aria-label="Post">'
        '<a href="https://substack.com/@writer">Writer</a>'
        '<a title="14 Oct 2026, 8:10 pm">14 Oct</a>'
        '<a href="https://pub.substack.com/p/a-made-up-post?utm_source=x">'
        "<div>A Publication</div><div>A made-up title</div><div>Its subtitle</div></a>"
        "<button><div>Fully AI-assisted text</div></button>"
        + _ss_buttons("12", "3", "1")
        + "</div>"
    )
    people = '<div role="article"><a href="https://substack.com/@x">X</a> People to follow</div>'
    chat = (
        '<div role="article" aria-label="Chat"><a href="/chat/42">A chat</a>'
        '<a href="https://substack.com/@host">Host</a>'
        '<div class="body-Zz9"><div>Words of the chat post</div>'
        "<button>See more</button></div></div>"
    )
    p1, p2, p3 = parse_substack(note + post + people + chat)
    assert (p1.kind, p1.post_id, p1.author, p1.community) == ("note", "c-123", "someone", None)
    assert p1.url == "https://substack.com/@someone/note/c-123"
    assert p1.text == "First line\nSecond line" and p1.truncated is True
    # The page's absolute time is kept as printed; no offset is guessed.
    assert p1.time_text == "25 Nov 2026, 9:43 am" and p1.created_at is None
    # A content picture is served c_limit, an avatar c_fill.
    assert p1.media["photos"] == 1
    # A rounded count is no number, and kept as printed; an empty one is None.
    assert p1.engagement["likes"] == 248 and p1.engagement["comments"] is None
    assert p1.engagement["comments_shown"] == "10K" and p1.engagement["restacks"] is None
    assert (p2.kind, p2.community, p2.author) == ("post", "pub.substack.com", "writer")
    assert p2.url == p2.post_id == "https://pub.substack.com/p/a-made-up-post"
    assert p2.text == "A made-up title\nIts subtitle" and p2.truncated is True
    assert p2.platform_labels == ["Fully AI-assisted text"] and p2.media["card"] is True
    assert (
        p3.kind == "chat"
        and p3.post_id.startswith("chat-")
        and p3.url == "https://substack.com/chat/42"
    )
    assert p3.text == "Words of the chat post" and p3.truncated is True
    assert review.account_of("substack", p2.as_dict()) == "pub.substack.com"
    assert review.account_of("substack", p1.as_dict()) == "@someone"


def test_github_reads_pull_requests_and_nested_trending_cards():
    def card(card_type, resource_type, rid, body):
        view = json.dumps(
            {
                "payload": {
                    "feed_card": {
                        "card_type": card_type,
                        "resource_type": resource_type,
                        "resource_id": rid,
                    }
                }
            }
        )
        return (
            f"<article class=\"js-feed-item-component\" data-hydro-view='{view}'>{body}</article>"
        )

    def link(target, href, text=""):
        click = json.dumps({"payload": {"click_target": target}})
        return f"<a href=\"{href}\" data-hydro-click='{click}'>{text}</a>"

    pr = card(
        "MERGED_PULL_REQUEST",
        "PULL_REQUEST",
        5766838256,
        link("feed_user_link", "/someone", "someone")
        + link("repository_link", "/someone/tool", "someone/tool")
        + '<relative-time datetime="2026-12-10T18:37:08-08:00"></relative-time>'
        + '<a href="/someone/tool/pull/7">Make the thing better #7</a>'
        + '<section class="comment-body">What changed, in words.</section>'
        + '<a href="/someone/tool/pull/7">Read more</a>'
        + '<a href="/someone/tool/pull/7">4 comments</a>',
    )
    inner = card(
        "TRENDING_REPOSITORY",
        "REPO",
        2,
        link("repository_link", "/org2/repo2", "org2/repo2")
        + '<div class="pt-2"><div>Second description, cut…</div></div>'
        + '<a href="/org2/repo2/stargazers" aria-label="21988 stargazers">22k</a>',
    )
    outer = card(
        "TRENDING_REPOSITORY",
        "REPO",
        1,
        link("repository_link", "/org1/repo1", "org1/repo1")
        + '<div class="pt-2"><div>First description</div></div>'
        + '<a href="/org1/repo1/stargazers" aria-label="3935 stargazers">3.9k</a>'
        + inner,
    )
    p1, p2, p3 = parse_github(pr + outer)
    assert p1.post_id == "merged_pull_request-pull_request-5766838256"
    assert (p1.author, p1.community, p1.kind) == ("someone", "someone/tool", "merged_pull_request")
    assert p1.url == "https://github.com/someone/tool/pull/7"
    assert p1.text == "Make the thing better #7\nWhat changed, in words." and p1.truncated is True
    assert p1.created_at == "2026-12-10T18:37:08-08:00"
    assert p1.engagement == {"stars": None, "comments": 4}
    # The outer trending card is read without the card it holds.
    assert (p2.community, p2.author, p2.text) == (
        "org1/repo1",
        "org1",
        "org1/repo1\nFirst description",
    )
    assert p2.engagement == {"stars": 3935, "comments": None} and p2.truncated is False
    assert p2.created_at is None
    assert (p3.community, p3.engagement["stars"], p3.truncated) == ("org2/repo2", 21988, True)
    assert review.account_of("github", p2.as_dict()) == "@org1"


def test_dailydev_keeps_tags_their_hidden_count_and_the_must_read_label():
    # 2026-12-11's cards: tags are divs printing "#word", "+N" stands for those
    # that did not fit, and "Must-read" is a chip.
    card = _dd_card("TaG123abc").replace(
        "<div>#llm</div>",
        '<span class="breaking-news-chip-fill"><span></span>Must-read</span>'
        "<div>#local-ai</div><div>#opencode</div><div>+2</div>",
    )
    (p,) = parse_dailydev(card)
    assert p.tags == ["#local-ai", "#opencode"] and p.tags_more == 2
    assert p.platform_labels == ["Must-read"]
    assert jev.state_of(p.as_dict())["tags"] == ["#local-ai", "#opencode"]
    (plain,) = parse_dailydev(_dd_card("NoMore123"))
    assert plain.tags == ["#llm"] and plain.tags_more == 0 and plain.platform_labels == []
    # Read on no other platform: absent, never "none".
    assert parse_x(_x2("solo", "3"))[0].tags is None


def test_dailydev_reads_cards_ads_and_skips_the_happening_now_box():
    zw = "\u200b"
    ad = (
        "<article><div>Buy our made-up tool</div>"
        f"<span>P{zw}r</span><span>o{zw}m</span><span>oted {zw}by Ac</span><span>me</span>"
        '<a href="https://api.daily.dev/v2/c?id=tracking"></a>'
        "<span>Advertise here</span></article>"
    )
    box = (
        "<article><div>Happening Now</div><div>A headline</div>"
        "<time datetime='x'>1h</time></article>"
    )
    html = (
        _dd_card("AbC123xyz", summary="A short summary of the article.")
        + ad
        + box
        + _dd_card(
            "ViD000aaa",
            action="Watch video",
            by='<a href="https://daily.dev/someone"></a>',
            counts=("6", None, "68K"),
        )
    )
    p1, p2, p3 = parse_dailydev(html)
    assert (p1.post_id, p1.kind, p1.community, p1.author) == (
        "AbC123xyz",
        "article",
        "sources/somepub",
        None,
    )
    assert p1.url == "https://daily.dev/posts/a-title-abc123xyz"
    assert p1.text == "A made-up title\nA short summary of the article."
    assert p1.created_at == "2026-12-05T07:55:02.986Z" and p1.promoted is False
    # A card: the article is elsewhere, so the words are a lower bound.
    assert p1.truncated is True and p1.media["card"] is True and p1.media["photos"] == 0
    # Rounded impressions stay as printed; they are never made a count.
    assert p1.engagement == {"upvotes": 12, "comments": 3, "impressions_shown": "4.3K"}
    # The ad: its label is broken into pieces and zero-width spaces.
    assert p2.promoted is True and p2.author == "Acme" and p2.text == "Buy our made-up tool"
    assert p2.post_id.startswith("ad-") and p2.url == "https://daily.dev/"  # never the click link
    assert (p3.kind, p3.author, p3.media["videos"]) == ("video", "someone", 1)
    assert p3.engagement["comments"] is None  # no label: not read, never 0
    assert review.account_of("dailydev", p1.as_dict()) == "sources/somepub"
    assert review.account_of("dailydev", p3.as_dict()) == "@someone"


def test_reddit_text_is_title_then_body():
    html = (
        '<shreddit-post id="t3_t" permalink="/r/a/comments/t/" post-title=" A title ">'
        '<div slot="text-body"><p>first</p><p>second</p></div></shreddit-post>'
    )
    assert parse_reddit(html)[0].text == "A title\nfirst second"


def test_feed_positions_are_first_seen_order_across_snapshots():
    feed = Feed("x", 40)
    s0 = _x_post("a", "1") + _x_post("b", "2")
    s1 = _x_post("b", "2") + _x_post("c", "3")  # post 1 scrolled out of the page
    assert feed.add_snapshot(s0, 0) == 2
    assert feed.add_snapshot(s1, 1) == 1
    assert [(p["position"], p["post_id"], p["first_snapshot"]) for p in feed.posts] == [
        (1, "1", 0),
        (2, "2", 0),
        (3, "3", 1),
    ]


def test_feed_stops_at_its_limit():
    feed = Feed("x", 2)
    assert feed.add_snapshot(_x_post("a", "1") + _x_post("b", "2") + _x_post("c", "3"), 0) == 2
    assert feed.full and feed.add_snapshot(_x_post("d", "4"), 1) == 0
    assert [p["post_id"] for p in feed.posts] == ["1", "2"]


def test_the_kept_copy_reads_back_to_the_same_posts_and_is_deterministic():
    feed = Feed("x", 40)
    feed.add_snapshot(_x_post("a", "1", text="one") + _x_post("b", "2", text="two"), 0)
    feed.add_snapshot(_x_post("b", "2", text="two") + _x_post("c", "3", text="three"), 3)
    data = feed.compact()
    assert data == feed.compact()  # no gzip timestamp
    assert b"<svg" not in gzip.decompress(data)  # icons are not kept
    again = Feed.from_compact("x", data, 40)
    assert again.posts == feed.posts  # positions and first_snapshot included


# ── selection in the feed, makers, detail ────────────────────────────────


def _post(pid, text, promoted=False):
    return {
        "platform": "x",
        "post_id": pid,
        "url": f"https://x.com/a/status/{pid}",
        "text": text,
        "created_at": "2026-12-09T10:00:00Z",
        "lang": "en",
        "promoted": promoted,
    }


def _by(handle, text):
    return {**_post("9", text), "author": handle}


def test_the_kept_maker_list_reads_handles_as_x_compares_them(tmp_path):
    f = tmp_path / "makers.txt"
    f.write_text("# ruled by hand\n@GoogleDeepMind  # a lab\n", encoding="utf-8")
    assert makers.read_maker_list(str(f)) == (frozenset({"@googledeepmind"}), True)
    assert makers.read_maker_list(str(tmp_path / "none.txt")) == (frozenset(), False)
    assert makers.read_maker_list("") == (frozenset(), False)


def test_a_listed_makers_post_is_read_as_promotional(tmp_path):
    f = tmp_path / "makers.txt"
    f.write_text("@ValsAI\n", encoding="utf-8")
    raw = _raw()
    raw["platforms"]["x"]["maker_list"] = str(f)
    cfg = feeds_config.parse(raw)
    rec = {
        "session_id": "x-20261211T090000",
        "platform": "x",
        "started_at": "2026-12-11T09:00:00+05:30",
        "posts": [_by("ValsAI", _T1), {**_by("doctor", _T1), "post_id": "8"}],
    }
    selection.select_records(cfg, tmp_path, [rec], INPUTS)
    types = [p["selection"]["channel_type"] for p in rec["posts"]]
    assert types == ["official_company", None]


def test_selection_labels_every_organic_post_and_gives_it_its_detail(tmp_path):
    cfg = _cfg()
    rec = {
        "session_id": "x-20261211T090000",
        "platform": "x",
        "started_at": "2026-12-11T09:00:00+05:30",
        "posts": [
            _post("1", "How our hospital uses an AI model for radiology triage: 3 of 4 scans"),
            _post("2", "Hospital nurses strike over pay", promoted=None),
            _post("3", "AI for banks", promoted=True),
            _post("4", None),
        ],
    }
    others = selection.select_records(cfg, tmp_path, [rec], INPUTS)
    assert others == []
    s = rec["selection"]
    assert s["organic"] == 3 and s["selected"] + s["skipped"] == 3  # the ad is not organic
    assert "selection" not in rec["posts"][2]
    assert selection.status_of(rec["posts"][0]) in ("SELECTED", "SKIPPED")
    # The Industry AI tiers ride along as a recorded field: condition 8's count.
    assert [p["industry_tier"]["tier"] for p in rec["posts"]] == ["1", "0", "ad", None]
    assert rec["industry_tiers"]["condition8"] == 1 and rec["industry_tiers"]["organic"] == 2
    d = rec["posts"][0]["detail"]
    assert d["figures"] == 2 and d["words"] == 14
    assert d["age_hours"] == 41.5  # 2026-12-09 10:00Z to 2026-12-11 03:30Z
    assert "detail" not in rec["posts"][3]  # no text read: nothing to measure
    assert detail.of({"relevance": {"detail": {"words": 3}}}) == {"words": 3}  # older records


def test_registry_names_follow_the_lanes_rule():
    got = model_names.select(
        ["Anthropic: Claude Opus 5.6", "Meta: Muse Ember 1.1", "xAI: Grok", "o3", "GPT-5.2"]
    )
    # a short name needs 4+ characters and a digit, after "Provider: "
    assert got == ["Claude Opus 5.6", "GPT-5.2", "Muse Ember 1.1"]


def test_registry_names_reach_round_1_and_a_missing_file_refuses(tmp_path):
    p = tmp_path / "model-names.txt"
    raw = _raw()
    raw["selection"]["model_names_file"] = str(p)
    cfg = feeds_config.parse(raw)
    with pytest.raises(model_names.ModelNamesError, match="model-names"):
        selection.with_model_names(INPUTS, cfg)
    model_names.write(p, ["Muse Ember 1.1"], rows=3)
    got = selection.with_model_names(INPUTS, cfg)
    assert got["model_names"]["names"] == 1 and got["model_terms"]
    assert got["model_terms"] <= selection.round1_terms(got)
    p.write_text("# header only\n", encoding="utf-8")
    with pytest.raises(model_names.ModelNamesError, match="no names"):
        selection.with_model_names(INPUTS, cfg)


def test_the_importance_section_is_refused_and_retention_is_required():
    raw = _raw()
    raw["importance"] = {"weights": {}}
    raw["retention"]["clear_text_after_days"] = 0
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "importance: was removed" in joined and "clear_text_after_days" in joined


# ── retention and reparse ────────────────────────────────────────────────


def _record(root, started, texts, exchange=_EXCHANGE):
    feed = Feed("x", 40)
    feed.add_snapshot("".join(_x_post("a", str(i), text=t) for i, t in enumerate(texts)), 0)
    rec = {
        "session_id": f"x-{started:%Y%m%dT%H%M%S}",
        "platform": "x",
        "started_at": started.isoformat(),
        "parser_version": "old",
        "limits": {"posts_per_session": 40},
        "snapshots": [{"index": 0}],
        "posts": feed.posts,
    }
    cfg = _cfg()
    cfg = dataclasses.replace(
        cfg, selection=dataclasses.replace(cfg.selection, exchange_dir=str(exchange))
    )
    selection.select_session(rec, cfg, INPUTS, set())
    data = feed.compact()
    rec.update(
        posts_file=write_session_file(root, rec, ".posts.html.gz", data).name,
        posts_sha256=hashlib.sha256(data).hexdigest(),
        posts_bytes=len(data),
    )
    return write_session_record(root, rec)


def test_retention_clears_old_words_and_selections_words_and_keeps_the_status(tmp_path):
    now = datetime(2026, 12, 9, 12, tzinfo=TZ)
    ex = tmp_path / "exchange"
    old = _record(tmp_path, now - timedelta(days=31), ["AI model in hospitals"], ex)
    new = _record(tmp_path, now - timedelta(days=2), ["AI model in hospitals"], ex)
    label = json.loads(old.read_text(encoding="utf-8"))["posts"][0]["selection"]
    assert label["status"] in ("SELECTED", "SKIPPED") and label["reason"]
    assert (ex / old.stem).is_dir()  # its Round 3 request carries the post's words
    assert clear_old_text(tmp_path, 30, now, exchange_dir=str(ex)) == [old.stem]
    rec = json.loads(old.read_text(encoding="utf-8"))
    assert rec["posts"][0]["text"] is None and rec["text_cleared_at"]
    kept = rec["posts"][0]["selection"]
    assert kept["reason"] is None and kept["rationale"] is None  # may restate the post
    assert {k: v for k, v in kept.items() if k not in ("reason", "rationale")} == {
        k: v for k, v in label.items() if k not in ("reason", "rationale")
    }  # decided while the words were kept
    assert not (ex / old.stem).exists() and (ex / new.stem).is_dir()
    assert not old.with_suffix(".posts.html.gz").exists()
    assert new.with_suffix(".posts.html.gz").exists()
    assert clear_old_text(tmp_path, 30, now, exchange_dir=str(ex)) == []  # once only
    with pytest.raises(StateError, match="words cleared"):
        reparse(_cfg(), tmp_path, old, INPUTS)


def test_reparse_reads_the_kept_copy_and_selects_again(tmp_path):
    p = _record(tmp_path, datetime(2026, 12, 9, 11, tzinfo=TZ), ["a", "b"])
    before = json.loads(p.read_text(encoding="utf-8"))
    before["relevance"] = {"tiers": {"0": 2}}  # a session labelled with the tiers
    write_session_record(tmp_path, before)
    r = reparse(_cfg(), tmp_path, p, INPUTS)
    assert r["posts"] == 2 and not r["converted"] and r["duplicates_in_other_sessions"] == []
    rec = json.loads(p.read_text(encoding="utf-8"))
    assert rec["parser_version"] == PARSER_VERSION and "relevance" not in rec
    assert rec["selection"]["organic"] == 2 and rec["selection"]["skipped"] == 2


def test_reparse_refuses_a_kept_copy_that_does_not_match_its_hash(tmp_path):
    p = _record(tmp_path, datetime(2026, 12, 9, 11, tzinfo=TZ), ["a"])
    p.with_suffix(".posts.html.gz").write_bytes(gzip.compress(b"<section></section>"))
    with pytest.raises(StateError, match="does not match"):
        reparse(_cfg(), tmp_path, p, INPUTS)


def test_reparse_converts_a_raw_store_record_once(tmp_path):
    from collect.rawstore import RawStore

    store = RawStore(tmp_path / "raw", remote=None)
    refs = [
        store.put(_x_post("a", "1", text="one")).ref,
        store.put(_x_post("a", "1", text="one") + _x_post("b", "2", text="two")).ref,
    ]
    rec = {
        "session_id": "x-20261209T110945",
        "platform": "x",
        "started_at": "2026-12-09T11:09:45+05:30",
        "parser_version": "browser_feeds.parse/1",
        "limits": {"posts_per_session": 40},
        "snapshots": [{"index": i, "ref": ref} for i, ref in enumerate(refs)],
        "posts": [{"post_id": "1"}, {"post_id": "2"}],
    }
    p = write_session_record(tmp_path, rec)
    r = reparse(_cfg(), tmp_path, p, INPUTS)
    assert r["converted"] and r["posts"] == 2
    rec = json.loads(p.read_text(encoding="utf-8"))
    assert all("ref" not in s for s in rec["snapshots"])
    assert [x["first_snapshot"] for x in rec["posts"]] == [0, 1]
    assert not reparse(_cfg(), tmp_path, p, INPUTS)["converted"]  # second time: the kept copy


# ── review (step C) ──────────────────────────────────────────────────────

_T1 = "How our hospital uses an AI model to triage radiology scans for patients"
_T0 = "Hospital nurses strike over pay"


def _xp(handle, pid, text, promoted=False):
    return {
        **_post(pid, text, promoted),
        "author": handle,
        "url": f"https://x.com/{handle}/status/{pid}",
    }


def _label(rec, makers_=frozenset()):
    """Selection's labels, set by hand so a review test tests the review: _T0 and
    unread posts SKIPPED, every other organic post SELECTED (importance 70), as a
    model's reply would give them; an account in `makers_` is a maker's."""
    org = [p for p in rec["posts"] if selection.organic(p)]
    for p in org:
        st = "SKIPPED" if p.get("text") in (None, _T0) else "SELECTED"
        p["selection"] = {
            "status": st,
            "importance": 70.0 if st == "SELECTED" else 20.0,
            "reason": "r",
            "rationale": "x",
            "round1": {"score": 0.6, "status": st},
            "answered_by": "model",
            "breakdown": {},
            "trust_tag": "unknown",
            "channel_type": (
                "official_company" if review.account_of("x", p) in makers_ else None
            ),
        }
    sel = sum(1 for p in org if p["selection"]["status"] == "SELECTED")
    rec["selection"] = {
        "method": selection.METHOD,
        "prompt_sha256": selection.prompt_version(),
        "model_names": {"names": 0, "terms": 0, "read": None},
        "organic": len(org),
        "selected": sel,
        "skipped": len(org) - sel,
        "by": {"model": len(org)},
        "requests": {"written": 1, "answered": 1, "waiting": 0},
    }
    detail.label(rec)


def _session_rec(root, started, posts, makers_=frozenset()):
    for i, p in enumerate(posts, 1):
        p["position"] = i
    rec = {
        "session_id": f"x-{started:%Y%m%dT%H%M%S}",
        "platform": "x",
        "started_at": started.isoformat(),
        "posts": posts,
    }
    _label(rec, makers_)
    write_session_record(root, rec)
    return rec


def _review_cfg(tmp_path, **review_overrides):
    seed = tmp_path / "seed.txt"
    seed.write_text("@Followed_Quiet\n@followed_rare\n@never_seen\n", encoding="utf-8")
    raw = _raw()
    raw["platforms"]["x"].update({"account_label": "trial-x-1", "seed_list": str(seed)})
    raw["review"].update(review_overrides)
    return feeds_config.parse(raw)


def test_review_lists_follow_unfollow_and_not_interested(tmp_path):
    cfg = _review_cfg(tmp_path, unfollow_min_posts=3)
    _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("followed_quiet", str(i), _T0) for i in range(2)] + [_xp("Sector_AI", "10", _T1)],
    )
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 16, tzinfo=TZ),
        [
            _xp("FOLLOWED_QUIET", "3", _T0),  # handles compare without case, as X does
            _xp("followed_rare", "4", _T0),
            _xp("sector_ai", "11", _T1),
            _xp("brand", "12", _T1, promoted=True),  # an ad is never a candidate
            _xp("brand", "13", _T0, promoted=True),
        ],
    )
    rv = review.build(cfg, cfg.platforms["x"], tmp_path, rec)
    assert [r["account"] for r in rv["follow"]] == ["@sector_ai"]
    assert rv["follow"][0]["selected"] == 2 and rv["follow"][0]["sessions"] == 2
    assert [r["account"] for r in rv["unfollow"]] == ["@followed_quiet"]
    assert [r["account"] for r in rv["followed_too_few_posts"]] == ["@followed_rare"]
    assert [r["url"] for r in rv["bookmark"]] == ["https://x.com/sector_ai/status/11"]
    assert [r["position"] for r in rv["not_interested"]] == [1, 2]  # not the ad
    assert rv["basis"] == {
        "sessions": 2,
        "labelled_posts": 6,
        "accounts_seen": 3,
        "followed": 3,
        "followed_seen": 2,
    }


def test_the_review_page_carries_no_post_words_and_escapes(tmp_path):
    cfg = _review_cfg(tmp_path)
    rec = _session_rec(
        tmp_path, datetime(2026, 12, 9, 11, tzinfo=TZ), [_xp("a<b", "1", _T1)]
    )
    page = review.render(review.build(cfg, cfg.platforms["x"], tmp_path, rec))
    assert "radiology" not in page
    assert "@a&lt;b" in page and "@a<b" not in page
    assert review.write(
        tmp_path, rec, review.build(cfg, cfg.platforms["x"], tmp_path, rec)
    ).name == (f"{rec['session_id']}.review.html")


def test_a_maker_post_is_listed_apart_and_never_bookmarked_or_followed(tmp_path):
    cfg = _review_cfg(tmp_path, follow_min_selected_posts=1)
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("ValsAI", "1", _T1), _xp("doctor", "2", _T1)],
        makers_=frozenset({"@valsai"}),
    )
    rv = review.build(cfg, cfg.platforms["x"], tmp_path, rec)
    assert [r["account"] for r in rv["maker"]] == ["@valsai"]
    assert [r["account"] for r in rv["bookmark"]] == ["@doctor"]  # though both are SELECTED
    assert [r["account"] for r in rv["follow"]] == ["@doctor"]


def test_the_bookmark_list_is_the_most_important_selected_posts(tmp_path):
    cfg = _review_cfg(tmp_path, bookmark_max=2)
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", str(i), _T1) for i in range(1, 5)],
    )
    for p, imp in zip(rec["posts"], (40.0, 90.0, 60.0, 90.0), strict=True):
        p["selection"]["importance"] = imp
    rv = review.build(cfg, cfg.platforms["x"], tmp_path, rec)
    assert [r["position"] for r in rv["bookmark"]] == [2, 4]  # ties by position
    assert rv["selected_total"] == 4


def test_add_maker_appends_once(tmp_path):
    cfg = _review_cfg(tmp_path)
    raw = _raw()
    raw["platforms"]["x"].update(
        {
            "account_label": "t",
            "seed_list": str(_SEED),
            "maker_list": str(tmp_path / "m" / "makers.txt"),
        }
    )
    plat = feeds_config.parse(raw).platforms["x"]
    assert review.add_maker(plat, "@ValsAI", "tool account") is True
    assert review.add_maker(plat, "valsai", None) is False
    assert makers.read_maker_list(plat.maker_list)[0] == frozenset({"@valsai"})
    del cfg


# ── verdicts (useful / not useful) ───────────────────────────────────────


def test_a_verdict_is_recorded_by_position_and_a_typo_writes_nothing(tmp_path):
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", "100", _T1), _xp("b", "200", _T0)],
    )
    with pytest.raises(StateError, match="no post \\[3\\]"):
        verdicts.record(tmp_path, "x", rec, [1, 3], "useful", None, via="command")
    assert not verdicts.verdicts_path(tmp_path, "x").exists()
    with pytest.raises(StateError, match="verdict must be"):
        verdicts.record(tmp_path, "x", rec, [1], "meh", None, via="command")
    verdicts.record(tmp_path, "x", rec, [1], "not_useful", "first look", via="command")
    verdicts.record(tmp_path, "x", rec, [1], "useful", "changed my mind", via="command")
    got = verdicts.load(tmp_path, "x")
    assert got["100"]["verdict"] == "useful" and got["100"]["note"] == "changed my mind"
    verdicts.record(tmp_path, "x", rec, [1], "clear", "not mine", via="command")
    assert verdicts.load(tmp_path, "x") == {}  # taken back: not judged, history kept
    assert len(verdicts.verdicts_path(tmp_path, "x").read_text(encoding="utf-8").splitlines()) == 3


def test_measure_counts_useful_over_judged_per_signal(tmp_path):
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", "100", _T1), _xp("b", "200", _T0), _xp("c", "300", _T1)],
    )
    verdicts.record(tmp_path, "x", rec, [1], "useful", None, via="command")
    verdicts.record(tmp_path, "x", rec, [2, 3], "not_useful", None, via="command")
    with verdicts.verdicts_path(tmp_path, "x").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"post_id": "gone", "verdict": "useful"}) + "\n")
    m = verdicts.measure(review.records(tmp_path, "x"), verdicts.load(tmp_path, "x"))
    assert m["judged"] == 3 and m["unmatched"] == ["gone"]
    assert m["by_signal"]["status"] == {
        "SELECTED": {"useful": 1, "judged": 2},
        "SKIPPED": {"useful": 0, "judged": 1},
    }
    assert m["by_signal"]["decided_by"] == {"model": {"useful": 1, "judged": 3}}
    assert any("status" in line for line in verdicts.report_lines(m))


def test_the_review_page_lists_every_post_with_its_verdict(tmp_path):
    cfg = _review_cfg(tmp_path)
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", "100", _T1), _xp("brand", "200", _T1, promoted=True)],
    )
    verdicts.record(tmp_path, "x", rec, [1], "useful", None, via="command")
    rv = review.build(cfg, cfg.platforms["x"], tmp_path, rec)
    assert [(r["position"], r["verdict"]) for r in rv["all_posts"]] == [(1, "useful"), (2, None)]
    assert rv["judged_in_session"] == 1


def test_review_config_is_strict():
    raw = _raw()
    raw["review"]["bookmark_tiers"] = ["1"]  # a contract from before 12-11
    raw["review"]["follow_min_selected_posts"] = 0
    del raw["review"]["unfollow_min_posts"]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "review.bookmark_tiers: removed with the tiers" in joined
    assert "review.unfollow_min_posts: missing" in joined
    assert "review.follow_min_selected_posts: must be at least 1" in joined


def test_a_note_still_holding_its_placeholder_is_refused_everywhere(tmp_path):
    # 2026-12-10: a resume was recorded with the note "<what you checked>".
    for text in ("<what you checked>", '  "<why>" ', "checked <the account> by hand"):
        with pytest.raises(StateError, match="placeholder"):
            person_note(text, required=True)
    with pytest.raises(StateError, match="needs a note"):
        person_note(None, required=True)
    with pytest.raises(StateError, match="empty"):
        person_note("   ", required=False)
    assert person_note(None, required=False) is None
    assert person_note(" saw no warning, score <3 is fine ", required=True) == (
        "saw no warning, score <3 is fine"
    )

    st = PlatformState()
    st.stop("challenge one", "x-1", _at(8))
    with pytest.raises(StateError, match="placeholder"):
        st.resume("<what you checked>", _at(9), halt_after=2, halt_window_days=7, after_halt=False)
    assert st.paused is not None and st.resumes == []

    session = {"session_id": "x-1", "posts": [{"position": 1, "post_id": "p1"}]}
    with pytest.raises(StateError, match="placeholder"):
        verdicts.record(tmp_path, "x", session, [1], "useful", "<why>", via="command")
    assert not verdicts.verdicts_path(tmp_path, "x").exists()
    with pytest.raises(StateError, match="placeholder"):
        review.record_actions(tmp_path, "x", "x-1", {"bookmarked": 1}, "<what>")
    assert not review.actions_path(tmp_path, "x").exists()


def test_acted_records_only_what_was_said(tmp_path):
    with pytest.raises(StateError, match="say what you did"):
        review.record_actions(tmp_path, "x", "x-1", dict.fromkeys(review.ACTIONS), None)
    with pytest.raises(StateError, match="not counts"):
        review.record_actions(tmp_path, "x", "x-1", {"liked": -1}, None)
    entry = review.record_actions(
        tmp_path, "x", "x-1", {"bookmarked": 2, "liked": None, "not_interested": 0}, "n"
    )
    assert "liked" not in entry and entry["not_interested"] == 0
    lines = review.actions_path(tmp_path, "x").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["bookmarked"] == 2


def test_config_parse_does_not_mutate_its_input():
    raw = _raw()
    before = copy.deepcopy(raw)
    feeds_config.parse(raw)
    assert raw == before


# ── seed-move ────────────────────────────────────────────────────────────

_DRAFT = """# DRAFT, not yet followed
# notes about the list

# day 2 - researchers
@karpathy
@rasbt

# day 3 - builders
@simonw
@rasbt
"""


def _seed_files(tmp_path):
    draft, seed = tmp_path / "draft.txt", tmp_path / "seed.txt"
    draft.write_text(_DRAFT, encoding="utf-8")
    seed.write_text("# follows\n@ylecun\n", encoding="utf-8")
    return draft, seed


def test_seed_move_moves_one_group_and_keeps_the_rest(tmp_path):
    draft, seed = _seed_files(tmp_path)
    moved = move_group(draft, seed, "day 2")
    assert moved.added == ["@karpathy", "@rasbt"] and moved.already == []
    assert seed.read_text(encoding="utf-8") == "# follows\n@ylecun\n@karpathy\n@rasbt\n"
    left = draft.read_text(encoding="utf-8")
    assert "# day 2" not in left and "@karpathy" not in left
    assert "# notes about the list" in left and "# day 3 - builders\n@simonw" in left


def test_seed_move_run_twice_refuses_and_writes_nothing(tmp_path):
    # Observation 0037: a repeated run on a missing header must stop, not read from the top.
    draft, seed = _seed_files(tmp_path)
    move_group(draft, seed, "day 2")
    seed_before, draft_before = seed.read_text(encoding="utf-8"), draft.read_text(encoding="utf-8")
    with pytest.raises(SeedError, match="no group '# day 2'.*already moved.*day 3 - builders"):
        move_group(draft, seed, "day 2")
    assert seed.read_text(encoding="utf-8") == seed_before
    assert draft.read_text(encoding="utf-8") == draft_before


def test_seed_move_never_adds_an_account_twice(tmp_path):
    draft, seed = _seed_files(tmp_path)
    move_group(draft, seed, "day 2")
    moved = move_group(draft, seed, "day 3")
    assert moved.added == ["@simonw"] and moved.already == ["@rasbt"]
    accounts = [ln for ln in seed.read_text(encoding="utf-8").splitlines() if ln.startswith("@")]
    assert len(accounts) == len(set(accounts)) == 4


def test_seed_move_group_name_is_not_a_loose_prefix(tmp_path):
    draft, seed = _seed_files(tmp_path)
    with pytest.raises(SeedError, match="no group"):
        move_group(draft, seed, "day")


# ── the random sample and the verdict buttons ────────────────────────────


def _posts(n: int) -> list[dict]:
    """Organic posts with only a position, an id and text."""
    return [{"position": i, "post_id": f"p{i}", "text": "t"} for i in range(1, n + 1)]


def test_the_sample_is_an_equal_chance_draw_of_organic_posts_with_text():
    rule = feeds_config.Sample(size=6)
    posts = _posts(30)
    posts.append({"position": 98, "post_id": "ad", "text": "t", "promoted": True})
    posts.append({"position": 99, "post_id": "unread", "text": None})
    got = sample_mod.draw(posts, rule, "x-20261209T110945")
    assert len(got) == 6 and not {"ad", "unread"} & {d["post_id"] for d in got}
    assert got == sample_mod.draw(posts, rule, "x-20261209T110945")  # same seed, same draw
    assert got != sample_mod.draw(posts, rule, "x-20261210T090000")
    assert [d["position"] for d in got] == sorted(d["position"] for d in got)
    # each post equally likely: over many seeds, no position is drawn far more than another
    seen = Counter(
        d["position"] for s in range(600) for d in sample_mod.draw(_posts(30), rule, str(s))
    )
    assert len(seen) == 30 and max(seen.values()) < 2 * min(seen.values())


def test_a_small_session_is_drawn_whole():
    got = sample_mod.draw(_posts(4), feeds_config.Sample(size=15), "s")
    assert [d["position"] for d in got] == [1, 2, 3, 4]


def test_the_sample_is_written_once_and_measured_by_each_posts_status_now(tmp_path):
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", "100", _T1), _xp("b", "200", _T0), _xp("c", "300", _T0)],
    )
    first = sample_mod.ensure(tmp_path, rec, feeds_config.Sample(size=3))
    assert first["method"] == sample_mod.METHOD and first["pool"] == 3
    assert "status" not in json.dumps(first)  # the draw does not see the labels
    wider = feeds_config.Sample(size=5)
    assert sample_mod.ensure(tmp_path, rec, wider) == first  # a later rule never redraws
    verdicts.record(tmp_path, "x", rec, [1], "useful", None, via="page")
    verdicts.record(tmp_path, "x", rec, [2], "not_useful", None, via="page")
    old = {"session_id": "x-old", "platform": "x", "started_at": "2026-12-08T10:00:00+05:30"}
    write_session_file(
        tmp_path, old, sample_mod.SUFFIX, json.dumps({**old, "drawn": []}).encode()
    )  # a sample drawn per tier, before 12-11
    recs = review.records(tmp_path, "x")
    m = sample_mod.measure(sample_mod.samples(tmp_path, "x"), verdicts.load(tmp_path, "x"), recs)
    assert m["sessions"] == 1 and m["left_out_by_tier"] == 1
    assert m["by_status"] == {
        "SELECTED": {"with_status": 1, "drawn": 1, "judged": 1, "useful": 1},
        "SKIPPED": {"with_status": 2, "drawn": 2, "judged": 1, "useful": 0},
    }
    # a later Round 3 reply changes a status: the measure follows it
    rec["posts"][1]["selection"]["status"] = "SELECTED"
    write_session_record(tmp_path, rec)
    recs = review.records(tmp_path, "x")
    m = sample_mod.measure(sample_mod.samples(tmp_path, "x"), verdicts.load(tmp_path, "x"), recs)
    assert m["by_status"]["SELECTED"] == {"with_status": 2, "drawn": 2, "judged": 2, "useful": 1}
    text = " ".join(sample_mod.report_lines(m))
    assert "1 earlier sample(s) drawn per tier are left out" in text


def test_sample_config_is_strict():
    raw = _raw()
    raw["review"]["sample"] = {"size": 15, "min_per_tier": 2, "tiers": ["1", "0"]}
    with pytest.raises(feeds_config.ConfigError, match="min_per_tier: removed with the tiers"):
        feeds_config.parse(raw)
    raw["review"]["sample"] = {"size": 0}
    with pytest.raises(feeds_config.ConfigError, match="review.sample.size: must be at least 1"):
        feeds_config.parse(raw)
    del raw["review"]["sample"]
    with pytest.raises(feeds_config.ConfigError, match="review.sample: missing"):
        feeds_config.parse(raw)


def test_a_verdict_needs_to_say_where_it_was_given(tmp_path):
    rec = _session_rec(
        tmp_path, datetime(2026, 12, 9, 11, tzinfo=TZ), [_xp("a", "100", _T1)]
    )
    with pytest.raises(StateError, match="via must be"):
        verdicts.record(tmp_path, "x", rec, [1], "useful", None, via="model")


def _post_json(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_the_judge_page_takes_a_verdict_only_from_itself(tmp_path):
    cfg = _review_cfg(tmp_path)
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", "100", _T1), _xp("b", "200", _T0)],
    )
    static = review.render(review.build(cfg, cfg.platforms["x"], tmp_path, rec))
    assert "data-v=" not in static and "<script>" not in static
    with judge_page.serve(cfg, cfg.platforms["x"], tmp_path, rec) as url:
        origin = "/".join(url.split("/", 3)[:3])
        with urllib.request.urlopen(url, timeout=5) as r:
            page = r.read().decode()
        assert 'data-v="useful"' in page and "Judge this random sample" in page
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(origin + "/wrong-token/", timeout=5)
        assert e.value.code == 404
        ok_headers = {"Content-Type": "application/json", "Origin": origin}
        body = {"position": 1, "verdict": "useful", "note": " detailed "}
        assert _post_json(url + "verdict", body, {"Content-Type": "application/json"})[0] == 403
        evil = {**ok_headers, "Origin": "https://example.com"}
        assert _post_json(url + "verdict", body, evil)[0] == 403
        rebound = {**ok_headers, "Host": "attacker.example:80"}
        assert _post_json(url + "verdict", body, rebound)[0] == 404
        assert _post_json(url + "verdict", {**body, "position": 9}, ok_headers)[0] == 400
        assert verdicts.load(tmp_path, "x") == {}
        assert _post_json(url + "verdict", body, ok_headers) == (
            200,
            {"position": 1, "verdict": "useful"},
        )
    got = verdicts.load(tmp_path, "x")["100"]
    assert got["via"] == "page" and got["note"] == "detailed"


# ── text in pictures (shadow) ────────────────────────────────────────────

_PIC_WORDS = "Our hospital AI model triages radiology scans for patients"


def _pic_cfg(**pictures):
    raw = _raw()
    raw["pictures"]["tesseract_path"] = sys.executable  # any program that exists
    raw["platforms"]["x"]["pictures"].update(pictures)
    return feeds_config.parse(raw)


def _photo(handle, pid, text, links):
    media = {"photos": len(links), "photo_links": links, "videos": 0, "card": False}
    return {**_xp(handle, pid, text), "media": {**media, "x_article": False}}


def _fake_reader(calls):
    def read(link, **kw):
        calls.append((link, kw))
        if "/blank?" in link:
            return PictureRead("no_text")
        words = _PIC_WORDS.split()
        conf = tuple(40 if w == "Our" else 90 for w in words)
        return PictureRead("ok", text=" ".join(words), confidence=conf)

    return read


#: Round 1's keywords in the picture tests, as a session would pass them.
_KW = selection.round1_terms(INPUTS)


def test_picture_words_are_recorded_and_change_no_status(tmp_path):
    cfg = _pic_cfg(max_per_session=2)
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [
            _photo("a", "100", _T0, ["https://pbs.twimg.com/media/A?format=jpg&name=small", "x"]),
            _photo("b", "200", _T0, ["https://pbs.twimg.com/media/blank?name=medium"]),
            _photo("c", "300", _T0, ["https://pbs.twimg.com/media/C?name=small"]),
            _xp("d", "400", _T0),  # no picture
        ],
    )
    calls = []
    s = pictures.read_session(
        cfg,
        cfg.platforms["x"],
        rec,
        client=None,
        gate=None,
        keywords=_KW,
        reader=_fake_reader(calls),
    )
    assert [c[0].rsplit("/", 1)[1] for c in calls] == [
        "A?format=jpg&name=small",
        "blank?name=medium",
    ]
    assert calls[0][1]["tesseract"] == sys.executable
    a, b, c, d = rec["posts"]
    assert a["selection"]["status"] == "SKIPPED"  # SHADOW: the status is the caption's
    wb = a["picture"]["would_be"]
    assert a["picture"]["size"] == "small" and wb["changed"] is True
    assert (wb["round1_caption_only"], wb["round1"]) == ("SKIPPED", "SELECTED")
    assert wb["kept_words"] == len(_PIC_WORDS.split()) - 1  # "Our" at 40
    assert b["picture"]["status"] == "no_text" and b["picture"]["would_be"] is None
    assert c["picture"]["status"] == "over_cap" and "picture" not in d
    assert s["with_picture_link"] == 3 and s["status"] == {"ok": 1, "no_text": 1, "over_cap": 1}
    assert s["would_change_round1"] == 1 and s["would_change"] == {"SKIPPED -> SELECTED": 1}
    # a second run reads only what may pass: the over_cap one
    calls.clear()
    pictures.read_session(
        cfg,
        cfg.platforms["x"],
        rec,
        client=None,
        gate=None,
        keywords=_KW,
        reader=_fake_reader(calls),
    )
    assert [c[0].rsplit("/", 1)[1] for c in calls] == ["C?name=small"]


def test_pictures_refuse_without_tesseract(tmp_path):
    cfg = _pic_cfg()
    raw = _raw()
    raw["pictures"]["tesseract_path"] = str(tmp_path / "no-tesseract.exe")
    cfg = feeds_config.parse(raw)
    rec = {"platform": "x", "posts": [_photo("a", "1", _T0, ["https://pbs.twimg.com/media/A"])]}
    with pytest.raises(StateError, match="tesseract_path"):
        pictures.read_session(
            cfg,
            cfg.platforms["x"],
            rec,
            client=None,
            gate=None,
            keywords=_KW,
            reader=_fake_reader([]),
        )
    assert "picture" not in rec["posts"][0]


def test_pictures_config_is_strict():
    raw = _raw()
    raw["platforms"]["reddit"]["pictures"]["enabled"] = True
    raw["platforms"]["x"]["pictures"]["min_confidence"] = 101
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "reddit.pictures.enabled" in joined and "min_confidence: must be 0-100" in joined


def test_retention_clears_picture_words_and_skips_sample_files(tmp_path):
    rec = _session_rec(
        tmp_path,
        datetime(2026, 10, 1, 11, tzinfo=TZ),
        [_photo("a", "100", _T0, ["https://pbs.twimg.com/media/A"])],
    )
    rec["posts"][0]["picture"] = {"status": "ok", "text": "words", "confidence": [90]}
    write_session_record(tmp_path, rec)
    sample_mod.ensure(tmp_path, rec, feeds_config.Sample(size=1))
    cleared = clear_old_text(
        tmp_path, 30, datetime(2026, 12, 9, tzinfo=TZ), exchange_dir=str(tmp_path / "ex")
    )
    assert cleared == [rec["session_id"]]
    kept = json.loads(next(p for p in session_record_paths(tmp_path, "x")).read_text("utf-8"))
    assert kept["posts"][0]["picture"] == {"status": "ok", "text": None, "confidence": [90]}


def test_selection_turns_a_tier_labelled_picture_into_round_1s(tmp_path):
    # Pictures read before 2026-12-11 hold what the TIER would be; the review page
    # read `round1` from them and failed on the first real session.
    rec = {
        "session_id": "x-20261210T090000",
        "platform": "x",
        "started_at": "2026-12-10T09:00:00+05:30",
        "posts": [_photo("a", "1", _T0, ["https://pbs.twimg.com/media/A?name=small"])],
    }
    words = _PIC_WORDS.split()
    rec["posts"][0]["picture"] = {
        "status": "ok",
        "size": "small",
        "text": " ".join(words),
        "confidence": [90] * len(words),
        "would_be": {"tier": "1", "changed": True, "kept_words": len(words)},
    }
    cell = review._picture_cell(rec["posts"][0]["picture"])
    assert "run select" in cell  # said, never shown as a Round 1 answer
    selection.select_records(_cfg(), tmp_path, [rec], INPUTS)
    wb = rec["posts"][0]["picture"]["would_be"]
    assert (wb["round1_caption_only"], wb["round1"]) == ("SKIPPED", "SELECTED")
    assert rec["pictures"]["would_change_round1"] == 1
    assert "Round 1 would be SELECTED" in review._picture_cell(rec["posts"][0]["picture"])


def test_picture_words_that_leave_round_1_as_it_was_change_nothing(tmp_path):
    cfg = _pic_cfg()
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_photo("SamRivera", "100", _T0, ["https://pbs.twimg.com/media/T?name=small"])],
    )

    def thumbnail(link, **kw):
        words = ["SALE", "TODAY", "SAM", "RIVERA"]
        return PictureRead("ok", text=" ".join(words), confidence=tuple(90 for _ in words))

    s = pictures.read_session(
        cfg, cfg.platforms["x"], rec, client=None, gate=None, keywords=_KW, reader=thumbnail
    )
    wb = rec["posts"][0]["picture"]["would_be"]
    assert wb["round1"] == wb["round1_caption_only"] == "SKIPPED" and wb["changed"] is False
    assert s["would_change_round1"] == 0 and s["ok_with_kept_words"] == 1


# ── D: the trend ─────────────────────────────────────────────────────────


def test_the_trend_lines_up_sessions_with_what_was_done_between(tmp_path):
    s1 = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 11, tzinfo=TZ),
        [_xp("a", "100", _T1), _xp("b", "200", _T0), _xp("c", "300", _T0)],
    )
    review.record_actions(
        tmp_path, "x", s1["session_id"], {"bookmarked": 1, "not_interested": 2}, None
    )
    s2 = _session_rec(
        tmp_path,
        datetime(2026, 12, 9, 16, tzinfo=TZ),
        [_xp("a", "101", _T1), _xp("d", "201", _T1), _xp("brand", "301", _T0, promoted=True)],
    )
    s2["seed_accounts"] = ["@a", "@d"]
    s2["feed"] = "following"
    write_session_record(tmp_path, s2)
    sample_mod.ensure(tmp_path, s2, feeds_config.Sample(size=2))
    verdicts.record(tmp_path, "x", s2, [1], "useful", None, via="page")
    rs = trend.rows(tmp_path, "x")
    assert [r["organic"] for r in rs] == [3, 2]  # the ad is not organic
    assert [r["feed"] for r in rs] == ["home", "following"]  # no feed recorded = home
    assert [r["selected"] for r in rs] == [1, 2] and rs[0]["by"] == {"model": 3}
    assert rs[0]["acted_before"] is None and rs[0]["followed"] is None  # not recorded then
    assert rs[1]["acted_before"] == {"bookmarked": 1, "not_interested": 2}
    assert rs[1]["followed"] == 2
    assert rs[1]["sample"] == {"drawn": 2, "judged": 1, "useful": 1, "by_tier": False}
    assert all(r["same_labels_as_newest"] for r in rs)
    s1["selection"]["prompt_sha256"] = "0" * 16  # as if answered for another prompt
    write_session_record(tmp_path, s1)
    rs = trend.rows(tmp_path, "x")
    assert rs[0]["same_labels_as_newest"] is False
    text = "\n".join(trend.report_lines(rs))
    assert "first session" in text and "reparse it" in text


# ── Jev: shadow answers, checked by code, never shown before judging ─────

#: The hash of the questions scripts/jev_trial.py asked on 2026-12-10 (runs
#: jev-20261210T101321 and jev-pools-*). Pinned: an edit to the contract's questions
#: is a new experiment, and must be made on purpose, with this line.
_TRIAL_QUESTIONS_SHA256 = "3b721637c8f14ab3397551f7656d558f7eec650486d2775c75b79825afd9da33"


def _ok_answers(useful=0.7, tier="tier_1", kind="use_story"):
    return {
        "useful": {"type": "noul", "noul": useful},
        "tier": {"type": "choice", "choice": tier, "confidence": 0.9},
        "kind": {"type": "choice", "choice": kind, "confidence": 1},
    }


class _JevResp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.text = json.dumps(data)

    def json(self):
        return self._data


class _FakeJev:
    """A client whose answers come from a list, one per call; an exception is raised."""

    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def post(self, url, json=None, headers=None):
        self.bodies.append(json)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _jev_ok(answers=None, cost=0.00005):
    return _JevResp(
        200,
        {
            "model": "typesafe/jev-1.14-20261014",
            "id": "gen-dec-1",
            "answers": answers or _ok_answers(),
            "usage": {"cost": cost},
        },
    )


def _jev_cfg(**over):
    raw = _raw()
    raw["jev"].update(over)
    return feeds_config.parse(raw)


def _jev_rec(posts):
    for i, p in enumerate(posts, 1):
        p["position"] = i
    rec = {
        "session_id": "x-20261210T120000",
        "platform": "x",
        "started_at": "2026-12-10T12:00:00+05:30",
        "posts": posts,
    }
    _label(rec)
    return rec


def test_the_contract_asks_jev_the_trials_frozen_questions():
    assert jev.questions_sha256(feeds_config.load().jev) == _TRIAL_QUESTIONS_SHA256


def test_jev_config_refuses_what_jev_cannot_answer():
    for over, says in (
        ({"endpoint": "http://openrouter.ai/x"}, "jev.endpoint: must be an https://"),
        ({"max_cost_usd_per_session": 0}, "jev.max_cost_usd_per_session: must be above 0"),
        ({"max_per_session": True}, "jev.max_per_session: expected a number, got True"),
    ):
        with pytest.raises(feeds_config.ConfigError, match=says):
            _jev_cfg(**over)
    raw = _raw()
    raw["jev"]["questions"]["useful"]["criteria"] = {"yes": "a", "no": "b"}
    raw["jev"]["questions"]["kind"]["type"] = "score"
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert "exactly 'true' and 'false'" in str(e.value)
    assert "questions.kind.type: expected one of ['choice', 'noul']" in str(e.value)


def test_jev_answers_go_on_the_posts_and_change_no_status():
    cfg = _jev_cfg()
    rec = _jev_rec([_xp("a", "1", _T1), _xp("b", "2", _T0)])
    labels = copy.deepcopy([p["selection"] for p in rec["posts"]])
    fake = _FakeJev(_jev_ok(cost=0.00005), _jev_ok(_ok_answers(0.1, "none", "not_ai"), 0.00004))
    s = jev.ask_session(cfg, rec, client=fake, key="k")
    assert [p["selection"] for p in rec["posts"]] == labels  # shadow: nothing relabelled
    assert rec["posts"][0]["jev"]["useful"] == 0.7 and rec["posts"][0]["jev"]["tier"] == "tier_1"
    assert rec["posts"][1]["jev"]["kind"] == "not_ai"
    assert s["status"] == {"ok": 2} and s["cost_usd"] == 0.00009 and s["shadow"] is True
    assert s["questions_sha256"] == _TRIAL_QUESTIONS_SHA256
    sent = fake.bodies[0]
    assert sent["model"] == "typesafe/jev-1.14" and sent["state"]["author"] == "a"
    assert "SELECTED" not in json.dumps(sent["state"])  # never selection's answer


def test_an_answer_code_cannot_accept_is_stored_invalid_never_corrected():
    cfg = _jev_cfg()
    rec = _jev_rec([_xp("a", "1", _T1), _xp("b", "2", _T1)])
    bad_tier = _ok_answers(tier="tier_9")
    bad_noul = _ok_answers(useful=1.4)
    jev.ask_session(cfg, rec, client=_FakeJev(_jev_ok(bad_tier), _jev_ok(bad_noul)), key="k")
    a, b = rec["posts"][0]["jev"], rec["posts"][1]["jev"]
    assert a["status"] == "invalid" and "tier" not in a and a["raw"] == bad_tier
    assert any("tier_9" in x for x in a["problems"])
    assert b["status"] == "invalid" and any("1.4" in x for x in b["problems"])


def test_a_failed_call_is_failed_never_not_useful_and_is_asked_again():
    import httpx

    cfg = _jev_cfg()
    rec = _jev_rec([_xp("a", "1", _T1), _xp("b", "2", _T1)])
    s = jev.ask_session(
        cfg, rec, client=_FakeJev(httpx.ConnectError("down"), _JevResp(500, {"e": 1})), key="k"
    )
    assert s["status"] == {"failed": 2}
    assert all("useful" not in p["jev"] for p in rec["posts"])
    fake = _FakeJev(_jev_ok(), _jev_ok())
    assert jev.ask_session(cfg, rec, client=fake, key="k")["status"] == {"ok": 2}
    again = _FakeJev()
    jev.ask_session(cfg, rec, client=again, key="k")  # answered posts are not asked twice
    assert again.bodies == []


def test_jev_stops_at_its_cap_and_its_budget():
    posts = [_xp("a", str(i), _T1) for i in range(1, 5)]
    capped = _jev_rec(copy.deepcopy(posts))
    s = jev.ask_session(_jev_cfg(max_per_session=1), capped, client=_FakeJev(_jev_ok()), key="k")
    assert s["status"] == {"ok": 1, "over_cap": 3}
    broke = _jev_rec(copy.deepcopy(posts))
    fake = _FakeJev(_jev_ok(cost=0.03), _jev_ok(cost=0.03))
    s = jev.ask_session(_jev_cfg(max_cost_usd_per_session=0.05), broke, client=fake, key="k")
    assert s["status"] == {"ok": 2, "over_budget": 2}


def _browser_feeds_script():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "browser_feeds.py"
    spec = importlib.util.spec_from_file_location("_browser_feeds_script", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_answered_jev_call_is_one_spend_ledger_row_never_two(
    tmp_path, monkeypatch
):
    # #743 review, condition 4: Jev's spend shows beside the board's.
    import httpx

    from judge import spend_ledger

    ledger = tmp_path / "var" / "spend-ledger.jsonl"
    monkeypatch.setenv(spend_ledger.LEDGER_PATH_ENV, str(ledger))
    root = tmp_path / "feeds"
    cfg = _jev_cfg()
    posts = [_xp("a", "1", _T1), _xp("b", "2", _T1), _xp("c", "3", _T1), _xp("d", "4", _T1)]
    rec = _jev_rec(posts)
    with_tokens = _jev_ok(cost=0.00005)
    with_tokens._data["usage"] |= {"prompt_tokens": 410, "completion_tokens": 37}
    fake = _FakeJev(
        with_tokens,
        _jev_ok(cost=None),  # answered, but no reported cost
        _jev_ok(_ok_answers(tier="tier_9"), 0.00004),  # invalid: still a billed call
        httpx.ConnectError("down"),  # failed: no answer, no row
    )
    jev.ask_session(cfg, rec, client=fake, key="k", field="jev")
    for i, p in enumerate(rec["posts"][1:], 2):
        # Answered like the ones from before 2026-12-11: no time of their own, so
        # only the generation id tells two of them apart.
        p["jev"].pop("at", None)
        p["jev"]["id"] = f"gen-dec-{i}"
    path = write_session_record(root, rec)

    script = _browser_feeds_script()
    sent: list = []

    def mirror(calls):
        calls = list(calls)
        if not calls:
            return spend_ledger.Mirrored(spend_ledger.MIRROR_NOTHING_TO_SEND, 0)
        sent.append(calls)
        return spend_ledger.Mirrored(spend_ledger.MIRROR_WRITTEN, len(calls), len(calls))

    monkeypatch.setattr(spend_ledger, "append_to_database", mirror)
    rows, usd, unpriced, mirrored = script.record_jev_spend(root)
    assert (rows, unpriced) == (3, 1) and usd == pytest.approx(0.00009)
    # The shared table gets the same three, in one batch (2026-12-11).
    assert len(sent) == 1 and mirrored.written == 3
    calls = spend_ledger.read_all(ledger)
    assert {c.stage for c in calls} == {"browser_feed"}
    assert {c.run_id.split("/")[0] for c in calls} == {"x-20261210T120000"}
    # One id per call even where the time and tokens are the same: an older
    # answer carries neither, and the table keeps one row per id.
    assert len({c.id for c in calls}) == 3
    assert sorted((c.input_tokens, c.output_tokens) for c in calls)[-1] == (410, 37)
    assert sum(c.unpriced for c in calls) == 1  # never read as free (rule 6)

    kept = json.loads(path.read_text(encoding="utf-8"))
    assert [bool(p["jev"].get("ledger_id")) for p in kept["posts"]] == [True, True, True, False]
    again = script.record_jev_spend(root)  # run again: nothing twice
    assert again[:3] == (0, 0.0, 0) and again.mirrored.status == spend_ledger.MIRROR_NOTHING_TO_SEND
    assert len(spend_ledger.read_all(ledger)) == 3
    assert [c.id for c in sent[0]] == [c.id for c in calls]


def test_jev_spend_refuses_rather_than_marking_calls_it_could_not_write(
    tmp_path, monkeypatch
):
    from judge import spend_ledger

    blocker = tmp_path / "not-a-folder"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setenv(spend_ledger.LEDGER_PATH_ENV, str(blocker / "spend-ledger.jsonl"))
    rec = _jev_rec([_xp("a", "1", _T1)])
    jev.ask_session(_jev_cfg(), rec, client=_FakeJev(_jev_ok()), key="k")
    path = write_session_record(tmp_path / "feeds", rec)
    with pytest.raises(StateError, match="cannot be written"):
        _browser_feeds_script().record_jev_spend(tmp_path / "feeds")
    assert "ledger_id" not in json.loads(path.read_text(encoding="utf-8"))["posts"][0]["jev"]


def test_jev_spend_the_table_did_not_get_is_said_and_kept_in_the_file(
    tmp_path, monkeypatch, capsys
):
    # Under pytest the real mirror stands down (MIRROR_TEST_GUARD), which is the
    # same shape as an unset DATABASE_URL or an unreachable database: the rows
    # stay in the file and the run says so, never a silent "spent".
    from judge import spend_ledger

    ledger = tmp_path / "var" / "spend-ledger.jsonl"
    monkeypatch.setenv(spend_ledger.LEDGER_PATH_ENV, str(ledger))
    rec = _jev_rec([_xp("a", "1", _T1)])
    jev.ask_session(_jev_cfg(), rec, client=_FakeJev(_jev_ok(cost=0.00002)), key="k")
    write_session_record(tmp_path / "feeds", rec)
    _browser_feeds_script().cmd_spend(tmp_path / "feeds")
    out = capsys.readouterr().out
    assert "1 new spend_ledger row(s)" in out and "NOT sent" in out and "backfill_telemetry" in out
    assert len(spend_ledger.read_all(ledger)) == 1


def test_jev_spend_takes_the_write_gate_before_the_shared_table(
    tmp_path, monkeypatch
):
    # The development flag pointed at a database that is not this machine is
    # refused (judge.writeguard), and the refusal is reported, never raised:
    # the rows stay in the file for the backfill.
    from judge import spend_ledger

    monkeypatch.setenv(spend_ledger.LEDGER_PATH_ENV, str(tmp_path / "var" / "spend-ledger.jsonl"))
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@shared.example.com:5432/board")
    sent: list = []
    monkeypatch.setattr(spend_ledger, "append_to_database", lambda calls: sent.append(calls))
    rec = _jev_rec([_xp("a", "1", _T1)])
    jev.ask_session(_jev_cfg(), rec, client=_FakeJev(_jev_ok(cost=0.00002)), key="k")
    write_session_record(tmp_path / "feeds", rec)
    spent = _browser_feeds_script().record_jev_spend(tmp_path / "feeds")
    assert spent.rows == 1 and sent == []
    assert spent.mirrored.status == spend_ledger.MIRROR_FAILED
    assert spent.mirrored.reason.startswith("write gate:")
    assert len(spend_ledger.read_all()) == 1


def test_jev_is_never_asked_about_an_ad():
    rec = _jev_rec([_xp("a", "1", _T1, promoted=True), _xp("b", "2", _T1)])
    fake = _FakeJev(_jev_ok())
    s = jev.ask_session(_jev_cfg(), rec, client=fake, key="k")
    assert len(fake.bodies) == 1 and "jev" not in rec["posts"][0] and s["eligible"] == 1


def test_the_review_page_never_shows_jev_so_judging_stays_blind(tmp_path):
    cfg = _review_cfg(tmp_path)
    rec = _session_rec(
        tmp_path,
        datetime(2026, 12, 10, 12, tzinfo=TZ),
        [_xp("a", "1", _T1), _xp("b", "2", _T0)],
    )
    rec["posts"][0]["jev"] = {
        "status": "ok",
        "useful": 0.8731,
        "tier": "tier_1",
        "kind": "use_story",
    }
    rec["jev"] = {"status": {"ok": 1}, "eligible": 2, "cost_usd": 0.00005}
    page = review.render(review.build(cfg, cfg.platforms["x"], tmp_path, rec))
    assert "0.8731" not in page and "use_story" not in page and "jev" not in page.lower()


def test_reparse_keeps_jevs_answers(tmp_path):
    cfg = _cfg()
    path = _record(tmp_path, datetime(2026, 12, 10, 12, tzinfo=TZ), [_T1])
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["posts"][0]["jev"] = {"status": "ok", "useful": 0.6, "tier": "tier_1", "kind": "news"}
    path.write_text(json.dumps(rec), encoding="utf-8")
    reparse(cfg, tmp_path, path, INPUTS)
    assert json.loads(path.read_text(encoding="utf-8"))["posts"][0]["jev"]["useful"] == 0.6


def test_the_key_comes_from_the_environment_else_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('OTHER=1\nOPENROUTER_API_KEY="from-file"\n', encoding="utf-8")
    j = _jev_cfg(env_file=str(env)).jev
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert jev.api_key(j) == "from-file"
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-env")
    assert jev.api_key(j) == "from-env"
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(jev.JevError, match="not set"):
        jev.api_key(_jev_cfg(env_file=str(tmp_path / "missing.env")).jev)


def test_jev_scores_keep_the_trials_own_sessions_apart():
    def rec(sid, started, answers_useful):
        r = _jev_rec([_xp("a", f"{sid}{i}", _T1) for i in range(len(answers_useful))])
        r["session_id"], r["started_at"] = sid, started
        for p, u in zip(r["posts"], answers_useful, strict=True):
            p["jev"] = {"status": "ok", "useful": u, "tier": "tier_1", "kind": "news"}
        return r

    old = rec("x-old", "2026-12-09T15:12:31+05:30", [0.9, 0.1])
    new = rec("x-new", "2026-12-10T15:00:00+05:30", [0.3, 0.6, 0.0])
    judged = {
        p["post_id"]: {"verdict": v}
        for p, v in zip(
            old["posts"] + new["posts"],
            ["useful", "not_useful", "useful", "not_useful", "not_useful"],
            strict=True,
        )
    }
    drawn = {"x-new": {new["posts"][0]["post_id"]}}
    g = jev.scores([old, new], judged, drawn)
    assert len(g["trial sessions"]["all judged"]) == 2
    assert len(g["after the trial"]["all judged"]) == 3
    assert len(g["after the trial"]["random sample only"]) == 1
    text = "\n".join(jev.score_lines(g))
    assert "after the trial, all judged: 1 useful of 3 judged" in text
    assert "Jev useful >= 0.2   called useful 2, of which useful 1; found 1 of 1 useful" in text


# ── engagement counts (parser 6) ─────────────────────────────────────────


def test_x_engagement_reads_the_action_bar_and_a_left_out_count_is_zero():
    bar = '<div role="group" aria-label="17 reposts, 1,128 likes, 1 bookmark, 427351 views"></div>'
    html = _x_post("a", "1", text="hi").replace("</article>", f"{bar}</article>")
    (p,) = parse_x(html)
    assert p.engagement == {
        "replies": 0,  # X leaves a zero out of the label
        "reposts": 17,
        "likes": 1128,
        "bookmarks": 1,
        "views": 427351,
    }
    (q,) = parse_x(_x_post("a", "2", text="no bar"))
    assert q.engagement is None  # no label: not read, never zeros


def test_reddit_engagement_reads_score_and_comments_and_keeps_a_missing_one_missing():
    (p,) = parse_reddit(
        '<shreddit-post id="t3_e" permalink="/r/a/comments/e/" score="27" comment-count="18">'
        "</shreddit-post>"
    )
    assert p.engagement == {"score": 27, "comments": 18}
    (q,) = parse_reddit('<shreddit-post id="t3_f" permalink="/r/a/comments/f/"></shreddit-post>')
    assert q.engagement == {"score": None, "comments": None}


# ── velocity tiers (virality.py, the team's X rule) ──────────────────────

_SEEN = datetime(2026, 12, 10, 12, tzinfo=TZ)


def _vp(pid, *, hours=1.0, promoted=False, platform="reddit", **eng):
    created = (_SEEN - timedelta(hours=hours)).isoformat() if hours is not None else None
    return {
        "platform": platform,
        "post_id": pid,
        "promoted": promoted,
        "created_at": created,
        "engagement": eng or None,
    }


def test_velocity_is_the_teams_x_formula_without_quotes():
    cfg = _cfg().virality
    (p,) = posts = [_vp("1", hours=2, platform="x", likes=100, reposts=10, replies=4)]
    virality.label_all(posts, cfg, "x", _SEEN)
    # 1.5 x 100 + 2 x 10 + 2.5 x 4 = 180, over 2 hours
    assert p["virality"] == {
        "weighted": 180.0,
        "age_hours": 2.0,
        "velocity": 90.0,
        "tier": "viral",
    }


def test_a_new_post_is_aged_at_least_the_floor():
    cfg = _cfg().virality
    (p,) = posts = [_vp("1", hours=0.02, score=10, comments=0)]
    virality.label_all(posts, cfg, "reddit", _SEEN)
    assert p["virality"]["age_hours"] == cfg.min_age_hours == 0.5
    assert p["virality"]["velocity"] == 20.0


def test_tiers_from_breakout_to_normal_and_ads_do_not_move_the_bar():
    cfg = _cfg().virality
    organic = [3, 4, 6, 7, 8, 9, 10, 12, 15, 30]
    posts = [_vp(str(v), score=v, comments=0) for v in organic]
    posts += [_vp("b", score=120, comments=0), _vp("v", score=55, comments=0)]
    posts.append(_vp("ad", promoted=True, score=1000, comments=0))
    summary = virality.label_all(posts, cfg, "reddit", _SEEN)
    tier = {p["post_id"]: p["virality"]["tier"] for p in posts}
    # 12 organic velocities [3 .. 30, 55, 120]; the team's index int(0.9 x 11) = 9 -> 30.
    # The ad's 1000 is not among them.
    assert summary["top_performer_at"] == 30
    assert tier["b"] == "breakout" and tier["v"] == "viral" and tier["ad"] == "breakout"
    assert tier["30"] == "top_performer"
    assert tier["15"] == tier["6"] == "trending"
    assert tier["4"] == tier["3"] == "normal"
    assert summary["tiers"] == {
        "breakout": 2,
        "viral": 1,
        "top_performer": 1,
        "trending": 7,
        "normal": 2,
    }


def test_a_missing_time_or_count_is_unmeasured_never_a_zero_velocity():
    cfg = _cfg().virality
    posts = [
        _vp("no-counts"),
        _vp("no-score", score=None, comments=3),
        _vp("no-time", hours=None, score=5, comments=1),
    ]
    summary = virality.label_all(posts, cfg, "reddit", _SEEN)
    assert [p["virality"] for p in posts] == [
        {"tier": None, "missing": "engagement"},
        {"tier": None, "missing": "score"},
        {"tier": None, "missing": "created_at"},
    ]
    assert summary["unmeasured"] == 3 and sum(summary["tiers"].values()) == 0


def test_the_virality_config_refuses_bad_bars_and_unknown_counts():
    raw = _raw()
    raw["virality"]["viral"] = 200  # above breakout
    raw["virality"]["weights"]["x"]["quotes"] = 3  # the feed gives no quote count
    del raw["virality"]["weights"]["reddit"]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    text = str(e.value)
    assert "breakout > viral > trending" in text
    assert "weights.x.quotes" in text
    assert "virality.weights.reddit: missing" in text


def test_the_review_page_never_shows_counts_or_velocity(tmp_path):
    cfg = _review_cfg(tmp_path)
    rec = _session_rec(tmp_path, _SEEN, [_xp("a", "1", _T1), _xp("b", "2", _T0)])
    rec["posts"][0]["engagement"] = {"replies": 0, "reposts": 0, "likes": 98765}
    rec["posts"][0]["virality"] = {"velocity": 4321.5, "tier": "breakout"}
    page = review.render(review.build(cfg, cfg.platforms["x"], tmp_path, rec))
    assert "98765" not in page and "98,765" not in page and "4321" not in page
    assert "breakout" not in page.lower() and "velocity" not in page.lower()


def test_reparse_measures_velocity(tmp_path):
    path = _record(tmp_path, _SEEN, [_T1, _T0])
    reparse(_cfg(), tmp_path, path, INPUTS)
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["virality"]["method"] == virality.METHOD
    assert all("virality" in p for p in rec["posts"])


def test_virality_scores_split_by_tier_and_by_sample():
    recs = [
        {
            "session_id": "s",
            "posts": [
                {"post_id": "1", "virality": {"tier": "viral"}},
                {"post_id": "2", "virality": {"tier": "viral"}},
                {"post_id": "3", "virality": {"tier": None, "missing": "created_at"}},
                {"post_id": "4", "promoted": True, "virality": {"tier": "breakout"}},
            ],
        }
    ]
    judged = {
        "1": {"verdict": "useful"},
        "2": {"verdict": "not_useful"},
        "3": {"verdict": "useful"},
        "4": {"verdict": "useful"},
    }
    groups = virality.scores(recs, judged, {"s": {"1"}})
    assert groups == {
        "all judged": {"viral": [True, False], "unmeasured": [True]},
        "random sample only": {"viral": [True]},
    }
    text = "\n".join(virality.score_lines(groups))
    assert "viral          1 useful of 2" in text
    assert "unmeasured     1 useful of 1" in text


# ── junk flags (junk.py, the team's skip rules) ──────────────────────────

_LONG = " ".join(["word"] * 20)


def _jp(pid, text, *, platform="x", **extra):
    return {"platform": platform, "post_id": pid, "text": text, "promoted": False, **extra}


def _flags(post):
    junk.flag_all([post], _cfg().junk)
    return post["junk"]["flags"]


def test_short_is_the_teams_fifteen_words_unless_the_feed_cut_the_post():
    assert _flags(_jp("1", "only fourteen words " + " ".join(["w"] * 11))) == ["short"]
    assert _flags(_jp("2", " ".join(["w"] * 15))) == []
    assert _flags(_jp("3", "cut short", truncated=True, expanded=False)) == []
    assert _flags(_jp("4", "cut and opened", truncated=True, expanded=True)) == ["short"]


def test_their_skip_patterns_read_a_reddit_title_and_body_apart():
    assert _flags(_jp("1", f"[removed]\n{_LONG}", platform="reddit")) == ["removed"]
    assert _flags(_jp("2", f"Position open for ML\n{_LONG}", platform="reddit")) == ["hiring_start"]
    assert _flags(_jp("3", f"A title\nCareer change into ML {_LONG}", platform="reddit")) == [
        "hiring_start"
    ]
    # Not at the start of either part: no flag.
    assert _flags(_jp("4", f"My new job uses AI\n{_LONG}", platform="reddit")) == []


def test_negative_terms_match_whole_words_never_inside_one():
    post = _jp("1", f"Join the giveaway and DM   me {_LONG}")
    assert _flags(post) == ["negative"]
    assert post["junk"]["negative_hits"] == ["dm me", "giveaway"]
    # A substring rule finds "retweet" in "retweeted" and "discount" in "discounted".
    assert _flags(_jp("2", f"She retweeted a discounted paper {_LONG}")) == []


def test_a_post_with_no_text_is_not_flagged_and_ads_are_not_counted():
    posts = [
        _jp("1", None),
        {**_jp("2", "short ad"), "promoted": True},
        _jp("3", "short one"),
    ]
    summary = junk.flag_all(posts, _cfg().junk)
    assert posts[0]["junk"] == {"flags": None, "missing": "text"}
    assert posts[1]["junk"]["flags"] == ["short"]
    assert summary["organic"] == 1 and summary["flagged"] == 1
    assert summary["flags"] == {"short": 1}


def test_the_junk_config_refuses_a_bad_regex_a_taken_name_and_a_twice_listed_term():
    raw = _raw()
    raw["junk"]["patterns"]["bad"] = "(unclosed"
    raw["junk"]["patterns"]["short"] = "x"
    raw["junk"]["negative_terms"].append("Giveaway")
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    text = str(e.value)
    assert "junk.patterns.bad: not a regex" in text
    assert "junk.patterns.short" in text
    assert "listed twice: ['giveaway']" in text


def test_the_review_page_never_shows_junk_flags(tmp_path):
    cfg = _review_cfg(tmp_path)
    rec = _session_rec(tmp_path, _SEEN, [_xp("a", "1", _T1), _xp("b", "2", _T0)])
    rec["posts"][0]["junk"] = {"flags": ["hiring_start"], "negative_hits": ["side hustle"]}
    page = review.render(review.build(cfg, cfg.platforms["x"], tmp_path, rec))
    assert "hiring_start" not in page and "side hustle" not in page.lower()


def test_reparse_flags_junk(tmp_path):
    path = _record(tmp_path, _SEEN, [_T1, _T0])
    reparse(_cfg(), tmp_path, path, INPUTS)
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["junk"]["method"] == junk.METHOD
    assert all("junk" in p for p in rec["posts"])


def test_junk_scores_count_each_flag_and_the_unflagged():
    recs = [
        {
            "session_id": "s",
            "posts": [
                {
                    "post_id": "1",
                    "junk": {"flags": ["short", "negative"], "negative_hits": ["dm me"]},
                },
                {"post_id": "2", "junk": {"flags": []}},
                {"post_id": "3", "junk": {"flags": None, "missing": "text"}},
            ],
        }
    ]
    judged = {k: {"verdict": v} for k, v in (("1", "not_useful"), ("2", "useful"), ("3", "useful"))}
    groups = junk.scores(recs, judged, {"s": {"2"}})
    assert groups == {
        "all judged": {
            "short": [False],
            "negative": [False],
            "any flag": [False],
            "no flag": [True],
        },
        "random sample only": {"no flag": [True]},
    }
    assert junk.term_hits(recs, judged) == {"dm me": [False]}


# ── account trust (trust.py, the team's channel trust rule) ──────────────


def _tr(**over):
    return dataclasses.replace(_cfg().trust, **over)


def test_trust_tags_are_the_teams_rule_with_followed_as_trusted():
    cfg = _tr()
    assert (cfg.promote_above, cfg.demote_below, cfg.min_evaluated) == (0.70, 0.30, 20)
    rows = lambda k: [True] * k + [False] * (20 - k)  # noqa: E731
    assert trust.tag(rows(5), True, cfg) == "demote"  # 0.25, followed
    assert trust.tag(rows(5), False, cfg) == "steady"  # theirs leaves a low unknown alone
    assert trust.tag(rows(15), False, cfg) == "promote"  # 0.75, not followed
    assert trust.tag(rows(15), True, cfg) == "steady"
    assert trust.tag(rows(14), False, cfg) == "steady"  # exactly 0.70: theirs is strictly above
    assert trust.tag(rows(6), True, cfg) == "steady"  # exactly 0.30: strictly below
    assert trust.tag([True] * 19, False, cfg) == "too_few"


def _trust_rec():
    def p(pid, author, *, promoted=False, jev_useful=None, status="ok"):
        out = {"post_id": pid, "author": author, "promoted": promoted}
        if jev_useful is not None:
            out["jev"] = {"status": status, "useful": jev_useful}
        return out

    return {
        "session_id": "s",
        "posts": [
            p("1", "Alpha", jev_useful=0.9),
            p("2", "alpha", jev_useful=0.1),
            p("3", "ALPHA"),
            p("4", "beta"),
            p("5", "alpha", promoted=True, jev_useful=0.9),
            p("6", "beta", jev_useful=0.9, status="invalid"),
        ],
    }


def test_trust_gathers_each_source_apart_and_leaves_ads_and_bad_answers_out():
    judged = {
        "1": {"verdict": "useful"},
        "2": {"verdict": "useful"},
        "3": {"verdict": "not_useful"},
    }
    ev = trust.gather("x", [_trust_rec()], judged, {"@beta"}, _tr())
    a, b = ev["@alpha"], ev["@beta"]
    assert (a.followed, a.seen, b.followed, b.seen) == (False, 3, True, 2)
    assert a.rows == {"verdicts": [True, True, False], "jev": [True, False], "selection": []}
    # an invalid Jev answer is no evidence
    assert b.rows == {"verdicts": [], "jev": [], "selection": []}
    rows, used = trust.table(ev, _tr(), min_evaluated=3)
    assert used.min_evaluated == 3
    assert rows == [
        {
            "account": "@alpha",
            "followed": False,
            "seen": 3,
            "verdicts": (2, 3),
            "jev": (1, 2),
            "selection": (0, 0),
            "tag_verdicts": "steady",
            "tag_jev": "too_few",
            "tag_selection": "too_few",
            "worth_a_look": False,
            "quoted_by": [],
        }
    ]  # @beta has no evidence, so no row


def _sel_post(pid, author, status, by="claude-code-by-hand", **more):
    return {"post_id": pid, "author": author, "promoted": False,
            "selection": {"status": status, "answered_by": by}, **more}


def test_trust_reads_selection_only_where_the_model_answered():
    rec = {"session_id": "s", "posts": [
        _sel_post("1", "gamma", "SELECTED"),
        _sel_post("2", "gamma", "SKIPPED"),
        _sel_post("3", "gamma", "SELECTED", by="trusted"),       # the list's pass, not the model's
        _sel_post("4", "gamma", "SKIPPED", by="fallback"),       # code-only, while a reply waited
        _sel_post("5", "gamma", "SKIPPED", by="fallback:no reply"),
        _sel_post("6", "gamma", "MAYBE"),                        # neither word
        {"post_id": "7", "author": "gamma", "promoted": False,
         "selection": {"status": "SELECTED"}},                   # nobody named as answering
        {"post_id": "8", "author": "gamma", "promoted": False},  # never selected at all
        _sel_post("9", "gamma", "SELECTED", promoted=True),
    ]}
    rec["posts"][-1]["promoted"] = True
    ev = trust.gather("x", [rec], {}, set(), _tr())
    assert ev["@gamma"].seen == 8
    assert ev["@gamma"].rows["selection"] == [True, False]


def test_trust_applies_the_teams_rule_to_selection_and_marks_worth_a_look_below_it():
    def rec(author, selected, skipped):
        return [_sel_post(f"{author}{i}", author, "SELECTED") for i in range(selected)] + [
            _sel_post(f"{author}s{i}", author, "SKIPPED") for i in range(skipped)]

    posts = rec("rising", 16, 4) + rec("fading", 4, 16) + rec("few", 3, 1) + rec("two", 2, 0)
    cfg = _tr()
    assert (cfg.min_evaluated, cfg.suggest_at_selected) == (20, 3)
    ev = trust.gather("x", [{"session_id": "s", "posts": posts}], {}, {"@fading"}, cfg)
    rows = {r["account"]: r for r in trust.table(ev, cfg)[0]}
    assert rows["@rising"]["tag_selection"] == "promote"     # 0.80 over 20, not followed
    assert rows["@fading"]["tag_selection"] == "demote"      # 0.20 over 20, followed
    assert rows["@few"]["tag_selection"] == "too_few" and rows["@few"]["selection"] == (3, 4)
    # Below the bar: a count, for accounts not followed only.
    assert rows["@few"]["worth_a_look"] is True
    assert rows["@two"]["worth_a_look"] is False             # 2 selected, under 3
    assert rows["@fading"]["worth_a_look"] is False          # followed, whatever its count
    assert rows["@rising"]["worth_a_look"] is True
    assert all(r["tag_verdicts"] == "too_few" for r in rows.values())  # never mixed
    text = "\n".join(trust.table_lines(list(rows.values()), cfg))
    assert ("worth a look (not followed, at least 3 posts SELECTED): "
            "2 of 3 accounts not followed") in text


def test_trust_lists_who_a_followed_account_quotes_and_nobody_else():
    posts = [
        _sel_post("1", "Seed", "SELECTED", quoted_post={"author": "Quoted", "url": None}),
        _sel_post("2", "seed", "SKIPPED", quoted_post={"author": "quoted", "url": None}),
        _sel_post("3", "stranger", "SELECTED", quoted_post={"author": "Other", "url": None}),
        _sel_post("4", "seed", "SELECTED", quoted_post={"author": None, "url": None}),
        _sel_post("5", "seed", "SELECTED", quoted_post={"author": "Seed", "url": None}),
    ]
    ev = trust.gather("x", [{"session_id": "s", "posts": posts}], {}, {"@seed"}, _tr())
    assert ev["@quoted"].quoted_by == {"@seed"} and ev["@quoted"].seen == 0
    assert "@other" not in ev                      # quoted by an account nobody follows
    assert ev["@seed"].quoted_by == set()          # quoting itself suggests nothing
    rows = {r["account"]: r for r in trust.table(ev, _tr())[0]}
    assert rows["@quoted"]["quoted_by"] == ["@seed"]      # listed with no post of its own
    assert rows["@quoted"]["selection"] == (0, 0) and rows["@quoted"]["worth_a_look"] is False
    assert trust.empty_row("@x", True).keys() == rows["@quoted"].keys()


def test_worth_a_look_is_not_given_where_the_rules_own_numbers_say_mostly_skipped():
    # #781 review, point 1: 3 SELECTED of 60 judged is not a suggestion.
    cfg = _tr()
    assert trust.worth_a_look([True] * 3 + [False], False, cfg) is True          # 3 of 4
    assert trust.worth_a_look([True] * 3 + [False] * 57, False, cfg) is False    # 3 of 60, 0.05
    assert trust.worth_a_look([True] * 5 + [False] * 15, False, cfg) is False    # 5 of 20, 0.25
    assert trust.worth_a_look([True] * 6 + [False] * 14, False, cfg) is True     # exactly 0.30
    # Under min_evaluated a low rate does not take the mark away: too few to rate.
    assert trust.worth_a_look([True] * 3 + [False] * 16, False, cfg) is True     # 3 of 19
    assert trust.worth_a_look([True] * 30, True, cfg) is False                   # followed
    assert trust.worth_a_look([True] * 2, False, cfg) is False


def test_quotes_recorded_names_exactly_the_platforms_whose_parser_records_them():
    import ast
    import re

    from collect.browser_feeds import parse

    tree = ast.parse(Path(parse.__file__).read_text(encoding="utf-8"))
    records = set()
    for fn in ast.walk(tree):
        m = isinstance(fn, ast.FunctionDef) and re.fullmatch(r"_([a-z]+?)\d*_post", fn.name)
        if m and any(kw.arg == "quoted_post" for call in ast.walk(fn)
                     if isinstance(call, ast.Call) for kw in call.keywords):
            records.add(m.group(1))
    assert records == set(trust.QUOTES_RECORDED) == {"x"}


def test_the_trust_config_needs_a_whole_suggest_at_selected():
    for bad, said in ((0, "at least 1"), (True, "expected a number"), (2.5, "expected int")):
        raw = _raw()
        raw["trust"]["suggest_at_selected"] = bad
        with pytest.raises(feeds_config.ConfigError) as e:
            feeds_config.parse(raw)
        assert "trust.suggest_at_selected" in str(e.value) and said in str(e.value)
    raw = _raw()
    raw["trust"].pop("suggest_at_selected")
    with pytest.raises(feeds_config.ConfigError, match="trust.suggest_at_selected: missing"):
        feeds_config.parse(raw)


def test_trust_prior_never_lets_a_post_rate_its_own_account():
    judged = {
        "1": {"verdict": "useful"},
        "2": {"verdict": "useful"},
        "3": {"verdict": "not_useful"},
        "4": {"verdict": "useful"},
    }
    ev = trust.gather("x", [_trust_rec()], judged, set(), _tr())
    assert trust.prior_scores(ev, _tr()) == {
        # post 1: others [T, F] -> between; post 2 the same; post 3: others [T, T] -> above
        "verdicts": {"between": [True, True], "above 0.7": [False], "no other evidence": [True]},
        # post 1: Jev on others [F] -> below; post 2: [T] -> above; post 3: [T, F] -> between
        "jev": {
            "below 0.3": [True],
            "above 0.7": [True],
            "between": [False],
            "no other evidence": [True],
        },
        # no post here carries a selection, so no judged post has other evidence by it
        "selection": {"no other evidence": [True, True, False, True]},
    }


def test_the_trust_config_refuses_crossed_or_out_of_range_rates():
    raw = _raw()
    raw["trust"].update(promote_above=0.2, demote_below=0.4, jev_useful_at=1.5)
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    text = str(e.value)
    assert "demote_below must be under promote_above" in text
    assert "trust.jev_useful_at: must be between 0 and 1" in text


# ── the team's 17 categories (jev_category) ──────────────────────────────

_TEAM_CATEGORIES = [
    "Foundation Models and Applied Research",
    "Silicon War: Hardware and Infrastructure",
    "Venture Capital and Startup Movements",
    "Enterprise Integration and Big Tech Pivot",
    "Robotics, Automation and Physical AI",
    "Global Policy and Ethical Frameworks",
    "Open Source Progress and Developer Tools",
    "Consumer Devices and Next Gen Interfaces",
    "BioPharma and Health Intelligence",
    "Fintech, Quantum Finance and Digital Trust",
    "Sustainable Tech and Green Infrastructure",
    "Synthetic Media and the New Entertainment Stack",
    "Industrial AI and Smart Manufacturing",
    "Cybersecurity and Preemptive Defense",
    "Retail, E-commerce and Hyper-personalization",
    "AgTech and Autonomous Farming",
    "AI Ethics and Regulatory Frameworks",
]


def _cat_answer(choice, probs=None):
    a = {"type": "choice", "choice": choice, "confidence": 0.8}
    if probs is not None:
        a["probabilities"] = probs
    return {"category": a}


def _all_probs(**set_):
    keys = feeds_config.load().jev.category_questions["category"]["criteria"]
    return {k: set_.get(k, 0.0) for k in keys}


def test_the_contract_asks_the_teams_17_categories_in_their_order_plus_none():
    j = feeds_config.load().jev
    crit = j.category_questions["category"]["criteria"]
    descs = list(crit.values())
    assert len(crit) == 18 and list(crit)[-1] == "none_of_these"
    # Their names hold ": " themselves ("Silicon War: Hardware ..."), so match whole names.
    assert all(d.startswith(f"{n}: ") for d, n in zip(descs[:17], _TEAM_CATEGORIES, strict=True))
    assert jev.fields_asked(j) == ("jev", "jev_category")
    assert jev.questions_sha256(j) == _TRIAL_QUESTIONS_SHA256  # the trial set is untouched


def test_categories_are_their_own_call_and_leave_the_trial_answers_alone():
    cfg = _jev_cfg()
    rec = _jev_rec([_xp("a", "1", _T1), _xp("b", "2", _T0)])
    trial = {"status": "ok", "useful": 0.7, "tier": "tier_1", "kind": "use_story"}
    for p in rec["posts"]:
        p["jev"] = dict(trial)
    full = _all_probs(biopharma_health=0.8, none_of_these=0.2)
    partial = {"biopharma_health": 0.9}
    fake = _FakeJev(
        _jev_ok(_cat_answer("biopharma_health", full)),
        _jev_ok(_cat_answer("biopharma_health", partial)),
    )
    s = jev.ask_session(cfg, rec, client=fake, key="k", field="jev_category")
    assert all(set(b["questions"]) == {"category"} for b in fake.bodies)
    assert all(p["jev"] == trial for p in rec["posts"])
    a, b = rec["posts"][0]["jev_category"], rec["posts"][1]["jev_category"]
    assert a["status"] == "ok" and a["category"] == "biopharma_health"
    assert a["category_probabilities"] == full
    assert "category_probabilities" not in b  # a partial set is not kept (rule 6)
    assert rec["jev_category"] is s and s["status"] == {"ok": 2}
    assert s["questions_sha256"] == jev.questions_sha256(cfg.jev, "jev_category")


def test_a_category_that_is_not_listed_is_stored_invalid():
    cfg = _jev_cfg()
    rec = _jev_rec([_xp("a", "1", _T1)])
    fake = _FakeJev(_jev_ok(_cat_answer("space_travel")))
    jev.ask_session(cfg, rec, client=fake, key="k", field="jev_category")
    got = rec["posts"][0]["jev_category"]
    assert got["status"] == "invalid" and "category" not in got
    assert "space_travel" in got["problems"][0]


def test_the_teams_forced_pick_reads_the_probabilities_never_guesses():
    probs = _all_probs(none_of_these=0.6, fintech_finance=0.3, cybersecurity=0.1)
    assert jev.forced_pick({"category": "cybersecurity"}) == "cybersecurity"
    assert jev.forced_pick({"category": "none_of_these", "category_probabilities": probs}) == (
        "fintech_finance"
    )
    assert jev.forced_pick({"category": "none_of_these"}) is None


def test_category_scores_split_by_category_sample_and_forced_pick():
    probs = _all_probs(none_of_these=0.7, retail_ecommerce=0.2)

    def p(pid, cat, **extra):
        return {
            "post_id": pid,
            "text": "words",
            "promoted": False,
            "jev_category": {"status": "ok", "category": cat, **extra},
        }

    recs = [
        {
            "session_id": "s",
            "posts": [
                p("1", "biopharma_health"),
                p("2", "biopharma_health"),
                p("3", "none_of_these", category_probabilities=probs),
                p("4", "cybersecurity"),  # not judged
            ],
        }
    ]
    judged = {k: {"verdict": v} for k, v in (("1", "useful"), ("2", "not_useful"), ("3", "useful"))}
    g = jev.category_scores(recs, judged, {"s": {"1"}})
    assert g["all posts"] == {
        "biopharma_health": [True, False],
        "none_of_these": [True],
        "cybersecurity": [None],
    }
    assert g["all judged"] == {"biopharma_health": [True, False], "none_of_these": [True]}
    assert g["random sample only"] == {"biopharma_health": [True]}
    assert g["none_of_these, forced"] == {"retail_ecommerce": [True]}
    text = "\n".join(jev.category_lines(g))
    assert "retail_ecommerce             1 useful of 1" in text


def test_the_category_questions_may_not_reuse_a_trial_question_id():
    raw = _raw()
    raw["jev"]["category_questions"]["useful"] = raw["jev"]["questions"]["useful"]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert "ids also in questions: ['useful']" in str(e.value)


def test_reparse_keeps_the_category_answers(tmp_path):
    path = _record(tmp_path, _SEEN, [_T1])
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["posts"][0]["jev_category"] = {"status": "ok", "category": "biopharma_health"}
    path.write_text(json.dumps(rec), encoding="utf-8")
    reparse(_cfg(), tmp_path, path, INPUTS)
    after = json.loads(path.read_text(encoding="utf-8"))["posts"][0]
    assert after["jev_category"]["category"] == "biopharma_health"


# --- the exit code of `run` and `capture` (2026-12-23) ----------------------
# Task Scheduler reads it through scripts/browser_feeds_scheduled.cmd. Until
# 2026-12-23 both commands exited 0 whatever the session did, so four sessions
# that ended `error` (no internet) and two the guard refused showed 0x0.


@pytest.mark.parametrize(
    ("command", "record", "code"),
    [
        ("run", None, 2),  # no session: refused, or no parser
        ("run", {"outcome": "ok"}, 0),
        ("run", {"outcome": "error"}, 1),
        ("run", {"outcome": "challenge"}, 1),
        ("run", {"outcome": "refused"}, 1),
        ("run", {"outcome": "refused_by_robots"}, 1),
        ("run", {"outcome": "no_posts"}, 1),
        ("run", {"outcome": "captured"}, 1),  # a capture's word, not a run's
        ("run", {}, 1),  # no outcome is never a pass (rule 12)
        # A capture's success is `captured` (session.capture), never `ok`:
        # the first version of this exit code read `ok` for both and would
        # have failed every good capture (#841 review round, 2026-12-23).
        ("capture", {"outcome": "captured"}, 0),
        ("capture", {"outcome": "ok"}, 1),
        ("capture", {"outcome": "error"}, 1),
        ("capture", {}, 1),
    ],
)
def test_a_session_s_outcome_is_its_exit_code(command, record, code):
    assert _browser_feeds_script().session_exit_code(record, command=command) == code


def test_an_unknown_command_has_no_exit_code():
    with pytest.raises(ValueError, match="unknown command"):
        _browser_feeds_script().session_exit_code({"outcome": "ok"}, command="spend")


@pytest.mark.parametrize("cmd", ["run", "capture"])
@pytest.mark.parametrize(
    ("record", "code"),
    [(None, 2), ({"outcome": "error"}, 1), ("success", 0)],
)
def test_run_and_capture_exit_with_the_session_s_code(tmp_path, monkeypatch, cmd, record, code):
    if record == "success":
        record = {"outcome": "ok" if cmd == "run" else "captured"}
    script = _browser_feeds_script()
    calls: list[str] = []
    monkeypatch.setattr(script.feeds_config, "load", lambda: object())
    monkeypatch.setattr(script, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(script, "_platform", lambda cfg, key: key)
    monkeypatch.setattr(script.session, cmd, lambda *a, **k: record)
    monkeypatch.setattr(script, "no_internet", lambda *a, **k: False)
    # No record: the guard is asked why, at the session's own `now` (tested below).
    monkeypatch.setattr(script, "refusal_exit_code",
                        lambda *a, **k: calls.append(f"why:{k['command']}") or 2)
    monkeypatch.setattr(script, "search_after_run", lambda *a: calls.append("search"))
    monkeypatch.setattr(script, "cmd_spend", lambda root: calls.append("spend"))
    monkeypatch.setattr(script, "copy_lane_admin", lambda: calls.append("admin"))
    assert script.main([cmd, "x"]) == code
    # A failed or refused run still records its spend and copies the Admin view.
    why = [f"why:{cmd}"] if record is None else []
    assert calls == why + (["search", "spend", "admin"] if cmd == "run" else [])


# A refusal's code (#841 review, point 1): 0 when every reason only waits for
# time (quiet hours, the day's sessions run, the minimum gap), so a nightly
# "not now" never teaches anyone to ignore 0x2; 2 when any reason waits on a
# person, and when no reason can be read at all (rule 12).


def _refusal_code(tmp_path, cfg, st, now, command="run"):
    save_state("x", tmp_path, st)
    return _browser_feeds_script().refusal_exit_code(
        cfg, cfg.platforms["x"], tmp_path, now, command=command
    )


def test_a_refusal_that_only_waits_for_time_exits_0(tmp_path):
    cfg = _cfg(sessions_per_day=2, min_gap_minutes=240, quiet_hours={"start": 0, "end": 7})
    st = PlatformState()
    st.add_session("x-1", _at(8), "ok")
    assert _refusal_code(tmp_path, cfg, st, _at(10)) == 0  # the minimum gap
    st.add_session("x-2", _at(12, 30), "ok")
    assert _refusal_code(tmp_path, cfg, st, _at(18)) == 0  # 2 of 2 today
    assert _refusal_code(tmp_path, cfg, PlatformState(), _at(3)) == 0  # quiet hours
    assert _refusal_code(tmp_path, cfg, st, _at(18), command="capture") == 0


def test_a_refusal_that_waits_on_a_person_exits_2_even_beside_a_wait(tmp_path):
    cfg = _cfg(min_gap_minutes=240)
    st = PlatformState()
    st.add_session("x-1", _at(8), "challenge")
    st.stop("page says 'unusual activity'", "x-1", _at(8, 5))
    # Paused AND inside the minimum gap: the pause decides.
    assert _refusal_code(tmp_path, cfg, st, _at(10)) == 2
    assert _refusal_code(tmp_path, _cfg(account_label=""), PlatformState(), _at(10)) == 2


def test_a_refusal_with_no_readable_reason_exits_2(tmp_path):
    # The guard sees nothing wrong now, so why the session gave no record is
    # unknown: never read as a pass.
    assert _refusal_code(tmp_path, _cfg(), PlatformState(), _at(10)) == 2


def test_run_without_a_parser_exits_2_and_capture_is_what_it_is_for(tmp_path):
    cfg = _cfg(capture_only=True, min_gap_minutes=240)
    st = PlatformState()
    st.add_session("x-1", _at(8), "ok")
    assert _refusal_code(tmp_path, cfg, st, _at(10), command="run") == 2
    assert _refusal_code(tmp_path, cfg, st, _at(10), command="capture") == 0
    with pytest.raises(ValueError, match="unknown command"):
        _refusal_code(tmp_path, cfg, st, _at(10), command="spend")


def test_other_commands_still_exit_0(tmp_path, monkeypatch):
    script = _browser_feeds_script()
    monkeypatch.setattr(script.feeds_config, "load", lambda: object())
    monkeypatch.setattr(script, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(script, "cmd_spend", lambda root: None)
    assert script.main(["spend"]) == 0



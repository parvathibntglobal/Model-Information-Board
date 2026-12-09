"""Browser feeds: the config check, the guard, stops and halts, and the parsers.

No browser and no network: the guard and state are pure, and the parsers run
on small hand-written pages shaped like the real ones (no real posts).
"""

from __future__ import annotations

import copy
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import guard
from collect.browser_feeds.parse import Feed, parse_reddit, parse_x
from collect.browser_feeds.seeds import SeedError, move_group
from collect.browser_feeds.state import PlatformState, StateError, data_dir

TZ = timezone(timedelta(hours=5, minutes=30))


def _raw() -> dict:
    return yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))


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


# ── config ───────────────────────────────────────────────────────────────


def test_the_shipped_contract_loads():
    cfg = feeds_config.load()
    assert set(cfg.platforms) == {"x", "reddit", "instagram"}
    assert cfg.robots_on_disallow in {"record", "stop"}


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


def _x_post(handle, pid, *, ad=False, context=False):
    ts = (
        ""
        if ad
        else f'<a href="/{handle}/status/{pid}"><time datetime="2026-12-09T10:00:00Z">1h</time></a>'
    )
    other = f'<a href="/{handle}/status/{pid}/analytics">stats</a>' if ad else ""
    label = "<span>Ad</span>" if ad else ""
    ctx = '<div data-testid="socialContext">someone reposted</div>' if context else ""
    return (
        f'<article data-testid="tweet">{ctx}<a href="/{handle}">{handle}</a>'
        f"{ts}{other}{label}</article>"
    )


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


def test_reddit_parser_reads_posts_and_ad_posts():
    html = (
        '<shreddit-post id="t3_abc" permalink="/r/LocalLLaMA/comments/abc/x/" author="u1" '
        'subreddit-prefixed-name="r/LocalLLaMA" post-type="text"></shreddit-post>'
        '<shreddit-ad-post id="t3_ad1" content-href="https://example.com/landing"></shreddit-ad-post>'
        '<shreddit-post permalink="/r/x/comments/noid/"></shreddit-post>'
    )
    posts = parse_reddit(html)
    assert [p.post_id for p in posts] == ["t3_abc", "t3_ad1"]
    assert posts[0].url == "https://www.reddit.com/r/LocalLLaMA/comments/abc/x/"
    assert posts[0].community == "r/LocalLLaMA" and posts[0].promoted is False
    assert posts[1].promoted is True


def test_feed_positions_are_first_seen_order_across_snapshots():
    feed = Feed("x")
    s0 = _x_post("a", "1") + _x_post("b", "2")
    s1 = _x_post("b", "2") + _x_post("c", "3")  # post 1 scrolled out of the page
    assert feed.add_snapshot(s0, 0) == 2
    assert feed.add_snapshot(s1, 1) == 1
    assert [(p["position"], p["post_id"], p["first_snapshot"]) for p in feed.posts] == [
        (1, "1", 0),
        (2, "2", 0),
        (3, "3", 1),
    ]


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

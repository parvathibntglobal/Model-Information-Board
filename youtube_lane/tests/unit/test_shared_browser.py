"""OURS (2026-12-14): YouTube shares the browser lock and stop state with the feeds."""

from __future__ import annotations

import contextlib as _contextlib
import json
import os
import sys
from pathlib import Path

import pytest

LANE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LANE / "port"))

from src import shared_browser as sb  # noqa: E402
from src.exceptions import AuthenticationRequiredError  # noqa: E402

SHIPPED_RULES = sb.STOPS_PATH


class _Decision:
    def __init__(self, allowed, reason="test gate"):
        self.allowed, self.reason = allowed, reason
        self.ruling = type("R", (), {"http_status": 200})()


class _Gate:
    """Stands in for the board's RobotsGate: no network in unit tests."""

    def __init__(self, disallow=()):
        self.disallow, self.asked = tuple(disallow), []

    def allows(self, url):
        self.asked.append(url)
        return _Decision(not any(d in url for d in self.disallow))


def _rules(tmp_path_factory, **override):
    """A copy of the shipped rules with pages for the tests' short job names."""
    import yaml

    data = yaml.safe_load(SHIPPED_RULES.read_text(encoding="utf-8"))
    data["robots"]["pages"].update(
        {
            "home": ["https://www.youtube.com/"],
            "subscriptions": ["https://www.youtube.com/feed/subscriptions"],
        }
    )
    data["sessions_per_day"] = 100
    data["min_gap_minutes"] = 0
    data["lock_wait_seconds"] = 0
    # quiet hours that never hold the hour the test runs in
    h = sb._now().hour
    data["quiet_hours"] = {"start": (h + 2) % 24, "end": (h + 3) % 24}
    data.update(override)
    p = tmp_path_factory.mktemp("rules") / "browser_stops.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def gate(tmp_path_factory, monkeypatch):
    g = _Gate()
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory))
    monkeypatch.setattr(sb, "_open_gate", lambda: _contextlib.nullcontext(g))
    return g


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("BROWSER_FEEDS_DIR", str(tmp_path))
    return tmp_path


def test_unset_dir_refuses_rather_than_a_private_lock(monkeypatch):
    monkeypatch.delenv("BROWSER_FEEDS_DIR", raising=False)
    with (
        pytest.raises(sb.SharedBrowserRefused, match="BROWSER_FEEDS_DIR"),
        sb.youtube_session("home"),
    ):
        pass


def test_clean_run_records_ok_and_releases_the_lock(root):
    with sb.youtube_session("home") as sid:
        held = json.loads((root / "browser.lock").read_text(encoding="utf-8"))
        # the feeds' lock format, written by the feeds' own code
        assert set(held) == {"holder", "pid", "pid_started", "at"} and sid in held["holder"]
    assert not (root / "browser.lock").exists()
    st = sb.load_state(root)
    assert st["sessions"][-1]["outcome"] == "ok" and st["paused"] is None


def test_a_live_feed_holding_the_lock_refuses_youtube_naming_it(root):
    # a running process (this one) holds it, so the lock is never released
    (root / "browser.lock").write_text(
        json.dumps({"holder": "run x-1", "pid": os.getpid(), "at": "t"})
    )
    with pytest.raises(sb.SharedBrowserRefused, match="run x-1"), sb.youtube_session("home"):
        pytest.fail("must not enter")
    assert (root / "browser.lock").exists()  # the other holder's lock is left alone
    assert sb.load_state(root)["sessions"] == []  # a refusal is not a session


def _ended_pid() -> int:
    """The pid of a process that has run and ended."""
    import subprocess
    import sys

    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_a_dead_holders_lock_is_released_and_youtube_runs(root, caplog):
    pid = _ended_pid()
    (root / "browser.lock").write_text(
        json.dumps({"holder": "run reddit-1", "pid": pid, "at": "t"})
    )
    with caplog.at_level("WARNING"), sb.youtube_session("home"):
        pass
    assert "released the browser lock of run reddit-1" in caplog.text
    assert sb.load_state(root)["sessions"][-1]["outcome"] == "ok"


def test_the_gap_refuses_a_second_session_and_names_when(root, tmp_path_factory, monkeypatch):
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, min_gap_minutes=240))
    with sb.youtube_session("home"):
        pass
    with (
        pytest.raises(sb.SharedBrowserRefused, match="min gap 240 min: the last YouTube session"),
        sb.youtube_session("subscriptions"),
    ):
        pytest.fail("must not enter")
    assert len(sb.load_state(root)["sessions"]) == 1


def test_quiet_hours_refuse_and_wrap_midnight(root, tmp_path_factory, monkeypatch):
    h = sb._now().hour
    quiet = {"start": h, "end": (h + 1) % 24}
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, quiet_hours=quiet))
    with pytest.raises(sb.SharedBrowserRefused, match="quiet hours"), sb.youtube_session("home"):
        pytest.fail("must not enter")
    assert sb.in_quiet_hours((23, 6), 2) and sb.in_quiet_hours((23, 6), 23)
    assert not sb.in_quiet_hours((23, 6), 6) and not sb.in_quiet_hours((0, 7), 7)


def test_every_reason_is_given_not_only_the_first(root, tmp_path_factory, monkeypatch):
    h = sb._now().hour
    monkeypatch.setattr(
        sb,
        "STOPS_PATH",
        _rules(
            tmp_path_factory,
            sessions_per_day=1,
            min_gap_minutes=60,
            quiet_hours={"start": h, "end": (h + 1) % 24},
        ),
    )
    sb.save_state(
        root,
        {
            "sessions": [{"id": "a", "started_at": sb._now().isoformat(), "outcome": "ok"}],
            "paused": None,
            "stops": [],
            "resumes": [],
            "switched_off": None,
        },
    )
    reasons = sb.refusals(sb.stops_config(), sb.load_state(root))
    assert [r.split(" ")[0] for r in reasons] == ["quiet", "1", "min"]


@pytest.mark.parametrize(
    "override, key",
    [
        ({"min_gap_minutes": None}, "min_gap_minutes"),
        ({"min_gap_minutes": -1}, "min_gap_minutes"),
        ({"lock_wait_seconds": "1800"}, "lock_wait_seconds"),
        ({"quiet_hours": None}, "quiet_hours"),
        ({"quiet_hours": {"start": 3, "end": 3}}, "quiet_hours"),
        ({"quiet_hours": {"start": 0, "end": 24}}, "quiet_hours"),
    ],
)
def test_a_missing_or_bad_schedule_rule_refuses(tmp_path_factory, override, key):
    with pytest.raises(sb.SharedBrowserRefused, match=key):
        sb.stops_config(_rules(tmp_path_factory, **override))


def test_sign_in_wall_pauses_and_the_next_run_refuses(root):
    with pytest.raises(AuthenticationRequiredError), sb.youtube_session("home"):
        raise AuthenticationRequiredError("not signed in")
    st = sb.load_state(root)
    assert st["sessions"][-1]["outcome"] == "login_wall"
    assert "signed out" in st["paused"]["reason"]
    assert not (root / "browser.lock").exists()
    with (
        pytest.raises(sb.SharedBrowserRefused, match="PAUSED"),
        sb.youtube_session("subscriptions"),
    ):
        pytest.fail("must not enter")


def test_any_error_pauses_like_a_feed(root):
    with pytest.raises(ValueError), sb.youtube_session("home"):
        raise ValueError("boom")
    assert sb.load_state(root)["stops"][-1]["reason"].startswith("ValueError in home")


def test_resume_needs_a_real_note_and_lifts_the_pause(root):
    with pytest.raises(ValueError), sb.youtube_session("home"):
        raise ValueError("boom")
    with pytest.raises(sb.SharedBrowserRefused):
        sb.resume(root, "  ")
    with pytest.raises(sb.SharedBrowserRefused, match="placeholder"):
        sb.resume(root, "<what you checked>")
    sb.resume(root, "profile signed in, home loads")
    with sb.youtube_session("home"):
        pass


def test_switched_off_cannot_be_resumed(root):
    sb.save_state(
        root,
        {
            "sessions": [],
            "paused": {"at": "t", "reason": "r", "session_id": "s"},
            "stops": [],
            "resumes": [],
            "switched_off": {"at": "t", "reason": "blocked", "session_id": "s"},
        },
    )
    with pytest.raises(sb.SharedBrowserRefused, match="SWITCHED OFF"):
        sb.resume(root, "checked")


def test_the_team_lock_takes_the_shared_lock(root, tmp_path_factory):
    from src.browser_lock import browser_profile_lock

    prof = tmp_path_factory.mktemp("prof")
    with browser_profile_lock(prof, job_name="home_recommendations_collector"):
        assert (root / "browser.lock").exists()
    assert not (root / "browser.lock").exists()
    assert sb.load_state(root)["sessions"][-1]["job"] == "home_recommendations_collector"


def test_status_reads_all_platforms_and_skips_other_files(root):
    from lane_admin import browser_status

    (root / "state").mkdir()
    (root / "state" / "x.json").write_text(
        json.dumps(
            {
                "sessions": [
                    {
                        "id": "x-20261211T124311",
                        "started_at": "2026-12-11T12:43:11+05:30",
                        "outcome": "ok",
                    }
                ],
                "paused": None,
                "stops": [],
                "resumes": [],
            }
        )
    )
    (root / "state" / "lane-inputs.json").write_text("{}")
    s = browser_status(root, None)
    names = [p["platform"] for p in s["platforms"]]
    assert names == ["x", "youtube"] and s["lock"] is None
    assert next(p for p in s["platforms"] if p["platform"] == "youtube")["never_run"]


def test_a_verdict_taken_back_reads_as_not_judged(root):
    # verdicts.CLEAR, as collect/browser_feeds/verdicts.py load reads it: the post
    # comes back to To do, and never shows the word "clear" as its verdict
    from lane_admin import _verdicts

    (root / "state").mkdir()
    lines = [{"session_id": "x-1", "post_id": "7", "verdict": "useful"},
             {"session_id": "x-1", "post_id": "7", "verdict": "clear"},
             {"session_id": "x-1", "post_id": "8", "verdict": "clear"},
             {"session_id": "x-1", "post_id": "9", "verdict": "not_useful", "note": "n"}]
    (root / "state" / "x-verdicts.jsonl").write_text(
        "\n".join(json.dumps(v) for v in lines), encoding="utf-8")
    assert _verdicts(root, "x") == {("x-1", "9"): {"verdict": "not_useful", "note": "n"}}


def test_admin_reads_run_in_read_only_transactions():
    text = (LANE / "port" / "lane_admin.py").read_text(encoding="utf-8")
    assert "default_transaction_read_only=on" in text
    assert "@router.post" not in text and "@router.patch" not in text
    assert "@router.delete" not in text and "@router.put" not in text


def test_run_log_shows_refused_not_run_and_stopped_runs(root):
    """The state file never sees these; only the wrapper's log does (12-14 Dec 2026)."""
    from lane_admin import run_attempts

    (root / "logs").mkdir()
    (root / "logs" / "reddit.log").write_text(
        "===== 11-12-2026  8:35:37.69 reddit run \r\n"
        'refused: the browser lock is held: {"holder": "run x-1", "pid": 1}. delete it by hand.\r\n'
        "===== exit 2 \r\n"
        "===== 12-12-2026  1:40:10.60 reddit run \r\n"
        "reddit: not run\r\n"
        "  - quiet hours (00:00-07:00 local); it is 01:40\r\n"
        "===== exit 0 \r\n"
        "===== 12-12-2026 11:36:31.51 reddit run \r\n"
        "Could not reach robots.txt\r\n"
        "^C===== 13-12-2026 13:25:02.10 reddit run \r\n"
        "Collected 25 posts\r\n"
        "===== exit 0 \r\n",
        encoding="utf-8",
    )
    runs = run_attempts(root, "reddit")
    assert [r["result"] for r in runs] == [
        "ran",
        "stopped before it finished",
        "not run",
        "refused",
    ]
    assert runs[0]["at"] == "2026-12-13T13:25:02"
    assert runs[2]["not_run"] == ["quiet hours (00:00-07:00 local); it is 01:40"]
    assert runs[3]["refused"].startswith("the browser lock is held")
    assert run_attempts(root, "medium") == []


def test_trust_list_is_never_written_unapproved():
    text = (LANE / "port" / "apply_trust_list.py").read_text(encoding="utf-8")
    assert 'doc.get("status") == "approved"' in text and "approved_by" in text
    import yaml

    doc = yaml.safe_load((LANE / "config" / "trusted_channels.yaml").read_text(encoding="utf-8"))
    tags = {"trusted", "reliable", "mixed", "dubious", "unknown", "untrusted"}
    assert all(c["proposed_tag"] in tags for c in doc["channels"])
    # a news channel is never proposed as trusted or reliable
    assert all(c["proposed_tag"] == "unknown" for c in doc["channels"] if c["kind"] == "news")


# ── a block page switches YouTube off (2026-12-14, "fix the youtube block page") ──


class _Ctx:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class _Page:
    """What check_page reads: the address, the visible text, a selector query."""

    def __init__(self, url="https://www.youtube.com/", text="", selectors=()):
        self.url, self._text, self._sel, self.context = url, text, set(selectors), _Ctx()

    def inner_text(self, selector, timeout=None):
        return self._text

    def query_selector(self, selector):
        return object() if selector in self._sel else None


class _Resp:
    def __init__(self, status):
        self.status = status


SORRY = "https://www.google.com/sorry/index?continue=https://www.youtube.com/feed/subscriptions"


def test_the_shipped_stop_rules_parse_and_list_no_cleared_objection():
    cfg = sb.stops_config(SHIPPED_RULES)
    assert cfg["challenge_texts"] and cfg["challenge_url_contains"] and cfg["sign_in_url_contains"]
    assert cfg["objections_cleared"] == ()
    assert cfg["sessions_per_day"] == 2 and cfg["robots_on_disallow"] == "stop"
    # the feeds' own figures for one signed-in account (contract/browser_feeds.yaml)
    assert cfg["min_gap_minutes"] == 240 and cfg["quiet_hours"] == (0, 7)
    assert cfg["lock_wait_seconds"] == 1800
    # every job that opens Chrome through browser_profile_lock has its pages named
    assert set(cfg["robots_pages"]) == {
        "home_recommendations_collector",
        "subscription_feed_collector",
        "subscription_collector",
    }


# ── the daily cap and robots.txt (2026-12-14, "add robots.txt and daily cap") ──


def test_the_daily_cap_refuses_before_the_lock_whatever_the_outcomes(
    root, tmp_path_factory, monkeypatch
):
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, sessions_per_day=2))
    with sb.youtube_session("home"):
        pass
    with (
        pytest.raises(ValueError),  # an error still counts as a session
        sb.youtube_session("home"),
    ):
        raise ValueError("boom")
    sb.resume(root, "checked the profile")
    with (
        pytest.raises(sb.SharedBrowserRefused, match="2 of 2 YouTube sessions already ran today"),
        sb.youtube_session("subscriptions"),
    ):
        pytest.fail("must not enter")
    assert not (root / "browser.lock").exists()
    assert len(sb.load_state(root)["sessions"]) == 2  # a refusal is not a session


def test_yesterdays_sessions_do_not_count_today(root, tmp_path_factory, monkeypatch):
    from datetime import timedelta

    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, sessions_per_day=1))
    old = (sb._now() - timedelta(days=1)).isoformat()
    sb.save_state(
        root,
        {
            "sessions": [{"id": "y", "started_at": old, "outcome": "ok", "job": "home"}],
            "paused": None,
            "stops": [],
            "resumes": [],
            "switched_off": None,
        },
    )
    with sb.youtube_session("home"):
        pass


def test_robots_is_asked_for_the_jobs_pages_and_kept_on_the_session(root, gate):
    with sb.youtube_session("subscriptions"):
        sb.check_page(_Page("https://www.youtube.com/@somechannel/videos"), "channel page")
        sb.check_page(
            _Page("https://consent.youtube.com/m?x=1"), "consent"
        )  # not YouTube's own host
    asked = sb.load_state(root)["sessions"][-1]["robots"]
    assert [a["url"] for a in asked] == [
        "https://www.youtube.com/feed/subscriptions",
        "https://www.youtube.com/@somechannel/videos",
    ]
    assert all(a["allowed"] for a in asked) and asked[0]["where"] == "before start"


def test_a_disallowed_start_page_refuses_before_chrome_opens(root, gate):
    gate.disallow = ("/feed/subscriptions",)
    with (
        pytest.raises(sb.SharedBrowserRefused, match="robots.txt disallows"),
        sb.youtube_session("subscriptions"),
    ):
        pytest.fail("must not enter")
    st = sb.load_state(root)
    assert st["sessions"] == [] and st["paused"] is None and not (root / "browser.lock").exists()


def test_a_disallowed_later_page_pauses_youtube(root, gate):
    gate.disallow = ("/@blocked",)
    with (
        pytest.raises(sb.SharedBrowserRefused, match="robots.txt disallows"),
        sb.youtube_session("home"),
    ):
        sb.check_page(_Page("https://www.youtube.com/@blocked/videos"), "channel page")
    st = sb.load_state(root)
    assert "robots.txt disallows" in st["paused"]["reason"] and st["switched_off"] is None
    assert st["sessions"][-1]["robots"][-1]["allowed"] is False


def test_a_job_with_no_named_pages_is_refused(root):
    with (
        pytest.raises(sb.SharedBrowserRefused, match="names no pages"),
        sb.youtube_session("auto_play"),
    ):
        pytest.fail("must not enter")


def test_no_identifying_user_agent_refuses(root, monkeypatch, tmp_path_factory):
    monkeypatch.undo()  # the real gate, not the test one
    # ...but the test's rules, not the shipped ones: the shipped quiet hours
    # (0-7) refused this test before the gate whenever it ran in them (CI at
    # 05:46 UTC, 2026-12-16).
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory))
    monkeypatch.setenv("BROWSER_FEEDS_DIR", str(root))
    monkeypatch.setenv("USER_AGENT", "")
    with (
        pytest.raises(sb.SharedBrowserRefused, match="USER_AGENT"),
        sb.youtube_session("home_recommendations_collector"),
    ):
        pytest.fail("must not enter")


def test_a_block_page_switches_off_closes_the_browser_and_is_one_stop(root):
    page = _Page(SORRY)
    with (
        pytest.raises(sb.YouTubeObjected, match="SWITCHED OFF"),
        sb.youtube_session("subscriptions") as sid,
    ):
        sb.check_page(page, "subscriptions feed")
    assert page.context.closed
    st = sb.load_state(root)
    assert st["switched_off"]["session_id"] == sid and st["switched_off"]["objection"]
    assert st["sessions"][-1]["outcome"] == "objection"
    assert len(st["stops"]) == 1  # the session does not add a second stop for it
    assert not (root / "browser.lock").exists()


def test_a_swallowed_objection_is_still_recorded_and_the_next_run_refuses(root):
    # the team's collectors catch broad Exceptions: recording must not depend on the raise
    with sb.youtube_session("home"), _contextlib.suppress(Exception):
        sb.check_page(_Page(text="Our systems have detected unusual traffic"), "home feed")
    assert sb.load_state(root)["sessions"][-1]["outcome"] == "objection"
    with (
        pytest.raises(sb.SharedBrowserRefused, match="SWITCHED OFF"),
        sb.youtube_session("home"),
    ):
        pytest.fail("must not enter")


@pytest.mark.parametrize(
    "page,resp",
    [
        (_Page(text="Sign in to confirm you’re not a bot"), None),  # curly apostrophe
        (_Page(selectors=["iframe[src*='recaptcha']"]), None),
        (_Page(), _Resp(429)),
        (_Page(), _Resp(403)),
    ],
)
def test_each_kind_of_objection_switches_off(root, page, resp):
    with pytest.raises(sb.YouTubeObjected), sb.youtube_session("home"):
        sb.check_page(page, "home feed", resp)
    assert sb.load_state(root)["switched_off"]


def test_a_video_title_with_a_robot_or_blocked_is_not_an_objection(root):
    page = _Page(
        text="Are you a robot? I got blocked by an AI agent | full talk",
    )
    with sb.youtube_session("home"):
        sb.check_page(page, "home feed", _Resp(200))
    st = sb.load_state(root)
    assert st["switched_off"] is None and st["sessions"][-1]["outcome"] == "ok"
    assert not page.context.closed


def test_a_sign_in_address_pauses_and_does_not_switch_off(root):
    with pytest.raises(AuthenticationRequiredError), sb.youtube_session("home"):
        sb.check_page(_Page("https://accounts.google.com/ServiceLogin?x=1"), "sign-in check")
    st = sb.load_state(root)
    assert st["switched_off"] is None and st["paused"]
    sb.resume(root, "signed in again with port/youtube_login.py")


def test_only_a_listed_session_lets_a_person_resume(root, tmp_path_factory, monkeypatch):
    with pytest.raises(sb.YouTubeObjected), sb.youtube_session("home") as sid:
        sb.check_page(_Page(SORRY), "home feed")
    with pytest.raises(sb.SharedBrowserRefused, match="objections_cleared"):
        sb.resume(root, "waited a day")
    listed = tmp_path_factory.mktemp("cfg") / "browser_stops.yaml"
    listed.write_text(
        sb.STOPS_PATH.read_text(encoding="utf-8").replace(
            "objections_cleared: []", f'objections_cleared:\n  - "{sid}"'
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(sb, "STOPS_PATH", listed)
    st = sb.resume(root, "team agreed in a reviewed change; profile checked")
    assert st["switched_off"] is None and st["paused"] is None
    assert st["resumes"][-1]["objection_cleared"] == sid


def test_missing_stop_rules_refuse_before_the_lock(root, tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "STOPS_PATH", tmp_path / "absent.yaml")
    with pytest.raises(sb.SharedBrowserRefused, match="stop rules"), sb.youtube_session("home"):
        pytest.fail("must not enter")
    assert not (root / "browser.lock").exists()


def test_the_teams_block_check_now_switches_off_instead_of_a_retryable_error(root):
    from src.anti_detection import AntiDetectionConfig, AntiDetectionGuard

    guard = AntiDetectionGuard(AntiDetectionConfig.from_dict(None))
    with pytest.raises(sb.YouTubeObjected), sb.youtube_session("subscriptions"):
        guard.check_for_blocks(_Page(selectors=["#captcha-form"]))
    assert sb.load_state(root)["switched_off"]

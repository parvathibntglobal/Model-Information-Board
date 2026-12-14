"""OURS (2026-12-14): YouTube shares the browser lock and stop state with the feeds."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

LANE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LANE / "port"))

from src import shared_browser as sb  # noqa: E402
from src.exceptions import AuthenticationRequiredError  # noqa: E402


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("BROWSER_FEEDS_DIR", str(tmp_path))
    return tmp_path


def test_unset_dir_refuses_rather_than_a_private_lock(monkeypatch):
    monkeypatch.delenv("BROWSER_FEEDS_DIR", raising=False)
    with pytest.raises(sb.SharedBrowserRefused, match="BROWSER_FEEDS_DIR"):
        with sb.youtube_session("home"):
            pass


def test_clean_run_records_ok_and_releases_the_lock(root):
    with sb.youtube_session("home") as sid:
        held = json.loads((root / "browser.lock").read_text(encoding="utf-8"))
        # the feeds' lock format: holder, pid, at
        assert set(held) == {"holder", "pid", "at"} and sid in held["holder"]
    assert not (root / "browser.lock").exists()
    st = sb.load_state(root)
    assert st["sessions"][-1]["outcome"] == "ok" and st["paused"] is None


def test_a_feed_holding_the_lock_refuses_youtube_at_once(root):
    (root / "browser.lock").write_text(json.dumps({"holder": "run x-1", "pid": 1, "at": "t"}))
    with pytest.raises(sb.SharedBrowserRefused, match="run x-1"):
        with sb.youtube_session("home"):
            pytest.fail("must not enter")
    assert (root / "browser.lock").exists()  # the other holder's lock is left alone


def test_sign_in_wall_pauses_and_the_next_run_refuses(root):
    with pytest.raises(AuthenticationRequiredError):
        with sb.youtube_session("home"):
            raise AuthenticationRequiredError("not signed in")
    st = sb.load_state(root)
    assert st["sessions"][-1]["outcome"] == "login_wall"
    assert "signed out" in st["paused"]["reason"]
    assert not (root / "browser.lock").exists()
    with pytest.raises(sb.SharedBrowserRefused, match="PAUSED"):
        with sb.youtube_session("subscriptions"):
            pytest.fail("must not enter")


def test_any_error_pauses_like_a_feed(root):
    with pytest.raises(ValueError):
        with sb.youtube_session("home"):
            raise ValueError("boom")
    assert sb.load_state(root)["stops"][-1]["reason"].startswith("ValueError in home")


def test_resume_needs_a_real_note_and_lifts_the_pause(root):
    with pytest.raises(ValueError):
        with sb.youtube_session("home"):
            raise ValueError("boom")
    with pytest.raises(sb.SharedBrowserRefused):
        sb.resume(root, "  ")
    with pytest.raises(sb.SharedBrowserRefused, match="placeholder"):
        sb.resume(root, "<what you checked>")
    sb.resume(root, "profile signed in, home loads")
    with sb.youtube_session("home"):
        pass


def test_switched_off_cannot_be_resumed(root):
    sb.save_state(root, {"sessions": [], "paused": {"at": "t", "reason": "r", "session_id": "s"},
                         "stops": [], "resumes": [],
                         "switched_off": {"at": "t", "reason": "blocked", "session_id": "s"}})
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
    (root / "state" / "x.json").write_text(json.dumps(
        {"sessions": [{"id": "x-20261211T124311", "started_at": "2026-12-11T12:43:11+05:30",
                       "outcome": "ok"}], "paused": None, "stops": [], "resumes": []}))
    (root / "state" / "lane-inputs.json").write_text("{}")
    s = browser_status(root, None)
    names = [p["platform"] for p in s["platforms"]]
    assert names == ["x", "youtube"] and s["lock"] is None
    assert next(p for p in s["platforms"] if p["platform"] == "youtube")["never_run"]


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
    assert [r["result"] for r in runs] == ["ran", "stopped before it finished", "not run", "refused"]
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
    cfg = sb.stops_config()
    assert cfg["challenge_texts"] and cfg["challenge_url_contains"] and cfg["sign_in_url_contains"]
    assert cfg["objections_cleared"] == ()


def test_a_block_page_switches_off_closes_the_browser_and_is_one_stop(root):
    page = _Page(SORRY)
    with pytest.raises(sb.YouTubeObjected, match="SWITCHED OFF"):
        with sb.youtube_session("subscriptions") as sid:
            sb.check_page(page, "subscriptions feed")
    assert page.context.closed
    st = sb.load_state(root)
    assert st["switched_off"]["session_id"] == sid and st["switched_off"]["objection"]
    assert st["sessions"][-1]["outcome"] == "objection"
    assert len(st["stops"]) == 1  # the session does not add a second stop for it
    assert not (root / "browser.lock").exists()


def test_a_swallowed_objection_is_still_recorded_and_the_next_run_refuses(root):
    # the team's collectors catch broad Exceptions: recording must not depend on the raise
    with sb.youtube_session("home"):
        try:
            sb.check_page(_Page(text="Our systems have detected unusual traffic"), "home feed")
        except Exception:
            pass
    assert sb.load_state(root)["sessions"][-1]["outcome"] == "objection"
    with pytest.raises(sb.SharedBrowserRefused, match="SWITCHED OFF"):
        with sb.youtube_session("home"):
            pytest.fail("must not enter")


@pytest.mark.parametrize("page,resp", [
    (_Page(text="Sign in to confirm you’re not a bot"), None),  # curly apostrophe
    (_Page(selectors=["iframe[src*='recaptcha']"]), None),
    (_Page(), _Resp(429)),
    (_Page(), _Resp(403)),
])
def test_each_kind_of_objection_switches_off(root, page, resp):
    with pytest.raises(sb.YouTubeObjected):
        with sb.youtube_session("home"):
            sb.check_page(page, "home feed", resp)
    assert sb.load_state(root)["switched_off"]


def test_a_video_title_with_a_robot_or_blocked_is_not_an_objection(root):
    page = _Page(text="Are you a robot? I got blocked by an AI agent | full talk", )
    with sb.youtube_session("home"):
        sb.check_page(page, "home feed", _Resp(200))
    st = sb.load_state(root)
    assert st["switched_off"] is None and st["sessions"][-1]["outcome"] == "ok"
    assert not page.context.closed


def test_a_sign_in_address_pauses_and_does_not_switch_off(root):
    with pytest.raises(AuthenticationRequiredError):
        with sb.youtube_session("home"):
            sb.check_page(_Page("https://accounts.google.com/ServiceLogin?x=1"), "sign-in check")
    st = sb.load_state(root)
    assert st["switched_off"] is None and st["paused"]
    sb.resume(root, "signed in again with port/youtube_login.py")


def test_only_a_listed_session_lets_a_person_resume(root, tmp_path_factory, monkeypatch):
    with pytest.raises(sb.YouTubeObjected):
        with sb.youtube_session("home") as sid:
            sb.check_page(_Page(SORRY), "home feed")
    with pytest.raises(sb.SharedBrowserRefused, match="objections_cleared"):
        sb.resume(root, "waited a day")
    listed = tmp_path_factory.mktemp("cfg") / "browser_stops.yaml"
    listed.write_text(sb.STOPS_PATH.read_text(encoding="utf-8").replace(
        "objections_cleared: []", f'objections_cleared:\n  - "{sid}"'), encoding="utf-8")
    monkeypatch.setattr(sb, "STOPS_PATH", listed)
    st = sb.resume(root, "team agreed in a reviewed change; profile checked")
    assert st["switched_off"] is None and st["paused"] is None
    assert st["resumes"][-1]["objection_cleared"] == sid


def test_missing_stop_rules_refuse_before_the_lock(root, tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "STOPS_PATH", tmp_path / "absent.yaml")
    with pytest.raises(sb.SharedBrowserRefused, match="stop rules"):
        with sb.youtube_session("home"):
            pytest.fail("must not enter")
    assert not (root / "browser.lock").exists()


def test_the_teams_block_check_now_switches_off_instead_of_a_retryable_error(root):
    from src.anti_detection import AntiDetectionConfig, AntiDetectionGuard

    guard = AntiDetectionGuard(AntiDetectionConfig.from_dict(None))
    with pytest.raises(sb.YouTubeObjected):
        with sb.youtube_session("subscriptions"):
            guard.check_for_blocks(_Page(selectors=["#captcha-form"]))
    assert sb.load_state(root)["switched_off"]

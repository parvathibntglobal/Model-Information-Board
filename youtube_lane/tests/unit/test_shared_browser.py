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

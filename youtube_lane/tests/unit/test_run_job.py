"""OURS (2026-12-16): port/run_job.py's exit codes, which Windows Task
Scheduler shows for each scheduled YouTube run (port/youtube_scheduled.cmd)."""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

import pytest

LANE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LANE / "port"))

import run_job  # noqa: E402
from src import shared_browser as sb  # noqa: E402

SHIPPED_RULES = sb.STOPS_PATH


class _Gate:
    """robots.txt allows everything: no network in unit tests."""

    def allows(self, url):
        ruling = type("R", (), {"http_status": 200})()
        return type("D", (), {"allowed": True, "reason": "test gate", "ruling": ruling})()


def _rules(tmp_path_factory, **override):
    """The shipped rules with short job names, no gap, no wait, and quiet hours
    away from the hour the test runs in."""
    import yaml

    data = yaml.safe_load(SHIPPED_RULES.read_text(encoding="utf-8"))
    data["robots"]["pages"].update(
        {
            "home": ["https://www.youtube.com/"],
            "subscriptions": ["https://www.youtube.com/feed/subscriptions"],
        }
    )
    h = sb._now().hour
    data.update(
        sessions_per_day=100,
        min_gap_minutes=0,
        lock_wait_seconds=0,
        quiet_hours={"start": (h + 2) % 24, "end": (h + 3) % 24},
    )
    data.update(override)
    p = tmp_path_factory.mktemp("rules") / "browser_stops.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


@pytest.fixture(autouse=True)
def rules(tmp_path_factory, monkeypatch, tmp_path):
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory))
    monkeypatch.setattr(sb, "_open_gate", lambda: contextlib.nullcontext(_Gate()))
    monkeypatch.setenv("BROWSER_FEEDS_DIR", str(tmp_path))
    return tmp_path


def _collector(raise_inside=False):
    """A stand-in for the team's dispatcher: opens a YouTube session the way a
    collector does, and, like the team's collectors, swallows its error."""
    calls = []

    def fake(job):
        calls.append(job)
        with contextlib.suppress(Exception), sb.youtube_session(job):
            if raise_inside:
                raise RuntimeError("page did not load")
        return {"ok": True, "status": "SUCCESS"}

    fake.calls = calls
    return fake


def test_a_clean_browser_run_exits_0(capsys):
    assert run_job.run(["home"], _collector()) == (0, True)


def test_a_swallowed_error_still_exits_1_from_the_recorded_session():
    # _run_job says SUCCESS; the session the collector recorded says error
    assert run_job.run(["home"], _collector(raise_inside=True)) == (1, True)
    assert sb.load_state(sb.feeds_dir())["paused"] is not None


# Refused only by time is "not now", exit 0; refused by anything that waits on a
# person is exit 2 (#858 review: the split #841 made for the feeds).


@pytest.mark.parametrize("rule", ["gap", "cap", "quiet hours"])
def test_a_refusal_by_time_alone_exits_0_and_runs_nothing(
    tmp_path_factory, monkeypatch, capsys, rule
):
    assert run_job.run(["home"], _collector()) == (0, True)
    h = sb._now().hour
    override = {
        "gap": {"min_gap_minutes": 240},
        "cap": {"sessions_per_day": 1},
        "quiet hours": {"quiet_hours": {"start": h, "end": (h + 2) % 24}},
    }[rule]
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, **override))
    fake = _collector()
    assert run_job.run(["subscriptions"], fake) == (0, False)
    assert fake.calls == []
    assert '"status": "REFUSED"' in capsys.readouterr().out  # still said in the log


def test_a_refusal_by_time_does_not_hide_an_earlier_failure(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, min_gap_minutes=240))
    run_job.run(["home"], _collector())
    fail = _collector()

    def keywords_fails(job):
        return {"ok": False, "error": "x"} if job == "keywords" else fail(job)

    assert run_job.run(["keywords", "home"], keywords_fails) == (1, True)


def test_a_refusal_by_time_that_leaves_jobs_unrun_exits_2_and_names_them(
    tmp_path_factory, monkeypatch, capsys
):
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, min_gap_minutes=240))
    fake = _collector()
    assert run_job.run(["home", "subscriptions", "keywords"], fake) == (2, True)
    assert fake.calls == ["home"]
    assert "not run after the refusal: keywords" in capsys.readouterr().out


def test_a_paused_youtube_exits_2_before_the_job_starts_even_beside_a_wait(
    tmp_path_factory, monkeypatch, capsys
):
    run_job.run(["home"], _collector(raise_inside=True))  # pauses YouTube
    fake = _collector()
    assert run_job.run(["home"], fake) == (2, False)
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, min_gap_minutes=240))
    assert run_job.run(["home"], fake) == (2, False)
    assert "min gap" in capsys.readouterr().out  # both reasons, and the pause decides
    assert fake.calls == []


def test_a_switched_off_youtube_exits_2():
    st = sb.load_state(sb.feeds_dir())
    st["switched_off"] = {"at": "2026-12-25", "reason": "objection", "session_id": "youtube-1"}
    sb.save_state(sb.feeds_dir(), st)
    assert run_job.run(["home"], _collector()) == (2, False)


def test_a_job_that_records_no_session_exits_2():
    def no_session(job):
        return {"ok": True, "status": "SUCCESS"}

    assert run_job.run(["home"], no_session) == (2, True)


def test_a_browser_job_that_fails_before_the_browser_exits_1_not_2(capsys):
    # 2026-12-24: subscriptions could not reach the local database (it was
    # still starting up), failed, and opened no browser. It printed "refused
    # inside the collector" and exited 2, which reads as a rule stopping it.
    def db_down(job):
        return {"ok": False, "source": job, "status": "FAILED",
                "error": "the database system is starting up"}

    assert run_job.run(["subscriptions"], db_down) == (1, True)
    out = capsys.readouterr().out
    assert "the job failed before it" in out
    assert "refused" not in out


def test_a_job_that_does_not_open_the_browser_is_judged_by_its_answer():
    assert run_job.run(["keywords"], lambda j: {"ok": True}) == (0, True)
    assert run_job.run(["keywords"], lambda j: {"ok": False, "error": "x"}) == (1, True)


# No internet (2026-12-29): the board's check, with the feeds' own hosts and wait.


@pytest.mark.parametrize("up", [True, False])
def test_the_internet_check_uses_the_feeds_own_settings(monkeypatch, capsys, up):
    import yaml

    monkeypatch.syspath_prepend(str(LANE.parent))
    from collect.browser_feeds import online

    asked = []
    monkeypatch.setattr(online, "wait_until_online", lambda *a: asked.append(a) or up)
    assert run_job.internet_check() is up
    contract = LANE.parent / "contract" / "browser_feeds.yaml"
    network = yaml.safe_load(contract.read_text(encoding="utf-8"))["network"]
    assert asked == [(tuple(network["hosts"]), network["wait_seconds"])]
    assert ("NO INTERNET" in capsys.readouterr().out) is (not up)


def test_no_internet_has_the_feeds_exit_code():
    feeds = (LANE.parent / "scripts" / "browser_feeds.py").read_text(encoding="utf-8")
    assert f"EXIT_OFFLINE = {run_job.EXIT_OFFLINE} " in feeds


# The publish step after each run (#807 review): its result is recorded and
# printed, so a sync that fails every run shows in Admin, not only in a log.


def _result(**counts):
    import json

    base = {"inserted": 0, "updated": 0, "unchanged": 0, "refused": 0,
            "waiting_for_person": 0, "written": True}
    base.update(counts)
    return "publish: rapidapi_only (...)\nwritten\n" + run_job.RESULT_PREFIX + json.dumps(base)


def test_the_sync_result_line_matches_the_sync_script():
    sync = LANE.parent / "scripts" / "sync_yt_video_articles.py"
    assert f'RESULT_PREFIX = "{run_job.RESULT_PREFIX}"' in sync.read_text(encoding="utf-8")


def test_a_clean_publish_says_what_it_published_and_what_waits():
    got = run_job.publish_result(_result(inserted=2, updated=1, waiting_for_person=5))
    status, line = run_job.publish_summary(0, got)
    assert status == "SUCCESS"
    assert line == "published 3 (new 2, changed 1), left waiting for a person 5"


def test_a_sync_with_no_result_line_is_a_failure_not_zero_published():
    assert run_job.publish_result("Traceback (most recent call last):\n  boom") is None
    status, line = run_job.publish_summary(1, None)
    assert status == "FAILED"
    assert line.startswith("failed: exit 1")
    assert "published" not in line


def test_a_refusal_is_partial_and_named():
    got = run_job.publish_result(_result(inserted=1, refused=2))
    status, line = run_job.publish_summary(1, got)
    assert status == "PARTIAL"
    assert "refused 2" in line


def test_a_missing_count_stays_missing():
    got = run_job.publish_result(_result())
    del got["waiting_for_person"]
    _, line = run_job.publish_summary(0, got)
    assert line.endswith("left waiting for a person ?")


def test_a_damaged_result_line_is_no_result():
    assert run_job.publish_result(run_job.RESULT_PREFIX + "{not json") is None

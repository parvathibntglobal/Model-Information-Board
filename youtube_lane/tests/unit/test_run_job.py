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


def test_a_refusal_exits_2_runs_nothing_and_stops_the_list(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(sb, "STOPS_PATH", _rules(tmp_path_factory, min_gap_minutes=240))
    fake = _collector()
    assert run_job.run(["home", "subscriptions"], fake) == (2, True)
    assert fake.calls == ["home"]  # subscriptions was refused by the gap, before it ran


def test_a_paused_youtube_is_refused_before_the_job_starts():
    run_job.run(["home"], _collector(raise_inside=True))  # pauses YouTube
    fake = _collector()
    assert run_job.run(["home"], fake) == (2, False)
    assert fake.calls == []


def test_a_job_that_records_no_session_exits_2():
    def no_session(job):
        return {"ok": True, "status": "SUCCESS"}

    assert run_job.run(["home"], no_session) == (2, True)


def test_a_job_that_does_not_open_the_browser_is_judged_by_its_answer():
    assert run_job.run(["keywords"], lambda j: {"ok": True}) == (0, True)
    assert run_job.run(["keywords"], lambda j: {"ok": False, "error": "x"}) == (1, True)

"""thread_radar/latest.py: the Thread Radar tab's data, from var/ or the snapshot.

No database, no network. Each test builds a throwaway repo root in tmp_path.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_PATH = (Path(__file__).resolve().parents[1]
         / "web" / "src" / "kitepulse" / "thread_radar" / "latest.py")
_spec = importlib.util.spec_from_file_location("kp_thread_radar_latest_test", _PATH)
latest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(latest)


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _reddit_run(root: Path, run_id: str, title: str) -> None:
    _write(root / "var" / "thread-radar" / run_id / "review.json", {
        "run_at": "2026-12-09T12:19:24+00:00", "model": "m",
        "threads": [{"platform": "reddit", "title": title, "model": {"fit": "high"}}]})


def test_newest_reddit_run_with_reddit_threads_wins(tmp_path):
    _reddit_run(tmp_path, "20261201T000000Z", "older")
    _reddit_run(tmp_path, "20261209T000000Z", "newer")
    # A newer run holding only X threads (`--only x`) is skipped for Reddit.
    _write(tmp_path / "var" / "thread-radar" / "20261210T000000Z" / "review.json",
           {"threads": [{"platform": "x"}]})
    out = latest.build_latest(tmp_path)
    assert out["reddit"]["run_id"] == "20261209T000000Z"
    assert out["reddit"]["threads"][0]["title"] == "newer"
    assert out["x"] is None and out["hn"] is None


def test_live_reads_every_platform_from_the_snapshot(tmp_path):
    snap = tmp_path / "snapshot.json"
    _write(snap, {"reddit": {"run_id": "R"}, "x": {"run_id": "X"}, "hn": None})
    out = latest.load_latest(tmp_path, snap)  # no var/ at all, as on live
    assert out["reddit"] == {"run_id": "R"}
    assert out["x"] == {"run_id": "X"}
    assert out["hn"] is None  # in neither: the tab says "no run yet" (rule 4)


def test_a_run_in_var_wins_over_the_snapshot(tmp_path):
    _reddit_run(tmp_path, "20261209T000000Z", "local")
    snap = tmp_path / "snapshot.json"
    _write(snap, {"reddit": {"run_id": "old"}, "x": {"run_id": "X"}, "hn": None})
    out = latest.load_latest(tmp_path, snap)
    assert out["reddit"]["run_id"] == "20261209T000000Z"
    assert out["x"] == {"run_id": "X"}  # no X run locally: the snapshot fills it


def test_no_snapshot_file_leaves_platforms_null(tmp_path):
    out = latest.load_latest(tmp_path, tmp_path / "missing.json")
    assert out == {"reddit": None, "x": None, "hn": None}


def test_an_unreadable_snapshot_fails_loudly(tmp_path):
    snap = tmp_path / "snapshot.json"
    snap.write_text("{not json", encoding="utf-8")
    with pytest.raises(latest.RunUnreadable):
        latest.load_latest(tmp_path, snap)


def test_x_post_keeps_a_missing_count_null(tmp_path):
    _write(tmp_path / "var" / "thread-radar-reach" / "20261127T000000Z" / "result.json",
           {"posts": [{"url": "u", "place": "@a", "fit": "high", "engagement": {"likes": 5}}]})
    post = latest.build_latest(tmp_path)["x"]["posts"][0]
    assert post["likes"] == 5
    assert post["views"] is None and post["replies"] is None  # rule 6: never 0

"""The YouTube lane's RapidAPI meter on the board (#748 review, point 3).

Two things are pinned:

- `collect.usage.record_rapidapi_quota(..., env_database=False)` never reaches
  for `DATABASE_URL`: the lane's DATABASE_URL is its own database, so that
  fallback would drop every reading silently. Only a named `database_url` goes
  to a database.
- `/admin/usage`'s per-meter panel knows 'youtube' and refuses a meter it does
  not know, rather than labelling it as Reddit (which the old two-arm code did
  for anything that was not 'x').
"""

from __future__ import annotations

import json

import pytest

import collect.usage as usage
import judge.app as app_module


def _no_database(monkeypatch):
    calls = []
    monkeypatch.setattr(usage, "_record_to_database", lambda **kw: calls.append(("latest", kw)))
    monkeypatch.setattr(usage, "_append_quota_reading", lambda **kw: calls.append(("history", kw)))
    return calls


def test_env_database_false_writes_the_file_only(monkeypatch, tmp_path):
    calls = _no_database(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/yt_lane_dev")
    target = tmp_path / "rapidapi-quota.json"
    assert usage.record_rapidapi_quota(
        remaining=1769860, limit=1770500, read_on="youtube", read_by="youtube_lane",
        api_key="k", path=target, env_database=False,
    )
    assert calls == []
    rec = json.loads(target.read_text(encoding="utf-8"))["meters"]["youtube"]
    assert (rec["quota_remaining"], rec["quota_limit"]) == (1769860, 1770500)
    assert rec["key_fingerprint"] and rec["key_fingerprint"] != "k"


def test_a_named_database_is_used_without_the_env_fallback(monkeypatch, tmp_path):
    calls = _no_database(monkeypatch)
    usage.record_rapidapi_quota(
        remaining=1, limit=2, read_on="youtube", path=tmp_path / "q.json",
        database_url="postgresql://board.example/db", env_database=False,
    )
    assert [c[0] for c in calls] == ["latest", "history"]
    assert all(c[1]["url"] == "postgresql://board.example/db" for c in calls)


def test_board_callers_keep_the_env_default(monkeypatch, tmp_path):
    calls = _no_database(monkeypatch)
    usage.record_rapidapi_quota(remaining=1, limit=2, read_on="reddit", path=tmp_path / "q.json")
    assert [c[0] for c in calls] == ["latest", "history"]
    assert all(c[1]["url"] is None for c in calls)  # None -> DATABASE_URL, as before


def test_the_youtube_panel_is_its_own_arm(monkeypatch):
    monkeypatch.setattr(app_module, "_rapidapi_meters", lambda: {})
    monkeypatch.setattr(app_module, "_rapidapi_series", lambda read_on: None)
    panel = app_module._rapidapi_quota("youtube")
    assert panel["arm"] == "youtube"
    assert panel["instrumented"] is False
    assert "YouTube" in panel["headline"] and "Reddit" not in panel["headline"]
    assert panel["window"]["next_boundary"] is None  # nothing dated, nothing assumed


def test_an_unknown_meter_is_refused_not_labelled_reddit():
    with pytest.raises(ValueError, match="RAPIDAPI_ARMS"):
        app_module._rapidapi_quota("tiktok")

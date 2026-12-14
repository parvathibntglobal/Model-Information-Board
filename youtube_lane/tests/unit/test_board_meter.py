"""The lane's YT-API calls reach the board's RapidAPI meter 'youtube' (#748
review, point 3). No network, no database: the board's writer is replaced."""

import httpx
import pytest

from src.services import yt_rapidapi_call_logger as cl


class _FakeUsage:
    def __init__(self):
        self.calls = []

    def record_rapidapi_quota(self, **kw):
        self.calls.append(kw)
        return True


def _call():
    req = httpx.Request(
        "GET", "https://yt-api.p.rapidapi.com/search", headers={"x-rapidapi-key": "k-123"}
    )
    resp = httpx.Response(
        200,
        headers={
            "x-ratelimit-requests-limit": "1770500",
            "x-ratelimit-requests-remaining": "1769860",
            "x-ratelimit-requests-reset": "86400",
        },
        request=req,
    )
    return req, resp


@pytest.fixture
def fake(monkeypatch):
    f = _FakeUsage()
    monkeypatch.setattr(cl, "_board_usage", lambda: f)
    return f


def test_a_call_is_one_reading_of_the_youtube_meter(fake, monkeypatch):
    monkeypatch.delenv(cl.BOARD_DB_ENV, raising=False)
    cl._record_board_meter(*_call())
    (kw,) = fake.calls
    assert kw["read_on"] == "youtube"
    assert (kw["remaining"], kw["limit"], kw["reset_seconds"]) == (1769860, 1770500, 86400)
    assert kw["api_key"] == "k-123"  # the board's writer hashes it; never stored
    assert kw["read_by"] == "youtube_lane"


def test_the_lane_database_is_never_the_fallback(fake, monkeypatch):
    # DATABASE_URL in the lane is the LANE's database; the writer must not use it.
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/yt_lane_dev")
    monkeypatch.delenv(cl.BOARD_DB_ENV, raising=False)
    cl._record_board_meter(*_call())
    assert fake.calls[0]["env_database"] is False
    assert fake.calls[0]["database_url"] is None


def test_the_board_database_is_named_explicitly(fake, monkeypatch):
    monkeypatch.setenv(cl.BOARD_DB_ENV, " postgresql://board.example/db ")
    cl._record_board_meter(*_call())
    assert fake.calls[0]["database_url"] == "postgresql://board.example/db"
    assert fake.calls[0]["env_database"] is False


def test_a_metering_failure_never_fails_the_call(monkeypatch):
    def boom():
        raise ImportError("no collect package")

    monkeypatch.setattr(cl, "_board_usage", boom)
    cl._record_board_meter(*_call())  # must not raise

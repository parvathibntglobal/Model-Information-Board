"""Phase 4 on captions only.

Tiers 2 and 3 are held unless SRT_DIRECT_YOUTUBE is true. No network.
"""

import pytest
import src.agents.srt_fetcher as sf


@pytest.fixture(autouse=True)
def _no_cache_no_settings(monkeypatch):
    import src.settings_provider as sp

    monkeypatch.setattr(sp, "get_setting_value", lambda *a, **k: None)
    monkeypatch.delenv("SRT_DIRECT_YOUTUBE", raising=False)
    monkeypatch.setattr(sf, "_cache_hit", lambda vid: None)
    monkeypatch.setattr(sf, "_s3_hit", lambda vid: None)


def _forbid(*a, **k):
    raise AssertionError("a direct-YouTube tier was called while held")


@pytest.mark.parametrize(
    "status,reason",
    [
        ("returned_none", "rapidapi_returned_empty"),
        ("no_key", "rapidapi_no_key"),
        ("exception", "rapidapi_exception"),
    ],
)
def test_tiers_2_and_3_are_held_by_default(monkeypatch, status, reason):
    monkeypatch.setattr(sf, "_try_rapidapi", lambda vid, lang="en": (None, status))
    monkeypatch.setattr(sf, "_try_transcript_api", _forbid)
    path, why, extras = sf.fetch_srt("abcdefghijk")
    assert path is None and why == reason
    assert extras["transcript_api"] == extras["transcript_api_cookies"] == "held"


def test_rapidapi_hit_returns_before_the_hold(monkeypatch):
    monkeypatch.setattr(
        sf, "_try_rapidapi", lambda vid, lang="en": ("downloads/abcdefghijk.srt", "ok")
    )
    monkeypatch.setattr(sf, "_try_transcript_api", _forbid)
    assert sf.fetch_srt("abcdefghijk")[2]["source"] == "rapidapi"


def test_switch_on_reaches_tier_2(monkeypatch):
    monkeypatch.setenv("SRT_DIRECT_YOUTUBE", "true")
    monkeypatch.setenv("SRT_FETCHER_USE_COOKIES", "false")
    calls = []
    monkeypatch.setattr(sf, "_try_rapidapi", lambda vid, lang="en": (None, "returned_none"))
    monkeypatch.setattr(
        sf,
        "_try_transcript_api",
        lambda vid, use_cookies, langs=None: calls.append(use_cookies) or (None, "no_track"),
    )
    assert sf.fetch_srt("abcdefghijk")[1] == "no_caption_track" and calls == [False]

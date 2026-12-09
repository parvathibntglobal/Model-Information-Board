"""The photo module's User-Agent rule is the collector's, copied (Parvathi,
#701 review, 2026-11-30).

judge/news_report_photos.py cannot import collect/http.py - judge/ never
imports collect/ (tests/test_lane_boundary.py) - so it repeats the NFR-5 rule.
Two copies drift; this test holds them together. A test may import both sides.
"""

from __future__ import annotations

import pytest

from collect import http
from judge import news_report_photos as photos


def test_the_placeholder_lists_are_the_same():
    assert tuple(photos._PLACEHOLDERS) == tuple(http.PLACEHOLDER_MARKERS)


@pytest.mark.parametrize(
    "ua",
    [
        "",
        "   ",
        "modelboard/0.1",  # no contact URL
        "modelboard/0.1 (+https://your-contact-url.example)",  # the shipped placeholder
        "modelboard/0.1 (+http://localhost:8000)",
        "modelboard/0.1 (+https://example.org/x)",
        "modelboard/0.1 (+https://modelboard.invalid/project)",  # a real-looking one
    ],
)
def test_both_sides_refuse_and_accept_the_same_user_agents(ua, monkeypatch):
    monkeypatch.setenv("UNSPLASH_ACCESS_KEY", "k")
    monkeypatch.setenv("USER_AGENT", ua)
    try:
        http.assert_identifying_user_agent(ua)
        collector_accepts = True
    except http.UserAgentError:
        collector_accepts = False
    try:
        photos._headers()
        photos_accepts = True
    except photos.PhotoError:
        photos_accepts = False
    assert photos_accepts == collector_accepts, ua

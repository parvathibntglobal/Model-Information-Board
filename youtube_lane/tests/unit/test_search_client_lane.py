"""Keyword search.

The upload_date option and the 200-with-error reply (ours, 2026-12-11). No network.
"""

import src.services.rapidapi_search_client as rsc


class _Resp:
    def __init__(self, body):
        import json

        self.status_code = 200
        self.text = json.dumps(body)
        self._body = body
        self.headers = {}

    def json(self):
        return self._body


class _FakeClient:
    body = None
    sent = None

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url, headers=None, params=None):
        _FakeClient.sent = params
        return _Resp(_FakeClient.body)


def _client(monkeypatch, body, **kw):
    monkeypatch.setattr(rsc.httpx, "Client", _FakeClient)
    _FakeClient.body = body
    return rsc.RapidAPISearchClient(api_key="test-not-a-key", **kw)


def test_no_upload_date_unless_asked(monkeypatch):
    c = _client(monkeypatch, {"data": []})
    assert "upload_date" not in c._params("x")
    c2 = _client(monkeypatch, {"data": []}, upload_date="month")
    assert c2._params("x")["upload_date"] == "month"
    assert c2._params("x")["sort_by"] == "relevance"


def test_a_200_with_an_error_body_is_a_failure(monkeypatch):
    c = _client(
        monkeypatch, {"error": "Invalid request. Invalid filter(s): upload_date", "code": "403"}
    )
    res = c.search("x")
    assert res["ok"] is False and "Invalid filter" in res["error"] and res["data"] is None


def test_a_normal_reply_is_ok_and_carries_the_date_option(monkeypatch):
    c = _client(
        monkeypatch, {"data": [{"type": "video", "videoId": "abcdefghijk"}]}, upload_date="month"
    )
    res = c.search("x")
    assert res["ok"] is True and res["data"]["data"][0]["videoId"] == "abcdefghijk"
    assert _FakeClient.sent["upload_date"] == "month"

"""The lane's gate on a paid model (src/services/llm_gate.py).

No network and no database: the gate's decision is a function of three settings
and its own record file, and the transport is exercised against a fake "next"
send, so nothing here can reach OpenRouter.
"""

import importlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

MODEL = "deepseek/deepseek-v4.1-flash"
URL = "https://openrouter.ai/api/v1/chat/completions"


@pytest.fixture
def gate(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_BY_HAND", "false")
    from src.services import llm_by_hand, llm_gate

    monkeypatch.setattr(llm_by_hand, "ACTIVE", False)
    monkeypatch.setattr(llm_gate, "LOG_DIR", tmp_path)
    monkeypatch.setenv(llm_gate.MODEL_ENV, MODEL)
    monkeypatch.setenv(llm_gate.BUDGET_ENV, "0.50")
    monkeypatch.setenv(llm_gate.CALLS_ENV, "3")
    return llm_gate


def _lines(gate):
    path = gate.calls_file()
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _sent(gate, cost, at=None):
    gate._append({"at": (at or datetime.now(UTC)).isoformat(), "kind": "sent", "cost_usd": cost})


def test_all_settings_present_and_under_both_limits_allows(gate):
    assert gate.refusal(MODEL) is None


@pytest.mark.parametrize("name", ["MODEL_ENV", "BUDGET_ENV", "CALLS_ENV"])
def test_a_missing_setting_refuses_and_never_allows(gate, monkeypatch, name):
    monkeypatch.delenv(getattr(gate, name))
    assert getattr(gate, name) in gate.refusal(MODEL)


@pytest.mark.parametrize("value", ["", "abc", "0", "-1"])
def test_an_unusable_budget_refuses(gate, monkeypatch, value):
    monkeypatch.setenv(gate.BUDGET_ENV, value)
    assert gate.BUDGET_ENV in gate.refusal(MODEL)


def test_another_model_is_refused(gate):
    assert "only" in gate.refusal("google/gemini-2.5-flash")
    assert gate.refusal(None) is not None


def test_reported_cost_at_the_budget_refuses(gate):
    _sent(gate, 0.30)
    assert gate.refusal(MODEL) is None
    _sent(gate, 0.20)
    assert gate.BUDGET_ENV in gate.refusal(MODEL)


def test_a_call_with_no_reported_cost_is_not_free_the_call_cap_bounds_it(gate):
    for _ in range(3):
        _sent(gate, None)
    calls, usd, unpriced = gate.today_so_far()
    assert (calls, usd, unpriced) == (3, 0.0, 3)
    assert gate.CALLS_ENV in gate.refusal(MODEL)


def test_yesterdays_calls_and_refusals_do_not_count(gate):
    _sent(gate, 9.0, at=datetime(2026, 12, 16, 23, 59, tzinfo=UTC))
    gate.record_refused(MODEL, "x", "why")
    now = datetime(2026, 12, 17, 0, 1, tzinfo=UTC)
    assert gate.today_so_far(now) == (0, 0.0, 0)


def test_an_unreadable_line_counts_as_an_unpriced_call(gate):
    gate.LOG_DIR.mkdir(parents=True, exist_ok=True)
    gate.calls_file().write_text("not json\n", encoding="utf-8")
    assert gate.today_so_far() == (1, 0.0, 1)


def test_the_cost_recorded_is_the_response_s_own_or_none(gate):
    row = gate.record_sent(MODEL, "c", 200, {"id": "gen-1", "model": MODEL,
                                             "usage": {"prompt_tokens": 10, "completion_tokens": 5,
                                                       "cost": 0.0012}})
    assert (row["cost_usd"], row["generation_id"], row["input_tokens"]) == (0.0012, "gen-1", 10)
    assert gate.record_sent(MODEL, "c", 200, {"id": "gen-2", "usage": {"prompt_tokens": 9}})[
        "cost_usd"] is None
    assert gate.record_sent(MODEL, "c", 502, None)["cost_usd"] is None


def _client(gate, monkeypatch, seen):
    def fake_next(self, request, **kwargs):
        seen.append(str(request.url))
        return httpx.Response(200, json={"id": "gen-9", "model": MODEL,
                                         "usage": {"prompt_tokens": 3, "completion_tokens": 2,
                                                   "cost": 0.0004},
                                         "choices": [{"message": {"content": "ok"}}]},
                              request=request)

    monkeypatch.setattr(gate, "_next_httpx_send", fake_next)
    return httpx.Client()


def test_a_permitted_request_is_sent_once_and_written_down(gate, monkeypatch):
    seen = []
    with _client(gate, monkeypatch, seen) as c:
        r = gate._httpx_send(c, c.build_request("POST", URL, json={"model": MODEL, "messages": []},
                                                headers={"Authorization": "Bearer real"}))
    assert r.status_code == 200 and seen == [URL]
    (row,) = _lines(gate)
    assert (row["kind"], row["cost_usd"], row["generation_id"]) == ("sent", 0.0004, "gen-9")


def test_a_refused_request_never_reaches_the_network_and_is_written_down(gate, monkeypatch):
    seen = []
    monkeypatch.delenv(gate.BUDGET_ENV)
    with _client(gate, monkeypatch, seen) as c:
        r = gate._httpx_send(c, c.build_request("POST", URL, json={"model": MODEL, "messages": []},
                                                headers={"Authorization": "Bearer real"}))
    assert r.status_code == 503 and seen == []
    assert "nothing sent" in r.json()["error"]["message"]
    (row,) = _lines(gate)
    assert row["kind"] == "refused" and gate.BUDGET_ENV in row["why"]


def test_other_openrouter_requests_and_other_hosts_pass_untouched(gate, monkeypatch):
    seen = []
    with _client(gate, monkeypatch, seen) as c:
        gate._httpx_send(c, c.build_request("GET", "https://openrouter.ai/api/v1/generation?id=g"))
        gate._httpx_send(c, c.build_request("POST", "https://example.com/v1/chat/completions",
                                            json={"model": "x"}))
    assert len(seen) == 2 and _lines(gate) == []


def test_with_by_hand_on_the_gate_does_nothing(gate, monkeypatch):
    from src.services import llm_by_hand

    monkeypatch.setattr(llm_by_hand, "ACTIVE", True)
    assert gate._gated("POST", URL) is False


def test_the_module_has_no_default_for_any_setting():
    gate = importlib.import_module("src.services.llm_gate")
    src = Path(gate.__file__).read_text(encoding="utf-8")
    assert 'os.getenv(name) or ""' in src and "os.getenv(MODEL_ENV) or \"\"" in src
    assert "0.5" not in src.split('"""', 2)[2]

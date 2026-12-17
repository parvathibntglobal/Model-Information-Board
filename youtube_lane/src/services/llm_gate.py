"""The lane's gate on a paid model. OURS, not the team's (anooj, 2026-12-17).

anooj, 2026-12-17: "Give the lane a real model"; the model and the cap are his
(`deepseek/deepseek-v4-flash`, V4 Flash 0423; $0.50 a day). With `LLM_BY_HAND=true` nothing
here runs: `llm_by_hand` answers every request from a file and no request leaves
the machine. With it off, the team's agents call OpenRouter as they always did,
and this module stands between them and the network for one kind of request, a
POST to `.../chat/completions`:

- BEFORE the call, it refuses (503, so the team's code takes its own fallback,
  exactly as it does when by-hand has no reply) unless ALL of these hold. None
  has a default: a missing or unreadable setting refuses, it never allows.
    LANE_LLM_MODEL              the one model a request may name
    LANE_LLM_DAILY_BUDGET_USD   today's reported cost must be under this
    LANE_LLM_MAX_CALLS_PER_DAY  today's calls must be under this
  The call count is there because a cost OpenRouter has not reported yet is
  not $0: the budget counts reported costs only, and the count bounds the rest.
  "Today" is the UTC day, as spend_ledger's is.
- A call is COUNTED WHEN IT IS LET THROUGH, not when it is answered (#795
  review): the check and an `admitted` line are one step under a lock that
  holds across threads and processes (var/llm_gate/calls.lock), so calls in
  flight at once, from overlapping scheduled runs or parallel requests, cannot
  all pass the limits before any of them is written down.
- AFTER the call, it appends a `sent` line with the same call id: when, the
  caller, the model asked and the model that answered, OpenRouter's generation
  id, its token counts and its cost WHEN THE RESPONSE CARRIED ONE (`usage.cost`,
  else `usage.total_cost`). No cost is estimated here. That file is what the
  budget above reads and what scripts/yt_lane_spend.py turns into spend_ledger
  rows (stage `yt_lane`); a line with no cost is priced there from OpenRouter's
  own /generation answer, or waits. An `admitted` line with no `sent` line (the
  process died during the call) is reported there as billing unknown.
- A STREAMED request is refused (#795 review): its answer arrives in pieces
  after this returns, so it carries no generation id and no cost to record.
  None of the team's steps streams (checked 2026-12-17: no `stream=True` and no
  `"stream": true` in youtube_lane/src), so this refuses nothing they send.
- A refusal is a line too (`refused`, with why), so a day the gate stopped is
  visible and is not read as a quiet day.

`model_setting_problems()` lists the settings that name a model other than
LANE_LLM_MODEL. The team's steps read OPENROUTER_MODEL from the lane
database's `settings` table first and the environment second, and several fall
back to a model of their own when both are empty; any of those that differs
is refused on every call. port/run_job.py prints the list before a run.

Every other OpenRouter request (the team's cost lookup, a model list) passes
untouched. A request by-hand answers never reaches this module's network path.

Import AFTER src.services.llm_by_hand and BEFORE src.llm_call_monitor
(internal_api.py does), so by-hand is asked first and the team's monitor still
wraps both.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
import traceback
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import requests
from src.services import llm_by_hand

LOGGER = logging.getLogger("yt.llm_gate")
LOG_DIR = Path(__file__).resolve().parents[2] / "var" / "llm_gate"
MODEL_ENV = "LANE_LLM_MODEL"
BUDGET_ENV = "LANE_LLM_DAILY_BUDGET_USD"
CALLS_ENV = "LANE_LLM_MAX_CALLS_PER_DAY"


def calls_file() -> Path:
    return LOG_DIR / "calls.jsonl"


_THREAD_LOCK = threading.Lock()
#: How long a caller waits for another process's check-and-admit. Only that
#: step is under the lock, never the call itself, so a wait this long means a
#: process died holding it; then the call is refused, never let through unchecked.
LOCK_WAIT_SECONDS = 30


@contextlib.contextmanager
def _locked():
    """The check-and-admit step, one at a time across threads and processes."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK, open(LOG_DIR / "calls.lock", "a+b") as fh:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise TimeoutError("the gate's lock was held too long") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _positive(name: str, kind):
    """The setting as a positive number, or None with why it cannot be used."""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return None, f"{name} is not set"
    try:
        value = kind(raw)
    except ValueError:
        return None, f"{name} is {raw!r}, not a number"
    if not value > 0:
        return None, f"{name} is {raw!r}, not above zero"
    return value, None


def today_so_far(now: datetime | None = None) -> tuple[int, float, int]:
    """(calls let through, reported usd, calls with no reported cost) for the UTC day.

    A call counts from its `admitted` line, so one still in flight is already
    counted; its cost comes from its `sent` line when that arrives. A `sent`
    line with no call id (written before admission existed) is its own call. A
    line that cannot be read counts as one unpriced call: a damaged record of
    spending is never read as no spending.
    """
    day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    calls, usd, priced, damaged = 0, 0.0, 0, 0
    path = calls_file()
    if not path.exists():
        return 0, 0.0, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            at, kind, cost = str(row["at"]), row["kind"], row.get("cost_usd")
        except (ValueError, KeyError, TypeError):
            damaged += 1
            continue
        if not at.startswith(day):
            continue
        if kind == "admitted" or (kind == "sent" and not row.get("call_id")):
            calls += 1
        if kind == "sent" and isinstance(cost, (int, float)) and not isinstance(cost, bool):
            usd += float(cost)
            priced += 1
    return calls + damaged, usd, calls - priced + damaged


def refusal(model_asked, now: datetime | None = None) -> str | None:
    """Why this call may not be sent, or None when it may."""
    model = (os.getenv(MODEL_ENV) or "").strip()
    if not model:
        return f"{MODEL_ENV} is not set"
    if model_asked != model:
        return f"the request names model {model_asked!r}; only {model!r} is sent"
    budget, why = _positive(BUDGET_ENV, float)
    if why:
        return why
    max_calls, why = _positive(CALLS_ENV, int)
    if why:
        return why
    calls, usd, _unpriced = today_so_far(now)
    if usd >= budget:
        return f"today's reported cost ${usd:.4f} has reached {BUDGET_ENV} ${budget:.2f}"
    if calls >= max_calls:
        return f"today's {calls} calls have reached {CALLS_ENV} {max_calls}"
    return None


def admit(model_asked, caller: str, streamed: bool = False) -> tuple[str | None, str | None]:
    """(call id, None) when the call may be sent, (None, why) when it may not.

    The check and the `admitted` line are one step under the lock, so the next
    caller's check already counts this call.
    """
    if streamed:
        why = "a streamed request carries no generation id or cost to record"
        record_refused(model_asked, caller, why)
        return None, why
    try:
        with _locked():
            why = refusal(model_asked)
            if why is None:
                call_id = uuid.uuid4().hex
                _append({"at": datetime.now(UTC).isoformat(), "kind": "admitted",
                         "call_id": call_id, "caller": caller, "model_asked": model_asked})
                return call_id, None
    except TimeoutError as exc:
        why = str(exc)
    record_refused(model_asked, caller, why)
    return None, why


def model_setting_problems() -> list[str]:
    """Each setting a step reads its model from that names another model.

    Empty when LANE_LLM_MODEL is unset: then every call is refused anyway, and
    that refusal says why.
    """
    model = (os.getenv(MODEL_ENV) or "").strip()
    if not model:
        return []
    found = []
    env = (os.getenv("OPENROUTER_MODEL") or "").strip()
    try:
        from src.settings_provider import get_setting_value

        table = (get_setting_value("OPENROUTER_MODEL") or "").strip()
    except Exception as exc:  # noqa: BLE001  (an unreadable table is said, not skipped)
        found.append(f"the settings table could not be read ({type(exc).__name__})")
        table = ""
    if table and table != model:
        found.append(f"OPENROUTER_MODEL in the lane's settings table is {table!r}; "
                     "most steps read it before the environment")
    if env != model:
        # Some steps read the environment only, and fall back to a model of
        # their own when it is empty, so it must match whatever the table says.
        found.append(f"OPENROUTER_MODEL in the environment is {env or 'not set'!r}")
    for fb in (os.getenv("OPENROUTER_FALLBACK_MODELS") or "").split(","):
        if fb.strip() and fb.strip() != model:
            found.append(f"OPENROUTER_FALLBACK_MODELS names {fb.strip()!r}")
    return found


def _caller() -> str:
    for fr in reversed(traceback.extract_stack()[:-1]):
        f = fr.filename.replace("\\", "/")
        if "/src/" in f and not any(
            s in f for s in ("llm_gate", "llm_by_hand", "llm_call_monitor")
        ):
            return f"{f.split('/src/', 1)[1]}:{fr.lineno} {fr.name}"
    return "unknown"


def _append(row: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(calls_file(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _reported_cost(usage: dict):
    for key in ("cost", "total_cost"):
        v = usage.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def record_sent(model_asked, caller: str, status: int, payload,
                call_id: str | None = None) -> dict:
    """One `sent` line for a call that reached OpenRouter, whatever it answered."""
    body = payload if isinstance(payload, dict) else {}
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    row = {
        "at": datetime.now(UTC).isoformat(),
        "kind": "sent",
        "call_id": call_id,
        "caller": caller,
        "model_asked": model_asked,
        "model_answered": body.get("model"),
        "http_status": status,
        "generation_id": body.get("id"),
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "cost_usd": _reported_cost(usage),
    }
    _append(row)
    return row


def record_refused(model_asked, caller: str, why: str) -> None:
    _append({"at": datetime.now(UTC).isoformat(), "kind": "refused", "caller": caller,
             "model_asked": model_asked, "why": why})
    LOGGER.warning("llm_gate.refused caller=%s why=%s", caller, why)


def _gated(method: str, url: str) -> bool:
    return (
        not llm_by_hand.ACTIVE
        and llm_by_hand._is_openrouter(url)
        and (method or "").upper() == "POST"
        and urlparse(url).path.endswith("/chat/completions")
    )


def _body_of(body: bytes) -> dict:
    try:
        parsed = json.loads(body or b"{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _model_of(body: bytes):
    return _body_of(body).get("model")


def _streams(body: bytes, kwargs) -> bool:
    """Whether the answer would arrive streamed: asked in the body or the send."""
    return bool(kwargs.get("stream")) or _body_of(body).get("stream") is True


def _refused_payload(why: str) -> dict:
    return {"error": {"message": f"lane model gate: {why}; nothing sent"}}


def _json_of(resp):
    try:
        return resp.json()
    except Exception:  # noqa: BLE001  (a body that is not JSON is recorded as such)
        return None


_next_requests_send = requests.Session.send
_next_httpx_send = httpx.Client.send
_next_httpx_async_send = httpx.AsyncClient.send


def _requests_send(self, request, **kwargs):
    url = request.url or ""
    if not _gated(request.method or "", url) or llm_by_hand._handles(url, request.headers):
        return _next_requests_send(self, request, **kwargs)
    body = request.body if isinstance(request.body, bytes) else (request.body or "").encode("utf-8")
    model, caller = _model_of(body), _caller()
    call_id, why = admit(model, caller, _streams(body, kwargs))
    if why:
        resp = requests.Response()
        resp.status_code = 503
        resp._content = json.dumps(_refused_payload(why)).encode("utf-8")
        resp.headers = requests.structures.CaseInsensitiveDict(
            {"Content-Type": "application/json"}
        )
        resp.url, resp.request, resp.encoding = url, request, "utf-8"
        return resp
    resp = _next_requests_send(self, request, **kwargs)
    record_sent(model, caller, resp.status_code, _json_of(resp), call_id)
    return resp


def _httpx_send(self, request, **kwargs):
    url = str(request.url)
    if not _gated(request.method, url) or llm_by_hand._handles(url, request.headers):
        return _next_httpx_send(self, request, **kwargs)
    body = request.read()
    model, caller = _model_of(body), _caller()
    call_id, why = admit(model, caller, _streams(body, kwargs))
    if why:
        return httpx.Response(503, json=_refused_payload(why), request=request)
    resp = _next_httpx_send(self, request, **kwargs)
    record_sent(model, caller, resp.status_code, _json_of(resp), call_id)
    return resp


async def _httpx_async_send(self, request, **kwargs):
    url = str(request.url)
    if not _gated(request.method, url) or llm_by_hand._handles(url, request.headers):
        return await _next_httpx_async_send(self, request, **kwargs)
    body = request.read()
    model, caller = _model_of(body), _caller()
    call_id, why = admit(model, caller, _streams(body, kwargs))
    if why:
        return httpx.Response(503, json=_refused_payload(why), request=request)
    resp = await _next_httpx_async_send(self, request, **kwargs)
    record_sent(model, caller, resp.status_code, _json_of(resp), call_id)
    return resp


requests.Session.send = _requests_send  # type: ignore[assignment]
httpx.Client.send = _httpx_send  # type: ignore[assignment]
httpx.AsyncClient.send = _httpx_async_send  # type: ignore[assignment]

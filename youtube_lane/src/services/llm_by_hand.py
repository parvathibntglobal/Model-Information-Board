"""Claude Code as the lane's model, by hand. OURS, not the team's.

anooj, 2026-12-11: "claude code by hand" (for selection, as for keyword
mining). The team's agents build their OpenRouter chat request and parse its
answer as they always do; only the transport is replaced, the way the
official-API bridge replaces RapidAPI (both patch the HTTP client, the team's
own pattern in src/llm_call_monitor.py).

- Active when LLM_BY_HAND=true. Then NO request to openrouter.ai leaves this
  machine. A POST to .../chat/completions is written to
  var/llm_by_hand/<stamp>-<id>.request.json (model, messages, caller) and
  .prompt.txt (the same messages, readable). The answer is the text a person
  (Claude Code) writes into <stamp>-<id>.reply.txt; it is returned in
  OpenRouter's response shape, so the team's own parsing reads it. Any other
  openrouter.ai request (a cost lookup) is answered 503 here.
- Waiting: the call waits for the reply file for LLM_BY_HAND_WAIT_SECONDS
  (default 0). Set it only on a run someone is watching; with 0, the request
  is recorded and answered 503 at once, so a scheduled job never blocks. A
  chat request answered 503 (no reply, or another model) is noted with
  llm_waiting, and the asking selection step keeps its videos waiting for the
  next run instead of taking the team's fallback (#795 review).
- The placeholder key OPENROUTER_API_KEY=by-hand is refused (503) even when
  the switch is off, so it can never be sent to OpenRouter.
- Only model claude-code-by-hand is answered. The team's agents take the
  model from the settings table first (OPENROUTER_MODEL), and the team's
  llm_call_monitor (imported after this module, so it wraps it) records the
  model the REQUEST names. A request naming another model is refused (503):
  answering it would put a model in llm_usage_log that never answered.
- No usage and no cost are invented: the response carries neither. It does
  carry an id, byhand-<stamp>-<hash>-<random>, so the two rows the team's
  code writes per call (the agent's track_llm_usage row and the monitor's
  auto_monitor row) merge on generation_id into one, as they do for a real
  OpenRouter reply. Given an id, the tracker asks /api/v1/generation for the
  cost; that GET is answered 503 here (three attempts, about 4 s), so
  cost_usd stays NULL.

Import this module BEFORE src.llm_call_monitor (internal_api.py does).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import requests
from dotenv import load_dotenv
from src.services import llm_waiting

# internal_api.py calls load_dotenv() only after its imports, and the switch
# below is read at import time; existing environment values win.
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

LOGGER = logging.getLogger("yt.llm_by_hand")
ACTIVE = (os.getenv("LLM_BY_HAND") or "").strip().lower() in {"1", "true", "yes", "on"}
PLACEHOLDER_KEY = "by-hand"
PACK = Path(__file__).resolve().parents[2] / "var" / "llm_by_hand"
HAND_MODEL = "claude-code-by-hand"


def _wait_seconds() -> float:
    try:
        return float(os.getenv("LLM_BY_HAND_WAIT_SECONDS") or 0)
    except ValueError:
        return 0.0


def _is_openrouter(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _caller() -> str:
    """The first frame outside this module and the HTTP libraries."""
    for fr in reversed(traceback.extract_stack()[:-1]):
        f = fr.filename.replace("\\", "/")
        if (
            "/src/" in f
            and "llm_by_hand" not in f
            and "llm_call_monitor" not in f
            and "yt_rapidapi_call_logger" not in f
            and "official_api_bridge" not in f
        ):
            return f"{f.split('/src/', 1)[1]}:{fr.lineno} {fr.name}"
    return "unknown"


def _message_text(m) -> str:
    content = m.get("content")
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)


def _answer(method: str, url: str, body: bytes, auth: str) -> tuple[int, dict]:
    """Returns (status, OpenRouter-shaped JSON body)."""
    if not ACTIVE:
        return 503, {
            "error": {
                "message": "OPENROUTER_API_KEY is the by-hand placeholder "
                "but LLM_BY_HAND is off; nothing sent"
            }
        }
    path = urlparse(url).path
    if method != "POST" or not path.endswith("/chat/completions"):
        return 503, {
            "error": {
                "message": "by-hand mode: no OpenRouter request leaves this machine "
                f"({method} {path})"
            }
        }
    try:
        req = json.loads(body or b"{}")
    except Exception:
        req = {}
    if req.get("model") != HAND_MODEL:
        LOGGER.warning("llm_by_hand.refused model=%r", req.get("model"))
        # PORT FIX (ours, #795 review): the asking step keeps its videos waiting.
        llm_waiting.note_not_answered(f"by-hand: the request names model {req.get('model')!r}")
        return 503, {
            "error": {
                "message": f"by-hand: the request names model {req.get('model')!r}; only "
                f"{HAND_MODEL!r} is answered (set OPENROUTER_MODEL in the settings table)"
            }
        }
    messages = req.get("messages") or []
    rid = hashlib.sha256(json.dumps(messages, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    PACK.mkdir(parents=True, exist_ok=True)
    base = PACK / f"{stamp}-{rid}"
    meta = {
        "id": rid,
        "asked_at": stamp,
        "caller": _caller(),
        "model_asked": req.get("model"),
        "temperature": req.get("temperature"),
        "response_format": req.get("response_format"),
        "messages": messages,
    }
    base.with_suffix(".request.json").write_text(
        json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    readable = "\n\n".join(
        f"===== {m.get('role')} =====\n{_message_text(m)}" for m in messages
    )
    base.with_suffix(".prompt.txt").write_text(readable, encoding="utf-8")
    reply = base.with_suffix(".reply.txt")
    wait = _wait_seconds()
    LOGGER.warning(
        "llm_by_hand.request id=%s caller=%s file=%s wait=%ss", rid, meta["caller"], base.name, wait
    )
    deadline = time.time() + wait
    while not reply.exists() and time.time() < deadline:
        time.sleep(2)
    if not reply.exists():
        LOGGER.warning(
            "llm_by_hand.no_reply id=%s file=%s (the asking step keeps its videos waiting)",
            rid, base.name,
        )
        # PORT FIX (ours, #795 review): nobody answered, so nothing was decided.
        llm_waiting.note_not_answered(f"by-hand: no reply in {wait:g}s")
        return 503, {"error": {"message": f"by-hand: no reply in {wait:g}s for {base.name}"}}
    time.sleep(0.5)  # let the writer finish
    content = reply.read_text(encoding="utf-8")
    LOGGER.warning("llm_by_hand.reply id=%s chars=%d", rid, len(content))
    return 200, {
        "id": f"byhand-{base.name}-{secrets.token_hex(3)}",
        "model": HAND_MODEL,
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": content},
            }
        ],
    }


def _auth_of(headers) -> str:
    try:
        return str(headers.get("Authorization") or headers.get("authorization") or "")
    except Exception:
        return ""


def _handles(url: str, headers) -> bool:
    return _is_openrouter(url) and (ACTIVE or _auth_of(headers).endswith(" " + PLACEHOLDER_KEY))


_orig_requests_send = requests.Session.send
_orig_httpx_send = httpx.Client.send
_orig_httpx_async_send = httpx.AsyncClient.send


def _requests_send(self, request, **kwargs):
    if not _handles(request.url or "", request.headers):
        return _orig_requests_send(self, request, **kwargs)
    body = request.body if isinstance(request.body, bytes) else (request.body or "").encode("utf-8")
    status, payload = _answer(
        request.method or "", request.url or "", body, _auth_of(request.headers)
    )
    resp = requests.Response()
    resp.status_code = status
    resp._content = json.dumps(payload).encode("utf-8")
    resp.headers = requests.structures.CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.url = request.url
    resp.request = request
    resp.encoding = "utf-8"
    return resp


def _httpx_send(self, request, **kwargs):
    if not _handles(str(request.url), request.headers):
        return _orig_httpx_send(self, request, **kwargs)
    status, payload = _answer(
        request.method, str(request.url), request.read(), _auth_of(request.headers)
    )
    return httpx.Response(status, json=payload, request=request)


async def _httpx_async_send(self, request, **kwargs):
    if not _handles(str(request.url), request.headers):
        return await _orig_httpx_async_send(self, request, **kwargs)
    import asyncio

    status, payload = await asyncio.to_thread(
        _answer, request.method, str(request.url), request.read(), _auth_of(request.headers)
    )
    return httpx.Response(status, json=payload, request=request)


requests.Session.send = _requests_send  # type: ignore[assignment]
httpx.Client.send = _httpx_send  # type: ignore[assignment]
httpx.AsyncClient.send = _httpx_async_send  # type: ignore[assignment]

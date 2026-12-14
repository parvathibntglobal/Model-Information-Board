"""Phase 1 check: the team's run recorder and both cost-logging paths, offline.

Run from youtube_lane/ with POSTGRES_URL set (see .env):
    .venv/Scripts/python.exe port/phase1_check.py

1. record_cron_run: one SUCCESS row and one FAILED row in cron_runs.
2. track_llm_usage: one explicit row in llm_usage_log (source youtube, a
   generation id, a cost given by the caller, so no lookup is made).
3. llm_call_monitor: an httpx call to the OpenRouter chat URL is sent through
   httpx.MockTransport, so nothing leaves this machine; the monitor's patched
   Client.send must still log it with step_label 'auto'.
Prints what each wrote, read back from the database.
"""

import json
import os
import sys
import uuid

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import httpx  # noqa: E402
import psycopg  # noqa: E402
import src.llm_call_monitor  # noqa: E402,F401  (activates the patch, as internal_api does)
from src.jobs._cron_run_recorder import record_cron_run  # noqa: E402
from src.llm_usage_tracker import track_llm_usage  # noqa: E402

tag = uuid.uuid4().hex[:8]

# 1. run recorder
with record_cron_run(f"phase1_check_ok_{tag}") as ctx:
    ctx["counters"]["candidates"] = 3
    ctx["counters"]["processed"] = 3
try:
    with record_cron_run(f"phase1_check_fail_{tag}") as ctx:
        ctx["counters"]["candidates"] = 2
        raise RuntimeError("deliberate failure for the check")
except RuntimeError:
    pass

# 2. explicit usage row
gen_explicit = f"gen-explicit-{tag}"
track_llm_usage(
    module="phase1_check",
    step_label="explicit",
    model="google/gemini-2.5-flash",
    prompt_tokens=100,
    completion_tokens=20,
    total_tokens=120,
    latency_ms=5,
    http_status=200,
    cost_usd=0.00008,
    generation_id=gen_explicit,
)

# 3. auto-intercepted call through a mock transport (no network)
gen_auto = f"gen-auto-{tag}"


def handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": gen_auto,
            "model": "google/gemini-2.5-flash",
            "choices": [{"message": {"role": "assistant", "content": "ok"}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55},
        },
    )


with httpx.Client(transport=httpx.MockTransport(handler)) as client:
    client.post(
        "https://openrouter.ai/api/v1/chat/completions",
        json={
            "model": "google/gemini-2.5-flash",
            "messages": [{"role": "user", "content": "phase 1 check\nsecond line"}],
        },
    )

with psycopg.connect(os.environ["POSTGRES_URL"]) as conn:
    print("cron_runs:")
    for r in conn.execute(
        "SELECT cron_name, status, counters, error_summary, ended_at IS NOT NULL "
        "FROM cron_runs WHERE cron_name LIKE %s ORDER BY id",
        (f"%{tag}",),
    ):
        print("  ", r[0], r[1], json.dumps(r[2]), r[3], "ended" if r[4] else "NOT ENDED")
    print("llm_usage_log:")
    for r in conn.execute(
        "SELECT source, module, step_label, model, prompt_tokens, completion_tokens, "
        "cost_usd, generation_id, http_status, prompt_preview "
        "FROM llm_usage_log WHERE generation_id IN (%s, %s) ORDER BY id",
        (gen_explicit, gen_auto),
    ):
        print("  ", r)

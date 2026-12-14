"""Prove src/services/llm_by_hand.py end to end, on throwaway inputs. OURS.

    .venv/Scripts/python.exe port/llm_by_hand_check.py

1. requests transport: the team's Home selection call_llm sends one fake
   video; a thread plays Claude Code and writes the reply file; the team's
   parser must return that decision.
2. httpx transport: the same through the multi-signal agent's call_llm.
3. Wait 0: no reply file, so the call must fail fast with 503 and leave its
   request file; the team's fallback would run.
4. Placeholder key with the switch off: refused (503), nothing sent.
5. A request naming any other model is refused (503) and leaves no file.
6. Both agents take the model from the settings table first, so that row
   must say claude-code-by-hand (else check 5 refuses every real call).
7. llm_usage_log: the team's code writes two rows per call (the agent's
   track_llm_usage row and llm_call_monitor's auto_monitor row) and merges
   them on generation_id, so each answered call must leave exactly ONE row,
   model claude-code-by-hand, with a byhand- id and no cost.
Those rows and this check's files are deleted at the end.
No request reaches OpenRouter: the transport answers every one.
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["LLM_BY_HAND"] = "true"
os.environ["OPENROUTER_API_KEY"] = "by-hand"
os.environ["OPENROUTER_MODEL"] = "claude-code-by-hand"
os.environ["LLM_BY_HAND_WAIT_SECONDS"] = "30"

import psycopg  # noqa: E402
import src.llm_call_monitor  # noqa: E402,F401
import src.services.llm_by_hand as hand  # noqa: E402  (before the monitor, as in internal_api)
from src.agents import home_recommendation_selection_agent as home  # noqa: E402
from src.agents import multi_signal_selection_agent as ms  # noqa: E402

VID = "test-byhand01"
results = []
t_start = time.time()
before = set(hand.PACK.glob("*")) if hand.PACK.exists() else set()


def ok(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def play_model(reply: dict):
    """Wait for the next request file and answer it, as Claude Code would."""

    def run():
        for _ in range(100):
            new = [
                p
                for p in hand.PACK.glob("*.request.json")
                if p not in before
                and not p.with_name(p.name.replace(".request.json", ".reply.txt")).exists()
            ]
            if new:
                req = new[0]
                req.with_name(req.name.replace(".request.json", ".reply.txt")).write_text(
                    json.dumps(reply), encoding="utf-8"
                )
                before.add(req)
                return
            time.sleep(0.3)

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


video = {"videoId": VID, "title": "Building agents with Claude: a test", "description": "test"}

th = play_model(
    {
        "decisions": [
            {
                "videoId": VID,
                "status": "SELECTED",
                "skip_reason": None,
                "select_reason": "It is about building agents with an LLM.",
                "relevanceScore": 9,
                "rationale": "Title names agents and Claude.",
            }
        ]
    }
)
out = home.call_llm(home.load_prompt(), [video])
th.join(5)
ok(
    "requests transport: Home call_llm returns the hand decision",
    bool(out) and out[0].get("status") == "SELECTED" and out[0].get("videoId") == VID,
    str(out)[:160],
)

th = play_model(
    {
        "decisions": [
            {
                "videoId": VID,
                "status": "SKIPPED",
                "scores": {
                    "ai_relevance": 2,
                    "virality": 1,
                    "user_interest": 0,
                    "breaking_news": 0,
                    "channel_quality": 3,
                    "sentiment": 5,
                    "content_velocity": 0,
                },
                "composite_score": 1.5,
                "reason": "All signals are weak.",
                "rationale": "test",
            }
        ]
    }
)
out = ms.call_llm(ms._load_prompt(), [video])
th.join(5)
ok(
    "httpx transport: multi-signal call_llm returns the hand decision",
    bool(out) and out[0].get("status") == "SKIPPED",
    str(out)[:160],
)

os.environ["LLM_BY_HAND_WAIT_SECONDS"] = "0"
t0 = time.time()
try:
    ms.call_llm(ms._load_prompt(), [dict(video, title="no reply expected")])
    failed = False
except Exception:
    failed = True
ok("wait 0: no reply fails fast", failed and time.time() - t0 < 5, f"{time.time() - t0:.1f}s")

hand.ACTIVE = False
status, _ = hand._answer(
    "POST", "https://openrouter.ai/api/v1/chat/completions", b"{}", "Bearer by-hand"
)
ok(
    "switch off: the placeholder key is refused",
    status == 503
    and hand._handles(
        "https://openrouter.ai/api/v1/chat/completions", {"Authorization": "Bearer by-hand"}
    ),
)
hand.ACTIVE = True

files_before = set(hand.PACK.glob("*"))
status, body = hand._answer(
    "POST",
    "https://openrouter.ai/api/v1/chat/completions",
    json.dumps({"model": "google/gemini-2.5-flash", "messages": []}).encode(),
    "Bearer by-hand",
)
ok(
    "another model is refused, no file written",
    status == 503 and set(hand.PACK.glob("*")) == files_before,
    str(body)[:120],
)

ok(
    "the settings table names the hand model for both agents",
    home.OPENROUTER_MODEL == hand.HAND_MODEL and ms._get_model() == hand.HAND_MODEL,
    f"home={home.OPENROUTER_MODEL!r} multi_signal={ms._get_model()!r}",
)

time.sleep(2)  # the monitor persists in a thread
with psycopg.connect(os.environ.get("POSTGRES_URL") or os.environ["DATABASE_URL"]) as conn:
    rows = conn.execute(
        "select id, model, http_status, cost_usd, generation_id from llm_usage_log "
        "where created_at >= to_timestamp(%s)",
        (t_start - 1,),
    ).fetchall()
    answered = [r for r in rows if r[2] == 200]
    ok(
        "llm_usage_log: one row per answered call, hand model, byhand id, no cost",
        len(answered) == 2
        and len({r[4] for r in answered}) == 2
        and all(
            r[1] == hand.HAND_MODEL and r[3] is None and str(r[4]).startswith("byhand-")
            for r in answered
        )
        and all(r[1] == hand.HAND_MODEL for r in rows),
        f"{len(rows)} rows: {[(r[1], r[2], r[3], str(r[4])[:14]) for r in rows]}",
    )
    conn.execute(
        "delete from llm_usage_log where id = any(%s)",
        ([r[0] for r in rows if r[1] == hand.HAND_MODEL],),
    )
for p in set(hand.PACK.glob("*")) - before:
    p.unlink()
for p in [
    q
    for q in before
    if q.exists()
    and q.name.endswith((".request.json", ".prompt.txt", ".reply.txt"))
    and VID in q.read_text(encoding="utf-8", errors="ignore")
]:
    p.unlink()
print(f"{sum(results)} of {len(results)} pass")
sys.exit(0 if all(results) else 1)

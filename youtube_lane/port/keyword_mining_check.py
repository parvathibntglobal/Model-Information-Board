"""Offline check of port/keyword_mining_by_hand.py on throwaway rows.

    .venv/Scripts/python.exe port/keyword_mining_check.py

Adds three SELECTED videos (the team's mine_topic_candidates reads SELECTED
videos from the last 2 days), runs `export`, writes a fixed reply in place of
Claude Code, runs `ingest`, and checks that the team's code:
  - inserted the new keywords with source 'topic_titles';
  - skipped one already in relevance_keywords ('claude code workflow');
  - dropped one under 3 characters ('ai'), as its parsing does;
  - lowercased the reply.
Then deletes the videos, the candidates and the pack files it made.
"""

import os
import pathlib
import subprocess
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
from src.db_pool import get_bg_connection  # noqa: E402

PY = sys.executable
TOOL = "port/keyword_mining_by_hand.py"
PACK = pathlib.Path("var/keyword_mining")
IDS = ["KWMINECHK01", "KWMINECHK02", "KWMINECHK03"]
TITLES = [
    "Building agents with MCP servers",
    "Agent frameworks compared in 2026",
    "My Claude Code workflow for refactoring",
]
REPLY = "Agent Frameworks, MCP servers, claude code workflow, ai"
EXPECT = {"agent frameworks", "mcp servers"}


def q(sql, args=()):
    with get_bg_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            rows = cur.fetchall() if cur.description else []
        conn.commit()
    return rows


def run(mode):
    out = subprocess.run([PY, TOOL, mode], capture_output=True, text=True)
    lines = [ln for ln in out.stdout.splitlines() if not ln.startswith(("DEBUG", "INFO"))]
    print(f"$ {TOOL} {mode}\n  " + "\n  ".join(lines))
    return lines


before = {p.name for p in PACK.glob("*")} if PACK.exists() else set()
channel = q("SELECT yt_channel_id FROM channels ORDER BY yt_channel_id LIMIT 1")[0]["yt_channel_id"]
results = {}
try:
    for vid, title in zip(IDS, TITLES, strict=False):
        q(
            "INSERT INTO videos (yt_video_id, yt_channel_id, title, watch_url, status, feed_type) "
            "VALUES (%s, %s, %s, %s, 'SELECTED', 'KEYWORD')",
            (vid, channel, title, f"https://www.youtube.com/watch?v={vid}"),
        )

    lines = run("export")
    pids = [ln.split()[0] for ln in lines if "generate_keywords" in ln and "exported" in ln]
    results["export built one prompt"] = len(pids) == 1
    prompt = (PACK / f"{pids[0]}.prompt.txt").read_text(encoding="utf-8") if pids else ""
    results["prompt is the team's template with the titles"] = (
        "keyword specialist for an AI-focused YouTube" in prompt
        and all(f"- {t}" in prompt for t in TITLES)
    )
    if pids:
        (PACK / f"{pids[0]}.reply.txt").write_text(REPLY, encoding="utf-8")

    run("ingest")
    got = {
        r["keyword"]: r["source"]
        for r in q(
            "SELECT keyword, source FROM candidate_keywords WHERE keyword = ANY(%s)",
            (["agent frameworks", "mcp servers", "claude code workflow", "ai"],),
        )
    }
    print("candidate_keywords:", got)
    results["new keywords inserted, lowercased"] = set(got) == EXPECT
    results["source is the team's 'topic_titles'"] = all(
        s == "topic_titles" for s in got.values()
    ) and bool(got)
    results["tracked keyword skipped, short one dropped"] = (
        "claude code workflow" not in got and "ai" not in got
    )
finally:
    q(
        "DELETE FROM candidate_keywords WHERE keyword = ANY(%s) AND source = 'topic_titles'",
        (sorted(EXPECT),),
    )
    q("DELETE FROM videos WHERE yt_video_id = ANY(%s)", (IDS,))
    made = [p for p in PACK.glob("*") if p.name not in before] if PACK.exists() else []
    for p in made:
        p.unlink()
    print(f"cleaned up: 3 videos, candidates, {len(made)} pack files")

print()
for k, ok in results.items():
    print("PASS" if ok else "FAIL", k)
sys.exit(0 if results and all(results.values()) else 1)

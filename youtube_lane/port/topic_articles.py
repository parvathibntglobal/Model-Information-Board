"""Topic articles from the browser feeds, step by step (OURS, LANE RULE, anooj 2026-12-14).

    PY=.venv/Scripts/python.exe; W=LLM_BY_HAND_WAIT_SECONDS=3600
    $PY port/topic_articles.py pool                  # what the window holds
    env $W $PY port/topic_articles.py group
    env $W $PY port/topic_articles.py write var/topic_groups/<stamp>.json [--topic N]
    $PY port/topic_articles.py pending               # var/topic_article_review/<id>.md
    $PY port/topic_articles.py approve <id> [--note "..."]
    $PY port/topic_articles.py reject  <id> [--note "..."]

`group` asks the model for topics over the pool and keeps those code accepts
(src/agents/topic_articles.py, check_groups); the run is saved under
var/topic_groups/. `write` asks for one article per kept topic, checks each
(check_article) and stores it 'pending', or records a refusal under
var/topic_article_refusals/ and stores nothing. The pool is re-read from the
feeds' session files for the run's own window, and a post that is no longer
there refuses the topic rather than shrinking it.

src.internal_api is imported first, so the model call goes to the by-hand
transport (var/llm_by_hand/) and is logged in llm_usage_log. `group` and `write`
refuse to run with no wait set: with LLM_BY_HAND_WAIT_SECONDS=0 every call is
answered 503 at once.
"""

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
# isort: off  (src.internal_api must load first: it installs the by-hand transport)
import src.internal_api  # noqa: E402,F401,I001  (builds the app, starts no scheduler)
from psycopg.rows import dict_row  # noqa: E402

from src.agents import topic_articles as ta  # noqa: E402
from src.db_pool import get_bg_connection  # noqa: E402
from src.pipeline.youtube_transcriber.src.agentic.llm.openrouter_client import OpenRouterClient  # noqa: E402
from src.settings_provider import get_setting_value  # noqa: E402
# isort: on

sys.stdout.reconfigure(encoding="utf-8")
VAR = Path("var")
GROUPS, REFUSALS, REVIEW = (
    VAR / "topic_groups",
    VAR / "topic_article_refusals",
    VAR / "topic_article_review",
)
PROMPTS = Path("prompts")


def _feeds_dir() -> Path:
    raw = (os.getenv("BROWSER_FEEDS_DIR") or "").strip()
    if not raw:
        sys.exit("BROWSER_FEEDS_DIR is not set (the feeds' folder; see .env)")
    return Path(raw)


def _model() -> str:
    model = get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL")
    if not model:
        sys.exit("OPENROUTER_MODEL is not set; in the lane it is claude-code-by-hand")
    return model


def _need_wait() -> None:
    if float(os.getenv("LLM_BY_HAND_WAIT_SECONDS") or 0) <= 0:
        sys.exit("set LLM_BY_HAND_WAIT_SECONDS: with 0 the by-hand call is refused at once")


def _ask(prompt_file: str, payload: dict, caller: str) -> object:
    client = OpenRouterClient(model=_model())
    messages = [
        {"role": "system", "content": (PROMPTS / prompt_file).read_text(encoding="utf-8")},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    result, _raw = asyncio.run(
        client.complete_json(
            messages,
            temperature=0.2,
            strict=True,
            caller=caller,
            extra_params={"max_tokens": 32000},
        )
    )
    return result


def _settings(days: int) -> ta.Settings:
    return ta.Settings(days=days)


def cmd_pool(args) -> int:
    pool = ta.load_pool(_feeds_dir(), _settings(args.days), date.fromisoformat(args.today))
    n = len(pool["posts"])
    print(f"window {pool['window_start']} to {pool['window_end']}: {n} SELECTED posts")
    for p in ta.PLATFORMS:
        posts, sessions = pool["by_platform"].get(p, 0), pool["sessions"].get(p, 0)
        print(f"  {p:9} {posts:4} posts from {sessions} session(s)")
    for u in pool["unreadable"]:
        print(f"  UNREADABLE: {u}")
    return 0


def cmd_group(args) -> int:
    _need_wait()
    settings = _settings(args.days)
    pool = ta.load_pool(_feeds_dir(), settings, date.fromisoformat(args.today))
    if pool["unreadable"]:
        sys.exit(f"session files that cannot be read: {pool['unreadable']}")
    GROUPS.mkdir(parents=True, exist_ok=True)
    run = ta.stamp()
    print(
        f"run {run}: {len(pool['posts'])} posts {pool['by_platform']}; asking for topics",
        flush=True,
    )
    reply = _ask("topic_grouping_prompt.md", ta.grouping_payload(pool, settings), "topic_grouping")
    record = {
        "run": run,
        "days": settings.days,
        "window_start": pool["window_start"],
        "window_end": pool["window_end"],
        "min_posts": settings.min_posts,
        "min_platforms": settings.min_platforms,
        "by_platform": pool["by_platform"],
        "model": _model(),
        "reply": reply,
    }
    try:
        record.update(ta.check_groups(reply, pool, settings))
    except ta.RefusedReply as exc:
        record["refused"] = str(exc)
        (GROUPS / f"{run}.refused.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"REFUSED: {exc}; nothing kept (var/topic_groups/{run}.refused.json)")
        return 1
    out = GROUPS / f"{run}.json"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    for n, t in enumerate(record["kept"], 1):
        print(f"  kept {n}: {t['topic']} ({len(t['post_ids'])} posts: {', '.join(t['platforms'])})")
    for t in record["dropped"]:
        print(f"  dropped: {t['topic']} ({t['dropped']})")
    print(f"saved {out}")
    return 0


def cmd_write(args) -> int:
    _need_wait()
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    settings = ta.Settings(
        days=run["days"], min_posts=run["min_posts"], min_platforms=run["min_platforms"]
    )
    pool = ta.load_pool(_feeds_dir(), settings, date.fromisoformat(run["window_end"]))
    by_id = {p["id"]: p for p in pool["posts"]}
    REFUSALS.mkdir(parents=True, exist_ok=True)
    topics = list(enumerate(run["kept"], 1))
    if args.topic:
        topics = [t for t in topics if t[0] in args.topic]
    with get_bg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT topic FROM topic_articles WHERE grouping_run = %s", (run["run"],)
        )
        stored = {r["topic"] if isinstance(r, dict) else r[0] for r in cur.fetchall()}
    written = 0
    for n, topic in topics:
        if topic["topic"] in stored:
            # A rerun of the same grouping run must not store a topic twice; a
            # rejected one is rewritten from a new grouping run, not this one.
            print(f"topic {n}: already stored from run {run['run']}; skipped")
            continue
        gone = [i for i in topic["post_ids"] if i not in by_id]
        if gone:
            print(f"topic {n}: REFUSED, posts no longer in the feeds' files: {gone}")
            continue
        posts = [by_id[i] for i in topic["post_ids"]]
        print(
            f"topic {n}: {topic['topic']} ({len(posts)} posts); asking for the article", flush=True
        )
        article = _ask("topic_article_prompt.md", ta.article_payload(topic, posts), "topic_article")
        check = ta.check_article(article, posts, settings)
        if not check.ok:
            path = REFUSALS / f"{ta.stamp()}-{run['run']}-{n}.json"
            path.write_text(
                json.dumps(
                    {
                        "run": run["run"],
                        "topic": topic,
                        "problems": check.problems,
                        "article": article,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            print(f"topic {n}: REFUSED, {len(check.problems)} problem(s), nothing stored ({path})")
            for p in check.problems:
                print(f"   - {p}")
            continue
        with get_bg_connection() as conn:
            aid = ta.persist(
                conn,
                topic,
                posts,
                article,
                check,
                window=(run["window_start"], run["window_end"]),
                run=run["run"],
                model=run["model"],
            )
        written += 1
        print(
            f"topic {n}: stored as topic article #{aid}, pending ({check.quotes} quotes checked, "
            f"{len(check.cited)} of {len(posts)} posts cited)"
        )
    print(f"{written} article(s) stored, pending a person's approval")
    return 0


def _article(aid: int) -> tuple[dict, list[dict]]:
    with get_bg_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM topic_articles WHERE id = %s", (aid,))
        row = cur.fetchone()
        cur.execute(
            "SELECT * FROM topic_article_sources WHERE article_id = %s ORDER BY platform, post_id",
            (aid,),
        )
        return row, cur.fetchall()


def cmd_pending(args) -> int:
    with get_bg_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT id FROM topic_articles WHERE status = 'pending' ORDER BY id")
        ids = [r["id"] for r in cur.fetchall()]
    REVIEW.mkdir(parents=True, exist_ok=True)
    for aid in ids:
        row, sources = _article(aid)
        lines = [
            f"# {row['title']}",
            "",
            f"topic: {row['topic']}",
            f"window: {row['window_start']} to "
            f"{row['window_end']}; {row['post_count']} posts from {', '.join(row['platforms'])}; "
            f"{row['quotes_checked']} quotes checked",
            "",
            f"_{row['summary']}_",
            "",
            "## Key takeaways",
            "",
        ]
        lines += [f"- {t}" for t in row["key_takeaways"]] + ["", row["body"], "", "## Sources", ""]
        for s in sources:
            note = "" if s["cited"] else " (not cited)"
            lines.append(f"- {s['platform']} {s['community'] or s['author']}: {s['url']}{note}")
        path = REVIEW / f"{aid}.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"#{aid} {row['title']}  ->  {path}")
    print(f"{len(ids)} pending")
    return 0


def cmd_decide(args, status: str) -> int:
    row, _ = _article(args.id)
    if not row:
        sys.exit(f"no topic article #{args.id}")
    with get_bg_connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE topic_articles SET status = %s, review_note = %s, reviewed_at = now(), "
            "updated_at = now() WHERE id = %s",
            (status, args.note, args.id),
        )
    REVIEW.mkdir(parents=True, exist_ok=True)
    entry = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "topic_article_id": args.id,
        "action": "approve" if status == "completed" else "reject",
        "status_before": row["status"],
        "status_after": status,
        "note": args.note,
    }
    with (REVIEW / "decisions.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(json.dumps(entry, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pool", "group"):
        sp = sub.add_parser(name)
        sp.add_argument("--days", type=int, default=7)
        sp.add_argument("--today", default=date.today().isoformat())
    sp = sub.add_parser("write")
    sp.add_argument("run")
    sp.add_argument(
        "--topic", type=int, action="append", help="only this kept topic (1-based); repeatable"
    )
    sub.add_parser("pending")
    for name in ("approve", "reject"):
        sp = sub.add_parser(name)
        sp.add_argument("id", type=int)
        sp.add_argument("--note", default=None)
    args = ap.parse_args()
    if args.cmd == "pool":
        return cmd_pool(args)
    if args.cmd == "group":
        return cmd_group(args)
    if args.cmd == "write":
        return cmd_write(args)
    if args.cmd == "pending":
        return cmd_pending(args)
    return cmd_decide(args, "completed" if args.cmd == "approve" else "failed")


if __name__ == "__main__":
    raise SystemExit(main())

"""Approve or reject generated articles through the team's own admin route.

    .venv/Scripts/python.exe port/article_review.py setup
    .venv/Scripts/python.exe port/article_review.py pending
    .venv/Scripts/python.exe port/article_review.py approve <article_id> [--note "..."]
    .venv/Scripts/python.exe port/article_review.py reject  <article_id> [--note "..."]

LANE RULE (approval before readers see an article). The team writes every
article as status 'completed', which user_articles serves at once; an admin can
take one down afterwards with PATCH /api/v1/admin/articles/{id}. In the lane
the generator writes 'pending' (ARTICLE_INITIAL_STATUS), and this script is the
admin's side of that same route:

  approve -> PATCH {"status": "completed"}   readers see it
  reject  -> PATCH {"status": "failed"}      kept, never shown, never rewritten

Every call goes through the FastAPI app in-process (TestClient), signed in as
the local admin the team's bootstrap creates, so the route's own admin check
and validation run. Nothing is started: no server, no scheduler.

`setup` writes INTERNAL_ADMIN_EMAIL / INTERNAL_ADMIN_PASSWORD into the
gitignored .env when they are missing (the password is generated and never
printed) and runs the team's bootstrap_super_admin_account.

`pending` writes each pending article to var/article_review/<id>-<video>.md for
reading, with its video link and source, and lists them. Every decision is
appended to var/article_review/decisions.jsonl with the status it replaced.
"""

import argparse
import datetime as dt
import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

ENV_FILE = Path(".env")
OUT_DIR = Path("var/article_review")
ADMIN_EMAIL = "lane-admin@local"
BASE = "/api/v1/admin/articles"


def _setup() -> None:
    text = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
    names = {line.split("=", 1)[0].strip() for line in text.splitlines() if "=" in line}
    added = []
    lines = []
    if "INTERNAL_ADMIN_EMAIL" not in names:
        lines.append(f"INTERNAL_ADMIN_EMAIL={ADMIN_EMAIL}")
        added.append("INTERNAL_ADMIN_EMAIL")
    if "INTERNAL_ADMIN_PASSWORD" not in names:
        lines.append(f"INTERNAL_ADMIN_PASSWORD={secrets.token_urlsafe(24)}")
        added.append("INTERNAL_ADMIN_PASSWORD")
    if lines:
        sep = "" if text.endswith("\n") or not text else "\n"
        ENV_FILE.write_text(text + sep + "\n".join(lines) + "\n", encoding="utf-8")
    load_dotenv(override=True)
    from src.api.utils import bootstrap_super_admin_account

    bootstrap_super_admin_account()
    print("added to .env:", ", ".join(added) or "nothing (already set)")
    print("admin:", os.getenv("INTERNAL_ADMIN_EMAIL"), "(password in .env, not printed)")


def _client():
    load_dotenv()
    email = os.getenv("INTERNAL_ADMIN_EMAIL")
    password = os.getenv("INTERNAL_ADMIN_PASSWORD")
    if not email or not password:
        sys.exit("No local admin in .env: run `port/article_review.py setup` first.")
    from fastapi.testclient import TestClient
    from src.internal_api import app

    client = TestClient(app)  # not as a context manager: no startup event, no scheduler
    r = client.post("/api/v1/auth/admin/login", json={"email": email, "password": password})
    if r.status_code != 200:
        sys.exit(f"admin login refused: HTTP {r.status_code} {r.text[:300]}")
    client.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return client


def _ok(r):
    if r.status_code != 200:
        sys.exit(f"HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


def _sources(article_ids):
    """The route's item carries no `source`; read it beside the id (srt / transcription)."""
    from psycopg.rows import tuple_row
    from src.api.utils import get_db_connection

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=tuple_row) as cur:
            cur.execute(
                "SELECT article_id, source FROM video_articles WHERE article_id = ANY(%s)",
                (list(article_ids),),
            )
            return dict(cur.fetchall())
    finally:
        conn.close()


def _pending() -> None:
    client = _client()
    items = _ok(client.get(BASE, params={"status": "pending", "limit": 500}))["items"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sources = _sources(i["article_id"] for i in items)
    print(f"{len(items)} pending")
    for it in items:
        path = OUT_DIR / f"{it['article_id']}-{it['yt_video_id']}.md"
        head = [
            f"<!-- article {it['article_id']} | status {it['status']} | source "
            f"{sources.get(it['article_id'], '?')} -->",
            f"<!-- video https://www.youtube.com/watch?v={it['yt_video_id']} | channel "
            f"{it.get('channel_name') or '(no name stored)'} | "
            f"published {it.get('published_at')} -->",
            "",
            f"# {it['title']}",
            "",
        ]
        if it.get("summary"):
            head += [f"*{it['summary']}*", ""]
        if it.get("key_takeaways"):
            head += ["**Key takeaways**", ""] + [f"- {k}" for k in it["key_takeaways"]] + [""]
        path.write_text("\n".join(head) + (it.get("body") or "") + "\n", encoding="utf-8")
        print(
            f"  {it['article_id']:>5}  {it['yt_video_id']}  "
            f"{sources.get(it['article_id'], '?'):<13} "
            f"{len(it.get('body') or ''):>6} chars  {it['title'][:70]}"
        )
        print(f"         read: {path.as_posix()}")


def _decide(article_id: int, new_status: str, action: str, note: str) -> None:
    client = _client()
    before = _ok(client.get(f"{BASE}/{article_id}"))
    before = before.get("item", before)
    after = _ok(client.patch(f"{BASE}/{article_id}", json={"status": new_status}))["item"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    record = {
        "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "article_id": article_id,
        "yt_video_id": after["yt_video_id"],
        "action": action,
        "status_before": before.get("status"),
        "status_after": after["status"],
        "note": note,
    }
    with (OUT_DIR / "decisions.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    print(json.dumps(record))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    sub.add_parser("pending")
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("article_id", type=int)
        p.add_argument("--note", default="")
    args = ap.parse_args()
    if args.cmd == "setup":
        _setup()
    elif args.cmd == "pending":
        _pending()
    elif args.cmd == "approve":
        _decide(args.article_id, "completed", "approve", args.note)
    else:
        _decide(args.article_id, "failed", "reject", args.note)


if __name__ == "__main__":
    main()

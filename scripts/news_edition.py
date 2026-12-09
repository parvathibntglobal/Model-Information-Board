"""The News edition by hand (2026-11-30): export the day's material for the
editor, then ingest the edition it wrote. judge/news_edition.py has the rules.

    python scripts/news_edition.py export --out <file>
        reads the window's stories, candidate posts and feed reports (read-only)
        and writes them to <file>. THE FILE CARRIES POST TEXT, restricted data:
        it must be outside the repository, and is refused inside it.

    python scripts/news_edition.py ingest --pack <file> --edition <file> --dsn <url>
        checks every item and stores the edition as proposed (or refused when no
        item passed) in the database at <url>. A person approves it in Admin.

The database is always named on the command line for ingest: no default, so an
edition never lands in the shared database by accident (rule 12).
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _outside_repo(path: pathlib.Path) -> pathlib.Path:
    p = path.resolve()
    if ROOT in p.parents or p == ROOT:
        raise SystemExit(
            f"{p} is inside the repository; the pack carries post text - write it elsewhere"
        )
    return p


def main(argv: list[str] | None = None) -> int:
    import psycopg

    from judge import news_edition

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--out", required=True, type=pathlib.Path)
    ex.add_argument(
        "--days",
        type=int,
        help="a one-off backfill window (the first edition, or after a missed day); "
        "default: the contract's edition.window_days",
    )
    ex.add_argument(
        "--dsn",
        default=os.environ.get("DATABASE_URL"),
        help="where to read from (default DATABASE_URL); opened read-only",
    )
    ing = sub.add_parser("ingest")
    ing.add_argument("--pack", required=True, type=pathlib.Path)
    ing.add_argument("--edition", required=True, type=pathlib.Path)
    ing.add_argument("--dsn", required=True, help="the database to store the edition in")
    ing.add_argument("--writer", default="claude-code")
    args = ap.parse_args(argv)

    if args.cmd == "export":
        if not args.dsn:
            raise SystemExit("no --dsn and no DATABASE_URL")
        out = _outside_repo(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with psycopg.connect(args.dsn, options="-c default_transaction_read_only=on") as conn:
            pack = news_edition.export_pack(conn, days=args.days)
        out.write_text(json.dumps(pack, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(pack['stories'])} stories, {len(pack['debate_pool'])} feed reports -> {out}")
        return 0

    pack = json.loads(args.pack.read_text(encoding="utf-8"))
    edition = json.loads(args.edition.read_text(encoding="utf-8"))
    from judge import writeguard

    writeguard.check(args.dsn, command="news_edition ingest")
    with psycopg.connect(args.dsn) as conn:
        row = news_edition.store(conn, edition, pack, writer=args.writer)
        conn.commit()
    passed = sum(1 for i in row["items"] if i["ok"])
    print(f"{row['id']}: {row['status']}, {passed} of {len(row['items'])} items passed")
    for i in row["items"]:
        if not i["ok"]:
            print(f"  refused {i['id']}: {'; '.join(i['problems'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Our reports by hand (2026-11-30): export the day's material for the
reporter, then ingest the reports it wrote. judge/news_reports.py has the rules.

    python scripts/news_reports.py export --out <file> [--days N]
        reads every source the reports may draw on (read-only) and writes the
        pack to <file>. THE FILE CARRIES POST TEXT, restricted data: it must be
        outside the repository, and is refused inside it.

    python scripts/news_reports.py ingest --pack <file> --reports <file> --dsn <url>
        checks each report in <file> (a JSON list) and stores it as proposed, or
        refused with its reasons, in the database at <url>. A person approves
        or rejects each one in Admin -> Our reports.

The database is always named on the command line for ingest: no default, so a
report never lands in the shared database by accident (rule 12).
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

    from judge import news_reports

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--out", required=True, type=pathlib.Path)
    ex.add_argument("--days", type=int, help="override the contract's window_days")
    ex.add_argument(
        "--dsn",
        default=os.environ.get("DATABASE_URL"),
        help="where to read from (default DATABASE_URL); opened read-only",
    )
    ing = sub.add_parser("ingest")
    ing.add_argument("--pack", required=True, type=pathlib.Path)
    ing.add_argument("--reports", required=True, type=pathlib.Path)
    ing.add_argument("--dsn", required=True, help="the database to store the reports in")
    ing.add_argument("--writer", default="claude-code")
    args = ap.parse_args(argv)

    if args.cmd == "export":
        if not args.dsn:
            raise SystemExit("no --dsn and no DATABASE_URL")
        out = _outside_repo(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with psycopg.connect(args.dsn, options="-c default_transaction_read_only=on") as conn:
            pack = news_reports.export_pack(conn, days=args.days)
        out.write_text(
            json.dumps(pack, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
        kinds: dict[str, int] = {}
        for ref in pack["refs"].values():
            kinds[ref["kind"]] = kinds.get(ref["kind"], 0) + 1
        print(f"{len(pack['stories'])} stories, refs {kinds} -> {out}")
        for name, why in pack["unavailable"].items():
            print(f"  UNAVAILABLE {name}: {why}")
        return 0

    pack = json.loads(args.pack.read_text(encoding="utf-8"))
    reports = json.loads(args.reports.read_text(encoding="utf-8"))
    from judge import writeguard

    writeguard.check(args.dsn, command="news_reports ingest")
    with psycopg.connect(args.dsn) as conn:
        for report in reports:
            row = news_reports.store(conn, report, pack, writer=args.writer)
            conn.commit()
            print(f"{row['id']} {row['slug']}: {row['status']}")
            for p in row["checks"]:
                if not p["ok"]:
                    print(f"  refused {p['id']}: {'; '.join(p['problems'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

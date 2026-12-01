"""AI in industries blogs by hand (2026-12-01, PROPOSED with feat/industry-blogs):
check the stories written for Blogs -> AI in industries, then store them.
judge/industry_blogs.py has the rules.

    python scripts/industry_blogs.py check --dir industry_blogs
        validates every story file (*.json) under the folder and prints each
        refusal. Writes nothing.

    python scripts/industry_blogs.py ingest --dir industry_blogs --dsn <url>
        validates every story file, then stores them all `pending` in the
        database at <url>, or none if any is refused. A story already stored
        is left as it is. A person approves each one in Admin -> AI in
        industries blogs before it is shown.

The database is always named on the command line for ingest: no default, so a
story never lands in the shared database by accident (rule 12).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load(folder: pathlib.Path) -> list[dict]:
    files = sorted(folder.rglob("*.json"))
    if not files:
        raise SystemExit(f"no story files (*.json) under {folder}")
    docs = []
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        if f.stem != doc.get("slug"):
            raise SystemExit(f"{f}: the file name must be the story's slug ({doc.get('slug')!r})")
        docs.append(doc)
    return docs


def main(argv: list[str] | None = None) -> int:
    from judge import industry_blogs

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check")
    ck.add_argument("--dir", required=True, type=pathlib.Path)
    ing = sub.add_parser("ingest")
    ing.add_argument("--dir", required=True, type=pathlib.Path)
    ing.add_argument("--dsn", required=True, help="the database to store the stories in")
    ing.add_argument("--writer", default="claude-code")
    args = ap.parse_args(argv)

    docs = _load(args.dir)
    if args.cmd == "check":
        known = industry_blogs.domains()
        bad = 0
        for d in docs:
            try:
                industry_blogs.validate(d, known)
                print(f"ok       {d['domain']}/{d['slug']}")
            except industry_blogs.StoryRefused as e:
                bad += 1
                print(f"REFUSED  {d.get('domain')}/{e.slug}: " + "; ".join(e.reasons))
        print(f"{len(docs) - bad} of {len(docs)} stories pass")
        return 1 if bad else 0

    import psycopg

    from judge import writeguard

    writeguard.check(args.dsn, command="industry_blogs ingest")
    with psycopg.connect(args.dsn) as conn:
        got = industry_blogs.store(conn, docs, writer=args.writer)
    for r in got["refused"]:
        print(f"REFUSED  {r['slug']}: " + "; ".join(r["reasons"]))
    if got["refused"]:
        print("nothing was stored")
        return 1
    for s in got["stored"]:
        print(f"stored   {s} (pending)")
    for s in got["already"]:
        print(f"already  {s} (left as it is)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

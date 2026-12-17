"""List the coding lane's stored posts in the contract's order, for reading.

    python scripts/export_coding_lane.py --topic agent_instructions --dsn <local> --out <dir>

Writes, OUTSIDE the repository (the posts hold Reddit and X text, which never
enters the repo):

    <out>/listing.md     one line per post under its group heading, with the order
                         stated in words (collect/coding_lane/view.py order_words)
    <out>/posts.jsonl    the same posts in the same order, with their bodies

Reads only; `--dsn` must be local, as for scripts/run_coding_lane.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--topic", required=True)
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    out = args.out.resolve()
    if out == REPO or REPO in out.parents:
        raise SystemExit(f"refused: {out} is inside the repository; post text stays outside it")

    import psycopg

    from collect.coding_lane.config import load
    from collect.coding_lane.view import group_titles, order_words, ordered
    from scripts.run_coding_lane import local_only

    cfg = load()
    if args.topic not in cfg.topics:
        raise SystemExit(f"no topic {args.topic!r}; the contract has {sorted(cfg.topics)}")
    with psycopg.connect(local_only(args.dsn)) as conn:
        rows = ordered(conn, cfg, topic=args.topic)

    out.mkdir(parents=True, exist_ok=True)
    counts = Counter(r["group"] for r in rows)
    lines = [
        f"# {cfg.topics[args.topic].name}",
        "",
        f"{len(rows)} stored posts, topic `{args.topic}`, exported "
        f"{datetime.now(UTC):%Y-%m-%d %H:%M}Z from the local database.",
        "",
        f"**Order.** {order_words(cfg, args.topic)}",
    ]
    current = None
    for r in rows:
        if r["group"] != current:
            current = r["group"]
            lines += ["", f"## {group_titles(cfg, args.topic)[current]} "
                          f"({counts[current]})", ""]
        when = f"{r['created_at']:%Y-%m-%d}" if r["created_at"] else "date unknown"
        terms = ", ".join(r["strong_terms"] or r["general_terms"])
        title = (r["title"] or r["body"].split("\n", 1)[0])[:140].replace("|", "/")
        flags = f" [{', '.join(r['flags'])}]" if r["flags"] else ""
        lines.append(f"- {when} | {r['platform']} | {r['words']} words | {title} | "
                     f"{terms}{flags} | {r['url']}")
    (out / "listing.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with (out / "posts.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, default=str, ensure_ascii=False) + "\n")
    print(f"{len(rows)} posts -> {out} ({dict(counts)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

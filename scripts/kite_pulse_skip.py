"""Skip a content section's Kite Pulse slot, on the record (#752 review point 4).

    python scripts/kite_pulse_skip.py record --section news_reports \\
        --reason "no source this week is about team plan limits or AI spend" \\
        --by anooj --dsn <the database the section stores in>
    python scripts/kite_pulse_skip.py list --section news_reports --dsn <url>

contract/kite_pulse_mix.yaml asks for 1-2 Kite Pulse pieces in every 5 a section
stores; when the last 4 hold none, the next must be one. When no source in the week's
material shows an honest bridge to the product, the writer skips the slot here instead
of stretching a link to fit, and says why. The window counts the skip toward its minimum and never
toward its maximum (judge/kite_pulse_mix.py). A skip is refused unless the next piece
must be a Kite Pulse piece.

The database is the one the section's pieces are stored in: the blogs' store
(BLOG_DRAFTS_DATABASE_URL), or the --dsn its ingest is given. There is no default.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv: list[str] | None = None) -> int:
    import psycopg

    from judge import kite_pulse_mix as kpm

    ap = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record", help="skip the section's next Kite Pulse slot")
    rec.add_argument("--section", required=True)
    rec.add_argument("--reason", required=True,
                     help="why no source shows an honest bridge to the product")
    rec.add_argument("--by", required=True, help="who skipped")
    rec.add_argument("--dsn", required=True, help="the database the section stores in")
    ls = sub.add_parser("list", help="the section's recorded skips, newest first")
    ls.add_argument("--section", required=True)
    ls.add_argument("--dsn", required=True)
    ls.add_argument("--limit", type=int, default=20)
    args = ap.parse_args(argv)

    if args.cmd == "list":
        ro = "-c default_transaction_read_only=on"
        with psycopg.connect(args.dsn, options=ro) as conn:
            rows = kpm.skips(conn, args.section, args.limit)
        for sid, at, reason, by in rows:
            print(f"{sid}  {at:%Y-%m-%d %H:%M}  {by}: {reason}")
        if not rows:
            print(f"no recorded skip for {args.section}")
        return 0

    from judge import writeguard

    writeguard.check(args.dsn, command="kite_pulse_skip record")
    with psycopg.connect(args.dsn) as conn:
        try:
            sid = kpm.record_skip(conn, args.section, reason=args.reason, by=args.by)
        except kpm.SkipRefused as e:
            raise SystemExit(f"refused: {e}") from None
    print(f"skip {sid} recorded for {args.section}; the next piece may be written without "
          f"{kpm.rules()['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

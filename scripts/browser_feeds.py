"""Logged-in browser feeds, by hand. LOCAL TRIAL - see contract/browser_feeds.yaml.

    python scripts/browser_feeds.py status
    python scripts/browser_feeds.py login  x        # a person signs in; close the window when done
    python scripts/browser_feeds.py run    x        # one session, if the guard allows it
    python scripts/browser_feeds.py resume x --note "checked the account, no warning"
    python scripts/browser_feeds.py reparse <session.json>   # re-read posts and re-label relevance
    python scripts/browser_feeds.py seed-move x "day 2" --draft <draft.txt>
        # after following a draft group BY HAND: move it into the seed list (safe to re-run)

Needs BROWSER_FEEDS_DIR (a folder outside any repository) and USER_AGENT.
Nothing here is scheduled; every run is started by a person.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect.browser_feeds import config as feeds_config  # noqa: E402
from collect.browser_feeds import guard, session  # noqa: E402
from collect.browser_feeds.relevance import RelevanceError  # noqa: E402
from collect.browser_feeds.reparse import reparse  # noqa: E402
from collect.browser_feeds.seeds import SeedError, move_group  # noqa: E402
from collect.browser_feeds.state import StateError, data_dir, load_state, save_state  # noqa: E402


def _platform(cfg, key: str):
    if key not in cfg.platforms:
        raise StateError(f"unknown platform {key!r}; have {sorted(cfg.platforms)}")
    return cfg.platforms[key]


def cmd_status(cfg, root: Path) -> None:
    now = datetime.now().astimezone()
    print(
        f"master switch: {'on' if cfg.enabled else 'OFF'}   robots on disallow: "
        f"{cfg.robots_on_disallow}   dir: {root}"
    )
    for key, plat in cfg.platforms.items():
        st = load_state(key, root)
        last = st.sessions[-1] if st.sessions else None
        recent = st.stops_since(now - timedelta(days=cfg.halt_window_days))
        print(
            f"\n{key}: {'enabled' if plat.enabled else 'disabled'}, account "
            f"{plat.account_label or '(not named)'}"
        )
        print(
            f"  sessions today {len(st.sessions_on(now.date()))}/{plat.sessions_per_day}; "
            f"all time {len(st.sessions)}; stops in {cfg.halt_window_days} days "
            f"{len(recent)}/{cfg.halt_after_stops}"
        )
        if last:
            print(f"  last: {last['id']} {last['outcome']}")
        reasons = guard.refusals(cfg, plat, st, now)
        print("  may run now" if not reasons else "  may NOT run now:")
        for r in reasons:
            print(f"    - {r}")


def cmd_resume(cfg, root: Path, key: str, note: str, after_halt: bool) -> None:
    _platform(cfg, key)
    st = load_state(key, root)
    st.resume(
        note,
        datetime.now().astimezone(),
        halt_after=cfg.halt_after_stops,
        halt_window_days=cfg.halt_window_days,
        after_halt=after_halt,
    )
    save_state(key, root, st)
    print(f"{key}: resumed")


def cmd_reparse(cfg, root: Path, record_path: Path) -> None:
    r = reparse(cfg, root, record_path)
    b, rel = r["before"], r["relevance"]
    print(
        f"{r['session_id']}: {b['posts']} posts at {b['parser_version']}, "
        f"{r['posts']} at {r['parser_version']}"
    )
    if r["converted"]:
        print(
            f"  converted from the raw store: kept copy is {r['posts_bytes']:,} bytes; "
            "this record no longer reads raw/"
        )
    print(f"  relevance ({rel['rules']}, priority {', '.join(rel['priority_types'])})")
    print(f"  Tier 1: {rel['tier1_of_organic']} organic posts")
    print(f"  tiers: {rel['tiers']}")
    print(f"  organic posts with no ad label either way: {rel['organic_ad_unknown']}")
    if rel["domains"]:
        print(f"  domains: {rel['domains']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    for name in ("login", "run"):
        sp = sub.add_parser(name)
        sp.add_argument("platform")
    sp = sub.add_parser("resume")
    sp.add_argument("platform")
    sp.add_argument("--note", required=True, help="what the person saw and did")
    sp.add_argument("--after-halt", action="store_true")
    sp = sub.add_parser("reparse")
    sp.add_argument("record", type=Path)
    sp = sub.add_parser("seed-move")
    sp.add_argument("platform")
    sp.add_argument("group", help='the group header without "# ", e.g. "day 2"')
    sp.add_argument("--draft", type=Path, required=True)
    args = ap.parse_args(argv)

    try:
        cfg = feeds_config.load()
        root = data_dir()
        if args.cmd == "status":
            cmd_status(cfg, root)
        elif args.cmd == "login":
            session.login(cfg, _platform(cfg, args.platform), root)
        elif args.cmd == "run":
            session.run(cfg, _platform(cfg, args.platform), root)
        elif args.cmd == "resume":
            cmd_resume(cfg, root, args.platform, args.note, args.after_halt)
        elif args.cmd == "reparse":
            cmd_reparse(cfg, root, args.record)
        elif args.cmd == "seed-move":
            plat = _platform(cfg, args.platform)
            if not plat.seed_list:
                raise StateError(f"platforms.{plat.key}.seed_list is empty")
            moved = move_group(args.draft, Path(plat.seed_list), args.group)
            print(f"added {len(moved.added)} to {plat.seed_list}: {' '.join(moved.added) or '-'}")
            if moved.already:
                print(f"already there, not added again: {' '.join(moved.already)}")
            print(f"seed list now names {len(guard.seed_accounts(plat) or [])} accounts")
    except SeedError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except feeds_config.ConfigError as e:
        print(
            "contract/browser_feeds.yaml has problems:", *e.problems, sep="\n  - ", file=sys.stderr
        )
        return 2
    except (StateError, RelevanceError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

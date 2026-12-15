"""Put the home page's picture calls into the spend ledger, one row per call.

WHAT THIS IS FOR (#767 review, point 1). The home's AI-generated illustrations
were made once, by hand, on 2026-12-14, on the board's OpenRouter key, by a
script that kept its own record and wrote no ledger row. That record is
committed as web/src/design/art/home/manifest.json: one entry per call, with
the cost OpenRouter reported. This sends those calls to `spend_ledger` as stage
'site_picture', outside the daily cap, so the key's spend reads complete in one
place. Nothing calls a model for these pictures at run time.

IDEMPOTENT. A row's id is a hash of its content, and MACHINE and RUN_ID below
are fixed rather than taken from the host running this, so every machine builds
the same ids: a second run, here or elsewhere, finds them recorded and writes
nothing.

THE POPULATION IS THE MANIFEST (rule 7): the 14 calls it lists, $0.555 in all.
The picture script appended an entry for every response that came back,
whatever its status, including the three tiles made twice. A request that
failed before any response (a timeout) would have left no entry, and so no row.

TOKENS WERE NOT KEPT. The manifest has OpenRouter's reported cost but not its
token counts, so each row carries 0 and 0 tokens and reads as `unmetered`. That
says the tokens are unknown, not that the call was free: `usd` is the reported
figure. An entry with no reported cost stops the run rather than being priced
on a guess (rule 12).

    python scripts/record_site_pictures_spend.py            # report, change nothing
    python scripts/record_site_pictures_spend.py --apply

Needs migration 20261216T1000 on the target database; without it the table
refuses 'site_picture' rows, and --apply says so rather than reporting success.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

# .env FIRST: the ledger reads DATABASE_URL from the environment, and without it
# every read and write silently uses this machine's file alone.
load_dotenv(ROOT / ".env", override=False)

from judge import spend_ledger  # noqa: E402

MANIFEST = ROOT / "web" / "src" / "design" / "art" / "home" / "manifest.json"
#: Fixed, so the ids do not depend on who runs this (see IDEMPOTENT above).
RUN_ID = "home-pictures-2026-12-14"
MACHINE = "recorded-from-manifest"


def calls_from(entries: list[dict]) -> list[spend_ledger.Call]:
    """One ledger row per manifest entry. Raises on an entry with no reported cost."""
    calls = []
    for n, e in enumerate(entries, 1):
        usd = e.get("reported_usd")
        if usd is None:
            raise ValueError(f"manifest entry {n} ({e.get('name')!r}) has no reported cost")
        calls.append(spend_ledger.Call(
            at=datetime.fromisoformat(e["at"]),
            stage=spend_ledger.STAGE_SITE_PICTURE,
            model=e.get("model_served") or e["model_asked"],
            input_tokens=0, output_tokens=0, usd=float(usd),
            unmetered=True, unpriced=False, machine=MACHINE, run_id=RUN_ID,
        ))
    return calls


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true",
                    help="write the new calls (default: report only)")
    args = ap.parse_args()

    calls = calls_from(json.loads(MANIFEST.read_text(encoding="utf-8")))
    shared = spend_ledger.read_database()
    in_db = {c.id for c in shared} if shared is not None else set()
    new = [c for c in calls if c.id not in in_db]

    print("shared table      " + ("readable" if shared is not None
                                  else "NOT READABLE - is DATABASE_URL set?"))
    print(f"calls in manifest {len(calls)}  - ${sum(c.usd for c in calls):.4f} reported")
    print(f"in shared table   {len(calls) - len(new)}")
    print(f"to record         {len(new)}  - ${sum(c.usd for c in new):.4f} reported")
    if not args.apply:
        print()
        print("DRY RUN - nothing written. Re-run with --apply.")
        return
    if shared is None:
        sys.exit("refusing --apply: the shared table could not be read (is DATABASE_URL set?)")
    # THE WRITE GATE (tests/test_every_write_path_takes_the_gate.py): refuses
    # ENVIRONMENT=development pointed at a database that is not this machine.
    from judge.writeguard import UnsafeWriteRefused
    from judge.writeguard import check as writeguard_check

    try:
        writeguard_check(os.environ.get("DATABASE_URL"),
                         command="record_site_pictures_spend.py --apply")
    except UnsafeWriteRefused as e:
        sys.exit(str(e))

    spend_ledger.append_to_database(new)
    after = {c.id for c in spend_ledger.read_database() or []}
    landed = sum(1 for c in new if c.id in after)
    print()
    print(f"recorded {landed} of {len(new)} call(s) in the shared table.")
    if landed < len(new):
        sys.exit("some rows did not reach the shared table - has migration 20261216T1000 run?")


if __name__ == "__main__":
    main()

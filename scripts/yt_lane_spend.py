"""The YouTube lane's paid model calls -> spend_ledger rows, stage `yt_lane`.

    python scripts/yt_lane_spend.py            # report, change nothing
    python scripts/yt_lane_spend.py --apply

anooj, 2026-12-17: the lane's model steps move from Claude Code by hand to a paid
model on the board's OpenRouter key. CLAUDE.md's entry for those steps asks for
spend_ledger rows before an API caller runs (the #640 condition), so the lane's
spend reads in one place with the board's. This writes them.

WHAT IT READS: youtube_lane/var/llm_gate/calls.jsonl, the line
`youtube_lane/src/services/llm_gate.py` appends for every chat request that
reached OpenRouter. The lane's own `llm_usage_log` is not read: its cost column
can hold the team's token estimate, and a ledger row is OpenRouter's figure or
nothing.

WHAT BECOMES A ROW: a `sent` line answered 200 with a generation id. Its usd is
the cost on the response; where the response carried none, OpenRouter's
/generation answer for that id (`total_cost`) is asked once, here. A call with
no cost from either is NOT written: it is listed as waiting and tried again on
the next run, because a row written unpriced could never take its cost later.
A line answered with an error status is counted and not recorded: this script
does not know whether OpenRouter billed it, and says so.

IDEMPOTENT: a row's id is its content, and the generation id is in it (`run_id`),
so a call already in the shared table is skipped. Until
20261217T0900_spend_ledger_yt_lane_stage.sql has run on a database its CHECK
refuses the stage, and --apply says so.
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

from dotenv import dotenv_values, load_dotenv  # noqa: E402

# .env FIRST: the ledger reads DATABASE_URL from the environment.
load_dotenv(ROOT / ".env", override=False)

from judge import spend_ledger  # noqa: E402

LANE = ROOT / "youtube_lane"
CALLS = LANE / "var" / "llm_gate" / "calls.jsonl"
GENERATION_URL = "https://openrouter.ai/api/v1/generation"


def read_lines(path: pathlib.Path) -> tuple[list[dict], int]:
    """(readable lines, unreadable count). A missing file is no calls."""
    if not path.exists():
        return [], 0
    rows, bad = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("not an object")
            rows.append(row)
        except ValueError:
            bad += 1
    return rows, bad


def _cost(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def split(rows: list[dict]) -> dict[str, list[dict]]:
    """The lines by what can be done with them."""
    out: dict[str, list[dict]] = {"priced": [], "unpriced": [], "errors": [], "refused": [],
                                  "no_id": []}
    for r in rows:
        if r.get("kind") == "refused":
            out["refused"].append(r)
        elif r.get("kind") != "sent":
            continue
        elif r.get("http_status") != 200:
            out["errors"].append(r)
        elif not r.get("generation_id"):
            out["no_id"].append(r)
        elif _cost(r.get("cost_usd")) is None:
            out["unpriced"].append(r)
        else:
            out["priced"].append(r)
    return out


def call_from(row: dict, usd: float) -> spend_ledger.Call:
    return spend_ledger.Call(
        at=datetime.fromisoformat(row["at"]),
        stage=spend_ledger.STAGE_YT_LANE,
        model=row.get("model_answered") or row["model_asked"],
        input_tokens=int(row.get("input_tokens") or 0),
        output_tokens=int(row.get("output_tokens") or 0),
        usd=usd,
        unmetered=not (row.get("input_tokens") or row.get("output_tokens")),
        unpriced=False,
        machine=spend_ledger.machine(),
        run_id=str(row["generation_id"]),
    )


def generation_cost(generation_id: str, key: str, *, get=None) -> float | None:
    """OpenRouter's own cost for one generation, or None when it gives none."""
    import httpx

    get = get or httpx.get
    try:
        r = get(GENERATION_URL, params={"id": generation_id},
                headers={"Authorization": f"Bearer {key}"}, timeout=30)
        if r.status_code != 200:
            return None
        return _cost((r.json().get("data") or {}).get("total_cost"))
    except Exception:  # noqa: BLE001  (no answer is no cost, tried again next run)
        return None


def lane_key() -> str | None:
    """The key the lane itself calls with: the environment, else the lane's .env."""
    return os.environ.get("OPENROUTER_API_KEY") or dotenv_values(LANE / ".env").get(
        "OPENROUTER_API_KEY")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true",
                    help="write the new calls (default: report only)")
    args = ap.parse_args()

    rows, bad = read_lines(CALLS)
    kinds = split(rows)
    calls = [call_from(r, _cost(r["cost_usd"])) for r in kinds["priced"]]
    waiting = []
    key = lane_key() if kinds["unpriced"] else None
    for r in kinds["unpriced"]:
        usd = generation_cost(str(r["generation_id"]), key) if key else None
        if usd is None:
            waiting.append(r)
        else:
            calls.append(call_from(r, usd))

    shared = spend_ledger.read_database()
    in_db = {c.id for c in shared} if shared is not None else set()
    new = [c for c in calls if c.id not in in_db]

    print("shared table        " + ("readable" if shared is not None
                                    else "NOT READABLE - is DATABASE_URL set?"))
    print(f"calls answered 200  {len(calls) + len(waiting)}  - ${sum(c.usd for c in calls):.4f} "
          f"reported for the {len(calls)} with a cost")
    print(f"waiting for a cost  {len(waiting)}  (not written; tried again next run)")
    print(f"answered an error   {len(kinds['errors'])}  (not recorded: billing unknown)")
    print(f"no generation id    {len(kinds['no_id'])}  (not recorded: nothing to price by)")
    print(f"refused by the gate {len(kinds['refused'])}  (never sent)")
    print(f"unreadable lines    {bad}")
    print(f"in shared table     {len(calls) - len(new)}")
    print(f"to record           {len(new)}  - ${sum(c.usd for c in new):.4f} reported")
    if not args.apply:
        print()
        print("DRY RUN - nothing written. Re-run with --apply.")
        return
    if shared is None:
        sys.exit("refusing --apply: the shared table could not be read (is DATABASE_URL set?)")
    # THE WRITE GATE (tests/test_every_write_path_takes_the_gate.py).
    from judge.writeguard import UnsafeWriteRefused
    from judge.writeguard import check as writeguard_check

    try:
        writeguard_check(os.environ.get("DATABASE_URL"), command="yt_lane_spend.py --apply")
    except UnsafeWriteRefused as e:
        sys.exit(str(e))

    spend_ledger.append_to_database(new)
    after = {c.id for c in spend_ledger.read_database() or []}
    missing = [c for c in new if c.id not in after]
    if missing:
        sys.exit(f"{len(missing)} of {len(new)} calls did not reach the shared table. Has "
                 "20261217T0900_spend_ledger_yt_lane_stage.sql been applied there? Until it "
                 "has, the table's CHECK refuses stage 'yt_lane'.")
    print(f"recorded {len(new)} call(s).")


if __name__ == "__main__":
    main()

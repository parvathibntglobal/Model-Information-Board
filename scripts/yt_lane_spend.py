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

WHO RUNS IT: youtube_lane/port/run_job.py, after every scheduled or by-hand
job run, with --apply --after-run (#795 review), on the lane's machine, where
calls.jsonl is. A failure there is printed and never fails the job; the next
run writes what this one could not, because the write is idempotent.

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

from dotenv import dotenv_values  # noqa: E402

from judge import spend_ledger  # noqa: E402

LANE = ROOT / "youtube_lane"
CALLS = LANE / "var" / "llm_gate" / "calls.jsonl"
GENERATION_URL = "https://openrouter.ai/api/v1/generation"
#: The board's database on the lane's machine: the address every lane copy
#: writes to (scripts/sync_yt_video_articles.py). NEVER DATABASE_URL: run after a
#: job, this process inherits the lane's environment, where DATABASE_URL is the
#: lane's own local database, and the ledger there would read as unreachable,
#: or worse, as a ledger (rule 12).
BOARD_DSN_KEY = "VIDEO_ARTICLES_DATABASE_URL"


#: The `.env` beside this repo: board_dsn's fallback, and where a hand run takes
#: ENVIRONMENT from (environment_from_repo_env).
REPO_ENV = ROOT / ".env"


def board_dsn() -> str | None:
    """The board's address: the environment, else the `.env` beside this repo."""
    return os.environ.get(BOARD_DSN_KEY) or dotenv_values(REPO_ENV).get(BOARD_DSN_KEY)


def environment_from_repo_env() -> None:
    """ENVIRONMENT from the repo's `.env` when the shell sets none, as a run has
    it. board_dsn() may take the board's address from that `.env`, but the write
    guard reads ENVIRONMENT only from the environment, so a hand --apply saw
    "development" on a machine whose `.env` says staging and was refused, while
    the same step after a job (port/run_job.py has read the lane's `.env`) was
    not. #833 closed the same gap in sync_yt_video_articles.py. Only ENVIRONMENT
    is taken, never over a shell value, and a `.env` saying development is still
    refused."""
    if os.environ.get("ENVIRONMENT"):
        return
    value = (dotenv_values(REPO_ENV).get("ENVIRONMENT") or "").strip()
    if value:
        os.environ["ENVIRONMENT"] = value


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
    """The lines by what can be done with them.

    `no_answer` is a call the gate let through whose answer was never written
    (the process died during it): whether OpenRouter billed it is unknown, so
    it is reported, never silently absent.
    """
    out: dict[str, list[dict]] = {"priced": [], "unpriced": [], "errors": [], "refused": [],
                                  "no_id": [], "no_answer": []}
    answered = {r.get("call_id") for r in rows if r.get("kind") == "sent" and r.get("call_id")}
    for r in rows:
        if r.get("kind") == "refused":
            out["refused"].append(r)
        elif r.get("kind") == "admitted":
            if r.get("call_id") not in answered:
                out["no_answer"].append(r)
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
    ap.add_argument("--after-run", action="store_true",
                    help="as port/run_job.py calls it: one line and nothing else when "
                         "the gate has recorded no call (by hand answers every request)")
    args = ap.parse_args()
    environment_from_repo_env()

    rows, bad = read_lines(CALLS)
    if args.after_run and not rows and not bad:
        print("yt_lane_spend: the gate has recorded no call; nothing to write")
        return
    dsn = board_dsn()
    if not dsn:
        sys.exit(f"{BOARD_DSN_KEY} is not set (environment or .env): the board database "
                 "whose spend_ledger takes these rows. It is not DATABASE_URL.")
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

    shared = spend_ledger.read_database(dsn)
    in_db = {c.id for c in shared} if shared is not None else set()
    new = [c for c in calls if c.id not in in_db]

    print("shared table        " + ("readable" if shared is not None
                                    else f"NOT READABLE - is {BOARD_DSN_KEY} right?"))
    print(f"calls answered 200  {len(calls) + len(waiting)}  - ${sum(c.usd for c in calls):.4f} "
          f"reported for the {len(calls)} with a cost")
    print(f"waiting for a cost  {len(waiting)}  (not written; tried again next run)")
    print(f"answered an error   {len(kinds['errors'])}  (not recorded: billing unknown)")
    print(f"no generation id    {len(kinds['no_id'])}  (not recorded: nothing to price by)")
    print(f"sent, no answer     {len(kinds['no_answer'])}  (not recorded: still in flight in "
          "another run, or its run stopped during the call; billing unknown)")
    print(f"refused by the gate {len(kinds['refused'])}  (never sent)")
    print(f"unreadable lines    {bad}")
    print(f"in shared table     {len(calls) - len(new)}")
    print(f"to record           {len(new)}  - ${sum(c.usd for c in new):.4f} reported")
    if not args.apply:
        print()
        print("DRY RUN - nothing written. Re-run with --apply.")
        return
    if shared is None:
        sys.exit(f"refusing --apply: the shared table could not be read ({BOARD_DSN_KEY})")
    # THE WRITE GATE (tests/test_every_write_path_takes_the_gate.py).
    from judge.writeguard import UnsafeWriteRefused
    from judge.writeguard import check as writeguard_check

    try:
        writeguard_check(dsn, command="yt_lane_spend.py --apply")
    except UnsafeWriteRefused as e:
        sys.exit(str(e))

    spend_ledger.append_to_database(new, dsn=dsn)
    after = {c.id for c in spend_ledger.read_database(dsn) or []}
    missing = [c for c in new if c.id not in after]
    if missing:
        sys.exit(f"{len(missing)} of {len(new)} calls did not reach the shared table. Has "
                 "20261217T0900_spend_ledger_yt_lane_stage.sql been applied there? Until it "
                 "has, the table's CHECK refuses stage 'yt_lane'.")
    print(f"recorded {len(new)} call(s).")


if __name__ == "__main__":
    main()

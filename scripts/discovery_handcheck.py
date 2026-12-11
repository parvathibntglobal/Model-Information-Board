"""THE HAND CHECK of account discovery (the rework's fixes 18 and 22, PROPOSED
2026-12-11): how far each gate and the quality judge agree with accounts a person
labelled by hand. Read-only; spends nothing; calls no model.

THE LABELS STAY OUT OF THE REPOSITORY. They name private people's accounts, and the
repository is public, so they live in `var/discovery/handcheck.yaml` (gitignored):

    accounts:
      - platform: bluesky            # x | bluesky | reddit | devto
        handle: someone.bsky.social  # or account_id: did:plc:...
        genuine: true                # a person sharing real AI work in an industry
        category: tutorials          # optional: what the person would file it under

For each labelled account the report says where the funnel left it - never found,
watched, set aside (stage and reasons), not qualified, under the score gate, rated
under the bar, kept, verified - and then, per stage, how many GENUINE accounts that
stage dropped (its false drops) and how many NOT genuine accounts got past it (what it
let through). A stage that drops genuine accounts is the one to loosen; that is what
these counts are for (rule 8: an unmeasured check is measured here before it is
trusted). The figures are over the labelled accounts only, and say so.

    python scripts/discovery_handcheck.py [--labels var/discovery/handcheck.yaml]

Runs against DATABASE_URL (the local discovery database)."""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

import psycopg
import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "var" / "discovery" / "handcheck.yaml"
#: Where an account can be, in funnel order.
STAGES = ("never_found", "watched", "set_aside:search", "set_aside:profile",
          "set_aside:lookup", "not_qualified", "below_score_gate", "awaiting_judge",
          "set_aside:judge", "kept", "verified", "rejected")
#: The stages that DROP an account (everything before `kept` that is final).
DROPS = ("set_aside:search", "set_aside:profile", "set_aside:lookup", "not_qualified",
         "below_score_gate", "set_aside:judge")


def _norm(h: str | None) -> str:
    return (h or "").lower().lstrip("@")


def where(conn, a: dict) -> tuple[str, dict]:
    """Where the funnel left one labelled account, with what it holds there."""
    p = a["platform"]
    key = a.get("account_id")
    h = _norm(a.get("handle"))

    def find(table: str, cols: str):
        if key:
            return conn.execute(f"SELECT {cols} FROM {table} WHERE platform = %s AND "
                                "account_id = %s", (p, key)).fetchone()
        return conn.execute(f"SELECT {cols} FROM {table} WHERE platform = %s AND "
                            "lower(ltrim(handle, '@')) = %s", (p, h)).fetchone()

    c = find("iai_candidate", "status, inputs->'judge', labels")
    if c:
        status, judge, labels = c
        judge = judge or {}
        out = {"rating": judge.get("rating"), "category": judge.get("category"),
               "labels": labels}
        if status == "approved":
            return "verified", out
        if status in ("rejected", "retired"):
            return "rejected", out
        if status == "looked_up":
            return ("kept" if judge.get("kept") else "awaiting_judge"), out
        return "watched", out
    s = find("iai_set_aside", "stage, reasons, counts->'judge'")
    if s:
        stage, reasons, judge = s
        if stage == "qualify":
            stage_key = "below_score_gate" if reasons == ["below_score_gate"] else "not_qualified"
        else:
            stage_key = f"set_aside:{stage}"
        return stage_key, {"reasons": reasons, "rating": (judge or {}).get("rating")}
    if find("iai_sighting", "1"):
        return "watched", {}
    return "never_found", {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--labels", type=Path, default=DEFAULT)
    args = ap.parse_args(argv)
    if not args.labels.exists():
        print(f"No labels file at {args.labels}: write one as the docstring shows.")
        return 1
    labelled = (yaml.safe_load(args.labels.read_text(encoding="utf-8")) or {}).get("accounts") or []
    bad = [a for a in labelled if a.get("platform") not in ("x", "bluesky", "reddit", "devto")
           or not (a.get("handle") or a.get("account_id"))
           or not isinstance(a.get("genuine"), bool)]
    if bad:
        print(f"{len(bad)} labelled account(s) lack a platform, a handle or account_id, or "
              "genuine: true/false - fix them first.")
        return 1
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("DATABASE_URL is not set.")
        return 1
    rows, cat_agree, cat_n = [], 0, 0
    with psycopg.connect(dsn) as conn:
        for a in labelled:
            stage, got = where(conn, a)
            rows.append((a, stage, got))
            if a.get("category") and got.get("category"):
                cat_n += 1
                cat_agree += a["category"] == got["category"]
    n_gen = sum(a["genuine"] for a, _, _ in rows)
    n_not = len(rows) - n_gen
    print(f"HAND CHECK over {len(rows)} labelled account(s): {n_gen} genuine, {n_not} not "
          f"(labels: {args.labels.name}; figures are over these accounts only)\n")
    at = Counter((s, a["genuine"]) for a, s, _ in rows)
    print(f"  {'where the funnel left it':<26}{'genuine':>9}{'not':>6}")
    for s in STAGES:
        if at[(s, True)] or at[(s, False)]:
            print(f"  {s:<26}{at[(s, True)]:>9}{at[(s, False)]:>6}")
    print("\n  per stage: genuine accounts it DROPPED (false drops) | not-genuine it LET PAST")
    reached = [(a, s) for a, s, _ in rows if s not in ("never_found", "watched")]
    for i, s in enumerate(DROPS):
        before = {x for x in DROPS[:i]}
        came = [(a, st) for a, st in reached if st not in before]
        dropped_gen = sum(1 for a, st in came if st == s and a["genuine"])
        passed_not = sum(1 for a, st in came if not a["genuine"] and st != s)
        gen_in = sum(1 for a, _ in came if a["genuine"])
        not_in = len(came) - gen_in
        print(f"  {s:<20} dropped {dropped_gen} of {gen_in} genuine | "
              f"let past {passed_not} of {not_in} not genuine")
    kept_not = [a for a, s, _ in rows if s in ("kept", "verified") and not a["genuine"]]
    print(f"\n  kept but labelled NOT genuine: {len(kept_not)}")
    if cat_n:
        print(f"  judge's category agrees with yours: {cat_agree} of {cat_n} with both")
    print("\n  each account:")
    for a, s, got in rows:
        who = a.get("handle") or a.get("account_id")
        extra = ", ".join(f"{k} {v}" for k, v in got.items() if v)
        print(f"    {'genuine' if a['genuine'] else 'not    '}  {a['platform']:<8}{who:<34}"
              f"{s}{' - ' + extra if extra else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

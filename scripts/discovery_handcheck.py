"""THE BLIND HAND CHECK of account discovery (PROPOSED, feat/iai-account-discovery;
rebuilt 2026-12-16, disc-4): how far each code step and the account model agree with
accounts a person labelled by hand WITHOUT seeing what the pipeline did with them.
Read-only; spends nothing; calls no model.

THE LABELS STAY OUT OF THE REPOSITORY. They name private people's accounts, and the
repository is public, so they live in `var/discovery/handcheck.yaml` (gitignored):

    accounts:
      - platform: bluesky            # x | bluesky
        handle: someone.example      # or account_id: did:plc:... / the X user id
        genuine: true                # shares its OWN use of AI in an industry
        category: tutorials          # optional: what the person would file it under

For each labelled account the report says where the pipeline left it - never found,
queued, set aside (the step and its reasons), to review, verified, rejected - and
then, per step, how many GENUINE accounts that step set aside (its false drops) and
how many NOT genuine accounts got past it. A step that sets genuine accounts aside is
the one to loosen (rule 8: an unmeasured check is measured here before it is trusted).
The figures are over the labelled accounts only, and say so; the report prints
handles, so it is read on this machine and never pasted into a PR.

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
#: Where an account can be, in the pipeline's order.
STAGES = ("never_found", "queued", "set_aside:search", "set_aside:lookup",
          "set_aside:junk", "set_aside:enough", "set_aside:model", "to_review",
          "verified", "rejected")
#: The steps that SET ASIDE, in order.
DROPS = ("set_aside:search", "set_aside:lookup", "set_aside:junk", "set_aside:enough",
         "set_aside:model")


def _norm(h: str | None) -> str:
    return (h or "").lower().lstrip("@")


def where(conn, a: dict) -> tuple[str, dict]:
    """Where the pipeline left one labelled account, with what it holds there."""
    p = a["platform"]
    key = a.get("account_id")
    h = _norm(a.get("handle"))

    def find(table: str, cols: str):
        if key:
            return conn.execute(f"SELECT {cols} FROM {table} WHERE platform = %s AND "
                                "account_id = %s", (p, key)).fetchone()
        return conn.execute(f"SELECT {cols} FROM {table} WHERE platform = %s AND "
                            "lower(ltrim(handle, '@')) = %s", (p, h)).fetchone()

    s = find("iai_set_aside", "step, reasons, final")
    if s:
        return f"set_aside:{s[0]}", {"reasons": s[1], "for good": s[2]}
    c = find("iai_candidate", "status, labels, account_id")
    if c:
        status, labels, aid = c
        r = conn.execute(
            "SELECT rating, category FROM iai_discovery_rating WHERE platform = %s AND "
            "account_id = %s AND state = 'answered' ORDER BY rated_at DESC LIMIT 1",
            (p, aid)).fetchone()
        out = {"rating": r[0] if r else None, "category": r[1] if r else None,
               "labels": labels}
        return (status if status in STAGES else "queued"), out
    return "never_found", {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--labels", type=Path, default=DEFAULT)
    args = ap.parse_args(argv)
    if not args.labels.exists():
        print(f"No labels file at {args.labels}: write one as the docstring shows.")
        return 1
    labelled = (yaml.safe_load(args.labels.read_text(encoding="utf-8")) or {}).get("accounts") or []
    bad = [a for a in labelled if a.get("platform") not in ("x", "bluesky")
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
    print(f"  {'where the pipeline left it':<26}{'genuine':>9}{'not':>6}")
    for s in STAGES:
        if at[(s, True)] or at[(s, False)]:
            print(f"  {s:<26}{at[(s, True)]:>9}{at[(s, False)]:>6}")
    print("\n  per stage: genuine accounts it DROPPED (false drops) | not-genuine it LET PAST")
    reached = [(a, s) for a, s, _ in rows if s not in ("never_found", "queued")]
    for i, s in enumerate(DROPS):
        before = {x for x in DROPS[:i]}
        came = [(a, st) for a, st in reached if st not in before]
        dropped_gen = sum(1 for a, st in came if st == s and a["genuine"])
        passed_not = sum(1 for a, st in came if not a["genuine"] and st != s)
        gen_in = sum(1 for a, _ in came if a["genuine"])
        not_in = len(came) - gen_in
        print(f"  {s:<20} dropped {dropped_gen} of {gen_in} genuine | "
              f"let past {passed_not} of {not_in} not genuine")
    kept_not = [a for a, s, _ in rows if s in ("to_review", "verified") and not a["genuine"]]
    print(f"\n  on To review or verified but labelled NOT genuine: {len(kept_not)}")
    if cat_n:
        print(f"  the model's category agrees with yours: {cat_agree} of {cat_n} with both")
    print("\n  each account:")
    for a, s, got in rows:
        who = a.get("handle") or a.get("account_id")
        extra = ", ".join(f"{k} {v}" for k, v in got.items() if v)
        print(f"    {'genuine' if a['genuine'] else 'not    '}  {a['platform']:<8}{who:<34}"
              f"{s}{' - ' + extra if extra else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

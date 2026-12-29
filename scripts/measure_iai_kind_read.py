"""MEASURE STAGE 7 (iai-17): how the decision model's "kind of post" compares
with code's type and, when given, with a person's hand types.

A reader of `iai_kind_read` beside the Info view and AI Watch's list (contract/column_states.yaml).
Read-only: it writes nothing. Every figure is printed with its denominator (rule 7).

    python scripts/measure_iai_kind_read.py
    python scripts/measure_iai_kind_read.py --labels pool.csv

`--labels`: a CSV with columns `id` (the iai_item id) and `type` (the person's type,
in their own words). Their types are mapped onto `kind_read.kinds` by HAND_TYPE below;
a type with no mapping is counted apart, never forced onto a kind (rule 6). The pool
it measures is whatever the file holds - say which pool, and how it was drawn, beside
any figure taken from here. The 2026-12-04 pool is the one drawn without the code's
rules (docs/measurements/iai-score-bar-2026-12-04.md).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect.config import settings  # noqa: E402

#: A person's type (lower-cased, as in anooj's pools) -> a key of kind_read.kinds.
HAND_TYPE = {
    "news": "news", "research": "research", "tool or product": "tool_or_product",
    "tool review": "tool_or_product", "how-to": "how_to", "use case": "use_case",
    "discussion": "opinion", "question": "question", "a question": "question",
    "selling something": "selling", "not about ai": "not_about_ai",
    "not about using ai": "not_about_ai",
    # The 2026-12-04 collection pool's own picks ("what is it?").
    "tool or product launch": "tool_or_product", "tool review or comparison": "tool_or_product",
    "opinion or discussion": "opinion", "question or help request": "question",
    "promotion or ad": "selling",
}
#: Confidence bands for agreement, so a threshold can be chosen on evidence.
BANDS = ((0.9, "0.9+"), (0.7, "0.7-0.9"), (0.5, "0.5-0.7"), (0.0, "under 0.5"))


def band(conf: float | None) -> str:
    if conf is None:
        return "not reported"
    return next(name for floor, name in BANDS if conf >= floor)


def table(title: str, rows: Counter, total: int) -> None:
    print(f"\n{title} (of {total})")
    for key, n in rows.most_common():
        print(f"  {n:6d}  {key}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--labels", type=Path, help="CSV with columns id,type")
    args = ap.parse_args(argv)
    dsn = settings().database_url
    if not dsn:
        raise SystemExit("DATABASE_URL is not set; nothing to read")
    import psycopg

    with psycopg.connect(dsn, connect_timeout=20) as conn:
        rows = conn.execute(
            "SELECT item_id, state, kind, confidence, model, detail, code_type, "
            "min(read_at) OVER (), max(read_at) OVER () FROM iai_kind_read"
        ).fetchall()
    if not rows:
        print("iai_kind_read is empty: nothing has been asked yet.")
        return 0
    first, last = rows[0][7], rows[0][8]
    print(f"iai_kind_read: {len(rows)} post(s), asked {first:%Y-%m-%d} to {last:%Y-%m-%d}")
    table("By state", Counter(r[1] for r in rows), len(rows))
    failed = Counter((r[5] or "")[:120] for r in rows if r[1] in ("failed", "invalid", "refusal"))
    if failed:
        table("Why not answered", failed, sum(failed.values()))

    answered = [r for r in rows if r[1] == "answered"]
    table("Answered, by model", Counter(r[4] for r in answered), len(answered))
    table("Answered, by kind", Counter(r[2] for r in answered), len(answered))
    table("Model kind <- code type", Counter(f"{r[2]:16} <- {r[6]}" for r in answered),
          len(answered))

    if args.labels:
        hand = {}
        with args.labels.open(encoding="utf-8", newline="") as f:
            for rec in csv.DictReader(f):
                hand[rec["id"]] = rec["type"].strip().lower()
        both = [r for r in answered if r[0] in hand]
        print(f"\nHand labels: {len(hand)} in the file, {len(both)} of them answered by the model")
        unmapped = Counter(hand[r[0]] for r in both if hand[r[0]] not in HAND_TYPE)
        if unmapped:
            table("Hand types with no kind (left out below)", unmapped, len(both))
        scored = [r for r in both if hand[r[0]] in HAND_TYPE]
        agree = [r for r in scored if HAND_TYPE[hand[r[0]]] == r[2]]
        print(f"\nModel agrees with the hand type on {len(agree)} of {len(scored)}")
        by_band: dict[str, list[int]] = {}
        for r in scored:
            got = by_band.setdefault(band(r[3]), [0, 0])
            got[0] += HAND_TYPE[hand[r[0]]] == r[2]
            got[1] += 1
        for _, name in (*BANDS, (None, "not reported")):
            if name in by_band:
                print(f"  confidence {name:12}: {by_band[name][0]} of {by_band[name][1]}")
        for kind in ("selling", "not_about_ai", "question"):
            truth = [r for r in scored if HAND_TYPE[hand[r[0]]] == kind]
            said = [r for r in scored if r[2] == kind]
            hit = sum(1 for r in truth if r[2] == kind)
            print(f"  {kind}: found {hit} of the {len(truth)} the person typed so; "
                  f"{sum(1 for r in said if HAND_TYPE[hand[r[0]]] == kind)} of the "
                  f"{len(said)} the model typed so were right")
        table("Disagreements, hand type -> model kind",
              Counter(f"{hand[r[0]]} -> {r[2]}" for r in scored if r not in agree),
              len(scored) - len(agree))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

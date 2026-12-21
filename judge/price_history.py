"""One model's list-price history, for the step line on its page (site review
phase 5, part B; decided on #798, 2026-12-17).

PUBLIC (judge/gate.py). It reads `pricing_history`, which the registry poll
appends to when a model's OpenRouter list price moves between two polls
(collect/registry/events.py), plus the first price it saw. Nothing here writes.

WHAT IT RETURNS IS WHAT WAS OBSERVED, AND NOTHING ELSE. Every step is a price
OpenRouter listed, dated when our poll first saw it. No smoothing, no forecast,
no flag and no classification (rule 3): the admin's price changelog
(judge/price_changes.py) labels moves for people who review them; this page
draws the prices. A list price can move and move back within days; the poll
records when, not why (#806 review: no cause the data does not show, rule 7).
The page says so in words, and draws each move.

A STEP IS A MOVE OF THE INPUT OR OUTPUT PRICE. A row where only the cached-read
price moved is not a step on this line, which draws input and output.

A PRICE NOBODY STATED IS NONE, never 0 (rule 6): the line breaks there. 0 is
a listed free price and is drawn as 0. Before the first observation there is no
record, and the page starts the line there and says when that was.

Measured before drawing (#798 asked for it), shared database read-only,
2026-12-21: 107 of the 343 models in `pricing_history` had more than one
distinct (input, output) price; 68 of them had a change that held at least a
day (60 moving 20% or more from the price that held a week before, 8 going from
free or unstated to paid), and 1,004 steps in all, of which 120 held a day.
"""

from __future__ import annotations

from typing import Any


class PriceHistoryRequestError(ValueError):
    """A request the page should not have sent (no model id)."""


MODEL_SQL = "SELECT id, canonical_id FROM model_version WHERE canonical_id = %s"

HISTORY_SQL = """
SELECT observed_at, price_in, price_out FROM pricing_history
WHERE model_version_id = %s ORDER BY observed_at"""


def _num(v: Any) -> float | None:
    return None if v is None else float(v)


def history(conn: Any, model_id: str) -> dict[str, Any]:
    """The model's input and output list prices, one step per move, oldest
    first. `model` is None for an id the registry does not hold, and `steps` is
    empty for a model the poll has never priced."""
    if not model_id or not model_id.strip():
        raise PriceHistoryRequestError("name one model")
    row = conn.execute(MODEL_SQL, (model_id.strip(),)).fetchone()
    if row is None:
        return {"model": None, "unknown": model_id.strip()}
    steps: list[dict[str, Any]] = []
    for seen, price_in, price_out in conn.execute(HISTORY_SQL, (row[0],)).fetchall():
        step = {"from": seen.isoformat(), "input": _num(price_in), "output": _num(price_out)}
        if steps and (steps[-1]["input"], steps[-1]["output"]) == (step["input"], step["output"]):
            continue  # only the cached-read price moved: not a step on this line
        steps.append(step)
    return {"model": {"id": row[1]}, "steps": steps}

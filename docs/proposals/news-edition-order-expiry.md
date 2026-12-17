# News edition: how long the editor's order and Two views stay in use

Proposed 2026-12-17 (anooj), for Parvathi's review. Issue #785, from the #780
review. Nothing here is built; this document is the proposal.

## What happens today

On 16 December the News page said its order of Most discussed and its Two views
came from the "edition of 30 November".

`judge/news_edition.py` `latest_approved` reads every approved edition whose date
is within `edition.carry_days` (30, `contract/news_sources.yaml`). A story's
paragraph, merge and posts are taken from the newest edition that has one, which
is what `carry_days` is for. The order and the pairs are taken from the newest
edition only. The contract comment says they "are never carried - they are one
day's judgement".

That holds between two editions. It does not hold when no newer edition is
approved: the newest edition stays the newest, so its order and pairs stay in use
until `carry_days` runs out. A 16-day-old order was still labelled as the
editor's order, approved by a person.

## Measurement

Shared database, read-only, 2026-12-17. Population: every approved edition,
which is **one** (30 November: 37 items, 8 stories in its order, 4 pairs). For
each of the 8 ordered stories I took the publication date of the headline its key
names, and counted how many were still inside the page's default window
(`stories.default_days`, 7) as the edition aged.

| Edition's age | Ordered stories still in the 7-day window |
| --- | --- |
| the day it was approved | 8 of 8 |
| 1 day | 4 of 8 |
| 2 days | 2 of 8 |
| 3 days and after | 0 of 8 |

What this does and does not show:

- It is one edition, so it shows the shape and no rate. The shape follows from
  how an order is made: it ranks the stories of the week before the edition, and
  those leave a 7-day page within days.
- It uses the named headline's date. A story led by a later headline could stay
  on the page longer than this counts. That would move a story by a day or two;
  it would not make a 16-day-old order current.
- From day 3 the order named no story on the default page, and the page still
  said the order was the editor's.

## Proposal

Give the order and the pairs their own, shorter life. Paragraphs, merges, splits
and posts keep `carry_days` as now.

**Option A (recommended): reuse `edition.window_days` (2).** An edition's order
and pairs are used while the edition's date is no more than `window_days` old.
No new number: the edition is made from the stories of those days, so its
judgement about them ends when they do. On this one edition, 2 of 8 ordered
stories were still on the page at that age.

**Option B: a new key, `edition.order_days`.** The same rule with its own figure.
It lets the order's life differ from the window the edition covers. I do not have
a second edition to argue for a different figure, so I would start it at 2 and it
would be Option A with one more setting.

Either way:

- After that age, code's order returns (by how many sources carried each story),
  exactly as when an order item is struck or no edition is approved. Rule 2's
  condition for the order is unchanged.
- The page's sentence changes with it. While an edition's order is in use it
  reads as now. After it, the page says the paragraphs marked Editor come from
  the edition of that date, and that the order is by how many sources carried
  each story. It never names an edition as the source of an order it is not
  using.
- `editions_in_use` and `items_in_use` count only what is in use, so an expired
  order and expired pairs are not counted.

## What is not proposed

- No change to `carry_days` or to how a paragraph is carried.
- No change to what a person approves, or to any check at ingest.
- Whether a paragraph should also say how old it is. That is a separate question.

## Size of the change

`latest_approved` gets one date test where it reads `order` and `debate` items,
the page sentence in `web/src/routes/NewsHub.jsx` gets a second form, and
`tests/test_news_edition.py` gets a case for an edition older than the limit.
Option A changes one comment in `contract/news_sources.yaml`; Option B adds one
key there.

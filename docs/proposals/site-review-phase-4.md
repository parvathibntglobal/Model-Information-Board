# Site review, phase 4: three ideas that need a decision before any build

Proposed 2026-12-17 (anooj); decided the same day by Parvathi on #787. Nothing here is built.

The site review of 16 December listed ideas for showing the board's data as
pictures. Phases 1 to 3 were bugs, one unit for report counts, and charts drawn
from counts the pages already showed. The three ideas below are different: each
one, built as the review worded it, puts a computed figure somewhere rule 3 does
not allow it. This document gives, for each, a way to build it inside the rules
as they stand, and the amendment it would take to build it as worded.

Decisions wanted are at the end.

## 1. A grid on the Models hub, coloured by category score

**As worded:** one row per model, one column per category (the eight in
`contract/category_scores.yaml`), each cell coloured by the model's score.

**Why it needs a decision.** Rule 3's second exception allows one visible score,
"only the eight categories in the contract, only on Compare" (condition 5). A
colour that encodes the score is the score on screen. Two more conditions are
hard to keep on a grid:

- Condition 2: the counts sit beside the score, always. A coloured cell has no
  room for three counts.
- Condition 4: a model's scores across categories are not comparable. A grid
  row is a model's eight categories side by side in one colour scale, which is
  the reading the rule says the page must not invite.

**Option A (recommended): the same grid, drawn from counts.** Each cell is the
shared working-against-problems bar from phase 3, at one size, with the count of
reports beside it. Five states, each drawn differently: more working than
problems, more problems than working, mixed, too few to say, no reports (rules 4
and 6). No score, no colour scale, no rule change. A reader still sees at a
glance where a model has reports and which way they lean, and every cell opens
the reports behind it.

**Option B: amend rule 3 to allow the score on the hub grid.** A new numbered
place in condition 5, with its own conditions: the number and its counts on
every cell (not colour alone), each column scaled within its category, and the
page saying a row is not a profile. I do not recommend it: the grid's whole
appeal is the cross-category reading that condition 4 exists to prevent.

**Decided 2026-12-17, Parvathi (#787): Option A.** Counts, the shared bar in each cell, the five states drawn differently. No score and no colour scale. Condition 4 is the reason.

## 2. Benchmarks against real reports

**As worded:** a scatter of benchmark score against "the share of engineers who
say the model works".

**Why it needs a decision.** The benchmark score is fine: the Benchmarks page
shows each value as its leaderboard prints it. The other axis is a new computed
figure. A plain share (positive over sided reports) is the count ratio rule 3's
first paragraph forbids, and it has no floor, so a model with 1 report of 1
plots at 100%. The only computed figure the rules permit is the category score,
and that is permitted on Compare only.

**Option A (recommended): a table and dot chart with no new figure.** For one
benchmark at a time: models in the leaderboard's own order, the score as printed
on a dot line, and beside it the shared working-against-problems bar for the
matching category with its counts. "No reports" and "too few to say" are drawn
as themselves. The reader sees whether the top of a leaderboard is also where
the reports lean, without the board computing a second number or an agreement
figure.

**Option B: a scatter with the category score as the second axis.** Benchmark
score across, the matching category's score up, only for models at or above
`min_sided_reports`, with the models left out counted and named below the chart.
It needs an amendment to condition 5 (a second place for the score) and a new
contract entry mapping each benchmark to a category; the `metric` parents in
`contract/category_scores.yaml` are a start. It also needs a measurement first:
for each benchmark, how many models have both a score and enough sided reports.
If that is a handful per benchmark, the scatter is not worth the amendment.

**Not proposed under either option:** a correlation figure, a trend line, or any
sentence that says benchmarks do or do not predict reports. That would be the
board computing a finding.

**Decided 2026-12-17, Parvathi (#787): Option A.** One benchmark at a time, the score as the leaderboard prints it, the matching category's bar and counts beside it. No new figure, no correlation and no trend line.

## 3. A Kite Pulse sample dashboard

**As worded:** a sample dashboard on the Kite Pulse pages, including cost per
task.

**Why it needs a decision.**

- The signed-in Kite Pulse preview already carries charts marked "Sample data"
  (`web/src/kitepulse/site-preview/HomeCharts.jsx`, `SampleBadge`). Those are
  placeholder figures. Rule 3 says every figure on a page is counted or
  measured, so placeholders are tolerable on a signed-in preview and are not
  something to put in front of public readers as they stand.
- "Cost per task" is not something this board measures. The board holds list
  prices and token counts for its own calls, and no record of a task.
- Other people are working on the Kite Pulse pages, so this is not ours to
  build alone.

**Recommendation:** do not build it in this phase. If the Kite Pulse owners want
a public sample, two forms fit the rules: a dashboard of figures Kite Pulse
itself measured on a named, dated account, or a drawing with no numbers in it at
all. A dashboard of invented numbers under a "sample" badge fits neither.

**Decided 2026-12-17, Parvathi (#787): not in this phase.** It stays with the Kite Pulse owners. A public sample has to be real measured figures from a named, dated account, or a drawing with no numbers in it.

## Decisions wanted

All three were decided on 2026-12-17 (above), so phase 4 needs no change to `CLAUDE.md` or `contract/`. The questions are kept as they were asked.

1. Hub grid: Option A (counts, no rule change) or Option B (amend rule 3)?
2. Benchmarks against reports: Option A (no new figure) or Option B (scatter,
   amendment, measurement first)?
3. Kite Pulse sample dashboard: leave it with the Kite Pulse owners?

If both answers are Option A, phase 4 needs no change to `CLAUDE.md` or to
`contract/`, and both pieces reuse the bar that phase 3 added.

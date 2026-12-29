# Is the title-only rule right on new stories? First look, 2026-12-29

The re-check promised on #814 before any new story was read. **Result: too few
pairs to decide. 2 title-named pairs, where the bar asks for at least 20, so a
week is added, as agreed.**

## What was fixed beforehand (2026-12-21)

- Population: every story whose first headline is dated after 21 Dec 2026.
- Pairs that decide: those where a headline's **title** names the model.
- Bar: at least 85% are the story's subject, and at most 1 is a wrong name
  match. With fewer than 20 such pairs, add a week before deciding.

## What was found

Run on 29 Dec, one day later than planned, on the 30-day view built that day:
1,220 stories, 134 of them first dated after 21 Dec, 9 of those with a model,
13 story-model pairs. All 13 were read by hand, by the same reader as the first
check.

| named in | subject | mention | wrong | all |
| --- | --- | --- | --- | --- |
| some headline's **title** | 2 | 0 | 0 | 2 |
| a brief only | 5 | 6 | 0 | 11 |

2 of 2 says nothing about an 85% bar. It is not reported as a pass.

## Why so few

Counted from `news_item` on 29 Dec, by publication day, over the feeds the News
page reads: 141 headlines from 22 to 29 Dec, against 369 from 14 to 20 Dec.
The feeds were quiet over the holiday.

The matcher was checked as the other possible cause. 23 titles since 22 Dec
hold a model family's name and matched no model. Read by hand, 21 name a
product, a company or a tool and no particular model. The other two are misses:

- "Google Releases Gemini Helium": a specific model that was not matched.
- a newsletter title saying only "Opus 5.6", without "Claude".

Both would have added pairs, and neither changes the outcome.

## Next

Run again on 4 Jan 2027 over the same population, which then covers two weeks.
The 13 verdicts here stand and are not read again. If there are still fewer
than 20 title-named pairs, that is reported on #814 with the count, and the
wait or the bar is agreed there, not changed here.

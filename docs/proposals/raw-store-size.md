# The shared database is filling up, and the raw store is most of it

PROPOSED 2026-12-21 (anooj), for Parvathi's review. Nothing here is in force.
One thing in it is already done and is reported, not proposed (section 2).

## 1. Where the space goes

Railway reported the `postgres-volume` at **78% of capacity** on 2026-12-21.
Measured the same day on the shared database (`railway`), read-only, with the
scripts in `docs/measurements/raw-store-size-2026-12-21/`:

| Table | Total on disk | What it holds |
|---|---|---|
| `raw_blob` | 2,061 MB | the shared raw store: 379,900 payloads, zlib-compressed |
| `iai_item` | 457 MB | Industry AI posts: 77,037 kept, 71,134 dropped |
| `news_report_picture` | 185 MB, **21 MB after section 2** | 120 generated pictures |
| `document` | 146 MB | 186,417 documents |
| `fetch_log` | 104 MB | 119,460 run log rows, read by the fetch-history pages |
| everything else | under 100 MB each | |

The database was 3,381 MB before section 2 and 3,218 MB after it.
WAL was 80 MB; there are no replication slots holding WAL back.

**The raw store is what grows.** By the month a payload was stored:
223 MB in October, 1,054 MB in November, 570 MB in December to the 21st
(compressed bytes; 1,066, 4,381 and 2,682 MB uncompressed). At November's
rate the volume has roughly a month of headroom left. That is an estimate from
one month's rate, not a forecast.

## 2. Done today: the generated pictures are WebP (reported, not proposed)

`news_report_picture` held 118 FLUX pictures (2026-12-03 to 2026-12-21) and 2
Seedream ones, all PNG, about 1.5 MB each. Each is named by exactly one
`news_report.public -> picture -> id` (120 of 120; 118 of those reports are
approved), and nothing else names them (every text and json column checked).

Because the id is `sha256(bytes)[:24]` and the public route serves a picture as
`immutable` for a year, the new bytes got **new ids** rather than new bytes
under old ids. In one transaction, per picture: insert the WebP row (quality 90,
same size, same prompt, model, alt, `created_at`, `usd`, `pipeline_version`),
point its report at the new id, delete the PNG row; any count other than 1
rolled the whole thing back. Then `VACUUM FULL news_report_picture`.

- 186.3 MB of picture bytes became 20.5 MB; the table went from 205 MB to 21 MB.
- Checked after: all 120 served through `news_report_pictures.served` (the
  route's own read), all decode as WebP at their stored size, every id is the
  hash of its bytes, no picture row is left that no report names.
- The PNG originals and each report's old picture JSON are kept on anooj's
  machine (`mib-db-backups/2026-12-21-news-report-pictures/`, with a manifest).
- Cost to readers: a link to an OLD picture address now returns 404. A News page
  cached in the last 10 minutes before the change pointed at old addresses
  until its cache refreshed. The site is not open to the public yet, so no
  outside link saw an old address. **This is not a policy for re-keying.** It
  was acceptable once, for these 120 pictures, because nothing outside had
  linked them. Re-keying a picture after launch would break real links, and
  would need its own decision.

**Still open, and it is a code change, not a ruling:** `judge/news_report_pictures.py`
still stores what the model returns, PNG. At the measured rate (118 pictures in
19 days) that is about 9 MB a day back into the table. Encoding WebP before the
insert keeps the id rule as it is, since the id is taken from the stored bytes.
A small PR, if you agree.

## 3. The raw store: what is in it, and what nothing names

`collect/rawstore.py` has two namespaces: `raw` (never evictable) and
`flattened` (evictable, rebuilt from `raw`). In `raw_blob`:

| Namespace | Blobs | Stored |
|---|---|---|
| `raw` | 323,476 | 1,757 MB |
| `flattened` | 56,067 | 90 MB |

Then every ref the database names was gathered: every text, json, jsonb and
array column of every other table, matched on the ref pattern. 252,867
distinct refs, from `document.text_ref` (186,417), `fetch_log.payload`
(72,861), `thread_context.flattened_text_ref` (60,834), and six smaller columns.

| Namespace | Month stored | Named somewhere | Not named anywhere |
|---|---|---|---|
| raw | 2026-10 | 25,403 / 69 MB | 22,874 / 152 MB |
| raw | 2026-11 | 119,096 / 463 MB | 58,034 / 589 MB |
| raw | 2026-12 | 46,993 / 131 MB | 51,076 / 439 MB |
| flattened | all | 55,762 / 93 MB | 305 / 2 MB |

**131,984 `raw` payloads, 1,180 MB, are named by no row of this database.**
That is 67% of the raw namespace's bytes.

What they are, by SHAPE only (top-level JSON keys or HTML, never their text),
from a random sample of 600 of them:

- 383 single Reddit post objects (`all_awardings, approved_at_utc, ...`): most
  of the count, little of the bytes;
- 25 HTML pages: the largest share of the bytes;
- search-result pages: Hacker News Algolia (`exhaustive, hits`), Bluesky
  (`cursor, hitsTotal, posts`), and two API search shapes (`cursor, result,
  status` and `data, success`);
- Hacker News item trees (`author, children, created_at`) and dev.to articles.

The adapters say why such payloads exist: `collect/adapters/reddit.py` stores a
search page "BEFORE the sieve, so a rejected post's text survives and a later
re-sieve is possible", and appends its ref to `run.discovery_refs`. Where that
list is persisted, if anywhere, is the first open question: no table holds it.
Some of these payloads may be named by a run's local report file or a GitHub
Actions artifact, which this count cannot see. **So "named by nothing in the
database" is what was measured, not "read by nothing".**

## 4. The rule this touches

CLAUDE.md, Conventions: *"Raw payloads are immutable and content-hash
addressed. Reprocess from there rather than re-fetching."* The `raw` namespace
is `evictable=False` in code. Any deletion of `raw` payloads is a change to that
convention, so it is proposed here and not taken.

Rule 9 is the other half: a payload kept so that a re-sieve is "possible" has an
intended reader. If its ref is persisted nowhere, that reader cannot find it, and
the value has neither a consumer nor a declaration.

## 5. Options

**A. Record the refs, then decide.** Find each writer of an unnamed payload and
either persist its ref (a `discovery_ref` that is actually set; `iai_item` has
the column and its migration says it is never set) or declare it unconsumed
(rule 9). This shrinks nothing by itself; it turns "named by nothing" into a
list someone can rule on. A also checks the local report files on every machine
that runs harvests (and the Actions artifacts still kept), so that a payload a
file names is not counted among the 1,180 MB as named by nothing.

**B. A retention window for unnamed `raw` payloads.** Payloads that no row
names and that are older than N days leave `raw_blob`, after being exported to
an archive outside the database. The convention becomes "immutable while named;
archived when nothing names it", recorded in CLAUDE.md with this measurement.
Frees up to 1,180 MB now (then `VACUUM FULL raw_blob`, which locks the table and
needs free space about the size of what remains, so it must run after the
delete and in a quiet hour). Needs an answer to *where the archive lives*: one
person's laptop is not a team store, and this text includes Reddit and X posts,
so the public repo is not one either.

**C. Move the raw store out of Postgres.** `collect/rawstore_remote.py` already
has `S3Blobs`; it was not used because there was no storage account
(`contract/migrations/20261007T1200_raw_blob.sql`, 2026-10-07). With one, the
rule stays exactly as it is and the database stops carrying 1.8 GB of payloads.

**D. A bigger volume.** Railway's own upgrade. No data changes; it buys time at
the current growth rate and settles nothing.

**Our recommendation:** A now (it is needed before B or C can be judged), the
WebP-at-write PR from section 2, and D as the stopgap if the volume passes 85%
before A is done. Then B or C, decided on A's list.

**Not proposed:** deleting any payload a row names; `bench_snapshot` (the
benchmarks exception keeps every fetched page); `fetch_log`; `iai_item`'s
dropped rows, which already have an agreed path (a blind sample, then the
announced `retention.delete_dropped` flip in `contract/industry_ai.yaml`).

## 6. Questions for the review

1. Where are `discovery_refs` meant to be persisted, and is anything (a re-sieve,
   a relabel) expected to read them?
2. Is "immutable while named, archived when nothing names it" an acceptable
   change to the convention, and for what N?
3. Is a storage account for `S3Blobs` (option C) possible now?

## 7. Review answers (2026-12-22)

1. **Option A first, and no payload is deleted yet.** Whoever knows where
   `discovery_refs` were meant to live says so on the PR. If nothing ever reads
   them, the contract says that.
2. **The convention stays as it is.** "Raw payloads are immutable" is not
   changed here, and no N is agreed until A's list exists.
3. **A storage account is asked about separately.** A does not wait for it.

D stays the stopgap if the volume passes 85% before A is done. Until A is
done, the volume's percentage is posted on the PR weekly, and after each large
harvest, so that decision is made on a number.

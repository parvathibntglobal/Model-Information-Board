# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Engineers choosing models.** They build with coding agents and sub-agents and want to know which cheaper model is safe for a given task. They read the board's model pages, capability pages, Compare, Benchmarks, News and Blogs, mostly on a laptop between pieces of work.
- **The team, in Admin** (signed in). One person works through the queues most mornings, and other reviewers approve or check now and then. Every decision records who made it. Admin also holds a second product's own admin (Kite Pulse), which is separate from the board.

## Product Purpose

The board collects what engineers publicly report about AI models, strips paid and fake content, and states what they found in their own words, with the quote, its author and a link. An advisor uses that evidence to recommend cheaper models for specific sub-agent tasks. Success means a reader can see why a model qualifies and check it against the source in one click.

The **browser sources** (YouTube and five platforms read in a signed-in browser: X, Reddit, GitHub, daily.dev and Substack) feed the board with talks, posts and the articles written from them. A person approves what readers see.

## Positioning

- **Reports, not scores.** Every claim is a verbatim quote that code checks byte for byte against the text the extractor was given. No 0–100 capability figure exists, apart from one category score on Compare that is shown beside its counts.
- **Absence is shown as absence.** "Nobody has discussed this" looks different from "engineers report problems".
- **A model may propose, never decide.** Language models draft and classify; code checks every output, and a person approves anything a reader sees.

## Operating Context

- **Batch work.** The evidence pipeline runs nightly, and the browser sources run on a local machine on a schedule or by hand. The deployed board reads copies of their results and never reaches the local machine.
- **The Admin's daily work is a queue.** It holds articles to approve, posts to give a verdict on, keywords and accounts to accept, and platforms to resume. Each decision is stored on the board, and the collecting machine applies it at its next sync.
- **Two review rules.** CLAUDE.md is the working agreement. `contract/` holds every threshold and list, in versioned YAML, and changes to it are reviewed by two people.

## Capabilities and Constraints

- Official APIs and public feeds only, `robots.txt` respected, and an identifying User-Agent. Each recorded exception has its own conditions in CLAUDE.md.
- Published content is quote, attribution and link, never full text. Reddit and X text appears only as the platform's own embed or a paraphrase.
- Every figure on a page is counted or measured, and travels with its denominator and its date.
- No personal names on team-facing pages.
- The word "pulse" is not used for anything of the board's own: names, routes, copy.
- **Open (inferred, not confirmed):** whether Admin will need to work on a phone. Assume a laptop.

## Evidence on Hand

- The stored reports, claims and quotes in the shared database.
- Benchmark leaderboards as their sources print them.
- News headlines with their publishers.
- The browser sources' collected posts, videos and approved articles.
- Nothing here is a testimonial, customer list or usage figure, and none may be invented.

## Product Principles

1. Show the evidence, then the conclusion; never a conclusion without its evidence.
2. A missing value stays missing and says so; it never becomes a definite one.
3. A person decides what readers see; the page shows who decided and when.
4. Every queue states what waits, how many, and since when, so nothing waits unseen.
5. Equal footing for every source: no platform's evidence is presented as more authoritative by layout alone.

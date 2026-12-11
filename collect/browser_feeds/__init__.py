"""Logged-in browser feeds: what a platform's ranked feed shows one account.

LOCAL TRIAL (branch feat/feed-browser, 2026-12-09). Not a recorded exception
to CLAUDE.md's "official APIs and public feeds only" - see the header of
`contract/browser_feeds.yaml`, which also lists what this package never does.

    config.py   contract/browser_feeds.yaml, read strictly (rule 12)
    guard.py    may this platform run now? pure functions over state + clock
    state.py    per-platform session log, pause and halt, in BROWSER_FEEDS_DIR
    parse.py    posts out of a saved page (X, Reddit); re-runnable from raw
    robots.py   asks robots.txt once per session and says what it answered
    session.py  the browser: one lock, one profile per platform, read-only

Started only by `scripts/browser_feeds.py`: by hand, or from 2026-12-11 by
Windows Task Scheduler on the trial machine through
`scripts/browser_feeds_scheduled.cmd` (the contract file's header lists the
slots). A scheduled run passes the same guard as a run by hand.

Every session leaves a record whether or not it collected anything: what the
guard said, what robots.txt said, each page snapshot's raw-store ref, and the
posts in the order the feed first showed them. A session that met a challenge
is a result, not an error - it is the measurement this trial exists to take.
"""

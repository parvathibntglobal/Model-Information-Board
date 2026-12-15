"""AI Watch's run and labelling fixes (iai-21, 2026-12-15; anooj's answers on #760).

  * "no AI term" is a flag, not a drop, for posts a watched subreddit or Instagram
    account found (`watch.no_ai_term_flag_sources`); Hacker News keeps the drop;
  * Kimi, Kling, VRAM, "agent mode" and "prompting" are AI terms; the bare words
    "agent" and "prompt" are not;
  * a post opening "Show HN" is not a maker's launch for that alone;
  * a Reddit flair is stored with its HTML entities read;
  * a mapped Bluesky or Hacker News account is quiet when nothing it posted is dated
    inside the read-back window, not only when nothing came back;
  * Instagram starts from a different account each day;
  * a run record still `running` after `run.live_run_hours` is closed, and a younger
    one refuses the next run;
  * the run log leads with AI Watch's own figures.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.pipeline import evaluate
from collect.industry_ai.rules import Item, ai_terms_found, review_flags

NOW = datetime.now(UTC)
SINCE = NOW - timedelta(days=90)
NO_AI = "Anyone else notice the queue keeps stalling on long jobs since the update this week?"


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def post(text, key, *, platform="reddit", iid=None, created=None):
    iid = iid or f"{platform}:{abs(hash((text, key))) % 10**8}"
    return Item(id=iid, platform=platform, external_id=iid.split(":", 1)[1],
                url=f"https://e.x/{iid}", title="", body=text,
                created_at=created or NOW - timedelta(days=1), author_id=f"a-{iid}",
                engagement={"likes": 3}, domain_hints=set(), query_keys={key})


def one(cfg, it):
    return evaluate([it], cfg, since=SINCE, now=NOW)[0][it.id]


# ── "no AI term": a flag for watched subreddits and Instagram ───────────────


def test_the_contract_lists_the_flag_sources(cfg):
    assert cfg.watch["no_ai_term_flag_sources"] == ("watch:reddit:", "watch:instagram:")


def test_a_watched_subreddit_post_with_no_ai_term_is_kept_and_flagged(cfg):
    r = one(cfg, post(NO_AI, "watch:reddit:r/ClaudeAI"))
    assert r.verdict == "kept", r.reason
    assert "no_ai_term" in r.flags and "general_ai" in r.flags


def test_a_watched_instagram_post_with_no_ai_term_is_flagged_too(cfg):
    r = one(cfg, post(NO_AI + " Save this for later, it took me weeks to work out.",
                      "watch:instagram:ig:someone", platform="instagram"))
    assert r.verdict == "kept" and "no_ai_term" in r.flags


def test_hacker_news_keeps_the_drop(cfg):
    r = one(cfg, post(NO_AI, "watch:hackernews:hn:list:show_hn", platform="hackernews"))
    assert (r.verdict, r.reason) == ("dropped", "no_ai_term")


def test_a_post_that_names_ai_carries_no_such_flag(cfg):
    r = one(cfg, post("I moved our queue worker to Claude and it stopped stalling.",
                      "watch:reddit:r/ClaudeAI"))
    assert r.verdict == "kept" and "no_ai_term" not in r.flags


def test_a_bad_flag_source_is_refused():
    import copy

    import yaml

    raw = copy.deepcopy(yaml.safe_load(iai_config.CONTRACT.read_text(encoding="utf-8")))
    raw["watch"]["no_ai_term_flag_sources"] = ["watch:tiktok:"]
    with pytest.raises(iai_config.IndustryAIConfigError, match="no_ai_term_flag_sources"):
        iai_config.parse(raw)


def test_the_public_readers_hide_the_flag():
    import yaml

    from collect.industry_ai.config import ROOT

    trends = yaml.safe_load((ROOT / "contract/community_trends.yaml").read_text(encoding="utf-8"))
    assert "no_ai_term" in trends["show"]["hide_flags"]
    news = (ROOT / "contract/news_sources.yaml").read_text(encoding="utf-8")
    assert "no_ai_term]" in news


# ── the term list ──────────────────────────────────────────────────────────


def test_the_added_words_name_ai(cfg):
    found = ai_terms_found("Kling 4.5 and Kimi on 24GB of VRAM; agent mode", cfg)
    assert {"Kling", "Kimi", "VRAM", "agent mode"} <= set(found)


def test_the_bare_words_agent_and_prompt_still_name_no_ai(cfg):
    assert ai_terms_found("Our insurance agent sent a prompt reply.", cfg) == []
    # #766 review, point 3: "prompting" is an ordinary verb too.
    assert ai_terms_found("Falling sales are prompting a cut to the outlook.", cfg) == []


# ── Show HN, the flair, quiet accounts, Instagram's order ────────────────────


def test_show_hn_alone_is_not_a_makers_launch(cfg):
    it = post("Show HN: a reading queue for my phone and e-reader",
              "watch:hackernews:hn:list:show_hn", platform="hackernews")
    assert "promo_maker_launch" not in review_flags(it, cfg)
    pitch = post("Show HN: I built a reading queue, try it free at example.com",
                 "watch:hackernews:hn:list:show_hn", platform="hackernews")
    assert "promo_maker_launch" in review_flags(pitch, cfg)


def test_a_reddit_flair_is_stored_readable():
    from collect.adapters.reddit import RedditPost
    from collect.industry_ai.harvest import _reddit_item

    raw = {"link_flair_text": "Tips &amp; Tricks"}
    p = RedditPost(external_id="t3_f", url="https://www.reddit.com/r/x/comments/f/",
                   title="t", selftext="b", author="u", author_fullname="t2_u",
                   subreddit="ClaudeAI", created_utc=NOW.timestamp(), score=1,
                   num_comments=0, upvote_ratio=1.0, raw=raw)
    assert _reddit_item(p).flair == "Tips & Tricks"


def _bluesky(cfg, days_ago):
    from collect.industry_ai.harvest import Harvest, QueryStat

    person, entry = next((k, v) for k, v in cfg.watch["people"].items() if v.get("bluesky"))
    key = f"watch:bluesky:from:{entry['bluesky']}"
    out = Harvest()
    out.queries.append(QueryStat(key, "watch", "bluesky", f"from:{entry['bluesky']}", items=1))
    it = post("an older post", key, platform="bluesky", iid="bluesky:1",
              created=NOW - timedelta(days=days_ago))
    out.items[it.id] = it
    return out, entry["bluesky"]


def test_an_account_whose_posts_are_all_old_is_quiet(cfg):
    from collect.industry_ai.harvest import quiet_people

    out, handle = _bluesky(cfg, cfg.watch["lookback_days"] + 30)
    assert any(handle in n for n in quiet_people(cfg, out))


def test_an_account_with_a_post_inside_the_window_is_not_quiet(cfg):
    from collect.industry_ai.harvest import quiet_people

    out, handle = _bluesky(cfg, 1)
    assert not any(handle in n for n in quiet_people(cfg, out))


def test_instagram_starts_somewhere_else_each_day_and_asks_everyone_once():
    from collect.industry_ai.harvest import rotated

    accounts = [f"a{i}" for i in range(200)]
    starts = set()
    for d in range(10):
        order, start = rotated(accounts, date(2026, 12, 16) + timedelta(days=d))
        assert sorted(order) == sorted(accounts) and order[0] == accounts[start]
        starts.add(start)
    assert len(starts) == 10, "a different first account every day"
    assert rotated([], date(2026, 12, 16)) == ([], 0)


@pytest.mark.parametrize("n", [37, 74, 111])
def test_the_rotation_still_rotates_when_the_list_shares_the_steps_factor(n):
    """#766 review, point 6: at a multiple of 37 a step of 37 starts at 0 every day."""
    from collect.industry_ai.harvest import rotated

    accounts = [f"a{i}" for i in range(n)]
    starts = {rotated(accounts, date(2026, 12, 16) + timedelta(days=d))[1] for d in range(n)}
    assert len(starts) == n, "every account is the first on some day"


# ── one writing run at a time ───────────────────────────────────────────────


@pytest.fixture
def conn(test_dsn):
    from collect.db import apply_schema, connect
    from tests.conftest import assert_disposable, assert_safe_target

    assert_safe_target(test_dsn)
    connection = connect(test_dsn)
    try:
        assert_disposable(connection, test_dsn)
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        apply_schema(connection)
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def test_a_dead_run_is_closed_and_a_live_one_is_reported(conn):
    from collect.industry_ai import store

    for rid, hours_ago in (("dead", 5), ("live", 1)):
        store.start_run(conn, rid, mode="relabel", domains=[], platforms=[],
                        pipeline_version="test")
        conn.execute("UPDATE iai_run SET started_at = now() - make_interval(hours => %s) "
                     "WHERE id = %s", (hours_ago, rid))
    marked, live = store.settle_runs(conn, 3)
    assert (marked, live) == (1, ["live"])
    status, detail = conn.execute("SELECT status, detail FROM iai_run WHERE id = 'dead'").fetchone()
    assert status == "error" and "Still running after 3 hours" in detail
    assert store.settle_runs(conn, 3) == (0, ["live"]), "a closed record is not closed twice"


def test_a_run_is_checked_and_claimed_in_one_step(conn, test_dsn):
    """#766 review, point 1: the second of two runs starting together waits on the
    lock, then sees the first's record and claims nothing."""
    import threading

    from collect.db import connect
    from collect.industry_ai import store

    marked, live = store.claim_run(conn, "first", mode="harvest", domains=[], platforms=[],
                                   pipeline_version="test", live_hours=3)
    assert (marked, live) == (0, [])  # claimed; the lock is held until commit
    got = {}

    def second():
        other = connect(test_dsn)
        try:
            got["out"] = store.claim_run(other, "second", mode="relabel", domains=[],
                                         platforms=[], pipeline_version="test", live_hours=3)
            other.commit()
        finally:
            other.close()

    t = threading.Thread(target=second)
    t.start()
    t.join(timeout=2)
    assert t.is_alive(), "the second run waits while the first holds the lock"
    conn.commit()
    t.join(timeout=10)
    assert got["out"] == (0, ["first"])
    ids = [r[0] for r in conn.execute("SELECT id FROM iai_run").fetchall()]
    assert ids == ["first"], "the refused run left no record"


def test_a_run_marked_dead_keeps_the_note_when_it_finishes(conn):
    """#766 review, point 7."""
    from collect.industry_ai import store

    store.start_run(conn, "slow", mode="harvest", domains=[], platforms=[],
                    pipeline_version="test")
    conn.execute("UPDATE iai_run SET started_at = now() - interval '5 hours' WHERE id = 'slow'")
    store.settle_runs(conn, 3)
    store.finish_run(conn, "slow", status="ok", requests={}, quota={}, queries=[], counts={},
                     detail="12 new item(s)")
    status, detail = conn.execute("SELECT status, detail FROM iai_run WHERE id = 'slow'").fetchone()
    assert status == "ok"
    assert "marked by the next run" in detail
    assert detail.endswith("Then it finished: 12 new item(s)")


def test_the_news_readers_leave_out_posts_kept_on_the_flag():
    """#766 review, points 2 and 5: neither shown nor counted, nor given to the writer."""
    from judge import news_reports, news_stories

    for sql in (news_stories._POSTS_SQL, news_reports._POSTS_SQL):
        assert "NOT coalesce('no_ai_term' = ANY(flags), false)" in sql


def test_the_contract_sets_the_live_run_hours(cfg):
    assert cfg.run["live_run_hours"] == 3


# ── the run log ─────────────────────────────────────────────────────────────


def test_the_log_leads_with_ai_watch_and_skips_empty_keyword_buckets(cfg, capsys):
    import scripts.run_industry_ai as script

    empty = {"kept": 0, "authors": 0, "reach": 0, "by_type": {}, "by_platform": {}}
    counts = {"items": 3, "kept": 3, "dropped": {}, "domains": {
        "general": {**empty, "kept": 2, "by_type": {"discussion": 2}},
        "finance": {**empty, "from_watch": 1},
        "legal": dict(empty),
    }}
    script.print_counts(counts, cfg)
    out = capsys.readouterr().out
    assert "AI Watch: General AI 2; filed under an industry by its own terms: Finance" in out
    assert "Legal" not in out, "a keyword bucket with nothing kept is left out"
    # #766 review, point 4: General AI says how many of its posts name no AI term.
    script.print_counts({**counts, "kept_no_ai_term": 1}, cfg)
    assert "General AI 2 (of which 1 name no AI term" in capsys.readouterr().out


def test_the_counts_say_how_many_kept_posts_name_no_ai_term(cfg):
    from collect.industry_ai.pipeline import counts

    flagged = post(NO_AI, "watch:reddit:r/ClaudeAI", iid="reddit:f")
    named = post("Claude fixed our flaky queue worker in an afternoon.",
                 "watch:reddit:r/ClaudeAI", iid="reddit:n")
    results, _ = evaluate([flagged, named], cfg, since=SINCE, now=NOW)
    assert counts([flagged, named], results)["kept_no_ai_term"] == 1

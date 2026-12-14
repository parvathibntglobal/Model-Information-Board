"""AI Watch's iai-17 flags and helpers that had no test (review of 2026-12-13): the X
post-id clock, the author-cluster key, `link_only`, a watched account's busy day, a
busy community regular, a reply without its parent, and the cluster lead. Pure: no
database, no network. Each is a flag, never a drop (rule 8), so every test also checks
the post stays kept."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
import yaml

from collect.industry_ai import config as iai_config
from collect.industry_ai.config import CLUSTER_OF_PREFIX, CONTRACT
from collect.industry_ai.harvest import _X_EPOCH_MS, x_id_time
from collect.industry_ai.pipeline import _cluster_key, evaluate
from collect.industry_ai.rules import Item, link_only

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)
SINCE = NOW - timedelta(days=365)
AI_TEXT = "I used Claude to draft the weekly report for our team and it saved me an hour."
#: Distinct posts by one author: near-copies are (rightly) dropped as repeats by dedupe.
TOPICS = ["invoice matching", "contract review", "lesson plans", "unit tests", "sales emails",
          "meeting notes", "SQL queries", "support replies", "release notes", "budget sheets",
          "onboarding docs", "bug triage", "survey analysis", "grant writing"]


def distinct(i):
    t = TOPICS[i % len(TOPICS)]
    return (f"Tried ChatGPT on {t} this week: it handled the {t} faster than my old "
            f"process, though I still checked every {t} result by hand ({i}).")


@pytest.fixture(scope="module")
def cfg():
    return iai_config.parse(copy.deepcopy(yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))))


def item(iid, *, text=AI_TEXT, key="watch:x:(from:karpathy)", platform="x", author="a1",
         created=None, link=None, reply_to=None):
    return Item(id=iid, platform=platform, external_id=iid.split(":", 1)[1],
                url=f"https://e.x/{iid}", title="", body=text,
                created_at=created or NOW - timedelta(hours=1), author_id=author,
                engagement={"likes": 10}, domain_hints=set(), query_keys={key}, link=link,
                reply_to=reply_to)


def flags_of(cfg, items):
    results, _ = evaluate(items, cfg, since=SINCE, now=NOW)
    for it in items:
        assert results[it.id].verdict == "kept", (it.id, results[it.id].reason)
    return {it.id: results[it.id].flags for it in items}


# ── the X post-id clock ──────────────────────────────────────────────────────


def test_an_x_id_carries_its_creation_time():
    when = datetime(2026, 12, 11, 9, 30, 15, 250000, tzinfo=UTC)
    ms = int(when.timestamp() * 1000)
    assert x_id_time(str((ms - _X_EPOCH_MS) << 22 | 12345)) == when


@pytest.mark.parametrize("bad", [None, "", "abc", "12345", "-5"])
def test_an_id_that_is_not_a_snowflake_has_no_time(bad):
    assert x_id_time(bad) is None


# ── the author-cluster key ───────────────────────────────────────────────────


def test_a_code_host_link_is_keyed_by_its_repository(cfg):
    c = cfg.run["author_cluster"]
    a = _cluster_key("https://github.com/acme/tool/blob/main/README.md", c)
    b = _cluster_key("https://github.com/acme/tool/issues/3", c)
    assert a == b == "github.com/acme/tool"
    assert _cluster_key("https://github.com/acme", c) is None        # names no repository


def test_other_links_are_keyed_by_host_and_some_never(cfg):
    c = cfg.run["author_cluster"]
    assert _cluster_key("https://blog.example.com/a-post", c) == "blog.example.com"
    assert _cluster_key("https://www.youtube.com/watch?v=x", c) is None    # skip host
    assert _cluster_key("https://x.com/someone/status/1", c) is None       # social host
    assert _cluster_key(None, c) is None


# ── link_only ────────────────────────────────────────────────────────────────


def test_a_link_with_a_few_words_is_link_only_on_listed_platforms(cfg):
    share = "Great read on AI agents https://example.com/article"
    assert link_only(item("x:1", text=share, link="https://example.com/article"), cfg)
    long = AI_TEXT + " Here is the article https://example.com/article"
    assert not link_only(item("x:2", text=long, link="https://example.com/article"), cfg)
    # Reddit and HN share headlines this way: not listed in the contract.
    assert not link_only(item("reddit:3", text=share, platform="reddit",
                              link="https://example.com/article"), cfg)


# ── a watched account's busy day ─────────────────────────────────────────────


def test_past_the_daily_cap_a_watched_account_s_later_posts_are_flagged(cfg):
    cap = int(cfg.run["busy_account_day_max"])
    day = datetime(2026, 12, 10, 8, tzinfo=UTC)
    posts = [item(f"x:b{i}", text=distinct(i), created=day + timedelta(minutes=i))
             for i in range(cap + 2)]
    fl = flags_of(cfg, posts)
    busy = [p.id for p in posts if "busy_account_day" in fl[p.id]]
    assert len(busy) == 2
    # The earliest posts of the day stay unflagged (none here is below the show bar).
    assert all("busy_account_day" not in fl[p.id] for p in posts[:cap])


# ── busy posters: a community regular has its own name ───────────────────────


def test_a_busy_community_regular_is_flagged_apart_from_a_heavy_poster(cfg):
    floor = int(cfg.run["heavy_poster_min_posts"])
    community = [item(f"reddit:c{i}", text=distinct(i), platform="reddit",
                      key="watch:reddit:r/ChatGPT", author="regular") for i in range(floor)]
    fl = flags_of(cfg, community)
    assert all("heavy_poster_community" in fl[p.id] for p in community)
    assert all("heavy_poster" not in fl[p.id] for p in community)


def test_community_and_keyword_posts_are_counted_apart(cfg):
    # #747 review, point 1: one author's community posts do not lift their keyword
    # posts over the floor. Half the floor each side: neither group is flagged.
    floor = int(cfg.run["heavy_poster_min_posts"])
    half = floor // 2 + 1
    community = [item(f"reddit:m{i}", text=distinct(i), platform="reddit",
                      key="watch:reddit:r/ChatGPT", author="both") for i in range(half)]
    # A keyword post is kept only when filed under an industry, so it names one.
    keyword = [item(f"reddit:k{i}", text=distinct(i + half) + " Our hospital uses it for "
                    "patient intake and radiology reports.", platform="reddit",
                    key="reddit:kw", author="both") for i in range(half)]
    assert len(community) + len(keyword) >= floor > half
    fl = flags_of(cfg, community + keyword)
    assert not any({"heavy_poster", "heavy_poster_community"} & set(fl[p.id])
                   for p in community + keyword)


def test_a_chosen_account_is_never_a_heavy_poster(cfg):
    floor = int(cfg.run["heavy_poster_min_posts"])
    chosen = [item(f"x:h{i}", text=distinct(i),
                   created=NOW - timedelta(days=i + 1)) for i in range(floor)]
    fl = flags_of(cfg, chosen)
    assert not any({"heavy_poster", "heavy_poster_community"} & set(fl[p.id]) for p in chosen)


# ── a reply without its parent ──────────────────────────────────────────────


def test_a_reply_is_flagged_only_when_its_parent_is_not_stored(cfg):
    parent = item("x:p1", author="b")
    with_parent = item("x:r1", text=AI_TEXT + " Agreed.", reply_to="x:p1", author="c")
    orphan = item("x:r2", text=AI_TEXT + " Same here.", reply_to="x:gone", author="d")
    fl = flags_of(cfg, [parent, with_parent, orphan])
    assert "reply_parent_missing" not in fl["x:r1"]
    assert "reply_parent_missing" in fl["x:r2"]


# ── one author, one product ──────────────────────────────────────────────────


def test_one_author_linking_one_repository_is_a_cluster_with_a_lead(cfg):
    n = int(cfg.run["author_cluster"]["min_posts"])
    posts = [item(f"reddit:k{i}", text=distinct(i),
                  platform="reddit", key="watch:reddit:r/LocalLLaMA", author="maker",
                  created=NOW - timedelta(days=n - i),
                  link=f"https://github.com/maker/tool/releases/v{i}") for i in range(n)]
    fl = flags_of(cfg, posts)
    assert "cluster_lead" in fl[posts[0].id]                       # the earliest
    for p in posts[1:]:
        assert f"{CLUSTER_OF_PREFIX}{posts[0].id}" in fl[p.id]


# ── a removed Reddit post (#747 review, point 3) ────────────────────────────


def _evaluate_one(cfg, it):
    results, _ = evaluate([it], cfg, since=SINCE, now=NOW)
    return results[it.id]


def test_a_reddit_post_its_moderators_removed_is_dropped_with_its_text_kept(cfg):
    it = item("reddit:rm1", text=distinct(1), platform="reddit",
              key="watch:reddit:r/ChatGPT")
    it.removed_by = "moderator"
    r = _evaluate_one(cfg, it)
    assert r.verdict == "dropped" and r.reason == "removed_or_deleted"
    assert it.body == distinct(1)          # the text is not overwritten


def test_a_restored_reddit_post_is_kept_again(cfg):
    it = item("reddit:rm2", text=distinct(2), platform="reddit",
              key="watch:reddit:r/ChatGPT")
    it.removed_by = None
    assert _evaluate_one(cfg, it).verdict == "kept"


def test_removed_by_is_read_only_on_reddit(cfg):
    it = item("x:rm3", text=distinct(3))
    it.removed_by = "moderator"
    assert _evaluate_one(cfg, it).verdict == "kept"


# ── a harvest run labels only its new posts (2026-12-14) ────────────────────────


def _run(cfg, items, fresh):
    # The older posts are stored as kept, as the page shows them.
    stored = {it.id: ("kept", []) for it in items if it.id not in fresh}
    return evaluate(items, cfg, since=SINCE, now=NOW, fresh=set(fresh), stored=stored)


def test_only_the_new_posts_come_back_and_are_counted(cfg):
    old = item("x:o1", text=distinct(1), created=NOW - timedelta(days=3))
    new = item("x:n1", text=distinct(2))
    results, counts = _run(cfg, [old, new], {"x:n1"})
    assert set(results) == {"x:n1"}
    assert counts["items"] == 1 and counts["kept"] == 1


def test_a_stored_post_stays_the_kept_copy_even_when_the_new_one_is_older(cfg):
    stored = item("reddit:s1", text=distinct(3), platform="reddit",
                  key="watch:reddit:r/ChatGPT", author="dup", created=NOW - timedelta(hours=1))
    again = item("reddit:s2", text=distinct(3), platform="reddit",
                 key="watch:reddit:r/ChatGPT", author="dup", created=NOW - timedelta(hours=5))
    results, _ = _run(cfg, [stored, again], {"reddit:s2"})
    r = results["reddit:s2"]
    assert r.verdict == "dropped" and r.canonical_of == "reddit:s1"


def test_stored_posts_still_count_toward_heavy_poster(cfg):
    floor = int(cfg.run["heavy_poster_min_posts"])
    posts = [item(f"reddit:h{i}", text=distinct(i), platform="reddit",
                  key="watch:reddit:r/ChatGPT", author="busy") for i in range(floor)]
    results, _ = _run(cfg, posts, {posts[-1].id})
    assert set(results) == {posts[-1].id}
    assert "heavy_poster_community" in results[posts[-1].id].flags


def test_an_older_post_takes_part_as_stored_not_as_rejudged(cfg):
    # #747 re-review, point 2: stored dropped -> no part; stored kept -> the kept copy,
    # whatever today's rules would say of it.
    gone = item("x:g1", text=distinct(4), author="d1", created=NOW - timedelta(hours=9))
    shown = item("x:g2", text="too short", author="d2", created=NOW - timedelta(hours=9))
    new1 = item("x:g3", text=distinct(4), author="d1")
    new2 = item("x:g4", text="too short", author="d2")
    stored = {"x:g1": ("dropped", []), "x:g2": ("kept", [])}
    results, _ = evaluate([gone, shown, new1, new2], cfg, since=SINCE, now=NOW,
                          fresh={"x:g3", "x:g4"}, stored=stored)
    assert results["x:g3"].canonical_of is None          # its stored twin is not shown
    assert set(results) == {"x:g3", "x:g4"}


def test_fresh_without_stored_labels_refuses(cfg):
    with pytest.raises(ValueError, match="stored"):
        evaluate([item("x:z1")], cfg, since=SINCE, now=NOW, fresh={"x:z1"})

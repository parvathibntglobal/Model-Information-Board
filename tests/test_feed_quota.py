"""The weekly quota To do asks a person to judge (2026-12-15, anooj: judging every
post was "hectic"; collect/browser_feeds/sample.py quota_members).

Per platform and ISO week, the contract's `review.quota` of SELECTED and SKIPPED
posts with the lowest fixed random rank. These tests pin that the draw is fixed,
never depends on a verdict or on a post's words, takes the counts the contract
gives, and that the measure counts over exactly the set To do queues.
"""
from __future__ import annotations

import copy

import pytest
import yaml

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import sample
from collect.browser_feeds.config import Quota
from judge import lane_admin_copy as lc

WEEK_A = "2026-12-14T09:00:00+05:30"   # Mon, ISO week 2026-W51
WEEK_B = "2026-12-21T09:00:00+05:30"   # the next Monday, W52


def row(sid, pid, status="SELECTED", started=WEEK_A, promoted=False):
    return {"session_id": sid, "post_id": pid, "status": status, "started_at": started,
            "promoted": promoted}


def week_of(n, status, started=WEEK_A, sid="x-1"):
    return [row(sid, f"p{i}", status, started) for i in range(n)]


# ------------------------------------------------------------------ the contract


def test_the_contract_asks_ten_selected_and_five_skipped_a_week():
    assert lc.quota_rule() == Quota(selected=10, skipped=5)
    raw = yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert raw["review"]["quota"] == {"selected": 10, "skipped": 5}


@pytest.mark.parametrize("q, says", [
    (None, "missing"),
    ({"selected": 10}, "skipped: must be a whole number"),
    ({"selected": 10, "skipped": -1}, "at least 0"),
    ({"selected": True, "skipped": 5}, "selected: must be a whole number"),
    ({"selected": 0, "skipped": 0}, "both 0"),
    ({"selected": 10, "skipped": 5, "per": "day"}, "per: unknown key"),
])
def test_a_quota_that_cannot_mean_anything_is_refused(q, says):
    rule, problems = feeds_config.quota_of(q)
    assert rule is None and any(says in p for p in problems), problems


def test_the_feeds_parser_refuses_a_contract_without_a_quota():
    raw = yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    raw["selection"]["model_names_file"] = ""
    del raw["review"]["quota"]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert any("review.quota" in p for p in e.value.problems)


# ------------------------------------------------------------------ the draw


def test_each_week_and_status_keeps_its_own_count():
    rows = (week_of(25, "SELECTED") + week_of(12, "SKIPPED", sid="x-2")
            + week_of(3, "SELECTED", WEEK_B, sid="x-9"))
    m = sample.quota_members("x", rows, Quota(selected=10, skipped=5))
    assert sum(1 for s, _ in m if s == "x-1") == 10     # W51 SELECTED
    assert sum(1 for s, _ in m if s == "x-2") == 5      # W51 SKIPPED
    assert sum(1 for s, _ in m if s == "x-9") == 3      # W52: fewer than 10 exist


def test_the_draw_is_fixed_and_a_later_post_with_a_higher_rank_changes_nothing():
    rows = week_of(30, "SELECTED")
    rule = Quota(selected=10, skipped=5)
    first = sample.quota_members("x", rows, rule)
    assert first == sample.quota_members("x", list(reversed(rows)), rule)
    worst = max(first, key=lambda k: sample.quota_rank("x", *k))
    later = [row("x-5", f"q{i}") for i in range(200)]
    higher = [r for r in later
              if sample.quota_rank("x", r["session_id"], r["post_id"])
              > sample.quota_rank("x", *worst)]
    assert sample.quota_members("x", rows + higher, rule) == first


def test_ads_posts_with_no_week_and_unlabelled_posts_are_never_drawn():
    rows = [row("x-1", "ad", promoted=True), row("x-1", "nozone", started="2026-12-14T09:00:00"),
            row("x-1", "nostart", started=None), row("x-1", "unl", status="NOT_JUDGED"),
            row("x-1", "ok")]
    assert sample.quota_members("x", rows, Quota(selected=10, skipped=5)) == {("x-1", "ok")}


def test_the_draw_reads_no_words_so_clearing_them_changes_no_week():
    rows = week_of(20, "SELECTED")
    with_text = [dict(r, text="some words") for r in rows]
    cleared = [dict(r, text=None, text_cleared=True) for r in rows]
    rule = Quota(selected=10, skipped=5)
    assert sample.quota_members("x", with_text, rule) == sample.quota_members("x", cleared, rule)


def test_the_week_is_the_sessions_start_in_utc():
    # 01:00 on Monday in India is still Sunday in UTC: the week before
    assert sample.quota_week("2026-12-21T01:00:00+05:30") == "2026-W51"
    assert sample.quota_week("2026-12-21T09:00:00+05:30") == "2026-W52"
    assert sample.quota_week("not a time") is None


# ------------------------------------------------------------------ the measure


def test_the_measure_counts_over_the_set_to_do_queues():
    rule = Quota(selected=2, skipped=1)
    recs = [{"session_id": "x-1", "started_at": WEEK_A, "posts": [
        {"post_id": f"s{i}", "selection": {"status": "SELECTED"}} for i in range(6)] + [
        {"post_id": f"k{i}", "selection": {"status": "SKIPPED"}} for i in range(4)]}]
    members = sample.quota_members("x", sample.quota_rows(recs), rule)
    picked_sel = sorted(pid for _, pid in members if pid.startswith("s"))
    outside = next(f"s{i}" for i in range(6) if f"s{i}" not in picked_sel)
    judged = {picked_sel[0]: {"verdict": "useful"}, picked_sel[1]: {"verdict": "not_useful"},
              outside: {"verdict": "useful"}}   # judged on its platform page: not counted here
    m = sample.quota_measure("x", recs, judged, rule)
    assert m["weeks"] == 1
    assert m["by_status"]["SELECTED"] == {"with_status": 6, "in_quota": 2, "judged": 2, "useful": 1}
    assert m["by_status"]["SKIPPED"] == {"with_status": 4, "in_quota": 1}
    assert any("1 useful of 2 judged" in line for line in sample.quota_lines(m))

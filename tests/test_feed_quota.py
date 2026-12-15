"""The weekly quota To do asks a person to judge (2026-12-15, anooj: judging every
post was "hectic"; collect/browser_feeds/sample.py quota_members).

Per platform and ISO week, the contract's `review.quota` of SELECTED and SKIPPED
posts with the lowest fixed random rank. These tests pin that the draw is fixed,
never depends on a verdict or on a post's words, takes the counts the contract
gives, that the lane's copy marks exactly that set for the board, and that the
measure reports each week apart and counts what it sets aside (#764 review).
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys

import pytest
import yaml

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import sample
from collect.browser_feeds.config import Quota

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import sync_lane_admin as sla  # noqa: E402

WEEK_A = "2026-12-14T09:00:00+05:30"   # Mon, ISO week 2026-W51
WEEK_B = "2026-12-21T09:00:00+05:30"   # the next Monday, W52


def row(sid, pid, status="SELECTED", started=WEEK_A, promoted=False):
    return {"session_id": sid, "post_id": pid, "status": status, "started_at": started,
            "promoted": promoted}


def week_of(n, status, started=WEEK_A, sid="x-1"):
    return [row(sid, f"p{i}", status, started) for i in range(n)]


# ------------------------------------------------------------------ the contract


def test_the_contract_asks_ten_selected_and_five_skipped_a_week():
    assert feeds_config.load().review.quota == Quota(selected=10, skipped=5)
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


def rec(sid, started, n_sel, n_skip, cleared=False):
    r = {"session_id": sid, "platform": "x", "started_at": started, "selection": {"n": 1},
         "posts": [{"post_id": f"{sid}-s{i}", "position": i + 1,
                    "selection": {"status": "SELECTED"}} for i in range(n_sel)]
         + [{"post_id": f"{sid}-k{i}", "position": n_sel + i + 1,
             "selection": {"status": "SKIPPED"}} for i in range(n_skip)]}
    if cleared:
        r["text_cleared_at"] = "2027-01-20T00:00:00+00:00"
    return r


def test_the_measure_counts_over_the_set_to_do_queues_and_counts_what_it_sets_aside():
    rule = Quota(selected=2, skipped=1)
    recs = [rec("x-1", WEEK_A, 6, 4)]
    members = sample.quota_members("x", sample.quota_rows(recs), rule)
    picked_sel = sorted(pid for _, pid in members if "-s" in pid)
    outside = next(f"x-1-s{i}" for i in range(6) if f"x-1-s{i}" not in picked_sel)
    judged = {picked_sel[0]: {"verdict": "useful"}, picked_sel[1]: {"verdict": "not_useful"},
              outside: {"verdict": "useful"}}   # judged outside the quota: set aside, counted
    m = sample.quota_measure("x", recs, judged, rule)
    assert m["weeks"] == 1 and list(m["by_week"]) == ["2026-W51"]
    assert m["pooled"]["SELECTED"] == {"with_status": 6, "in_quota": 2, "judged": 2, "useful": 1,
                                       "cleared": 0, "judged_outside": 1}
    assert m["pooled"]["SKIPPED"]["in_quota"] == 1
    lines = sample.quota_lines(m)
    assert any("1 useful of 2 judged" in x and "1 judged outside the quota, set aside" in x
               for x in lines)


def test_each_week_is_reported_apart_and_the_pooled_line_says_it_is_unweighted():
    """#764 review, point 1: a busy week and a quiet week give the same size of
    sample, so all weeks added together weight every week equally."""
    rule = Quota(selected=2, skipped=1)
    recs = [rec("x-1", WEEK_A, 30, 0), rec("x-2", WEEK_B, 3, 0)]
    m = sample.quota_measure("x", recs, {}, rule)
    assert {w: m["by_week"][w]["SELECTED"]["with_status"] for w in m["by_week"]} == {
        "2026-W51": 30, "2026-W52": 3}
    lines = sample.quota_lines(m)
    assert any("UNWEIGHTED" in x for x in lines)
    assert any(x.strip().startswith("2026-W51 SELECTED") and "of 30 posts" in x for x in lines)
    assert any(x.strip().startswith("2026-W52 SELECTED") and "of 3 posts" in x for x in lines)


def test_a_quota_post_whose_words_were_cleared_unjudged_is_counted_as_cleared():
    """#764 review, point 3: a short week reads as not judged in time."""
    rule = Quota(selected=2, skipped=1)
    m = sample.quota_measure("x", [rec("x-1", WEEK_A, 5, 0, cleared=True)], {}, rule)
    c = m["by_week"]["2026-W51"]["SELECTED"]
    assert (c["in_quota"], c["judged"], c["cleared"]) == (2, 0, 2)
    assert any("2 in the quota whose words were cleared" in x for x in sample.quota_lines(m))


# ------------------------------------------------------------------ the copy's mark


def test_the_lanes_copy_marks_exactly_the_set_the_measure_counts(tmp_path):
    """One definition (#764 review): the board reads `in_quota`, never computes it."""
    d = tmp_path / "sessions" / "2026-12-14"
    d.mkdir(parents=True)
    r = rec("x-20261214T090000", WEEK_A, 14, 7)
    (d / f"{r['session_id']}.json").write_text(json.dumps(r), encoding="utf-8")
    items = [{"session_id": r["session_id"], "post_id": p["post_id"],
              "status": p["selection"]["status"]} for p in r["posts"]]
    items.append({"session_id": "x-unknown", "post_id": "z", "status": "SELECTED"})
    feed_posts = {"x": {"items": items, "sessions": []}}
    sla.feed_quota(tmp_path, feed_posts)
    rule = feeds_config.load().review.quota
    members = sample.quota_members("x", sample.quota_rows([r]), rule)
    marked = {(i["session_id"], i["post_id"]) for i in items if i["in_quota"] is True}
    assert marked == members and len(marked) == rule.selected + rule.skipped
    assert all(i["in_quota"] in (True, False) for i in items)   # every post marked
    assert feed_posts["x"]["quota"] == {"method": sample.QUOTA_METHOD,
                                        "selected": rule.selected, "skipped": rule.skipped}

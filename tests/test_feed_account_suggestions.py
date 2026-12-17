"""What the deployed Admin suggests for a feed account, and what it rests on.

Since 2026-12-16 a feed's account suggestions come from the posts the signed-in
browser already read, not from keyword searches on the APIs: the trust rule
over a person's verdicts, the same rule over the feed's own selection, and a
below-the-bar mark for an account not followed whose posts keep being selected
(collect/browser_feeds/trust.py, judge/lane_admin_copy.py). No database.
"""
from __future__ import annotations

from datetime import UTC, datetime

from judge import lane_admin_copy as lc


def _row(account="@a", **over):
    return {"account": account, "followed": False, "seen": 4,
            "verdicts": [0, 0], "jev": [0, 0], "selection": [3, 4],
            "tag_verdicts": "too_few", "tag_jev": "too_few", "tag_selection": "too_few",
            "worth_a_look": False, "quoted_by": [], **over}


def test_a_persons_verdicts_are_asked_before_the_feeds_selection():
    assert lc.account_suggestion(_row(tag_verdicts="demote", tag_selection="promote")) == (
        "unfollow", "verdicts")
    assert lc.account_suggestion(_row(tag_selection="promote")) == ("follow", "selection")
    assert lc.account_suggestion(_row(tag_selection="demote")) == ("unfollow", "selection")


def test_worth_a_look_suggests_a_follow_only_when_the_rule_says_nothing():
    assert lc.account_suggestion(_row(worth_a_look=True)) == ("follow", "look")
    assert lc.account_suggestion(_row(worth_a_look=True, tag_selection="promote")) == (
        "follow", "selection")
    assert lc.account_suggestion(_row()) == (None, None)
    assert lc.account_suggestion(_row(tag_selection="steady")) == (None, None)


def test_jev_never_suggests():
    assert lc.account_suggestion(_row(tag_jev="promote")) == (None, None)


def test_a_copy_from_before_selection_was_read_suggests_by_verdicts_alone():
    old = {"account": "@a", "followed": True, "seen": 30, "verdicts": [2, 25], "jev": [0, 0],
           "tag_verdicts": "demote", "tag_jev": "too_few"}
    assert lc.account_suggestion(old) == ("unfollow", "verdicts")
    quiet = {**old, "tag_verdicts": "too_few"}
    assert lc.account_suggestion(quiet) == (None, None)
    # A truthy value that is not the mark itself is not read as the mark (rule 12).
    assert lc.account_suggestion({**quiet, "worth_a_look": "yes"}) == (None, None)


def test_the_accounts_page_and_the_to_do_queue_say_what_a_suggestion_rests_on():
    block = {"rule": {}, "followed": [], "decided": [], "waiting": [], "search": None,
             "keyword_library": None,
             "rows": [_row("@look", worth_a_look=True, quoted_by=["@seed"]),
                      _row("@rule", tag_selection="promote", selection=[18, 20]),
                      _row("@none")]}
    got = {"payload": {"x": block}, "copy": {"read_at": None}}
    page = lc.feed_accounts(got, platform="x", item_decisions={}, show="suggested")
    assert {r["account"]: (r["suggests"], r["suggests_from"]) for r in page["rows"]} == {
        "@look": ("follow", "look"), "@rule": ("follow", "selection")}
    assert page["counts"]["suggested"] == 2 and page["counts"]["all"] == 3

    decided: list[dict] = []
    queue = lc._account_items("x", block, {}, datetime.now(UTC), decided)
    assert decided == []
    by = {i["target"]: i for i in queue}
    assert set(by) == {"@look", "@rule"}
    assert by["@look"]["suggests_from"] == "look" and by["@look"]["quoted_by"] == ["@seed"]
    assert by["@rule"]["selection"] == [18, 20]

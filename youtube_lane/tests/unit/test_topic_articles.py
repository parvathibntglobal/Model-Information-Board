"""Topic articles from the browser feeds (LANE RULE, OURS): pool, grouping and article checks.

No database and no network. Each check is shown failing on a wrong input as
well as passing a right one, so a check that passes everything fails here.
"""

import json
from datetime import date

import pytest
from src.agents import topic_articles as ta

S = ta.Settings(days=7, min_posts=3, min_platforms=2)


def _post(pid, status="SELECTED", text="text", **kw):
    return {
        "post_id": pid,
        "text": text,
        "selection": {"status": status},
        "promoted": False,
        "author": kw.get("author", "someone"),
        "url": f"https://example/{pid}",
        **kw,
    }


def _session(root, platform, stamp, posts, started):
    d = root / "sessions" / f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
    d.mkdir(parents=True, exist_ok=True)
    rec = {"session_id": f"{platform}-{stamp}", "started_at": started, "posts": posts}
    (d / f"{platform}-{stamp}.json").write_text(json.dumps(rec), encoding="utf-8")
    (d / f"{platform}-{stamp}.sample.json").write_text(json.dumps(rec), encoding="utf-8")


def test_pool_takes_selected_posts_in_the_window_once(tmp_path):
    _session(
        tmp_path,
        "x",
        "20261214T090103",
        [
            _post("1"),
            _post("2", status="SKIPPED"),
            _post("3", promoted=True),
            _post("4", text="  "),
        ],
        "2026-12-14T09:01:03+05:30",
    )
    _session(
        tmp_path,
        "x",
        "20261210T090103",
        [_post("1", text="older copy")],
        "2026-12-10T09:01:03+05:30",
    )
    _session(tmp_path, "reddit", "20261201T090000", [_post("r1")], "2026-12-01T09:00:00+05:30")
    _session(tmp_path, "medium", "20261214T090000", [_post("m1")], "2026-12-14T09:00:00+05:30")
    pool = ta.load_pool(tmp_path, S, date(2026, 12, 14))
    assert [p["id"] for p in pool["posts"]] == ["x:1"]
    assert pool["posts"][0]["text"] == "text"  # the latest session's copy
    assert pool["window_start"] == "2026-12-08"
    assert pool["sessions"] == {"x": 2}  # .sample.json, other platforms and old sessions not read


def test_pool_names_an_unreadable_session(tmp_path):
    d = tmp_path / "sessions" / "2026-12-14"
    d.mkdir(parents=True)
    (d / "x-20261214T090103.json").write_text("{not json", encoding="utf-8")
    assert ta.load_pool(tmp_path, S, date(2026, 12, 14))["unreadable"]


def _pool(*specs):
    return {
        "posts": [{"id": f"{p}:{i}", "platform": p, "post_id": i, "text": t} for p, i, t in specs]
    }


POOL = _pool(
    ("x", "1", "a"), ("reddit", "2", "b"), ("substack", "3", "c"), ("x", "4", "d"), ("x", "5", "e")
)


def test_groups_keep_three_posts_on_two_platforms():
    out = ta.check_groups(
        {"topics": [{"topic": "T", "post_ids": ["x:1", "reddit:2", "substack:3"]}]}, POOL, S
    )
    assert len(out["kept"]) == 1 and out["kept"][0]["platforms"] == ["reddit", "substack", "x"]


@pytest.mark.parametrize(
    "ids,why", [(["x:1", "reddit:2"], "posts"), (["x:1", "x:4", "x:5"], "platform")]
)
def test_groups_drop_small_or_one_platform_topics(ids, why):
    out = ta.check_groups({"topics": [{"topic": "T", "post_ids": ids}]}, POOL, S)
    assert not out["kept"] and why in out["dropped"][0]["dropped"]


@pytest.mark.parametrize(
    "reply",
    [
        {"topics": [{"topic": "T", "post_ids": ["x:1", "reddit:2", "x:99"]}]},  # unknown id
        {
            "topics": [
                {"topic": "A", "post_ids": ["x:1", "reddit:2", "substack:3"]},
                {"topic": "B", "post_ids": ["x:1", "x:4", "reddit:2"]},
            ]
        },  # one post twice
        {"topics": [{"topic": "", "post_ids": ["x:1"]}]},  # no title
        {"groups": []},  # wrong shape
    ],
)
def test_groups_refuse_a_wrong_reply(reply):
    with pytest.raises(ta.RefusedReply):
        ta.check_groups(reply, POOL, S)


POSTS = [
    {
        "id": "x:1",
        "platform": "x",
        "text": "The model scored 64% on the benchmark, said nobody else.",
    },
    {
        "id": "reddit:2",
        "platform": "reddit",
        "text": "I ran it for 23 hours and it fixed six bugs.",
    },
    {
        "id": "substack:3",
        "platform": "substack",
        "text": "Intelligence per dollar is becoming the measure that matters for local models.",
    },
]


def _article(body, **kw):
    return {
        "title": kw.get("title", "Local models"),
        "summary": "",
        "body": body,
        "key_takeaways": kw.get("takeaways", []),
        "tags": [],
        "sources_used": kw.get("sources", ["x:1", "reddit:2", "substack:3"]),
    }


def test_article_passes_with_a_quotable_quote_and_known_numbers():
    body = (
        "A Substack writer argued that "
        '"intelligence per dollar is becoming the measure that matters." '
        "On X, a post put one model at **64%**; a Reddit user ran one for 23 hours. "
        "On daily.dev too."
    )
    res = ta.check_article(_article(body), POSTS, S)
    assert res.ok, res.problems
    assert res.quotes == 1


@pytest.mark.parametrize(
    "body,needle",
    [
        ('Someone said "I ran it for 23 hours and it fixed six bugs."', "X or Reddit"),
        ('A writer said "local models are the only thing that matters now."', "not in any post"),
        ("It scored 71% in one test.", "numbers"),
        ("Read more at https://example.com/x today.", "link"),
        ("See example.com for the chart.", "link"),
        ("As @someone put it, it works.", "handle"),
    ],
)
def test_article_is_refused(body, needle):
    res = ta.check_article(_article(body), POSTS, S)
    assert not res.ok and any(needle in p for p in res.problems), res.problems


def test_article_refused_when_sources_span_one_platform_or_are_unknown():
    assert not ta.check_article(_article("Fine text.", sources=["x:1"]), POSTS, S).ok
    assert not ta.check_article(_article("Fine text.", sources=["x:1", "github:9"]), POSTS, S).ok


def test_numbers_in_takeaways_and_title_are_checked_too():
    res = ta.check_article(
        _article("Fine text.", title="Model hits 90%", takeaways=["It ran 40 hours"]), POSTS, S
    )
    assert not res.ok and len([p for p in res.problems if "numbers" in p]) == 2

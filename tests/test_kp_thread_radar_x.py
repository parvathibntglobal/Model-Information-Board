"""THREAD RADAR, X flow (x_flow.py, second version): no network, no database,
no model."""

import copy
import dataclasses
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web/src/kitepulse/thread_radar"))
import engine  # noqa: E402
import x_flow  # noqa: E402

NOW = datetime(2026, 11, 24, tzinfo=UTC)


@pytest.fixture(scope="module")
def cfg():
    return engine.load_config()


@pytest.fixture(scope="module")
def xc(cfg):
    return x_flow.load_x_config(cfg)


def test_every_topic_has_an_x_entry_and_features_load(cfg, xc):
    assert [t.key for t in xc.topics] == [p.key for p in cfg.problems]
    keys = [f.key for f in xc.features]
    assert "office" in keys and "plan-limits" in keys and "agent-control" in keys
    assert any("git history" in d for d in xc.does_not)


def test_unknown_topic_is_refused(cfg, tmp_path):
    bad = tmp_path / "x.yaml"
    bad.write_text(x_flow.X_KEYWORDS.read_text(encoding="utf-8")
                   + "\n  made-up:\n    needs_context: true\n    phrases: [a]\n",
                   encoding="utf-8")
    with pytest.raises(engine.ConfigError, match="not in reddit_keywords.yaml"):
        x_flow.load_x_config(cfg, bad)


def test_phrase_query(cfg, xc):
    t = xc.topics[0]
    p = x_flow.phrase_query(cfg, xc, t, t.phrases[0], NOW)
    assert p.startswith(f"({t.phrases[0]}) (\"claude code\" OR cursor")
    assert t.phrases[0].startswith('"')        # a phrase is searched as an exact phrase
    assert '"vibe coding"' in p and "windsurf" not in p.lower()
    assert "min_replies" not in p and "-filter:replies" not in p
    assert p.endswith("since:2026-10-25")


def test_prompts_carry_the_features_and_the_thresholds(cfg, xc):
    one = x_flow.system_prompt(cfg, xc, "post")
    two = x_flow.system_prompt(cfg, xc, "conversation")
    assert "check_post" in one and "check_conversation" not in one
    assert "check_conversation" in two
    for s in (one, two):
        assert "office, The Office" in s and "scan git history" in s
        assert "{" not in s.split("THE 14 PROBLEMS")[1]   # every placeholder filled
    for s in (one, two):
        assert "8 to 10" in s and "6 to 7" in s and "at most 5" in s


POST = "the more interesting question is how to build a workspace where agents can collaborate"
STEP1 = {"need": "a workspace to work with agents together",
         "feature_area": "office",
         "kite_pulse_angle": "The Office shows every agent live in one view.",
         "author_has_problem": "no", "problem": "none",
         "evidence": "how to build a workspace where agents can collaborate",
         "score": 8, "who": "individual", "thread_kind": "discussion",
         "needs_comments": "no", "reason": "Open question about an agent workspace."}
NO_FEATURE = {**STEP1, "need": "", "feature_area": "none", "kite_pulse_angle": "",
              "evidence": "", "score": 2}
REPLY = "i want to jump into an agent's work halfway through and change direction"
STEP2 = {"problem": "working-with-agents", "who_has_it": "commenter",
         "evidence": "jump into an agent's work halfway through", "score": 8,
         "who": "individual", "thread_kind": "discussion",
         "developer_problems": ["wants to steer an agent mid-task"],
         "needs_more_replies": "no", "reason": "A commenter wants to steer agents mid-task."}


def test_step1_answer_checks(cfg, xc):
    assert x_flow.check_post(cfg, xc, STEP1, POST) == []
    reworded = {**STEP1, "evidence": "a workspace for agents to collaborate"}
    assert any("not an exact part" in f for f in x_flow.check_post(cfg, xc, reworded, POST))
    no_problem = {**STEP1, "author_has_problem": "yes"}
    assert any("problem is none" in f for f in x_flow.check_post(cfg, xc, no_problem, POST))
    empty = {**STEP1, "evidence": ""}
    assert any("evidence is empty" in f for f in x_flow.check_post(cfg, xc, empty, POST))
    assert x_flow.check_post(cfg, xc, NO_FEATURE, POST) == []
    no_angle = {**STEP1, "kite_pulse_angle": ""}
    assert any("kite_pulse_angle is empty" in f
               for f in x_flow.check_post(cfg, xc, no_angle, POST))
    high_for_nothing = {**NO_FEATURE, "score": 7}
    assert any("feature_area is none" in f
               for f in x_flow.check_post(cfg, xc, high_for_nothing, POST))
    bad_score = {**STEP1, "score": 11}
    assert any("0 to 10" in f for f in x_flow.check_post(cfg, xc, bad_score, POST))


def test_step2_evidence_must_be_in_a_comment_shown(cfg, xc):
    assert x_flow.check_conversation(cfg, xc, STEP2, POST, [REPLY]) == []
    assert any("not an exact part" in f
               for f in x_flow.check_conversation(cfg, xc, STEP2, POST, []))
    nobody = {**STEP2, "who_has_it": "nobody", "problem": "none", "evidence": "", "score": 7}
    assert any("who_has_it is nobody" in f
               for f in x_flow.check_conversation(cfg, xc, nobody, POST, [REPLY]))


def test_fit_comes_from_the_score_in_code(xc):
    assert [x_flow.fit_for(xc, s) for s in (9, 8, 7, 6, 5, 0)] == [
        "high", "high", "medium", "medium", "low", "low"]


def test_search_skips_ads_and_user_profiles():
    user = {"__typename": "User", "rest_id": "77", "legacy": {"description": "we sell"},
            "core": {"screen_name": "advertiser"}}
    payload = {"result": {"timeline": [
        {"itemContent": {"tweet_results": {"result": {
            "__typename": "Tweet", "rest_id": "1", "legacy": {"full_text": "real post"},
            "core": {"user_results": {"result": user}}}}}},
        {"itemContent": {"promotedMetadata": {"advertiser_results": {"result": user}},
                         "tweet_results": {"result": {
                             "__typename": "Tweet", "rest_id": "2",
                             "legacy": {"full_text": "an ad"}}}}},
        {"userModule": {"result": user}}]}}
    posts, _ = engine.x_threads(payload, "t")
    assert [t.id for t in posts] == ["x:1"]
    assert posts[0].place == "@advertiser"


def test_reply_page_keeps_only_replies_below_the_post():
    payload = {"cursor": {"bottom": "next"}, "result": [
        {"rest_id": "100", "legacy": {"conversation_id_str": "100", "full_text": "builder"}},
        {"rest_id": "200", "legacy": {"conversation_id_str": "100", "full_text": "the post"}},
        {"rest_id": "300", "legacy": {"conversation_id_str": "100", "full_text": "a reply"}},
        {"rest_id": "400", "legacy": {"conversation_id_str": "999", "full_text": "an ad"}}]}
    assert x_flow.x_reply_page(payload, "200", "100") == (["a reply"], "next")


# ------------------------------------------------------------- the whole flow

class _Resp:
    status_code = 200
    headers: dict = {}

    def __init__(self, body):
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


class _FakeX:
    """Every search returns 3 new posts with `comments` comments each; each
    post's comments include REPLY."""

    def __init__(self, comments=2):
        self.n, self.queries, self.reply_reads, self.comments = 1000, [], 0, comments

    def get(self, url, params, headers):
        if url.endswith(engine.X_REPLIES):
            self.reply_reads += 1
            pid = int(params["pid"])
            return _Resp({"cursor": {"bottom": None}, "result": [
                {"rest_id": str(pid + 1), "legacy": {"conversation_id_str": str(pid),
                                                     "full_text": f"@x {REPLY}"}}]})
        self.queries.append(params["query"])
        tweets = []
        for _ in range(3):
            self.n += 10
            tweets.append({"rest_id": str(self.n), "legacy": {
                "conversation_id_str": str(self.n), "full_text": f"{POST} {self.n}",
                "reply_count": self.comments,
                "created_at": (NOW - timedelta(days=1)).strftime("%a %b %d %H:%M:%S +0000 %Y")}})
        return _Resp({"cursor": {"bottom": f"c{len(self.queries)}"}, "result": tweets})


def _model(feature="office", score=8, post_score=8, needs_comments=None, step2_ok=True):
    """Step 1 answers `post_score` and asks for comments per `needs_comments`
    (default: yes for a feature post, no for "none"); step 2 answers `score`,
    or a reworded quote when not `step2_ok`."""
    if needs_comments is None:
        needs_comments = "no" if feature == "none" else "yes"

    def call(cfg, api_key, ua, system, user, http, tool=None):
        if tool["name"] == "check_post":
            args = (dict(NO_FEATURE) if feature == "none" else
                    {**STEP1, "feature_area": feature, "score": post_score})
            args["needs_comments"] = needs_comments
        else:
            args = {**STEP2, "score": score}
            if score < 6:
                args |= {"who_has_it": "nobody", "problem": "none", "evidence": ""}
            if not step2_ok:
                args["evidence"] = "words nobody wrote"
        return {"arguments": args, "served_by": "m", "input_tokens": 1, "output_tokens": 1,
                "reasoning_tokens": None, "usd": "0.0001", "finish_reason": "tool_calls"}
    return call


def _run(cfg, xc, tmp_path, monkeypatch, http, model, **flow):
    """_FakeX's posts are POST plus a number: near copies of each other by
    design. Unless a test passes its own `prefilter`, only an exact copy is a
    near copy here, so these tests keep testing what they were written for."""
    monkeypatch.setattr(engine, "call_model", model)
    flow.setdefault("prefilter", {**xc.flow["prefilter"], "near_duplicate_min_overlap": 1.0})
    xc2 = dataclasses.replace(xc, flow={**copy.deepcopy(xc.flow), **flow})
    log = engine.RunLog(tmp_path, echo=False)
    out = x_flow.run_x(cfg, xc2, http, log, key="k", host="h", user_agent="ua", now=NOW,
                       api_key="key", sleep=lambda s: None)
    log.close()
    return out


BIG = {"max_api_calls_per_run": 10_000, "model_budget_usd": 100}


def test_a_post_is_picked_from_the_post_alone(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    judged, _, stats, model = _run(cfg, xc, tmp_path, monkeypatch, http,
                                   _model(needs_comments="no"), **BIG)
    assert http.reply_reads == 0                         # comments never read
    assert stats["topics"]["plan-limits"]["picked"] == 3
    t = judged[0]
    assert t.model["fit"] == "high" and t.model["stage"] == "post" and t.replies is None
    assert t.model["post_check"]["kite_pulse_angle"]
    assert model["calls"] == len(judged)                 # step 1 only


def test_step1_score_sets_the_fit(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    judged, _, stats, _ = _run(cfg, xc, tmp_path, monkeypatch, http,
                               _model(post_score=6, needs_comments="no"), **BIG)
    assert {t.model["fit"] for t in judged} == {"medium"}
    assert stats["topics"]["plan-limits"]["picked"] == 0


def test_a_failed_step2_keeps_the_post_judgement(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    judged, _, _, _ = _run(cfg, xc, tmp_path, monkeypatch, http,
                           _model(post_score=7, step2_ok=False), **BIG)
    t = judged[0]
    assert t.replies and t.model["fit"] == "medium" and t.model["stage"] == "post"
    assert t.model["conversation_check"]["state"] == "invalid"
    assert "judged from the post" in t.model["note"]


def test_a_feature_post_has_its_comments_read_and_is_picked(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    judged, _, stats, _ = _run(cfg, xc, tmp_path, monkeypatch, http, _model(), **BIG)
    first = stats["topics"]["plan-limits"]
    assert first["picked"] == 3 and first["judged"] == 3
    assert first["stopped_because"].startswith("3 picked")
    t = judged[0]
    assert t.replies and t.model["fit"] == "high" and t.model["stage"] == "conversation"
    assert t.model["post_check"]["feature_area"] == "office"
    # search is phrases only: the first query is the first topic's first phrase
    assert http.queries[0].startswith(f"({xc.topics[0].phrases[0]})")
    assert not any("from:" in q for q in http.queries)


def test_a_post_about_no_feature_reads_no_comments(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    judged, _, stats, model = _run(cfg, xc, tmp_path, monkeypatch, http, _model("none"), **BIG)
    assert http.reply_reads == 0
    assert all(t.model["fit"] == "low" and t.replies is None for t in judged)
    assert model["calls"] == len(judged)                 # step 1 only
    # every phrase of the topic is searched, then next pages up to the search
    # limit (the fake always has one); 3 posts judged from each search
    limits = xc.topics[0]
    n = xc.flow["max_searches_per_topic"]
    assert len(limits.phrases) <= n
    assert stats["topics"]["plan-limits"]["searches"] == n
    assert stats["topics"]["plan-limits"]["judged"] == 3 * n
    for ph in limits.phrases:
        assert any(q.startswith(f"({ph})") for q in http.queries)


def test_only_the_first_posts_of_each_search_are_judged(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    _, dropped, _, _ = _run(cfg, xc, tmp_path, monkeypatch, http, _model("none"), **BIG,
                            max_judged_per_search=2)
    assert any("only the first 2 new posts" in t.drop_reason for t in dropped)


def test_a_feature_post_with_no_comments_stops_after_step_1(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX(comments=0)
    judged, _, _, _ = _run(cfg, xc, tmp_path, monkeypatch, http, _model(), **BIG)
    assert http.reply_reads == 0
    assert "X reports 0" in judged[0].model["note"]
    assert judged[0].model["fit"] == "high"              # judged from the post


def test_the_x_call_cap_stops_the_whole_run(cfg, xc, tmp_path, monkeypatch):
    http = _FakeX()
    _, _, stats, _ = _run(cfg, xc, tmp_path, monkeypatch, http, _model("none"),
                          max_api_calls_per_run=4, model_budget_usd=100)
    assert stats["api_calls"] == 4
    assert "max_api_calls_per_run" in stats["stopped_because"]
    assert stats["topics"]["working-with-agents"]["stopped_because"].startswith("not searched")


# ------------------------------------------------------------------ prefilter

import prefilter  # noqa: E402


class _ScriptedX:
    """The first search returns `posts` ((handle or None, text) each); every
    later search returns nothing."""

    def __init__(self, posts):
        self.posts, self.searches = posts, 0

    def get(self, url, params, headers):
        self.searches += 1
        tweets = []
        if self.searches == 1:
            for i, (handle, text) in enumerate(self.posts):
                tid = str(5000 + i)
                tw = {"rest_id": tid, "legacy": {
                    "conversation_id_str": tid, "full_text": text, "reply_count": 0,
                    "created_at": (NOW - timedelta(days=1)).strftime("%a %b %d %H:%M:%S +0000 %Y")}}
                if handle:
                    tw["core"] = {"user_results": {"result": {"legacy": {"screen_name": handle}}}}
                tweets.append(tw)
        return _Resp({"cursor": {"bottom": None}, "result": tweets})


def _thread(text, handle="someone", tid="1"):
    return engine.Thread("x", f"x:{tid}", f"https://x.com/{handle or 'i'}/status/{tid}", "",
                         text, f"@{handle}", None, 0, "t: p")


def test_prefilter_config_is_required_and_checked(xc):
    pf = xc.flow["prefilter"]
    with pytest.raises(engine.ConfigError):
        prefilter.load({"prefilter": {k: v for k, v in pf.items() if k != "shingle_words"}})
    with pytest.raises(engine.ConfigError):
        prefilter.load({"prefilter": {**pf, "bait_patterns": ["(unclosed"]}})
    with pytest.raises(engine.ConfigError):
        prefilter.load({"prefilter": {**pf, "near_duplicate_min_overlap": 0}})


def test_bait_and_near_copies_are_caught_and_plain_posts_are_not(xc):
    pre = prefilter.Prefilter(prefilter.load(xc.flow))
    bait = _thread("THIS IS ACTUAL F*CKING GOLD Anthropic just shared one of the best tricks",
                   tid="1")
    assert pre.copy_or_bait(bait)[0] == "bait"
    # a copy of a DROPPED post is still a copy
    assert pre.copy_or_bait(_thread("this is an actual f*cking goldmine", tid="2"))[0] == "bait"
    first = _thread("my weekly limit ran out after two days of claude code, anyone else?", tid="3")
    assert pre.copy_or_bait(first) is None
    copy_ = _thread("My weekly limit ran out after two days of Claude Code!! Anyone else? 😩 "
                    "https://t.co/x @someone", tid="4")
    tally, why = pre.copy_or_bait(copy_)
    assert tally == "near copy" and "x:3" in why and why.startswith(prefilter.PREFIX)
    # words a real complaint uses are not bait on their own
    for i, text in enumerate(("I can't f*cking believe Claude Code deletes my session history",
                              "nobody is talking about how fast the codex limit drains"), 5):
        assert pre.copy_or_bait(_thread(text, tid=str(i))) is None


def test_author_cap_counts_judged_posts_and_never_caps_an_unknown_author(xc):
    pre = prefilter.Prefilter(prefilter.load(
        {"prefilter": {**xc.flow["prefilter"], "max_posts_per_author": 2}}))
    for i in range(2):
        t = _thread(f"post {i}", handle="Frank", tid=str(i))
        assert pre.author_full(t) is None
        pre.judged(t)
    assert pre.author_full(_thread("post 3", handle="frank", tid="3"))[0] == "author cap"
    for i in range(5):                                   # X gave no handle
        t = _thread(f"anon {i}", handle=None, tid=str(10 + i))
        assert pre.author_full(t) is None
        pre.judged(t)


def test_the_run_drops_spam_before_the_model_and_gives_its_slots_away(
        cfg, xc, tmp_path, monkeypatch):
    http = _ScriptedX([
        ("alice", "THIS IS ACTUAL F*CKING GOLD Anthropic just shared a claude code trick"),
        ("bob", "my weekly limit ran out after two days of claude code, anyone else seeing this?"),
        ("carol", "My weekly limit ran out after two days of Claude Code!! anyone else seeing "
                  "this 😩"),
        ("dave", "token bill doubled this month and I cannot tell which project burned it"),
        ("erin", "codex keeps failing the same migration step and I only find out hours later"),
    ])
    judged, dropped, stats, model = _run(cfg, xc, tmp_path, monkeypatch, http, _model("none"),
                                         **BIG, max_judged_per_search=3,
                                         prefilter=xc.flow["prefilter"])
    assert [t.url.split("/")[3] for t in judged] == ["bob", "dave", "erin"]
    assert model["calls"] == 3                           # nothing filtered reached the model
    reasons = {t.url.split("/")[3]: t.drop_reason for t in dropped}
    assert "engagement bait" in reasons["alice"] and "near copy" in reasons["carol"]
    assert stats["dropped"]["bait"] == 1 and stats["dropped"]["near copy"] == 1


def test_the_run_caps_one_author(cfg, xc, tmp_path, monkeypatch):
    http = _ScriptedX([("frank", "weekly limit gone by tuesday again"),
                       ("frank", "who on my team is burning the codex seats"),
                       ("frank", "cursor lost yesterday's chat history"),
                       (None, "no handle on this one")])
    judged, dropped, _, model = _run(
        cfg, xc, tmp_path, monkeypatch, http, _model("none"), **BIG, max_judged_per_search=5,
        prefilter={**xc.flow["prefilter"], "max_posts_per_author": 2})
    assert model["calls"] == 3                           # 2 of frank's, and the unknown author
    assert [t.drop_reason for t in dropped if "frank" in t.url][0].startswith(
        "prefilter: @frank already has 2")

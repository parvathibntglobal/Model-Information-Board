"""THREAD RADAR, Hacker News model step (hn_model.py): fake HTTP, no network."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web/src/kitepulse/thread_radar"))
import engine  # noqa: E402
import hn  # noqa: E402
import hn_model  # noqa: E402


def _step1(score, feature="ai-spend", problem="ai-spend", evidence="", needs="no"):
    has = problem != "none"
    return {"need": "see usage" if feature != "none" else "", "feature_area": feature,
            "kite_pulse_angle": "shows tokens per person" if feature != "none" else "",
            "author_has_problem": "yes" if has else "no", "problem": problem,
            "evidence": evidence, "score": score, "who": "individual",
            "thread_kind": "asking_for_help", "needs_comments": needs, "reason": "because"}


def _step2(score, evidence):
    return {"problem": "ai-spend", "who_has_it": "commenter", "evidence": evidence,
            "score": score, "who": "team", "thread_kind": "discussion",
            "developer_problems": ["no view of spend"], "needs_more_replies": "no",
            "reason": "a replier asks"}


class _Resp:
    def __init__(self, body):
        self.status_code, self._body, self.text = 200, body, json.dumps(body)

    def json(self):
        return self._body


class _Http:
    """Answers by the marker word in the comment shown and the tool asked for."""
    def __init__(self, answers, cost=0.0003):
        self.answers, self.cost, self.sent = answers, cost, []

    def post(self, url, json, headers, timeout):
        tool = json["tool_choice"]["function"]["name"]
        user = json["messages"][1]["content"]
        self.sent.append((tool, user))
        comment = user.split("<<<COMMENT\n", 1)[1].split("\nCOMMENT>>>", 1)[0]
        args = self.answers[(comment.split()[0], tool)]
        return _Resp({"model": "m", "usage": {"prompt_tokens": 9, "completion_tokens": 3,
                                              "cost": self.cost},
                      "choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
                          {"function": {"name": tool, "arguments": __import__("json").dumps(args)}}
                      ]}}]})


def _c(cid, text, replies=None):
    return {"id": cid, "url": f"u{cid}", "text": text, "parent_text": None, "found_by": ["q"],
            "replies": replies, "direct_replies": None if replies is None else len(replies)}


def _result():
    return {"stories": [
        {"id": "1", "title": "Vendor news", "comments": 300, "candidates": [
            _c("a", "LOW nothing here"),
            _c("b", "INVALID I wonder about tokens"),
            _c("c", "REPLIES our bills", replies=["MORE how do we see token spend per dev?"]),
            _c("d", "FOURTH is there a way to see usage")]},
        {"id": "2", "title": "Ask", "comments": 10, "candidates": [
            _c("e", "HIGH is there even a way to audit token usage?")]}]}


ANSWERS = {
    ("LOW", "check_comment"): _step1(2, "none", "none"),
    ("INVALID", "check_comment"): _step1(9, evidence="words that are not there"),
    ("REPLIES", "check_comment"): _step1(5, evidence="our bills", needs="yes"),
    ("REPLIES", "check_replies"): _step2(8, "how do we see token spend per dev?"),
    ("HIGH", "check_comment"): _step1(9, evidence="is there even a way to audit token usage?"),
}


def _run(tmp_path, http, key="k", **mc_over):
    mc = {**hn_model.load_model(), **mc_over}
    log = engine.RunLog(tmp_path, echo=False)
    r = _result()
    summary = hn_model.judge_all(engine.load_config(), mc, r, http, log, key, "ua")
    log.close()
    return r, summary


def test_model_config_loads_and_every_key_is_required(tmp_path):
    mc = hn_model.load_model()
    assert mc["max_judged_per_story"] >= 1 and mc["model_budget_usd"] > 0
    bad = tmp_path / "hn.yaml"
    bad.write_text(hn.HN_FILE.read_text(encoding="utf-8").replace(
        "max_judged_per_story:", "max_judged_per_storyy:"), encoding="utf-8")
    with pytest.raises(engine.ConfigError):
        hn_model.load_model(bad)


def test_judge_rates_checks_orders_and_says_why(tmp_path):
    http = _Http(ANSWERS)
    r, s = _run(tmp_path, http)
    by = {c["id"]: c["model"] for st in r["stories"] for c in st["candidates"]}
    # a valid step 1 sets the fit from the score, in code
    assert by["e"]["fit"] == "high" and by["e"]["fit_from"] == "step 1"
    assert by["a"]["fit"] == "low"
    # a quote that is not in the comment fails the check: no fit, kept on the page
    assert by["b"]["fit"] is None and by["b"]["comment_check"]["state"] == "invalid"
    # step 2 only when asked and replies exist; its better fit wins
    assert by["c"]["fit"] == "high" and by["c"]["fit_from"] == "step 2"
    assert by["c"]["replies_check"]["developer_problems"] == ["no view of spend"]
    # past max_judged_per_story: listed, not rated, says why
    assert by["d"]["fit"] is None and "max_judged_per_story" in by["d"]["note"]
    assert [t for t, _ in http.sent].count("check_replies") == 1
    assert s["calls"] == 5 and s["judged"] == 4 and s["high"] == 2
    # best-rated first, across and inside stories
    assert [c["id"] for c in r["stories"][0]["candidates"]][0] in ("c", "e")
    assert [c["id"] for c in r["stories"][1]["candidates"]][-1] in ("b", "d")


def test_replies_are_never_fetched_and_none_means_unread(tmp_path):
    ans = {**ANSWERS, ("HIGH", "check_comment"): _step1(
        6, evidence="is there even a way to audit token usage?", needs="yes")}
    r, s = _run(tmp_path, _Http(ans))
    e = next(c for st in r["stories"] for c in st["candidates"] if c["id"] == "e")
    assert e["model"]["replies_check"] is None
    assert "thread was not read" in e["model"]["note"]


def test_budget_and_missing_key_stop_the_calls(tmp_path):
    http = _Http(ANSWERS, cost=1.0)
    r, s = _run(tmp_path, http, model_budget_usd=0.5)
    assert len(http.sent) == 1 and "budget" in s["stopped_because"]
    notes = [c["model"]["note"] for st in r["stories"] for c in st["candidates"]
             if c["model"]["fit"] is None and not c["model"].get("comment_check")]
    assert notes and all(n.startswith("not judged") for n in notes)

    http = _Http(ANSWERS)
    _, s = _run(tmp_path / "nokey", http, key="")
    assert http.sent == [] and s["judged"] == 0 and "OPENROUTER_API_KEY" in s["stopped_because"]


def test_prompt_marks_untrusted_text_and_names_the_comment(tmp_path):
    http = _Http(ANSWERS)
    _run(tmp_path, http)
    user = http.sent[0][1]
    assert "<<<COMMENT" in user and "Hacker News story" in user
    cfg = engine.load_config()
    xc = hn_model.xconfig(cfg, hn_model.load_model())
    for stage in hn_model.STAGES:
        text = hn_model.system_prompt(cfg, xc, stage)
        assert "<<<COMMENT" in text and not any(
            p in text for p in ("{PICKED_MIN}", "{EVIDENCE_WORDS}", "{BUSY}", "{MAX_ITEMS}"))

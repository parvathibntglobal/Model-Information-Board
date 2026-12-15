"""Channel trust suggestions on To do (PROPOSED 2026-12-16, anooj,
feat/channel-trust-suggestions; contract/lane_trust.yaml, judge/lane_trust.py).

To do suggests trusting a YouTube channel whose articles a person approves often
enough, or taking trust away from a trusted one whose articles they reject often
enough. These tests pin the rule's arithmetic and its contract, which channels
are suggested and when a suggestion is hidden, what the board refuses, and that
the sync closes a decision only on the lane's own record of the tag it wrote.
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import sys
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from starlette.requests import Request

from judge import gate
from judge import lane_admin_copy as lc
from judge import lane_trust as lt

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIGRATIONS = [ROOT / "contract" / "migrations" / name for name in (
    "20261214T1800_lane_admin_copy.sql", "20261215T1200_lane_article_decision.sql",
    "20261215T1600_lane_decision.sql", "20261215T1700_lane_admin_copy_feed_accounts.sql",
    "20261216T0900_lane_trust_decision.sql")]
COPY = {"read_at": "2026-12-16T06:00:00+00:00", "copied_at": "2026-12-16T06:00:05+00:00"}
NOW = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
RULE = lt.Rule(promote_at=0.70, demote_below=0.50, min_decided=5, min_selected_share=0.50,
               wilson_z=1.96, untrust_to="reliable")

from scripts import sync_lane_admin as sla  # noqa: E402


def got(payload: dict) -> dict:
    return {"payload": payload, "copy": COPY}


def arts(cid, name, tag, approved, rejected, waiting=0, start=1):
    out, i = [], start
    for status, n in (("approved", approved), ("rejected", rejected), ("waiting", waiting)):
        for _ in range(n):
            out.append({"article_id": i, "status": status, "title": f"{name} {i}",
                        "channel": name, "channel_id": cid, "channel_tag": tag,
                        "created_at": "2026-12-10"})
            i += 1
    return out


#: Good: 10 of 10 approved, not trusted (suggest trust). Bad: trusted, 1 of 8
#: (upper bound 0.47: suggest untrust; 1 of 6 would be 0.56, nothing). Few: 3 of 3
#: (too few). Fine: trusted, 5 of 6 (nothing). Mid: 10 of 10 approved, but
#: selection picked 3 of the 10 videos it scored (held back by the floor).
ITEMS = (arts("UCgood", "Good", "unknown", 10, 0, waiting=1)
         + arts("UCbad", "Bad", "trusted", 1, 7, start=100)
         + arts("UCfew", "Few", "reliable", 3, 0, start=200)
         + arts("UCfine", "Fine", "trusted", 5, 1, start=300)
         + arts("UCmid", "Mid", "unknown", 10, 0, start=400))
ARTICLES = got({"items": ITEMS})


def chan(cid, selected, skipped, videos):
    return {"yt_channel_id": cid, "videos": videos, "selected": selected, "skipped": skipped,
            "first_collected": "2026-12-11T04:22:56+00:00"}


#: The board's copy of the lane's channels. Good: 9 of 10 scored (lower bound 0.60).
CHANNELS = got({"items": [chan("UCgood", 9, 1, 14), chan("UCbad", 4, 0, 30),
                          chan("UCfew", 2, 0, 2), chan("UCfine", 6, 0, 9),
                          chan("UCmid", 3, 7, 12)]})
SEL_GOOD = {"selected": 9, "scored": 10, "collected": 14,
            "first_collected": "2026-12-11T04:22:56+00:00"}


# ------------------------------------------------------------- the rule


def test_the_contract_holds_every_key_and_the_code_none():
    r = lt.rule()
    assert r == RULE


@pytest.mark.parametrize("change, match", [
    ({"promote_at": None}, "missing"),
    ({"surprise": 1}, "unknown"),
    ({"promote_at": 1.2}, "between 0 and 1"),
    ({"demote_below": 0.8}, "below promote_at"),
    ({"min_decided": 0}, "whole number"),
    ({"min_decided": True}, "whole number"),
    ({"min_selected_share": None}, "missing"),
    ({"min_selected_share": 0}, "between 0 and 1"),
    ({"wilson_z": -1}, "positive"),
    ({"untrust_to": "trusted"}, "other than trusted"),
    ({"untrust_to": "great"}, "team's tags"),
])
def test_the_rule_refuses_a_contract_it_cannot_trust(tmp_path, change, match):
    r = {"promote_at": 0.7, "demote_below": 0.5, "min_decided": 5, "min_selected_share": 0.5,
         "wilson_z": 1.96, "untrust_to": "reliable", **change}
    r = {k: v for k, v in r.items() if v is not None}
    p = tmp_path / "lane_trust.yaml"
    p.write_text(json.dumps({"youtube": r}), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        lt.rule(p)


def test_wilson_bounds_match_the_figures_the_contract_quotes():
    assert round(lt.wilson(2, 2, 1.96)[0], 2) == 0.34
    assert round(lt.wilson(10, 10, 1.96)[0], 2) == 0.72
    assert round(lt.wilson(11, 11, 1.96)[0], 2) == 0.74
    assert round(lt.wilson(6, 7, 1.96)[0], 2) == 0.49
    lo, hi = lt.wilson(4, 5, 1.96)
    assert (round(lo, 2), round(hi, 2)) == (0.38, 0.96)
    # the selection floor's figures, 2026-12-15 (contract comment)
    assert round(lt.wilson(6, 11, 1.96)[0], 2) == 0.28
    assert round(lt.wilson(8, 11, 1.96)[0], 2) == 0.43


def test_suggest_needs_enough_decisions_and_a_known_tag():
    assert lt.suggest(10, 0, "unknown", RULE, SEL_GOOD) == "trust"
    assert lt.suggest(10, 0, "trusted", RULE, SEL_GOOD) is None   # already trusted
    assert lt.suggest(4, 0, "unknown", RULE, SEL_GOOD) is None    # 4 of 4 is too few
    assert lt.suggest(10, 0, None, RULE, SEL_GOOD) is None        # unknown tag: no suggestion
    assert lt.suggest(1, 7, "trusted", RULE, None) == "untrust"
    assert lt.suggest(1, 5, "trusted", RULE, None) is None        # 1 of 6: upper bound 0.56
    assert lt.suggest(4, 1, "trusted", RULE, None) is None        # one rejection takes nothing
    assert lt.suggest(6, 1, "unknown", RULE, SEL_GOOD) is None    # 6 of 7: lower bound 0.49


def test_trust_also_needs_selection_to_pick_most_of_what_it_scored():
    def sel(selected, scored):
        return {"selected": selected, "scored": scored, "collected": 50,
                "first_collected": None}
    assert lt.suggest(10, 0, "unknown", RULE, sel(9, 10)) == "trust"    # lower bound 0.60
    assert lt.suggest(10, 0, "unknown", RULE, sel(6, 11)) is None       # 0.28
    assert lt.suggest(10, 0, "unknown", RULE, sel(3, 3)) is None        # 3 of 3 is 0.44
    assert lt.suggest(10, 0, "unknown", RULE, sel(0, 0)) is None        # nothing scored
    assert lt.suggest(10, 0, "unknown", RULE, None) is None             # no counts: not a yes
    # taking trust away ignores it: a trusted channel's picks are automatic
    assert lt.suggest(1, 7, "trusted", RULE, sel(0, 10)) == "untrust"


def test_scored_is_selected_plus_skipped_not_everything_collected():
    s = lt.selection(CHANNELS)["UCmid"]
    assert (s["selected"], s["scored"], s["collected"]) == (3, 10, 12)
    # a copy made before the lane read SKIPPED per channel has no counts at all
    old = got({"items": [{k: v for k, v in c.items() if k != "skipped"}
                         for c in CHANNELS["payload"]["items"]]})
    assert lt.selection(old) is None and lt.selection(None) is None


# ------------------------------------------------------------- the queue


def part(tdec=None, adec=None, articles=ARTICLES, channels=CHANNELS):
    return lt.todo_part(articles, adec or {}, tdec or {}, RULE, channels_got=channels, now=NOW)


def test_good_is_suggested_for_trust_and_bad_for_untrust_and_no_figure_leaves():
    out = part()
    assert [(i["target"], i["suggests"], i["approved"], i["rejected"]) for i in out["queue"]] == [
        ("UCbad", "untrust", 1, 7), ("UCgood", "trust", 10, 0)]
    assert out["queue"][1]["selection"] == SEL_GOOD
    assert out["available"] is True and out["selection_why"] is None
    # the bounds decide and are discarded: no payload field carries one
    flat = json.dumps(out)
    assert "lower" not in flat and "upper" not in flat and "wilson" not in flat


def test_a_channel_the_floor_holds_back_is_listed_with_its_counts():
    out = part()
    assert [(w["target"], w["why"], w["selection"]["selected"], w["selection"]["scored"])
            for w in out["withheld"]] == [("UCmid", "below_floor", 3, 10)]
    t = lc.todo(ARTICLES, got({}), None, article_decisions={}, item_decisions={},
                channels=out, trust_decides=True, now=NOW, days=30)
    assert [w["target"] for w in t["trust"]["withheld"]] == ["UCmid"]


def test_without_selection_counts_no_trust_is_suggested_and_the_page_says_why():
    out = part(channels=None)
    assert [i["suggests"] for i in out["queue"]] == ["untrust"]      # Bad only
    assert "SKIPPED counts" in out["selection_why"]
    assert {(w["target"], w["why"]) for w in out["withheld"]} == {
        ("UCgood", "no_counts"), ("UCmid", "no_counts")}


def test_a_waiting_article_decision_counts_as_that_decision():
    recs = lt.records(ARTICLES, {11: {"decision": "reject", "waiting": True}}, CHANNELS)
    assert (recs["UCgood"]["approved"], recs["UCgood"]["rejected"]) == (10, 1)
    # an applied one is already in the copy's status, and is not counted twice
    recs = lt.records(ARTICLES, {11: {"decision": "reject", "waiting": False}}, CHANNELS)
    assert (recs["UCgood"]["approved"], recs["UCgood"]["rejected"]) == (10, 0)


def test_a_copy_without_channel_ids_says_so_rather_than_suggesting_nothing():
    old = got({"items": [{k: v for k, v in a.items() if k not in ("channel_id", "channel_tag")}
                         for a in ITEMS]})
    out = part(articles=old)
    assert out["available"] is False and "channel ids" in out["why"]
    t = lc.todo(old, got({}), None, article_decisions={}, item_decisions={},
                channels=out, trust_decides=True, now=NOW, days=30)
    yt = next(p for p in t["platforms"] if p["platform"] == "youtube")
    assert yt["channels"] is None and t["trust"]["available"] is False


def _d(decision, *, waiting=False, error=None, approved=10, rejected=0, days_ago=1):
    return {"decision": decision, "waiting": waiting, "apply_error": error,
            "approved": approved, "rejected": rejected,
            "decided_at": (NOW - timedelta(days=days_ago)).isoformat(),
            "applied_status": None if waiting else ("kept" if decision == "keep" else "x")}


def test_a_waiting_decision_moves_to_decided_and_an_error_brings_the_suggestion_back():
    out = part({"UCgood": _d("trust", waiting=True)})
    assert [i["target"] for i in out["queue"]] == ["UCbad"]
    assert [i["target"] for i in out["decided"]] == ["UCgood"]
    out = part({"UCgood": _d("trust", error="refused: tagged reliable now")})
    good = next(i for i in out["queue"] if i["target"] == "UCgood")
    assert good["decision"]["apply_error"].startswith("refused")


def test_an_applied_trust_is_decided_even_before_the_copy_shows_the_new_tag():
    out = part({"UCgood": _d("trust")})
    assert "UCgood" not in [i["target"] for i in out["queue"]]
    assert "UCgood" in [i["target"] for i in out["decided"]]
    # and after a week it leaves Decided; the copy by then shows the tag
    out = part({"UCgood": _d("trust", days_ago=9)})
    assert "UCgood" not in [i["target"] for i in out["decided"]]


def test_not_now_hides_a_suggestion_until_min_decided_more_decisions():
    out = part({"UCgood": _d("keep", approved=8, rejected=0)})      # 10 now, 8 then: held
    assert "UCgood" not in [i["target"] for i in out["queue"]]
    assert "UCgood" in [i["target"] for i in out["decided"]]
    out = part({"UCgood": _d("keep", approved=5, rejected=0)})      # 10 now, 5 then: back
    assert "UCgood" in [i["target"] for i in out["queue"]]


def test_channels_lead_youtubes_turn_and_count_in_its_row():
    t = lc.todo(ARTICLES, got({}), None, article_decisions={}, item_decisions={},
                channels=part(), trust_decides=True, now=NOW, days=30)
    yt = next(p for p in t["platforms"] if p["platform"] == "youtube")
    assert yt["channels"] == 2 and yt["waiting"] == 3          # two channels, one article
    assert [i["kind"] for i in t["items"]][:2] == ["channel", "channel"]
    assert t["decides"]["channel"] is True and t["trust"]["rule"]["min_decided"] == 5


def test_the_routes_are_signed_in():
    for method in ("POST", "DELETE"):
        req = Request({"type": "http", "method": method, "path": "/admin/lane/trust",
                       "query_string": b"", "headers": []})
        assert gate.is_public_read(req) is False and gate.is_public_write(req) is False


# ------------------------------------------------------------- deciding


@pytest.mark.parametrize("platform, target, decision, by, match", [
    ("x", "UCgood", "trust", "A", "platform"),
    ("youtube", "UCgood", "promote", "A", "decision must be"),
    ("youtube", "UCgood", "trust", " ", "type your name"),
    ("youtube", "UCnone", "trust", "A", "no articles"),
    ("youtube", "UCgood", "untrust", "A", "not suggested for untrust"),
    ("youtube", "UCfew", "trust", "A", "not suggested for trust"),
    ("youtube", "UCfine", "keep", "A", "not suggested for keep"),
    ("youtube", "UCmid", "trust", "A", "selection picked 3 of 10 scored"),
])
def test_decide_refuses_before_touching_the_database(platform, target, decision, by, match):
    recs = lt.records(ARTICLES, {}, CHANNELS)
    with pytest.raises(lc.DecisionRefused, match=match):
        lt.decide(None, platform, target, decision, by=by, note=None, records_now=recs, r=RULE)


def test_decide_refuses_a_copy_without_channel_ids():
    with pytest.raises(lc.DecisionRefused, match="channel ids"):
        lt.decide(None, "youtube", "UCgood", "trust", by="A", note=None, records_now=None,
                  r=RULE)


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        for m in MIGRATIONS:
            c.execute(m.read_text(encoding="utf-8"))
        c.commit()
        yield c


def decide(conn, target="UCgood", decision="trust", by="A", note=None):
    return lt.decide(conn, "youtube", target, decision, by=by, note=note,
                     records_now=lt.records(ARTICLES, {}, CHANNELS), r=RULE)


def test_a_decision_records_the_counts_and_tag_it_was_made_on(conn):
    d = decide(conn, note="consistently good")
    assert (d["approved"], d["rejected"], d["tag_before"], d["waiting"]) == (10, 0, "unknown", True)
    decide(conn, by="B")                                         # replaces the open one
    conn.commit()
    (o,) = lt.open_decisions(conn)
    assert (o["decided_by"], o["note"]) == ("B", None)


def test_not_now_is_closed_when_stored_and_takes_back_an_open_trust(conn):
    decide(conn)
    k = decide(conn, decision="keep")
    conn.commit()
    assert lt.open_decisions(conn) == []
    assert (k["applied_status"], k["waiting"]) == ("kept", False)
    assert lt.latest_by_channel(conn)["UCgood"]["decision"] == "keep"
    assert lt.withdraw(conn, "youtube", "UCgood") is False


def test_the_table_refuses_an_open_keep_and_a_second_open_decision(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO lane_trust_decision (platform, target, decision, approved, "
                     "rejected, tag_before, decided_by) "
                     "VALUES ('youtube', 'UCx', 'keep', 1, 0, 'unknown', 'A')")
    conn.rollback()
    with pytest.raises(psycopg.errors.UniqueViolation):
        for _ in range(2):
            conn.execute("INSERT INTO lane_trust_decision (platform, target, decision, approved, "
                         "rejected, tag_before, decided_by) "
                         "VALUES ('youtube', 'UCx', 'trust', 1, 0, 'unknown', 'A')")


# ------------------------------------------------------------- the sync


def fake_lane(tags: dict[str, str], calls: list):
    """channel_trust.py set, as the lane answers it: refuses a changed tag."""
    def run(cmd):
        calls.append(cmd)
        _, cid, tag, _, expect, *_ = cmd
        if tags.get(cid) != expect:
            return 1, "", f"refused: tagged {tags.get(cid)!r} now, not {expect!r}"
        tags[cid] = tag
        return 0, "x\n" + json.dumps({"channel_id": cid, "tag_before": expect,
                                      "tag_after": tag}), ""
    return run


def test_the_sync_writes_the_tag_through_the_lanes_command_and_closes_the_row(conn, monkeypatch):
    monkeypatch.setattr(sla, "LANE_PYTHON", pathlib.Path(sys.executable))
    decide(conn, note="good")
    decide(conn, target="UCbad", decision="untrust")
    conn.commit()
    tags, calls = {"UCgood": "unknown", "UCbad": "trusted"}, []
    done = sla.apply_trust_decisions(conn, run=fake_lane(tags, calls))
    assert [(x["target"], x["status"]) for x in done] == [("UCgood", "trusted"),
                                                         ("UCbad", "reliable")]
    assert tags == {"UCgood": "trusted", "UCbad": "reliable"}
    assert calls[0][-4:] == ["--note", "A (board Admin): good", "--board-decision",
                             str(done[0]["decision_id"])]
    assert lt.open_decisions(conn) == []


def test_a_tag_changed_since_the_person_decided_closes_with_the_lanes_refusal(conn, monkeypatch):
    monkeypatch.setattr(sla, "LANE_PYTHON", pathlib.Path(sys.executable))
    decide(conn)
    conn.commit()
    done = sla.apply_trust_decisions(conn, run=fake_lane({"UCgood": "reliable"}, []))
    assert done[0]["error"].startswith("refused: tagged 'reliable' now")
    latest = lt.latest_by_channel(conn)["UCgood"]
    assert latest["apply_error"] and not latest["waiting"]


# ------------------------------------------------------------- the routes


@pytest.fixture
def client(conn, monkeypatch):
    from fastapi.testclient import TestClient

    from judge import app as appmod

    @contextlib.contextmanager
    def one():
        yield conn
        conn.commit()
    monkeypatch.setattr(appmod, "_conn", one)
    lc.store(conn, "articles", ARTICLES["payload"], datetime.now(UTC))
    lc.store(conn, "channels", CHANNELS["payload"], datetime.now(UTC))
    lc.store(conn, "feed_posts", {}, datetime.now(UTC))
    conn.commit()
    return TestClient(appmod.app)


def test_a_trust_is_stored_waiting_and_can_be_taken_back(client):
    before = client.get("/admin/lane/todo").json()
    keys = {i["key"] for i in before["items"]}
    assert {"channel:youtube:UCgood", "channel:youtube:UCbad"} <= keys
    body = {"platform": "youtube", "target": "UCgood", "decision": "trust", "by": "A"}
    r = client.post("/admin/lane/trust", json=body)
    assert r.status_code == 200 and r.json()["waiting"] is True
    after = client.get("/admin/lane/todo").json()
    assert "channel:youtube:UCgood" not in [i["key"] for i in after["items"]]
    assert after["decided"][0]["key"] == "channel:youtube:UCgood"
    q = {"platform": "youtube", "target": "UCgood"}
    assert client.delete("/admin/lane/trust", params=q).status_code == 200
    assert client.delete("/admin/lane/trust", params=q).status_code == 404


def test_the_route_refuses_a_channel_not_suggested(client):
    body = {"platform": "youtube", "target": "UCfine", "decision": "trust", "by": "A"}
    assert client.post("/admin/lane/trust", json=body).status_code == 400


def test_without_the_table_the_suggestions_show_and_say_why(client, conn):
    conn.execute("DROP TABLE lane_trust_decision")
    conn.commit()
    out = client.get("/admin/lane/todo").json()
    assert out["decides"]["channel"] is False and "20261216T0900" in out["decides_reason"]
    assert "channel:youtube:UCgood" in [i["key"] for i in out["items"]]
    body = {"platform": "youtube", "target": "UCgood", "decision": "trust", "by": "A"}
    assert client.post("/admin/lane/trust", json=body).status_code == 503

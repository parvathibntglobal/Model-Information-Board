"""ACCOUNT DISCOVERY: what scripts/run_account_discovery.py stored, read for two
signed-in surfaces (PROPOSED, feat/iai-account-discovery, Parvathi 2026-12-10/11):

    runs_view      Admin -> Account discovery: the runs, their logs and the stats
    accounts_view  the Discovered accounts page: every candidate with its group and its
                   trust score per industry, the industries with their counts, how many
                   were set aside (a count only)
    info           that page's Info view: the pipeline, the checks, the score and
                   Jev's question, read from the contract as it stands

and `decide`, which writes a person's decision.

THE TRUST SCORE IS SHOWN, PROPOSED (Parvathi, 2026-12-11; a rule-3 exception recorded
in CLAUDE.md for Anooj's review, not in force until the PR adding it merges). It is
computed here when the page is read and stored nowhere. Every part is shown by its
full name with the counts it was read from, the page says how many of the seven parts
are known, and an unknown part is UNKNOWN, never 0 (rule 6). It ranks only WITHIN an
industry and a group, and only an account with at least `score.rank_min_parts` parts
known: the rest are listed after the ranked ones, as too little known to rank.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import yaml

from judge.industry_ai.kind_read import ROOT

CONTRACT = ROOT / "contract" / "account_discovery.yaml"
ACTIONS = ("approve", "reject", "retire", "reconsider")
#: Since 2026-12-11 every looked-up account still stored QUALIFIED (`qualify` in the
#: contract); one that did not is set aside, never listed.
GROUPS = (
    ("unflagged", "Kept by the quality judge, no label"),
    ("flagged", "Kept by the quality judge, with a label to read"),
    ("awaiting_judge", "Passed every code check, awaiting the quality judge"),
    # A new account is QUALIFIED, labelled `emerging` ("new account") on its row: no
    # group of its own since 2026-12-11 (Parvathi: "lets remove emerging").
    ("went_quiet", "Needs recheck: qualified before, not at its last recheck"),
    ("cut_off", "Looked up but cut off: its weeks not all read, asked again later"),
    ("not_looked_up", "Queued: real work in searches, not looked up yet"),
    ("decided", "Decided"),
)
#: The seven parts, by their full names (plan §6). M is not built.
PARTS = (("P", "Priority work"), ("C", "Consistency"), ("F", "First-hand voice"),
         ("V", "Verifiable evidence"), ("B", "Bio"), ("E", "Engagement"),
         ("M", "Mentioned by others"))
#: Every part is built since 2026-12-11 (M reads `iai_referral`).
UNBUILT: tuple[str, ...] = ()
INDUSTRY_CONTRACT = ROOT / "contract" / "industry_ai.yaml"
#: Groups the Discovered accounts page does NOT list (Parvathi, 2026-12-11): an account
#: awaiting Jev is in the middle of the funnel, not a result; Admin counts it.
HIDDEN_GROUPS = ("awaiting_judge",)
#: Labels a stored account can still carry: information for the person, never a drop.
INFO_LABELS = ("one_product", "heavy_poster", "emerging", "lookup_failed", "brand_account",
               "promo_post", "hiring_post", "weeks_unread", "went_quiet", "selling_bio",
               "faceless", "follow_farm", "posts_flood", "judge_dip", "same_person")
#: Rows per group the page is sent: the looked-up groups are sent whole (they grow
#: by at most `lookup.max_accounts` a run); not looked up and decided are cut here,
#: and the page says "showing N of M".
SHOW_PER_GROUP = 2000


class DecisionRefused(ValueError):
    pass


def contract() -> dict:
    """contract/account_discovery.yaml as it stands. The collect/ loader checks the
    whole file; judge/ may not import it (the lane boundary), so this refuses a missing
    key rather than defaulting (rule 12)."""
    raw = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    for k in ("score", "judge", "evidence", "pipeline_version", "set_aside", "qualify",
              "brand", "search",
              "stage_b", "stage_c", "lookup", "retention", "community", "account_signals",
              "snowball"):
        if k not in raw:
            raise KeyError(f"contract/account_discovery.yaml has no `{k}`")
    return raw


def _band(value: float | None, bands: list) -> int | None:
    if value is None:
        return None
    for threshold, points in bands:
        if value >= threshold:
            return int(points)
    return 0


def _maxima(sc: dict) -> dict[str, int]:
    return {"P": int(sc["p_scale"]) * max(int(v) for v in sc["type_points"].values()),
            "C": max(int(b[1]) for b in sc["c_bands"]),
            "F": max(int(b[1]) for b in sc["f_bands"]),
            "V": max(int(b[1]) for b in sc["v_bands"]),
            "B": sum(int(v) for v in sc["b_points"].values()),
            "E": max(int(b[1]) for b in sc["e_bands"]),
            "M": max(int(b[1]) for b in sc["m_bands"])}


@lru_cache(maxsize=4)
def _industry_names(mtime: float) -> dict[str, str]:
    raw = yaml.safe_load(INDUSTRY_CONTRACT.read_text(encoding="utf-8"))
    return {d: v.get("name") or d for d, v in (raw.get("domains") or {}).items()}


def industry_names() -> dict[str, str]:
    """Each industry's name as contract/industry_ai.yaml gives it (read again when the
    file changes)."""
    return _industry_names(INDUSTRY_CONTRACT.stat().st_mtime)


def _bio_part(profile: dict | None, domain: str, sc: dict) -> dict:
    """B: points for a bio that names an AI term, and one that names the industry's."""
    if not profile or profile.get("bio_ai_terms") is None:
        return {"points": None, "basis": "no profile read" if not profile
                else "the profile came without a bio field"}
    ai = profile.get("bio_ai_terms") or []
    ind = (profile.get("bio_domain_terms") or {}).get(domain) or []
    pts = (int(sc["b_points"]["ai_term"]) if ai else 0) + (
        int(sc["b_points"]["industry_term"]) if ind else 0)
    if not (profile.get("bio") or "").strip():
        return {"points": 0, "basis": "no bio"}
    said = [f"AI ({', '.join(ai[:3])})" if ai else "no AI term",
            f"the industry ({', '.join(ind[:3])})" if ind else "no industry term"]
    return {"points": pts, "basis": "bio names " + " and ".join(said)}


def _engagement_part(account: dict, sc: dict) -> dict:
    """E: the median engagement of the account's original posts read."""
    n, med = account.get("engagement_posts"), account.get("engagement_median")
    if n is None:
        return {"points": None, "basis": "not read (a lookup before engagement was kept)"}
    if n < int(sc["e_min_posts"]) or med is None:
        return {"points": None, "basis": f"{n} original post(s) with counts; needs at "
                f"least {sc['e_min_posts']}"}
    shown = int(med) if float(med).is_integer() else med
    return {"points": _band(med, sc["e_bands"]),
            "basis": f"median {shown} likes, replies, reposts and quotes over {n} original "
                     "post(s)"}


def _parts(dom: dict, account: dict, sc: dict, *, domain: str = "",
           profile: dict | None = None) -> dict[str, dict]:
    """The built parts for one domain of one account: points (None = unknown) and, in
    words, the counts they were read from."""
    types = dom.get("types") or {}
    pri = [(t, n) for t, n in types.items() if t in sc["type_points"]]
    # A FIRST-HAND post of another type (a discussion in its own voice) is real work
    # too, at `first_hand_points` (2026-12-11).
    fh = int(dom.get("first_hand_other") or 0)
    n_pri = sum(n for _, n in pri) + fh
    pts = sum(sc["type_points"][t] * n for t, n in pri) + int(sc["first_hand_points"]) * fh
    p = (round(sc["p_scale"] * pts / n_pri) if n_pri >= int(sc["p_min_posts"]) else None)
    p_basis = ", ".join([f"{t.replace('_', ' ')} {n}" for t, n in pri]
                        + ([f"first-hand other {fh}"] if fh else [])) or "none"
    p_basis = (f"{n_pri} real-work post(s): {p_basis}" if p is not None else
               f"{n_pri} real-work post(s); needs at least {sc['p_min_posts']}")
    # A CUT-OFF LOOKUP read the newest posts only, so its weeks are a FLOOR: the account
    # posted on topic in AT LEAST that many. Scored as the floor and said so (it was
    # unknown until 2026-12-11, which left most accounts with too few parts to rank).
    cut = bool(account.get("truncated"))
    c = _band(dom.get("weeks"), sc["c_bands"]) if account.get("posts") else None
    c_basis = (f"on topic in {'at least ' if cut else ''}{dom.get('weeks', 0)} week(s)"
               + ("; the lookup read only its newest posts" if cut else ""))
    kept = account.get("kept") or 0
    first = account.get("first_hand")
    f = _band(first / kept, sc["f_bands"]) if kept and first is not None else None
    f_basis = (f"{first} of {kept} kept post(s) in its own voice" if kept and first is not None
               else "no kept post to read")
    if "concrete" in dom:
        # CONCRETE POSTS (2026-12-11): figures, a reasoned case, a use told, or a link
        # to a paper, code or data, over its on-topic posts.
        on = int(dom.get("on_topic") or 0)
        v = _band(dom["concrete"] / on, sc["v_bands"]) if on else None
        v_basis = (f"{dom['concrete']} of {on} on-topic post(s) are concrete (figures, a "
                   "reasoned case, a use told) or link a paper, code or data" if on
                   else "no on-topic post to read")
    else:
        v = (_band(dom["evidence"] / dom["priority"], sc["v_bands"])
             if dom.get("priority") else None)
        v_basis = (f"{dom.get('evidence', 0)} of {dom.get('priority', 0)} priority post(s) "
                   "link a paper, code or data" if dom.get("priority")
                   else "no priority post to read")
    return {"P": {"points": p, "basis": p_basis}, "C": {"points": c, "basis": c_basis},
            "F": {"points": f, "basis": f_basis}, "V": {"points": v, "basis": v_basis},
            "B": _bio_part(profile, domain, sc), "E": _engagement_part(account, sc)}


def _mentioned_part(referrals: int | None, sc: dict) -> dict:
    """M: distinct confirmed accounts, starter packs and lists referring to it. None
    found is UNKNOWN, not 0: the snowball reads only the confirmed accounts' posts."""
    if not referrals:
        return {"points": None, "basis": "no referral found yet"}
    return {"points": _band(referrals, sc["m_bands"]),
            "basis": f"referred by {referrals} confirmed account(s), starter pack(s) or "
                     "list(s)"}


def scores_by_domain(inputs: dict | None, sc: dict, referrals: int | None = None
                     ) -> dict[str, dict]:
    """The trust score of one looked-up account IN EACH of its industries: {domain:
    {total, known, parts, max_known, ranked}}. Empty before a lookup. `ranked`: at least
    `score.rank_min_parts` of the seven parts are known."""
    if not inputs:
        return {}
    mx = _maxima(sc)
    out = {}
    for d, dom in (inputs.get("domains") or {}).items():
        parts = _parts(dom, inputs.get("account") or {}, sc, domain=d,
                       profile=inputs.get("profile"))
        parts["M"] = _mentioned_part(referrals, sc)
        rows = []
        for k, name in PARTS:
            if k in UNBUILT:
                rows.append({"key": k, "name": name, "points": None, "max": None,
                             "basis": "not built yet"})
            else:
                rows.append({"key": k, "name": name, "points": parts[k]["points"],
                             "max": mx[k], "basis": parts[k]["basis"]})
        known = [r for r in rows if r["points"] is not None]
        out[d] = {"total": sum(r["points"] for r in known) if known else None,
                  "known": len(known), "parts": rows,
                  "max_known": sum(r["max"] for r in known) if known else None,
                  "ranked": len(known) >= int(sc["rank_min_parts"])}
    return out


def score_of(inputs: dict | None, sc: dict, referrals: int | None = None
             ) -> tuple[str | None, dict | None]:
    """(its best industry, the trust score there) for one looked-up account: ranked
    first, then the higher score, then more parts known. None before a lookup."""
    by = scores_by_domain(inputs, sc, referrals)
    if not by:
        return None, None
    d = max(sorted(by), key=lambda k: (by[k]["ranked"], by[k]["total"] or 0, by[k]["known"]))
    return d, by[d]


#: The groups as SQL, so each group is COUNTED in the database and the page says
#: "showing N of M".
GROUP_SQL = (
    "CASE WHEN c.status IN ('approved', 'rejected', 'retired') THEN 'decided' "
    "WHEN 'weeks_unread' = ANY(c.labels) THEN 'cut_off' "
    "WHEN 'went_quiet' = ANY(c.labels) THEN 'went_quiet' "
    "WHEN c.status = 'seen' OR c.lookup_status IS NULL THEN 'not_looked_up' "
    "WHEN NOT coalesce((c.inputs->'judge'->>'kept')::boolean, false) THEN 'awaiting_judge' "
    "WHEN cardinality(c.labels) > 0 THEN 'flagged' ELSE 'unflagged' END")
#: Which decision may follow which state.
ALLOWED = {"approve": ("seen", "looked_up"), "reject": ("seen", "looked_up", "approved"),
           "retire": ("approved",), "reconsider": ("rejected", "retired")}


def _profile_url(platform: str, handle: str | None, account_id: str) -> str:
    if platform == "x":
        return f"https://x.com/{handle}" if handle else f"https://x.com/i/user/{account_id}"
    if platform == "reddit":
        return f"https://www.reddit.com/r/{handle or account_id}/"
    if platform == "devto":
        return f"https://dev.to/{handle}" if handle else "https://dev.to/"
    return f"https://bsky.app/profile/{handle or account_id}"


def _no_tables(conn) -> bool:
    return conn.execute("SELECT to_regclass('iai_referral')").fetchone()[0] is None


_NO_TABLES = ("The account discovery tables are not all on this database: migrations "
              "20261216T1100_iai_account_discovery.sql, "
              "20261216T1110_iai_discovery_set_aside.sql, "
              "20261216T1120_iai_discovery_qualify.sql, "
              "20261216T1130_iai_discovery_reddit_jev_publish.sql, "
              "20261216T1140_iai_discovery_referrals_devto.sql, "
              "20261216T1150_iai_discovery_rework.sql and "
              "20261216T1200_iai_discovery_evidence_ids.sql must all be applied.")


def _judge_spend(conn) -> dict:
    """The discovery spend stage's calls and dollars: Jev's until 2026-12-11, then the
    quality judge's."""
    jev = conn.execute("SELECT count(*), coalesce(sum(usd), 0), count(*) FILTER (WHERE "
                       "unpriced) FROM spend_ledger WHERE stage = 'iai_discovery'").fetchone()
    return {"calls": jev[0], "usd": float(jev[1]), "unpriced": jev[2]}


def _query_yield(runs: list[list]) -> list[dict]:
    """EACH QUERY'S YIELD over the runs listed (2026-12-11): how often it ran, the posts
    it returned, and the accounts it found that were queued and that qualified, so a
    query that finds no genuine account can be dropped. Runs before the yield was
    recorded carry no `qualified` and are not counted (rule 6)."""
    by: dict[str, dict] = {}
    for qs in runs:
        for q in qs:
            if "qualified" not in q or q.get("status") != "ok":
                continue
            y = by.setdefault(q["key"], {"domain": q.get("domain"), "arm": q.get("platform"),
                                         "query": q.get("query"), "runs": 0, "posts": 0,
                                         "queued": 0, "qualified": 0})
            y["runs"] += 1
            y["posts"] += int(q.get("items") or 0)
            y["queued"] += int(q["queued"])
            y["qualified"] += int(q["qualified"])
    return sorted(by.values(), key=lambda y: (y["qualified"], y["queued"], -y["runs"],
                                              y["query"] or ""))


def runs_view(conn) -> dict[str, Any]:
    """ADMIN -> ACCOUNT DISCOVERY: the runs (each with its log) and the stats."""
    if _no_tables(conn):
        return {"reason": _NO_TABLES, "runs": []}
    runs = [{"id": r[0], "started_at": r[1], "finished_at": r[2], "status": r[3],
             "requests": r[4], "counts": r[5], "detail": r[6]}
            for r in conn.execute(
                "SELECT id, started_at, finished_at, status, requests, counts, detail "
                "FROM iai_discovery_run ORDER BY started_at DESC LIMIT 20").fetchall()]
    queries = [r[0] or [] for r in conn.execute(
        "SELECT queries FROM iai_discovery_run ORDER BY started_at DESC LIMIT 20").fetchall()]
    groups = dict(conn.execute(f"SELECT {GROUP_SQL}, count(*) FROM iai_candidate c "
                               "GROUP BY 1").fetchall())
    by_domain = conn.execute(
        "SELECT d, count(*), count(*) FILTER (WHERE lookup_status = 'ok') FROM iai_candidate, "
        "unnest(domains) d GROUP BY d ORDER BY 2 DESC").fetchall()
    labels = conn.execute("SELECT l, count(*) FROM iai_candidate, unnest(labels) l "
                          "GROUP BY l ORDER BY 2 DESC").fetchall()
    aside = conn.execute("SELECT stage, r, count(*) FROM iai_set_aside, unnest(reasons) r "
                         "GROUP BY 1, 2 ORDER BY 1, 3 DESC").fetchall()
    aside_n = conn.execute("SELECT count(*) FROM iai_set_aside").fetchone()[0]
    sighted = conn.execute("SELECT count(DISTINCT (platform, account_id)) FROM iai_sighting"
                           ).fetchone()[0]
    return {"reason": None, "runs": runs, "query_yield": _query_yield(queries),
            "stats": {
                "groups": [{"key": g, "title": t, "total": int(groups.get(g, 0))}
                           for g, t in GROUPS],
                "candidates": int(sum(groups.values())),
                "by_domain": [{"domain": d, "candidates": n, "looked_up": lk}
                              for d, n, lk in by_domain],
                "labels": [{"label": lab, "accounts": n} for lab, n in labels],
                "set_aside": aside_n,
                "set_aside_by_reason": [{"stage": st, "reason": r, "accounts": n}
                                        for st, r, n in aside],
                "sighted": int(sighted),
            },
            "judge_spend": _judge_spend(conn)}


def accounts_view(conn, *, limit: int = SHOW_PER_GROUP) -> dict[str, Any]:
    """THE DISCOVERED ACCOUNTS PAGE: every candidate with its group, counts, labels,
    profile and its trust score IN EACH of its industries; the industries with their
    counts per group; how many accounts were set aside (a COUNT only: Parvathi,
    2026-12-11, "we don't need them" - the reasons are in the run log and Admin).
    The page filters and sorts in the browser; the default order
    within an industry is the rank (`scores_by_domain` `ranked`, then the score)."""
    cfg = contract()
    sc = cfg["score"]
    names = industry_names()
    if _no_tables(conn):
        return {"reason": _NO_TABLES, "accounts": [], "industries": [], "groups": [],
                "rewards": sc["rewards"]}
    rows = conn.execute(
        "WITH g AS (SELECT c.platform, c.account_id, c.handle, c.domains, c.status, "
        "c.labels, c.inputs, c.account_created_at, c.first_seen_at, c.last_seen_at, "
        "c.looked_up_at, c.lookup_status, c.sample_links, c.published_at, "
        "(SELECT count(DISTINCT (f.by_platform, f.by_account_id)) FROM iai_referral f "
        " WHERE f.platform = c.platform AND f.account_id = c.account_id) AS refs, "
        "(SELECT count(DISTINCT w.week) FROM iai_candidate_week w WHERE w.platform = "
        " c.platform AND w.account_id = c.account_id) AS wk, "
        "(SELECT coalesce(sum(w.kept), 0) FROM iai_candidate_week w WHERE w.platform = "
        " c.platform AND w.account_id = c.account_id) AS kp, "
        # The judge's answer is read from `inputs.judge`; this column is kept as a NULL
        # only so the row's positions do not move (review, 2026-12-11).
        "NULL AS jev, "
        "(SELECT jsonb_build_object('action', e.action, 'by', e.by_whom, 'at', e.at, "
        " 'reason', e.reason) FROM iai_source_event e WHERE e.platform = c.platform AND "
        " e.account_id = c.account_id ORDER BY e.at DESC LIMIT 1) AS dec, "
        f"{GROUP_SQL} AS grp FROM iai_candidate c), "
        "r AS (SELECT g.*, row_number() OVER (PARTITION BY grp ORDER BY "
        " CASE WHEN grp = 'not_looked_up' THEN wk END DESC NULLS LAST, "
        " CASE WHEN grp = 'not_looked_up' THEN kp END DESC NULLS LAST, "
        " CASE WHEN grp = 'decided' THEN (dec->>'at')::timestamptz END DESC NULLS LAST, "
        " account_id) AS rn FROM g) "
        "SELECT platform, account_id, handle, domains, status, labels, inputs, "
        "account_created_at, first_seen_at, last_seen_at, looked_up_at, lookup_status, "
        "sample_links, wk, kp, jev, dec, grp, published_at, refs FROM r "
        "WHERE grp <> ALL(%s) AND (grp NOT IN ('not_looked_up', 'decided') OR rn <= %s) "
        "ORDER BY grp, rn", (list(HIDDEN_GROUPS), limit)).fetchall()
    totals = dict(conn.execute(f"SELECT {GROUP_SQL}, count(*) FROM iai_candidate c "
                               "GROUP BY 1").fetchall())
    by_dom = [r for r in conn.execute(
        f"SELECT d, {GROUP_SQL}, count(*) FROM iai_candidate c, unnest(c.domains) d "
        "GROUP BY 1, 2").fetchall() if r[1] not in HIDDEN_GROUPS]
    accounts = []
    for r in rows:
        inputs = r[6] if isinstance(r[6], dict) else (json.loads(r[6]) if r[6] else None)
        scores = scores_by_domain(inputs, sc, int(r[19] or 0))
        best, _ = score_of(inputs, sc, int(r[19] or 0))
        accounts.append({
            "platform": r[0], "account_id": r[1], "handle": r[2], "domains": list(r[3]),
            "status": r[4], "labels": list(r[5]), "account_created_at": r[7],
            "first_seen_at": r[8], "last_seen_at": r[9], "looked_up_at": r[10],
            "lookup_status": r[11], "sample_links": list(r[12]), "weeks_seen": r[13],
            "kept_in_searches": int(r[14]), "last_decision": r[16],
            "group": r[17], "url": _profile_url(r[0], r[2], r[1]),
            "account": (inputs or {}).get("account"),
            "profile": (inputs or {}).get("profile"),
            "by_domain": {d: {"counts": dom, "score": scores.get(d)}
                          for d, dom in ((inputs or {}).get("domains") or {}).items()},
            "best_domain": best,
            # How it qualified in each industry (`real_work` or `discussion`), and the
            # last recheck of a went-quiet or cut-off account (reasons and counts).
            "qualified_by": (inputs or {}).get("qualified_by"),
            "recheck": (inputs or {}).get("recheck"),
            # THE QUALITY JUDGE'S VERDICT (the rework's stage 5): rating, category, the
            # quotes code checked, its reason; and when this machine last copied it to
            # the shared database (None: never, or this IS the shared database).
            "judge": (inputs or {}).get("judge"),
            "published_at": r[18],
            "referrals": int(r[19] or 0),
        })
    per: dict[str, dict] = {}
    for d, grp, n in by_dom:
        per.setdefault(d, {})[grp] = int(n)
    industries = [{"key": d, "name": names.get(d, d), "groups": per.get(d, {}),
                   "total": sum(per.get(d, {}).values())}
                  for d in sorted(set(cfg["search"]["domains"]) | set(per),
                                  key=lambda d: names.get(d, d))]
    aside_total = conn.execute("SELECT count(*) FROM iai_set_aside").fetchone()[0]
    return {"reason": None, "accounts": accounts, "industries": industries,
            "groups": [{"key": g, "total": int(totals.get(g, 0)),
                        "sent": sum(1 for a in accounts if a["group"] == g)}
                       for g, _ in GROUPS if g not in HIDDEN_GROUPS],
            "set_aside_total": int(aside_total),
            "rank_min_parts": int(sc["rank_min_parts"]), "parts_total": len(PARTS),
            "rewards": sc["rewards"]}


#: The search arms, in the order a run asks them, and the platform each belongs to.
SEARCH_ARMS = (("x", "x"), ("x_explore", "x"), ("x_voice", "x"), ("bluesky", "bluesky"),
               ("bluesky_voice", "bluesky"), ("reddit", "reddit"), ("devto", "devto"))


def _platform_searches(dom: dict, platform: str) -> list[str]:
    """One industry's own keyword searches for a platform in contract/industry_ai.yaml,
    its groups' after its own, a repeat (case ignored) asked once."""
    found = list(((dom.get("queries") or {}).get(platform) or {}).get("search") or [])
    for g in (dom.get("groups") or {}).values():
        found += list(((g.get("queries") or {}).get(platform) or {}).get("search") or [])
    out, seen = [], set()
    for q in found:
        if q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out


def search_plan(cfg: dict) -> dict[str, dict[str, list[str]]]:
    """EVERY SEARCH A RUN MAKES, by industry and arm, as the run's own plan builds them
    (collect/industry_ai/discovery.py `plan`; judge/ may not import it, so it is read
    from the same two contract files by the same rules, and a test checks the two
    agree): X's queries with the AI words, the first-person and tutorial templates with
    the industry's shortest X query, Bluesky's (less `bluesky_exclude`, or only
    `bluesky_only`), Reddit's and dev.to's from contract/industry_ai.yaml."""
    s = cfg["search"]
    ind = (yaml.safe_load(INDUSTRY_CONTRACT.read_text(encoding="utf-8")).get("domains")
           or {})
    excluded = {q.lower() for q in s["bluesky_exclude"]}
    out = {}
    for d, q in s["domains"].items():
        dom = ind.get(d) or {}
        shortest = min([*q["x"], *q["x_explore"]], key=len)
        if d in s["bluesky_only"]:
            bsky = [x for x in dict.fromkeys(s["bluesky_only"][d]) if x.lower() not in excluded]
        else:
            bsky = [x for x in _platform_searches(dom, "bluesky") if x.lower() not in excluded]
        first = bsky[0] if bsky else None
        out[d] = {
            "x": [f"{x} {s['x_ai_words']}" for x in q["x"]],
            "x_explore": [f"{x} {s['x_ai_words']}" for x in q["x_explore"]],
            "x_voice": [t.replace("{ai}", s["x_ai_words"]).replace("{terms}", shortest)
                        for t in s["voice_templates"]],
            "bluesky": bsky,
            "bluesky_voice": ([f"{ph} {first}" for ph in s["bluesky_voice_phrases"]]
                              if first else []),
            "reddit": _platform_searches(dom, "reddit"),
            "devto": _platform_searches(dom, "devto"),
        }
    return out


def run_budget(cfg: dict, plan: dict) -> list[dict]:
    """THE MOST ONE RUN CAN SPEND, per meter, from the contract's caps and the plan:
    each search arm's searches and the requests they need against its cap, each
    platform's lookups, and the judge's day. Metered: X and Reddit (RapidAPI quota
    units), the judge (OpenRouter dollars). Free: Bluesky and dev.to."""
    s, lk, j = cfg["search"], cfg["lookup"], cfg["judge"]
    pages = {"x": int(s["x_pages"]), "x_explore": int(s["x_pages"]),
             "x_voice": int(s["x_pages"]), "bluesky": 1, "bluesky_voice": 1, "reddit": 1,
             "devto": 1}
    metered = {"x": True, "bluesky": False, "reddit": True, "devto": False}
    rows = []
    for arm, platform in SEARCH_ARMS:
        n = sum(len(v[arm]) for v in plan.values())
        cap = int(s["max_requests"][arm])
        need = n * pages[arm]
        rows.append({"meter": arm, "kind": "search", "platform": platform,
                     "metered": metered[platform], "searches": n, "pages": pages[arm],
                     "requests_needed": need, "cap": cap, "at_most": min(need, cap),
                     "all_run": need <= cap})
    for platform in ("x", "bluesky", "reddit", "devto"):
        # An X lookup: a plain page, then (if its profile passes) an AI-posts page.
        per = int(lk[f"{platform}_pages"]) + (int(lk["x_ai_pages"]) if platform == "x" else 0)
        acc = int(lk["max_accounts"][platform])
        rows.append({"meter": f"{platform}_lookups", "kind": "lookup", "platform": platform,
                     "metered": metered[platform], "accounts": acc, "pages": per,
                     "at_most": acc * per, "cap": acc * per})
    return rows + [{"meter": "judge", "kind": "judge", "platform": "openrouter",
                    "metered": True, "model": j["model"],
                    "daily_budget_usd": j["daily_budget_usd"], "max_calls": j["max_calls"],
                    "posts_per_call": int(j["top_posts"]) + int(j["sample_posts"])}]


def info() -> dict[str, Any]:
    """THE INFO VIEW of the Discovered accounts page: every setting it explains, read
    from contract/account_discovery.yaml as it stands, so the page cannot disagree with
    the contract (rule 11)."""
    from judge.industry_ai import discovery_judge

    cfg = contract()
    s, sc, jd = cfg["search"], cfg["score"], cfg["judge"]
    plan = search_plan(cfg)
    return {
        # Every search a run makes, by industry and arm, and the most a run can spend.
        "search_plan": plan,
        "budget": run_budget(cfg, plan),
        "pipeline_version": cfg["pipeline_version"],
        "search": {"window_days": s["window_days"], "x_pages": s["x_pages"],
                   "x_ai_words": s["x_ai_words"], "max_requests": s["max_requests"],
                   "stop_after_failures": s["stop_after_failures"],
                   # Every search, by industry and arm: `search_plan` above.
                   "voice_templates": s["voice_templates"],
                   "bluesky_voice_phrases": s["bluesky_voice_phrases"],
                   "window_overlap_hours": s["window_overlap_hours"],
                   "retire_after_runs": s["retire_after_runs"],
                   "default_platforms": s["default_platforms"],
                   "starter_packs": s["starter_packs"]},
        "evidence": cfg["evidence"],
        "stage_b": cfg["stage_b"],
        "set_aside": cfg["set_aside"],
        "qualify": cfg["qualify"],
        "brand": cfg["brand"],
        "lookup": {k: cfg["lookup"][k] for k in ("max_accounts", "x_pages", "x_ai_pages",
                                                 "bluesky_pages", "reddit_pages",
                                                 "lookback_days", "random_share",
                                                 "recheck_days")},
        "community": cfg["community"],
        "stage_c": {k: v for k, v in cfg["stage_c"].items() if k != "evidence_hosts"},
        "evidence_hosts": cfg["stage_c"]["evidence_hosts"],
        "score": {"parts": [{"key": k, "name": n, "built": k not in UNBUILT} for k, n in PARTS],
                  "type_points": sc["type_points"], "p_scale": sc["p_scale"],
                  "p_min_posts": sc["p_min_posts"], "c_bands": sc["c_bands"],
                  "f_bands": sc["f_bands"], "v_bands": sc["v_bands"],
                  "b_points": sc["b_points"], "e_bands": sc["e_bands"],
                  "e_min_posts": sc["e_min_posts"], "rank_min_parts": sc["rank_min_parts"],
                  "first_hand_points": sc["first_hand_points"], "m_bands": sc["m_bands"],
                  "maxima": _maxima(sc), "rewards": sc["rewards"], "gate": sc["gate"]},
        "judge": {k: jd[k] for k in ("enabled", "model", "daily_budget_usd", "max_calls",
                                      "top_posts", "sample_posts", "min_posts",
                                      "max_quotes", "keep_min_rating", "drop", "max_waits",
                                      "max_minutes", "rating_scale", "categories")} | {
            # THE REQUEST AS SENT for one account, built by the same function the call
            # uses, with placeholder posts.
            "prompt": discovery_judge.request_body(jd, discovery_judge.account_text(
                ["<its industry>"],
                [{"mark": "best", "type": "use_case", "text": "<its post>"},
                 {"mark": "sample", "type": "discussion", "text": "<another post>"}],
                int(jd["max_chars"]),
                facts={"followers": 120, "following": 300, "posts_total": 900,
                       "account_age_days": 400, "posts_per_day": 1.5,
                       "engagement_median": 3, "engagement_posts": 15,
                       "own_posts_read": 40, "with_link": 12, "to_own_sites": 4,
                       "top_link_hosts": [["example.com", 4]]},
                bio="<its bio>"))},
        "account_signals": cfg["account_signals"],
        "snowball": cfg["snowball"],
        "retention": cfg["retention"],
        "info_labels": list(INFO_LABELS),
    }


def decide(conn, *, platform: str, account_id: str, action: str, by: str,
           reason: str | None) -> dict:
    """One decision: an event row always (the audit trail), then the account's status.
    APPROVE MARKS IT VERIFIED, a genuine account with real posts (Parvathi, 2026-12-11:
    not connected to AI Watch; whether to collect its posts is decided later). Reject
    puts it out of the list; retire withdraws a verification; reconsider puts a
    rejected or retired account back."""
    if action not in ACTIONS:
        raise DecisionRefused(f"unknown action {action!r}")
    if reason and len(reason) > 500:
        raise DecisionRefused("a reason is at most 500 characters")
    row = conn.execute("SELECT status, looked_up_at FROM iai_candidate "
                       "WHERE platform = %s AND account_id = %s FOR UPDATE",
                       (platform, account_id)).fetchone()
    if row is None:
        raise DecisionRefused("no such account")
    status, looked_up_at = row
    if status not in ALLOWED[action]:
        raise DecisionRefused(f"cannot {action} an account that is {status}")
    conn.execute("INSERT INTO iai_source_event (platform, account_id, action, by_whom, reason) "
                 "VALUES (%s, %s, %s, %s, %s)", (platform, account_id, action, by, reason))
    # RECONSIDER RETURNS IT TO WHERE IT WAS: `looked_up` only if a lookup ever ran,
    # else `seen` (review, 2026-12-10).
    new = {"approve": "approved", "reject": "rejected", "retire": "retired",
           "reconsider": "looked_up" if looked_up_at else "seen"}[action]
    conn.execute("UPDATE iai_candidate SET status = %s WHERE platform = %s AND account_id = %s",
                 (new, platform, account_id))
    return {"platform": platform, "account_id": account_id, "status": new}

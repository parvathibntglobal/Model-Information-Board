"""WHAT THE ACCOUNT DISCOVERY PAGES READ (PROPOSED, feat/iai-account-discovery, Parvathi;
rebuilt 2026-12-16 with the pipeline, disc-4).

  accounts_view   the signed-in Discovered accounts page: the accounts the account
                  model rated at or over `judge.keep_min_rating` (To review), the ones
                  a person verified or rejected, and the AUDIT LIST (rule 8): a sample
                  of each run's set-asides for a person to read
  runs_view       Admin -> Account discovery: each run with its requests and counts,
                  what is set aside by step and reason, the model's spend
  info            the Info view: the steps and their settings from the contract as it
                  stands, with the exact instructions the model is sent
  decide          a person's decision on one account, one `iai_decision` row each
  communities_view  the same page's Reddit communities list (comm-3): every stored
                  community with its search fields, tier, reasons, labels and, once
                  read, its listing counts, and a person's newest decision on it
  decide_community  a person's decision on one community, one `iai_community_decision`
                  row each (2026-12-23)

THERE IS NO SCORE ON THE PAGE. Every figure shown is a count code made over the
account's own posts or the posts the model listed, beside the model's reason and
evidence (the openings of at most `judge.evidence_posts` posts it listed, taken by
code). Code's rating orders the lists and is never sent (#854 review: rule 3's first
exception). An unknown count is null, never 0 (rule 6). No machine's name is stored
or sent: a run says only whether it ran on this machine or another host.

DECLARED UNREAD (rule 9, #854 review, 2026-12-25). These routes are waived by
`scripts/audit_api_fields.py` (they return a call, not a dict literal), so
`contract/api_fields.yaml` cannot hold them; they are declared here instead. Each is
sent and no page reads it yet:
  accounts  `rated_at`               when the rating was made; for the rated detail
            `trace.found_named`      the account's named keywords; for the trace view
            `posts.cut_off`          a post list the platform cut short; for the counts
  audit     `run_id`                 the run that drew it; for an audit row's run link
  runs      `search_queries`, `pipeline_version`  per run; for the runs table
  listing   `english_share`          share of English posts; for the listing detail
Each is a stored fact the page may show; none is paid for. Delete one rather than
declare it again if its reader is not built when the pages are next changed.

Never imports collect/ (the lane boundary): it reads the tables and the contract.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Any

import yaml

from judge.industry_ai.discovery_judge import mismatches
from judge.industry_ai.kind_read import ROOT

CONTRACT = ROOT / "contract" / "account_discovery.yaml"
INDUSTRY_CONTRACT = ROOT / "contract" / "industry_ai.yaml"
TABLES = ("iai_discovery_run", "iai_candidate", "iai_set_aside", "iai_discovery_rating",
          "iai_decision")
#: What a person can decide. verify / reject: an account on To review (or one
#: already decided, to change it). audit_keep / audit_agree: a set-aside on the audit
#: list - "this was a genuine account" or "the set-aside was right". The audit
#: decisions only RECORD: they measure the checks, they move no account.
ACTIONS = ("verify", "reject", "audit_keep", "audit_agree")
#: Runs Admin lists.
RUNS_SHOWN = 30
_NO_TABLES = ("The account discovery tables are not on this database: migration "
              "20261216T1100_iai_account_discovery.sql must be applied.")
#: WHERE EACH SOURCE'S ACCOUNTS ARE (2026-12-17, Parvathi): the live searches' in
#: public; the kept keyword posts' in their own schema on this machine, which
#: scripts/run_account_discovery.py --archive writes (collect/industry_ai/discovery.py
#: ARCHIVE_SCHEMA; not imported, as judge/ never imports collect/). Kept apart so the
#: two never mix; only the kept posts' accounts are meant for the shared database.
SOURCES = {"search": "public", "kept_posts": "disc_archive"}
#: The lowest rating the Rated list shows is `judge.rated_list_min` in the contract
#: (Parvathi, 2026-12-17, "at least 2 and above"; moved there, #854 review, 20).


class DecisionRefused(ValueError):
    pass


def use_source(conn, source: str) -> str | None:
    """Points this request's transaction at one source's tables (a LOCAL search_path,
    gone at the request's commit, so a pooled connection is never left pointing at
    the archive). Returns why it cannot, or None."""
    if source not in SOURCES:
        raise DecisionRefused(f"unknown source {source!r}")
    schema = SOURCES[source]
    if schema != "public" and conn.execute(
            "SELECT to_regclass(%s) IS NULL", (f"{schema}.iai_candidate",)).fetchone()[0]:
        return ("No run has read the kept keyword posts on this database yet "
                "(scripts/run_account_discovery.py --archive).")
    conn.execute("SELECT set_config('search_path', %s, true)", (f"{schema}, public",))
    return None


def sources_here(conn) -> list[str]:
    """The sources this database holds accounts for."""
    return [s for s, schema in SOURCES.items() if schema == "public" or conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL", (f"{schema}.iai_candidate",)).fetchone()[0]]


def machine_id() -> str:
    """A hash of this machine's name: rows say WHICH machine wrote them without the
    name reaching a database or a page."""
    from judge import spend_ledger

    return hashlib.sha256(spend_ledger.machine().encode("utf-8")).hexdigest()[:12]


def contract() -> dict:
    """contract/account_discovery.yaml as it stands. The collect/ loader checks the
    whole file; this refuses a missing block rather than defaulting (rule 12)."""
    raw = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    for k in ("pipeline_version", "search", "junk", "labels", "lookup", "enough", "judge",
              "audit", "retention"):
        if k not in raw:
            raise KeyError(f"contract/account_discovery.yaml has no `{k}`")
    return raw


@lru_cache(maxsize=4)
def _industry_names(mtime: float) -> dict[str, str]:
    raw = yaml.safe_load(INDUSTRY_CONTRACT.read_text(encoding="utf-8"))
    return {d: v.get("name") or d for d, v in (raw.get("domains") or {}).items()}


@lru_cache(maxsize=4)
def _text_days(mtime: float) -> int:
    raw = yaml.safe_load(INDUSTRY_CONTRACT.read_text(encoding="utf-8"))
    return int(raw["retention"]["clear_text_after_days"])  # no default (rule 12)


def text_days() -> int:
    """How long discovery keeps post openings and bios: the Industry AI lane's
    `retention.clear_text_after_days` (#854 review, 5)."""
    return _text_days(INDUSTRY_CONTRACT.stat().st_mtime)


def industry_names() -> dict[str, str]:
    """Each industry's name as contract/industry_ai.yaml gives it (read again when the
    file changes)."""
    return _industry_names(INDUSTRY_CONTRACT.stat().st_mtime)


def _profile_url(platform: str, handle: str | None, account_id: str) -> str:
    if platform == "x":
        return f"https://x.com/{handle}" if handle else f"https://x.com/i/user/{account_id}"
    return f"https://bsky.app/profile/{handle or account_id}"


def _no_tables(conn) -> bool:
    have = conn.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = "
        "current_schema() AND table_name = ANY(%s)", (list(TABLES),)).fetchone()[0]
    return have != len(TABLES)


def _iso(v) -> str | None:
    return v.isoformat() if v is not None else None


# ── the Discovered accounts page ─────────────────────────────────────────────────────


def _account_rows(conn, where: str, params: tuple = ()) -> list[dict[str, Any]]:
    """Candidates matching `where`, each with its newest answered rating (and the
    pipeline version of the run that rated it) and its newest decision."""
    rows = conn.execute(
        "SELECT c.platform, c.account_id, c.handle, c.status, c.on_list, c.industry, "
        "c.industry_from, "
        "c.industries, c.guessed, c.labels, c.counts, c.found, c.looked_up_at, "
        "r.rating, r.category, r.reason, r.evidence, r.rated_at, r.detail, "
        "r.main_industry, r.reads_generated, r.run_id, v.pipeline_version, "
        "d.decision, d.reason, d.decided_by, d.decided_at "
        "FROM iai_candidate c "
        "LEFT JOIN LATERAL (SELECT * FROM iai_discovery_rating r WHERE r.platform = "
        "c.platform AND r.account_id = c.account_id AND r.state = 'answered' "
        "ORDER BY r.rated_at DESC LIMIT 1) r ON true "
        "LEFT JOIN iai_discovery_run v ON v.id = r.run_id "
        "LEFT JOIN LATERAL (SELECT * FROM iai_decision d WHERE d.platform = c.platform "
        "AND d.account_id = c.account_id AND d.decision IN ('verified', 'rejected') "
        "ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) d ON true "
        f"WHERE {where} "
        "ORDER BY r.rating DESC NULLS LAST, c.platform, c.account_id", params).fetchall()
    accounts, keys = [], []
    for (platform, aid, handle, status, on_list, industry, industry_from, industries, guessed,
         labels, counts, found, looked_up_at, _rating, category, reason, evidence,
         rated_at, rating_note, model_main, reads_generated, rating_run, version,
         decision, d_reason, d_by, d_at) in rows:
        c = counts or {}
        code_main = c.get("main_industry")
        accounts.append({
            "platform": platform, "account_id": aid, "handle": handle,
            "url": _profile_url(platform, handle, aid), "status": status,
            # Which list (2026-12-18): `industry`, rated by the model; or `ai_experts`,
            # put on To review by code from reach and AI posts, with no rating.
            "on_list": on_list,
            # The run that gave the rating, and its pipeline version: the Rated list
            # opens on the current version, so older rules' ratings stay apart.
            "rating_run": rating_run, "version": version,
            "industry": industry, "industry_from": industry_from,
            # The model's listed application posts, counted by code per industry.
            "application_posts": industries or {},
            # The account's own posts naming each industry's terms: it TALKS about
            # the industry there, which is not applying AI in it.
            "also_mentions": c.get("also_mentions") or {},
            "guessed": list(guessed or []), "labels": list(labels or []),
            # NO RATING IS SENT (#854 review, rule 3's first exception): code's rating
            # orders `_account_rows` (ORDER BY r.rating) and stops here; the page shows
            # the counts it is worked out from (`application_posts`).
            "category": category, "rating_reason": reason,
            "rating_note": rating_note, "evidence": evidence or [],
            "rated_at": _iso(rated_at), "looked_up_at": _iso(looked_up_at),
            "first_person_search": bool((found or {}).get("first_person")),
            # THE INDUSTRY TRACE (disc-6): the industries of the keywords that found it,
            # those its found posts named themselves, code's count by industry over its
            # own AI posts and its top one, the model's main industry, and where they
            # disagree. Null where a side was not read (accounts found before disc-6).
            "trace": {"found_by": list(guessed or []),
                      "found_named": (found or {}).get("named"),
                      "code_counts": c.get("industry_counts"), "code_main": code_main,
                      "model_main": model_main,
                      "breaks": mismatches(list(guessed or []), code_main, model_main),
                      "reads_as_generated": reads_generated},
            # The evidence line: counts only, each null when it could not be counted.
            "posts": {"own_posts": c.get("own_posts"), "replies": c.get("replies"),
                      "valid_ai_posts": c.get("valid_ai_posts"),
                      "industry_posts": c.get("industry_posts"),
                      "first_person": c.get("first_person"), "weeks": c.get("weeks"),
                      "cut_off": c.get("truncated")},
            "facts": c.get("facts"), "profile": c.get("profile"),
            "bio_roles": c.get("bio_roles"),
            "decided": ({"decision": decision, "why": d_reason, "by": d_by,
                         "at": _iso(d_at)} if decision else None),
        })
        # THE ORDER (#854 review): code's rating, then, between accounts rated alike,
        # the posts the model listed in the row's industry and in all - exactly the
        # counts the page shows beside each row. The rating stops here.
        per = industries or {}
        keys.append((-(_rating if _rating is not None else -1),
                     -int(per.get(industry or model_main) or 0),
                     -sum(int(v or 0) for v in per.values())))
    order = sorted(range(len(accounts)), key=lambda i: keys[i])   # stable
    return [accounts[i] for i in order]


#: The reason an account set aside on code's rating carries (#854 review, 27). Rows
#: written before it carry `rated_N`, which names the rating: read as this.
UNDER_KEEP = "under_keep_rating"
_RATED_N = re.compile(r"^rated_\d+$")
_REASON_SQL = "CASE WHEN r ~ '^rated_[0-9]+$' THEN 'under_keep_rating' ELSE r END"


def _reason(r: str) -> str:
    return UNDER_KEEP if _RATED_N.match(r or "") else r


def _model_set_asides(conn) -> set[tuple[str, str]]:
    """Accounts set aside on code's rating (step `model`): the only set-asides a person
    may verify or reject (rule 2's entry for the account model; `decide`)."""
    return {tuple(r) for r in conn.execute(
        "SELECT platform, account_id FROM iai_set_aside WHERE step = 'model'").fetchall()}


def accounts_view(conn, source: str = "search") -> dict[str, Any]:
    """To review, Verified, Rejected, the Rated list and the audit list, of one source
    (`SOURCES`). The Rated list: accounts whose newest rating is `judge.rated_list_min`
    or more and that are not on To review or decided (set aside - mostly under the keep
    rating, a few by a later check - or waiting again), every pipeline version, each
    with its version; the page filters them. Any other account still queued, or set
    aside and not drawn for the audit, is counted and not listed."""
    why = use_source(conn, source)
    if why:
        return {"reason": why, "source": source, "sources": sources_here(conn)}
    if _no_tables(conn):
        return {"reason": _NO_TABLES}
    names = industry_names()
    cfg = contract()
    rated_min = int(cfg["judge"]["rated_list_min"])
    accounts = _account_rows(conn, "c.status IN ('to_review', 'verified', 'rejected')")
    rated = _account_rows(conn, "c.status IN ('queued', 'set_aside') AND r.rating >= %s",
                          (rated_min,))
    # WHETHER A PERSON MAY DECIDE IT, by the same check as `decide` (#854 review, 28):
    # on the Rated list only an account set aside on code's rating; a queued one waits
    # to be read again, and one set aside later by another check is not decided here.
    by_model = _model_set_asides(conn)
    for a in accounts:
        a["can_decide"] = True
    for a in rated:
        a["can_decide"] = (a["status"] == "set_aside"
                           and (a["platform"], a["account_id"]) in by_model)
    audit = [{
        "platform": platform, "account_id": aid, "handle": handle,
        "url": _profile_url(platform, handle, aid), "step": step,
        # No rating in either (#854 review, 27): older rows stored it.
        "reasons": [_reason(r) for r in reasons or []],
        "step_counts": {k: v for k, v in (counts or {}).items() if k != "rating"},
        "run_id": run_id,
        "set_aside_at": _iso(at), "final": final, "recheck_after": _iso(recheck),
        "audited": ({"decision": a_dec, "by": a_by, "at": _iso(a_at)} if a_dec else None),
    } for (platform, aid, handle, step, reasons, counts, run_id, at, final, recheck,
           a_dec, a_by, a_at) in conn.execute(
        "SELECT s.platform, s.account_id, s.handle, s.step, s.reasons, s.counts, s.run_id, "
        "s.set_aside_at, s.final, s.recheck_after, d.decision, d.decided_by, d.decided_at "
        "FROM iai_set_aside s LEFT JOIN LATERAL (SELECT * FROM iai_decision d WHERE "
        "d.platform = s.platform AND d.account_id = s.account_id AND d.decision IN "
        "('audit_keep', 'audit_agree') AND d.decided_at >= s.set_aside_at "
        "ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) d ON true "
        "WHERE s.audit ORDER BY s.set_aside_at DESC, s.platform, s.account_id").fetchall()]
    by_status = dict(conn.execute(
        "SELECT status, count(*) FROM iai_candidate GROUP BY 1").fetchall())
    return {
        "source": source,
        "sources": sources_here(conn),
        "pipeline_version": cfg["pipeline_version"],
        "accounts": accounts,
        "rated": rated,
        "audit": audit,
        # The page counts each industry over the list it shows (accounts, or the
        # Rated list of one version), so no count is sent.
        "industries": [{"key": d, "name": names.get(d, d)} for d in cfg["search"]["domains"]],
        "status_totals": {s: int(by_status.get(s, 0))
                          for s in ("queued", "to_review", "verified", "rejected",
                                    "set_aside")},
        "set_aside_total": conn.execute("SELECT count(*) FROM iai_set_aside").fetchone()[0],
        "keep_min_rating": int(cfg["judge"]["keep_min_rating"]),
        "text_days": text_days(),
        "categories": list(cfg["judge"]["categories"]),
        # The AI experts list's bar, per platform, so the page says how an account
        # got there (contract enough.ai_experts).
        "ai_experts_bar": cfg["enough"]["ai_experts"],
    }


# ── Reddit communities (comm-4) ──────────────────────────────────────────────────────

COMMUNITY_CONTRACT = ROOT / "contract" / "community_discovery.yaml"
_NO_COMMUNITIES = ("The community table is not on this database: migration "
                   "20261216T1100_iai_account_discovery.sql must be applied.")


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


_SIBLING_GENERIC = {"ai", "aitools", "tools", "the", "and", "for", "bot", "bots", "gpt", "app"}


def sibling_groups(names: list[str]) -> dict[str, list[str]]:
    """Each name's siblings among `names`: a name that holds another (3 letters or more,
    not a generic word) or is held by it: seo, doseo, seo_llm, agent_seo. Computed over
    whatever set is shown; nothing is stored."""
    out: dict[str, list[str]] = {}
    for a in names:
        for b in names:
            if a == b:
                continue
            short, long_ = (a, b) if len(a) <= len(b) else (b, a)
            if len(short) >= 3 and short not in _SIBLING_GENERIC and short in long_:
                out.setdefault(a, []).append(b)
    return {k: sorted(v) for k, v in out.items()}


def communities_view(conn) -> dict[str, Any]:
    """The Discovered accounts page's Reddit communities list (comm-4, discovery only:
    a verified community is added to no list). Every stored community with what the
    pipeline recorded: its search fields, the keywords and industries that found it,
    S2's reasons, labels and read tier, and for a read one its listing counts and
    industry evidence (its grade is derived on the page). Counts only; an unread count
    is null, never 0 (rule 6). The page filters them; nothing here decides."""
    if conn.execute("SELECT to_regclass('public.iai_community') IS NULL").fetchone()[0]:
        return {"reason": _NO_COMMUNITIES}
    ccfg = yaml.safe_load(COMMUNITY_CONTRACT.read_text(encoding="utf-8"))
    names = industry_names()
    decided = _community_decisions(conn)
    audited = _community_decisions(conn, audit=True)
    rows = conn.execute(
        "SELECT name, status, on_list, industry, reasons, found, counts, first_seen_at, "
        "last_seen_at, checked_at FROM iai_community WHERE platform = 'reddit' "
        "ORDER BY name").fetchall()
    out = []
    for (name, status, on_list, industry, reasons, found, counts, first_at, last_at,
         checked_at) in rows:
        c = counts or {}
        meta = c.get("meta") or {}
        search = (found or {}).get("search") or {}
        li = c.get("listing") or None
        ev = c.get("evidence") or None
        out.append({
            "name": name, "url": f"https://www.reddit.com/r/{name}/",
            "status": status, "on_list": on_list, "industry": industry,
            "reasons": list(reasons or []), "labels": list(c.get("labels") or []),
            "tier": c.get("tier"), "tier_industry": c.get("tier_industry"),
            "step": c.get("step"),
            "subscribers": _num(meta.get("subscribers")),
            "title": meta.get("title") or "", "description": meta.get("public_description") or "",
            "keywords": list(search.get("keywords") or []),
            "found_for": search.get("found_for") or {},
            "previous_tier": c.get("previous_tier"),
            # How S3 chose it on its last read: in order, or drawn at random from a
            # sampled tier (the draws measure that tier's yield).
            "picked": c.get("picked"),
            # Its grade is of the rules it was last read under: comm-4 evidence carries
            # the posts naming an industry whatever their AI ("named").
            "read_under": None if ev is None else ("current" if "named_posts" in ev else "older"),
            "listing": None if li is None else {
                "posts": _num(li.get("posts")), "posts_per_week": _num(li.get("posts_per_week")),
                "ai_posts": _num(li.get("ai_posts")), "ai_share": _num(li.get("ai_share")),
                "junk_share": _num(li.get("junk_share")),
                "one_voice_share": _num(li.get("one_voice_share")),
                "question_share": _num(li.get("question_share")),
                "median_score": _num(li.get("median_score")),
                "median_comments": _num(li.get("median_comments")),
                "distinct_authors": _num(li.get("distinct_authors")),
                "first_person_posts": _num(li.get("first_person_posts")),
                "first_person_share": _num(li.get("first_person_share")),
                "link_share": _num(li.get("link_share")),
                "top_link_domain": li.get("top_link_domain"),
                "english_share": _num(li.get("english_share"))},
            "evidence": None if ev is None else {
                "by_industry": ev.get("by_industry") or {},
                "industry_posts": _num(ev.get("industry_posts")),
                "ai_authors": _num(ev.get("ai_authors")),
                "top_posts": _num(ev.get("top_posts")),
                "top_authors": _num(ev.get("top_authors")),
                "top_days": _num(ev.get("top_days")),
                "named_industry": ev.get("named_industry"),
                "named_posts": _num(ev.get("named_posts")),
                "named_authors": _num(ev.get("named_authors"))},
            "first_seen_at": _iso(first_at), "last_seen_at": _iso(last_at),
            "checked_at": _iso(checked_at),
            # A person's newest verify or reject, None before any (or before the
            # decision table's migration is applied).
            "decided": decided.get(name),
            # On the audit list (rule 8): the run and step that drew it, and a person's
            # newest reading of it (audit_keep: a genuine community; audit_agree:
            # rightly set aside). None when not drawn, or not read yet.
            "audit": c.get("audit"),
            "audit_said": audited.get(name),
        })
    shown = [r["name"] for r in out if r["status"] in ("to_review", "verified", "rejected")]
    sibs = sibling_groups(shown)
    for r in out:
        r["siblings"] = sibs.get(r["name"], [])
    return {
        "pipeline_version": ccfg["pipeline_version"],
        # False until migration 20261223T1200 is applied here: the page then shows no
        # Verify or Reject, and says why.
        "can_decide": _has_community_decisions(conn),
        "subscriber_floor": ccfg["s2"]["subscriber_floor"],
        "tier1_subscriber_floor": ccfg["s2"]["tier1_subscriber_floor"],
        "very_large_at": ccfg["s2"]["very_large_at"],
        # The keywords' industries, then those a person may file under and no keyword
        # searches (`file_only_industries`: Personal & everyday life, Parvathi 2026-12-25).
        "industries": [{"key": d, "name": names.get(d, d)}
                       for d in [*ccfg["keywords"], *ccfg["file_only_industries"]]],
        "communities": out,
    }


def _has_community_decisions(conn) -> bool:
    return conn.execute(
        "SELECT to_regclass('public.iai_community_decision') IS NOT NULL").fetchone()[0]


def _community_decisions(conn, audit: bool = False) -> dict[str, dict]:
    """Each Reddit community's newest verify or reject, by name; with `audit`, its
    newest audit reading instead (audit_keep or audit_agree)."""
    if not _has_community_decisions(conn):
        return {}
    kinds = list(COMMUNITY_AUDIT_ACTIONS if audit else ("verified", "rejected"))
    rows = conn.execute(
        "SELECT DISTINCT ON (name) name, decision, industry, reason, decided_by, decided_at "
        "FROM iai_community_decision WHERE platform = 'reddit' AND decision = ANY(%s) "
        "ORDER BY name, decided_at DESC, id DESC", (kinds,)).fetchall()
    return {name: {"decision": d, "industry": ind, "why": why, "by": by, "at": _iso(at)}
            for name, d, ind, why, by, at in rows}


#: What a person can decide of a community: verify (may file it under another
#: industry) or reject (needs a reason) one on To review; or, of a set-aside on the
#: audit list, record "a genuine community" (audit_keep) or "rightly set aside"
#: (audit_agree). The audit readings only RECORD: they measure the checks, they move
#: no community.
COMMUNITY_AUDIT_ACTIONS = ("audit_keep", "audit_agree")
COMMUNITY_ACTIONS = ("verify", "reject", *COMMUNITY_AUDIT_ACTIONS)
_NO_COMMUNITY_DECISIONS = ("The community decision table is not on this database: "
                           "migration 20261223T1200_iai_community_decision.sql must be "
                           "applied.")


def decide_community(conn, *, name: str, action: str, by: str, reason: str | None = None,
                     industry: str | None = None) -> dict[str, Any]:
    """One decision on a Reddit community, recorded as an `iai_community_decision` row
    naming who made it, and carried by `iai_community.status`. Only a community on To
    review, or one already decided, can be decided; no run changes either status, as
    the reads take only candidates and set-asides.

    verify   becomes verified; `industry` files it under another of the community
             contract's industries, or one of its `file_only_industries` (people using
             AI on themselves: Personal & everyday life, Parvathi 2026-12-25). Its list
             (A or B) stays, so its grade does too.
    reject   needs a reason; it is never read or put on To review again.
    audit_keep / audit_agree  of a set-aside on the audit list only: "a genuine
             community" or "rightly set aside". Recorded; moves nothing.

    Discovery only: a verified community is added to no list."""
    if action not in COMMUNITY_ACTIONS:
        raise DecisionRefused(f"unknown action {action!r}")
    if conn.execute("SELECT to_regclass('public.iai_community') IS NULL").fetchone()[0]:
        raise DecisionRefused(_NO_COMMUNITIES)
    if not _has_community_decisions(conn):
        raise DecisionRefused(_NO_COMMUNITY_DECISIONS)
    who = ("reddit", (name or "").strip().lower().removeprefix("r/"))
    if action in COMMUNITY_AUDIT_ACTIONS:
        # ONLY A SET-ASIDE STILL ON THE AUDIT LIST (#854 review, 8): a community a later
        # run moved off Set aside is no longer a set-aside to read.
        row = conn.execute("SELECT counts ? 'audit', status FROM iai_community WHERE "
                           "platform = %s AND name = %s", who).fetchone()
        if row is None or not row[0]:
            raise DecisionRefused("that community is not on the audit list")
        if row[1] != "set_aside":
            raise DecisionRefused("that community is no longer set aside, so there is no "
                                  "set-aside to read")
        conn.execute("INSERT INTO iai_community_decision (platform, name, decision, reason, "
                     "decided_by) VALUES (%s,%s,%s,%s,%s)", (*who, action, reason, by))
        conn.commit()
        return {"ok": True, "decision": action}
    row = conn.execute("SELECT status, industry FROM iai_community WHERE platform = %s "
                       "AND name = %s FOR UPDATE", who).fetchone()
    if row is None or row[0] not in ("to_review", "verified", "rejected"):
        raise DecisionRefused("that community is not one a person decides: only one on "
                              "To review, or one already decided")
    if action == "reject":
        if not reason:
            raise DecisionRefused("a rejection needs its reason")
        conn.execute("UPDATE iai_community SET status = 'rejected' WHERE platform = %s "
                     "AND name = %s", who)
        conn.execute("INSERT INTO iai_community_decision (platform, name, decision, "
                     "industry, reason, decided_by) VALUES (%s,%s,'rejected',%s,%s,%s)",
                     (*who, row[1], reason, by))
        conn.commit()
        return {"ok": True, "decision": "rejected"}
    filed = row[1]
    if industry and industry != row[1]:
        ccfg = yaml.safe_load(COMMUNITY_CONTRACT.read_text(encoding="utf-8"))
        if industry not in ccfg["keywords"] and industry not in ccfg["file_only_industries"]:
            raise DecisionRefused(f"{industry!r} is not one of the community industries")
        filed = industry
    conn.execute("UPDATE iai_community SET status = 'verified', industry = %s "
                 "WHERE platform = %s AND name = %s", (filed, *who))
    conn.execute("INSERT INTO iai_community_decision (platform, name, decision, industry, "
                 "reason, decided_by) VALUES (%s,%s,'verified',%s,%s,%s)",
                 (*who, filed, reason, by))
    conn.commit()
    return {"ok": True, "decision": "verified", "industry": filed}


# ── Admin -> Account discovery ───────────────────────────────────────────────────────


def _spend(conn) -> dict:
    n, usd, unpriced = conn.execute(
        "SELECT count(*), coalesce(sum(usd), 0), count(*) FILTER (WHERE unpriced) "
        "FROM spend_ledger WHERE stage = 'iai_discovery'").fetchone()
    return {"calls": n, "usd": float(usd), "unpriced": unpriced}


_PLATFORMS = ("x", "bluesky", "reddit")


def _run_platforms(requests, counts, detail) -> list[str]:
    """The platforms a run covered: the ones it was started for (`detail.platforms`,
    recorded since 2026-12-21), else the ones it made requests on; a Reddit community
    run that made none still counts as Reddit."""
    named = (detail or {}).get("platforms") or []
    made = {k.split("_")[0] for k, v in (requests or {}).items() if v}
    found = [p for p in _PLATFORMS if p in named or p in made]
    if not found and "communities" in (counts or {}):
        found = ["reddit"]
    return found


def _without_ratings(counts: dict | None) -> dict:
    """A run's counts without its accounts-by-rating tally (#854 review, rule 3): the
    rating is never sent, so neither is its distribution. The run's log keeps it."""
    out = dict(counts or {})
    if isinstance(out.get("model"), dict):
        out["model"] = {k: v for k, v in out["model"].items() if k != "ratings"}
    return out


def runs_view(conn, source: str = "search") -> dict[str, Any]:
    """The last runs (dry runs and failed runs included: every request is on the
    record), what is set aside by step and reason, accounts by status, the spend; of
    one source (`SOURCES`)."""
    why = use_source(conn, source)
    if why:
        return {"reason": why, "source": source, "sources": sources_here(conn)}
    if _no_tables(conn):
        return {"reason": _NO_TABLES}
    here = machine_id()
    runs = []
    for (rid, started, finished, status, mode, version, machine, requests, queries,
         counts, detail) in conn.execute(
            "SELECT id, started_at, finished_at, status, mode, pipeline_version, machine, "
            "requests, queries, counts, detail FROM iai_discovery_run "
            "ORDER BY started_at DESC LIMIT %s", (RUNS_SHOWN,)).fetchall():
        by_status: dict[str, int] = {}
        for q in queries or []:
            if not str(q.get("arm", "")).endswith("_lookup"):
                by_status[q.get("status")] = by_status.get(q.get("status"), 0) + 1
        runs.append({
            "id": rid, "started_at": _iso(started), "finished_at": _iso(finished),
            "status": status, "mode": mode, "pipeline_version": version,
            # Never the machine's name: only whether it was this one.
            "ran_here": machine == here,
            "requests": {k: v for k, v in (requests or {}).items() if v},
            "search_queries": by_status, "run_counts": _without_ratings(counts),
            "platforms": _run_platforms(requests, counts, detail),
            "notes": (detail or {}).get("notes") or [],
        })
    set_aside = [{"step": step, "reason": reason, "accounts": n, "final": final}
                 for step, reason, final, n in conn.execute(
        f"SELECT step, {_REASON_SQL}, final, count(*) FROM iai_set_aside, unnest(reasons) r "
        "GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC, 2").fetchall()]
    by_status = dict(conn.execute(
        "SELECT status, count(*) FROM iai_candidate GROUP BY 1").fetchall())
    # One reading per account, its newest (#854 review, 21): two readings of one
    # set-aside count once.
    audit = dict(conn.execute(
        "SELECT decision, count(*) FROM (SELECT DISTINCT ON (platform, account_id) "
        "decision FROM iai_decision WHERE decision IN ('audit_keep', 'audit_agree') "
        "ORDER BY platform, account_id, decided_at DESC, id DESC) d GROUP BY 1").fetchall())
    return {
        "source": source, "sources": sources_here(conn),
        "runs": runs, "set_aside": set_aside,
        "status_totals": {s: int(by_status.get(s, 0))
                          for s in ("queued", "to_review", "verified", "rejected",
                                    "set_aside")},
        # The audit so far: of the set-asides a person read, how many they would have
        # kept. With its denominator, and by no step: too few to split yet.
        "audit_read": {"keep": int(audit.get("audit_keep", 0)),
                       "agree": int(audit.get("audit_agree", 0))},
        "model_spend": _spend(conn),
        "communities": communities_totals(conn),
    }


def communities_totals(conn) -> dict[str, Any] | None:
    """Admin's Reddit communities now: by status, by grade (derived as the page derives
    it, never stored), unread candidates by read tier, and the set-aside reasons at the
    free check (S2) and after a read (S5-S6). None where the table is not."""
    if conn.execute("SELECT to_regclass('public.iai_community') IS NULL").fetchone()[0]:
        return None
    grade = (
        "CASE WHEN on_list = 'industry' THEN 'A' WHEN on_list = 'likely' THEN 'B' "
        "WHEN counts ? 'listing' AND status = 'set_aside' AND 'plain_industry' = ANY(reasons) "
        "THEN 'C' WHEN counts ? 'listing' AND status = 'set_aside' THEN 'D' END")

    def pairs(sql: str) -> dict:
        return {str(k): int(v) for k, v in conn.execute(sql).fetchall() if k is not None}

    return {
        "by_status": pairs("SELECT status, count(*) FROM iai_community WHERE platform = "
                           "'reddit' GROUP BY 1"),
        "by_grade": pairs(f"SELECT {grade}, count(*) FROM iai_community WHERE platform = "
                          "'reddit' GROUP BY 1"),
        "unread_by_tier": pairs("SELECT counts->>'tier', count(*) FROM iai_community WHERE "
                                "platform = 'reddit' AND status = 'candidate' GROUP BY 1"),
        "set_aside": [
            {"step": step, "reason": reason, "communities": int(k)}
            for step, reason, k in conn.execute(
                "SELECT CASE WHEN counts->>'step' IN ('s2', 'r2') THEN 's2' ELSE 'read' END, "
                "r, count(*) FROM iai_community, unnest(reasons) r WHERE platform = 'reddit' "
                "AND status = 'set_aside' GROUP BY 1, 2 ORDER BY 1 DESC, 3 DESC, 2").fetchall()],
    }


# ── the Info view ────────────────────────────────────────────────────────────────────


def info() -> dict[str, Any]:
    """The steps and their settings, from the contract as it stands. No database."""
    cfg = contract()
    s, jd = cfg["search"], cfg["judge"]
    names = industry_names()
    return {
        "pipeline_version": cfg["pipeline_version"],
        "search": {"window_days": s["window_days"],
                   "window_overlap_hours": s["window_overlap_hours"],
                   "max_requests": s["max_requests"],
                   "x_daily_requests": s["x_daily_requests"],
                   "stop_after_failures": s["stop_after_failures"],
                   "post_engagement": s["post_engagement"],
                   "domains": [{"key": d, "name": names.get(d, d),
                                "x": list((v or {}).get("x") or []),
                                "x_explore": list((v or {}).get("x_explore") or [])}
                               for d, v in s["domains"].items()]},
        "junk": {k: v for k, v in cfg["junk"].items() if k not in ("bait_patterns", "brand")},
        "label_settings": {k: v for k, v in cfg["labels"].items()
                           if k != "selling_bio_patterns"},
        "lookup": cfg["lookup"],
        "enough": {k: v for k, v in cfg["enough"].items() if k != "role_words"},
        "model": {"enabled": jd["enabled"], "name": jd["model"],
                  "daily_budget_usd": jd["daily_budget_usd"], "max_calls": jd["max_calls"],
                  "ai_posts": jd["ai_posts"], "sample_posts": jd["sample_posts"],
                  "evidence_posts": jd["evidence_posts"],
                  "evidence_chars": jd["evidence_chars"],
                  "keep_min_rating": jd["keep_min_rating"], "max_asks": jd["max_asks"],
                  "self_promo_share": jd["self_promo_share"],
                  "general_max_rating": jd["general_max_rating"], "kinds": jd["kinds"],
                  "capped_categories": jd["capped_categories"],
                  "capped_max_rating": jd["capped_max_rating"],
                  "instructions": jd["instructions"], "definition": jd["definition"],
                  "rating_scale": jd["rating_scale"], "standards": jd["standards"],
                  "categories": jd["categories"],
                  # The provider asked first, and those never used (2026-12-18).
                  "provider": jd["provider"]},
        "audit": cfg["audit"],
        "retention": {**cfg["retention"], "text_days": text_days()},
        "communities": communities_info(names),
    }


def communities_info(names: dict[str, str]) -> dict[str, Any]:
    """The Reddit community branch's stages and every bar, from
    contract/community_discovery.yaml as it stands."""
    c = yaml.safe_load(COMMUNITY_CONTRACT.read_text(encoding="utf-8"))
    return {
        "pipeline_version": c["pipeline_version"],
        "reddit_daily_requests": c["reddit_daily_requests"],
        "search": c["community_search"],
        "s2": {k: v for k, v in c["s2"].items() if k != "english_words"},
        "reads": c["reads"],
        "gates": c["gates"],
        "grades": c["grades"],
        "labels": c["labels"],
        "audit": c["audit"],
        "keywords": [{"key": d, "name": names.get(d, d), **kw}
                     for d, kw in c["keywords"].items()],
    }


# ── a person's decision ──────────────────────────────────────────────────────────────


def decide(conn, *, platform: str, account_id: str, action: str, by: str,
           reason: str | None = None, industry: str | None = None,
           source: str = "search") -> dict[str, Any]:
    """One decision, recorded as an `iai_decision` row naming who made it, in the
    tables of the account's source (`SOURCES`).

    verify       an account on To review (or rejected before, or set aside on code's
                 rating) becomes verified;
                 `industry` files it under another industry than the model's
                 (`industry_from` becomes `person`)
    reject       needs a reason; the account is never queued or looked up again
    audit_keep   on the audit list only: "this set-aside was a genuine account"
    audit_agree  on the audit list only: "the set-aside was right"

    The audit decisions move nothing: they are the measurement of the checks."""
    if action not in ACTIONS:
        raise DecisionRefused(f"unknown action {action!r}")
    why = use_source(conn, source)
    if why:
        raise DecisionRefused(why)
    if _no_tables(conn):
        raise DecisionRefused(_NO_TABLES)
    who = (platform, account_id)
    if action in ("audit_keep", "audit_agree"):
        row = conn.execute("SELECT audit FROM iai_set_aside WHERE platform = %s AND "
                           "account_id = %s", who).fetchone()
        if row is None or not row[0]:
            raise DecisionRefused("that account is not on the audit list")
        conn.execute("INSERT INTO iai_decision (platform, account_id, decision, reason, "
                     "decided_by) VALUES (%s,%s,%s,%s,%s)", (*who, action, reason, by))
        conn.commit()
        return {"ok": True, "decision": action}
    row = conn.execute("SELECT status, industry FROM iai_candidate WHERE platform = %s "
                       "AND account_id = %s FOR UPDATE", who).fetchone()
    # An account set aside on code's rating (step `model`, final after a second low
    # rating) stays on the Rated list, where a person may still verify or reject it
    # (rule 2's entry for the account model). Any other set-aside is not decided here.
    by_model = row is not None and row[0] == "set_aside" and conn.execute(
        "SELECT 1 FROM iai_set_aside WHERE platform = %s AND account_id = %s "
        "AND step = 'model'", who).fetchone() is not None
    if row is None or (row[0] not in ("to_review", "verified", "rejected") and not by_model):
        raise DecisionRefused("that account is not one a person decides: only an account "
                              "on To review (rated there by the model, or put on the AI "
                              "experts list by code), one set aside on code's rating, or "
                              "one already decided")
    if by_model:
        # AN UNREAD AUDIT DRAW IS NOT LOST (#854 review, 29): the person has just said
        # whether the set-aside was right, so that is recorded as the audit reading
        # before the row goes, and the measured error is not too low (rule 8).
        unread = conn.execute(
            "SELECT 1 FROM iai_set_aside s WHERE s.platform = %s AND s.account_id = %s "
            "AND s.audit AND NOT EXISTS (SELECT 1 FROM iai_decision d WHERE d.platform = "
            "s.platform AND d.account_id = s.account_id AND d.decision IN ('audit_keep', "
            "'audit_agree') AND d.decided_at >= s.set_aside_at)", who).fetchone()
        if unread:
            conn.execute("INSERT INTO iai_decision (platform, account_id, decision, "
                         "reason, decided_by) VALUES (%s,%s,%s,%s,%s)",
                         (*who, "audit_keep" if action == "verify" else "audit_agree",
                          "recorded with the decision on the Rated list", by))
        conn.execute("DELETE FROM iai_set_aside WHERE platform = %s AND account_id = %s",
                     who)
    if action == "reject":
        if not reason:
            raise DecisionRefused("a rejection needs its reason")
        conn.execute("UPDATE iai_candidate SET status = 'rejected' WHERE platform = %s "
                     "AND account_id = %s", who)
        conn.execute("INSERT INTO iai_decision (platform, account_id, decision, industry, "
                     "reason, decided_by) VALUES (%s,%s,'rejected',%s,%s,%s)",
                     (*who, row[1], reason, by))
        conn.commit()
        return {"ok": True, "decision": "rejected"}
    filed = row[1]
    if industry and industry != row[1]:
        if industry not in contract()["search"]["domains"]:
            raise DecisionRefused(f"{industry!r} is not one of the board's industries")
        filed = industry
        conn.execute("UPDATE iai_candidate SET status = 'verified', industry = %s, "
                     "industry_from = 'person' WHERE platform = %s AND account_id = %s",
                     (filed, *who))
    else:
        conn.execute("UPDATE iai_candidate SET status = 'verified' WHERE platform = %s "
                     "AND account_id = %s", who)
    conn.execute("INSERT INTO iai_decision (platform, account_id, decision, industry, "
                 "reason, decided_by) VALUES (%s,%s,'verified',%s,%s,%s)",
                 (*who, filed, reason, by))
    conn.commit()
    return {"ok": True, "decision": "verified", "industry": filed}

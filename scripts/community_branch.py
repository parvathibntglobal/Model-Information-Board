"""The Reddit community branch of the account discovery run (comm-4, Parvathi
2026-12-22). Called by scripts/run_account_discovery.py when `--platforms` names
reddit; the logic and requests are in collect/industry_ai/community_discovery.py, the
bars in contract/community_discovery.yaml.

Steps, each logged as it goes:
  S1  Reddit's community search for `community_search.keywords_per_run` AI + industry
      keywords, those asked longest ago first (one page each, paced, failures asked
      again); each community found is recorded with the keywords and industries that
      found it, and the next run asks each keyword's next page;
  S2  free checks on each community's own fields, and its read tier (no request);
  S3  the communities to read: `reads.read_tiers` in order, plus a share drawn at
      random from `reads.sample_tiers`;
  S4-S6  up to `reads.max_per_run` listings read, gated and graded: A and B go to
      To review, C and D are set aside with their reasons.
Discovery only: nothing is added to AI Watch or to any keyword list. No model call.
Writes only the local `iai_community` table.
"""

from __future__ import annotations

import json
import random
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from types import SimpleNamespace

from collect.industry_ai import community_discovery as cd

PLATFORM = "reddit"
#: A row set aside by S2 (`r2` is comm-3's name for the step): never read.
S2_STEPS = ("s2", "r2")
GRADES = ("A", "B", "C", "D")
GRADE_WORDS = {
    "A": "industry AI",
    "B": "likely, check by hand",
    "C": "plain industry",
    "D": "set aside",
}


def idle(conn) -> None:
    """END ANY TRANSACTION BEFORE A NETWORK STEP (#861 review): the shared database ends
    a session idle in a transaction after 15 minutes (`idle_in_transaction_session_timeout`,
    read 2026-12-25), and a run's network steps can wait longer than that - X paced at
    `x_min_seconds`, a Reddit 429 waiting 60 s, failed keywords retried. A read before
    them opens a transaction; this closes it, and refuses if one is still open. Used by
    scripts/run_account_discovery.py too."""
    from psycopg.pq import TransactionStatus

    conn.commit()
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("a transaction is still open before a network step")


def reddit_used_today(conn, now: datetime) -> int:
    """Reddit requests every discovery run recorded today (UTC day) has made."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = conn.execute(
        "SELECT requests FROM iai_discovery_run WHERE started_at >= %s", (start,)
    ).fetchall()
    return sum(int((r[0] or {}).get(a) or 0) for r in rows for a in cd.ARMS)


def caps(ccfg: dict, used_today: int, *, search: bool = True) -> dict[str, int]:
    """Search and listing requests this run may make: searches (retries included)
    under `community_search.max_requests`, listings under `reads.max_per_run` x pages,
    both under what is left of the day's `reddit_daily_requests`."""
    left = max(int(ccfg["reddit_daily_requests"]) - used_today, 0)
    # A named read makes no search: it must not leave the listings no requests (2026-12-22).
    search = min(int(ccfg["community_search"]["max_requests"]), left) if search else 0
    reads = ccfg["reads"]
    listing = min(int(reads["max_per_run"]) * int(reads["pages"]), left - search)
    return {"reddit_search": search, "reddit_listing": max(listing, 0), "left": left}


def _searches(conn):
    """(keyword, cursor, status, run start) of every community search recorded, newest
    run first."""
    rows = conn.execute(
        "SELECT q->>'key', q->>'cursor', q->>'status', r.started_at FROM iai_discovery_run r, "
        "jsonb_array_elements(r.queries) q WHERE q->>'key' LIKE %s ORDER BY r.started_at DESC",
        (cd.SEARCH_KEY + "%",),
    ).fetchall()
    return [(k[len(cd.SEARCH_KEY) :], c, s, t) for k, c, s, t in rows]


def last_cursors(conn) -> dict[str, str | None]:
    """Each keyword's cursor from the newest run that searched it successfully: the
    next run asks the page after it. None (the last page, or never asked) starts
    again at page one."""
    out: dict[str, str | None] = {}
    for kw, cursor, status, _ in _searches(conn):
        if status == "ok":
            out.setdefault(kw, cursor or None)
    return out


def last_asked(conn) -> dict:
    """When each keyword was last asked (a search the cap stopped was not asked)."""
    out: dict = {}
    for kw, _, status, started in _searches(conn):
        if status != "capped":
            out.setdefault(kw, started)
    return out


def stored(conn, names) -> dict[str, dict]:
    if not names:
        return {}
    rows = conn.execute(
        "SELECT name, status, found, counts, checked_at, reasons FROM iai_community "
        "WHERE platform = %s AND name = ANY(%s)",
        (PLATFORM, list(names)),
    ).fetchall()
    return {
        n: {
            "status": s,
            "found": f or {},
            "counts": c or {},
            "checked_at": ch,
            "reasons": list(r or []),
        }
        for n, s, f, c, ch, r in rows
    }


def record_found(conn, found: dict[str, dict], run_id: str, m, ccfg, in_config) -> Counter:
    """S1's sightings and S2's checks written: one row per community, with the keywords
    and industries that found it (over every run), its fields, S2's reasons and labels
    and its read tier. A row a person still has to read, or has read, keeps its status;
    a candidate or an S2 set-aside takes this sighting's S2 answer.
    `found`: name -> {"meta": fields, "hits": {keyword: {industry: kind}}}."""
    have = stored(conn, found)
    n = Counter()
    for name, f in found.items():
        old = have.get(name)
        ofound = (old or {}).get("found") or {}
        ocounts = (old or {}).get("counts") or {}
        osearch = ofound.get("search") or {}
        keywords = list(dict.fromkeys([*(osearch.get("keywords") or []), *f["hits"]]))[-50:]
        found_for = dict(osearch.get("found_for") or {})
        for inds in f["hits"].values():
            for ind, kind in inds.items():
                # An industry word outranks an AI pair for the same industry.
                if found_for.get(ind) != "industry":
                    found_for[ind] = kind
        meta = f["meta"]
        # The tier first: it picks S2's member floor.
        tier, tier_ind = cd.reading_tier(meta, found_for, m)
        why, labels = cd.s2_check(meta, ccfg, in_keyword_config=name in in_config, tier=tier)
        counts = {
            **ocounts,
            "meta": meta,
            "tier": tier,
            "tier_industry": tier_ind,
            # Named in its name or title, not only its description: S3's order.
            "tier_in_title": m.names_industry_in_title(meta, tier_ind),
            "labels": cd.with_s2_labels(ocounts.get("labels"), labels),
            "ai_named": m.has_ai(meta),
            "ai_in_description": m.ai_in_description(meta),
        }
        new_found = {**ofound, "search": {"keywords": keywords, "found_for": found_for}}
        step = "s2" if why else "search"
        if old is None:
            conn.execute(
                "INSERT INTO iai_community (platform, name, status, reasons, found, counts, "
                "first_seen_run, last_seen_run) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    PLATFORM,
                    name,
                    "set_aside" if why else "candidate",
                    why,
                    json.dumps(new_found),
                    json.dumps({**counts, "step": step}),
                    run_id,
                    run_id,
                ),
            )
            n["new"] += 1
            n["s2_set_aside" if why else "candidate"] += 1
            continue
        n["seen_before"] += 1
        reopen = old["status"] == "candidate" or (
            old["status"] == "set_aside" and ocounts.get("step") in S2_STEPS
        )
        if not reopen:
            conn.execute(
                "UPDATE iai_community SET found = %s, counts = %s, last_seen_run = %s, "
                "last_seen_at = now() WHERE platform = %s AND name = %s",
                (json.dumps(new_found), json.dumps(counts), run_id, PLATFORM, name),
            )
            n[f"kept_{old['status']}"] += 1
            continue
        conn.execute(
            "UPDATE iai_community SET status = %s, on_list = NULL, industry = NULL, "
            "reasons = %s, found = %s, counts = %s, last_seen_run = %s, "
            "last_seen_at = now() WHERE platform = %s AND name = %s",
            (
                "set_aside" if why else "candidate",
                why,
                json.dumps(new_found),
                json.dumps(
                    audit_kept({**counts, "step": step}, "set_aside" if why else "candidate")
                ),
                run_id,
                PLATFORM,
                name,
            ),
        )
        n["s2_set_aside" if why else "candidate"] += 1
    return n


def pick(
    conn, ccfg: dict, now: datetime, limit: int, rng=None, run_id: str | None = None
) -> list[dict]:
    """S3: the communities to read this run. Rows a community search found, still
    candidates or set aside after a listing, not read within `reads.recheck_days`, not
    set aside at S2 and, with `reads.read_backlog` off, found by `run_id`'s search: new
    or found again (2026-12-23; until then only the ones it found first). Of those:
    `reads.read_tiers` in `cd.order_key`'s order, plus `reads.sample_share` of the reads
    drawn at random from `reads.sample_tiers`, so a tier not read in order still has its
    yield measured (rule 8). Other tiers are never read."""
    r_cfg = ccfg["reads"]
    since = now - timedelta(days=int(r_cfg["recheck_days"]))
    rows = conn.execute(
        "SELECT name, status, found, counts, first_seen_run, last_seen_run FROM iai_community "
        "WHERE platform = %s AND status IN ('candidate', 'set_aside') AND found ? 'search' "
        "AND NOT COALESCE(counts->>'step', '') = ANY(%s) "
        "AND (checked_at IS NULL OR checked_at < %s)",
        (PLATFORM, list(S2_STEPS), since),
    ).fetchall()
    due = [
        {"name": n, "status": s, "found": f or {}, "counts": c or {}}
        for n, s, f, c, first, last in rows
        if r_cfg["read_backlog"] or run_id is None or run_id in (first, last)
    ]

    def tier(r):
        return r["counts"].get("tier") or 4

    in_order = sorted((r for r in due if tier(r) in r_cfg["read_tiers"]), key=cd.order_key)
    pool = sorted((r for r in due if tier(r) in r_cfg["sample_tiers"]), key=cd.order_key)
    k = min(int(round(limit * float(r_cfg["sample_share"]))), len(pool))
    drawn = (rng or random.Random()).sample(pool, k)
    head = in_order[: max(limit - k, 0)]
    return [{**r, "counts": {**r["counts"], "picked": "order"}} for r in head] + [
        {**r, "counts": {**r["counts"], "picked": "drawn"}} for r in drawn
    ]


def pick_named(conn, names: list[str]) -> tuple[list[dict], list[str]]:
    """The named communities, read again whatever their status (a named read: a person
    asked for these). Returns (rows, names not stored)."""
    want = sorted({n.lower().removeprefix("r/") for n in names})
    rows = conn.execute(
        "SELECT name, status, found, counts FROM iai_community WHERE platform = %s "
        "AND name = ANY(%s)",
        (PLATFORM, want),
    ).fetchall()
    out = [{"name": n, "status": s, "found": f or {}, "counts": c or {}} for n, s, f, c in rows]
    out.sort(key=cd.order_key)
    return out, [n for n in want if n not in {r["name"] for r in out}]


def _name(cfg, key):
    d = cfg.domains.get(key) if key else None
    return d.name if d else (key or "none")


def _weakest(fits, ccfg) -> list[tuple[str, str, int, int]]:
    """The keywords whose finds least often name their industry: at least
    `fit_report_min_found` finds, lowest share first, `fit_report_weakest` of them."""
    s = ccfg["community_search"]
    ok = [f for f in fits if f[3] >= int(s["fit_report_min_found"])]
    return sorted(ok, key=lambda f: (f[2] / f[3], f[0], f[1]))[: int(s["fit_report_weakest"])]


def _row(s, **extra) -> dict:
    return {
        "key": s.key,
        "arm": s.platform,
        "domain": s.domain,
        "status": s.status,
        "requests": s.requests,
        "items": s.items,
        "detail": s.detail,
        **extra,
    }


def _verdict(cfg, grade, industry, why) -> str:
    out = f"{grade} {GRADE_WORDS[grade]}"
    if industry:
        out += f" ({_name(cfg, industry)})"
    if grade in ("A", "B"):
        return "TO REVIEW " + out
    return out + (": " + ", ".join(why) if why and grade == "D" else "")


def not_readable(conn, name: str, cts: dict, detail: str, run_id: str, *, named: bool) -> None:
    """REDDIT ANSWERED THAT A COMMUNITY CANNOT BE READ (banned, private, gone). A run's own
    read sets it aside, read again after reads.recheck_days, not every run. A NAMED READ
    CHANGES NO STATUS, this answer included (#854 review, 6): a verified community that
    now answers 404 stays verified, and only the error is recorded."""
    if named:
        conn.execute(
            "UPDATE iai_community SET counts = %s, checked_run = %s, checked_at = now() "
            "WHERE platform = %s AND name = %s",
            (
                json.dumps({**cts, "listing_error": detail[:200], "rechecked": run_id}),
                run_id,
                PLATFORM,
                name,
            ),
        )
    else:
        conn.execute(
            "UPDATE iai_community SET status = 'set_aside', on_list = NULL, "
            "industry = NULL, reasons = %s, counts = %s, checked_run = %s, "
            "checked_at = now() WHERE platform = %s AND name = %s",
            (
                ["not_readable"],
                json.dumps({**cts, "step": "listing", "listing_error": detail[:200]}),
                run_id,
                PLATFORM,
                name,
            ),
        )
    conn.commit()


def audit_kept(counts: dict, status: str) -> dict:
    """THE AUDIT MARK BELONGS TO A SET-ASIDE (#854 review, 8): a community that leaves
    Set aside drops it, so the Audit tab never lists one that is no longer set aside."""
    return counts if status == "set_aside" else {k: v for k, v in counts.items() if k != "audit"}


def draw_audit(conn, ccfg: dict, run_id: str, search_run: str, say, rng=None) -> dict:
    """The audit list (rule 8): up to `audit.per_step` of this run's set-asides at each
    step, drawn at random, marked `counts.audit` = {run, step}. S2's are those the search
    of `search_run` set aside; the listing's, those this run read and set aside. A row
    drawn before is not drawn again. Moves no community."""
    rows = conn.execute(
        "SELECT name, CASE WHEN checked_run = %s THEN 'listing' ELSE 's2' END FROM iai_community "
        "WHERE platform = %s AND status = 'set_aside' AND NOT counts ? 'audit' AND "
        "(checked_run = %s OR (COALESCE(counts->>'step', '') = ANY(%s) AND last_seen_run = %s))",
        (run_id, PLATFORM, run_id, list(S2_STEPS), search_run),
    ).fetchall()
    by_step: dict[str, list[str]] = {s: [] for s in cd.AUDIT_STEPS}
    for name, step in rows:
        by_step[step].append(name)
    per = int(ccfg["audit"]["per_step"])
    drawn = cd.audit_draw(by_step, per, rng or random.Random())
    for step, names in drawn.items():
        for name in names:
            conn.execute(
                "UPDATE iai_community SET counts = counts || %s WHERE platform = %s AND name = %s",
                (json.dumps({"audit": {"run": run_id, "step": step}}), PLATFORM, name),
            )
    conn.commit()
    out = {s: {"set_aside": len(by_step[s]), "drawn": len(drawn.get(s, []))} for s in by_step}
    say(
        "\nAudit list: "
        + ", ".join(f"{s} {v['drawn']} of {v['set_aside']}" for s, v in out.items())
        + " set-asides drawn at random for a person to read (Discovered accounts -> "
        "Communities -> Audit); a reading moves no community"
    )
    return out


def run(
    conn,
    ccfg: dict,
    cfg,
    *,
    run_id: str,
    rows,
    contract,
    store,
    client_factory,
    now: datetime,
    is_bot,
    say,
    log,
    share: dict,
    say_item=None,
    sleep=None,
    named: list[str] | None = None,
    read_found_by: str | None = None,
) -> None:
    """The whole branch. Fills `share`, the run row's part: its counts, "requests"
    and "query_rows", EVEN WHEN IT FAILS part-way, so every Reddit request a run made
    is on the run row and counts towards the day's cap. Commits after each keyword and
    each listing, so a failure later keeps what was found.

    `named`: read only these communities again; no search, statuses unchanged.
    `read_found_by`: an earlier run's id; no search, and S3-S6 read what THAT run's
    search found as if it were this run's (statuses change as in any read)."""
    from collect.industry_ai import harvest as hv

    t_start = time.monotonic()
    sleep = sleep or time.sleep
    s_cfg, r_cfg = ccfg["community_search"], ccfg["reads"]
    say(
        f"\nReddit communities | pipeline {ccfg['pipeline_version']} | discovery only, "
        "nothing added to any list | no model call"
    )
    used = reddit_used_today(conn, now)
    no_search = bool(named or read_found_by)
    cap = caps(ccfg, used, search=not no_search)
    say(
        f"  Reddit requests: searches up to {cap['reddit_search']} (retries included), "
        f"listings up to {cap['reddit_listing']} ({cap['left']} left of today's "
        f"{ccfg['reddit_daily_requests']}; {used} used by today's runs) | at most "
        f"{s_cfg['per_minute']} a minute"
    )
    out = SimpleNamespace(requests=Counter())
    budget = hv.Budget({"reddit_listing": cap["reddit_listing"]})
    query_rows: list[dict] = []
    counts: dict = {}
    pacer = cd.Pacer(s_cfg["per_minute"], sleep=sleep)
    m = cd.Matcher(cfg, ccfg)
    watched = cd.watched(cfg) if ccfg["leave_out_watched"] else set()
    in_config = cd.keyword_config_subreddits(cfg)
    runner = cd.open_runner(
        cfg,
        rows=rows,
        contract=contract,
        store=store,
        client_factory=client_factory,
        since=cd.listing_since(now),
        listing_pages=int(r_cfg["pages"]),
        more_pages_while_span_under_days=float(r_cfg["more_pages_while_span_under_days"]),
    )
    graded = Counter()
    broken: list[str] = []  # a run where every request of a step failed is not OK
    try:
        # ── S1 + S2: community search and the free checks ──
        every = cd.plan(ccfg)
        planned = [] if no_search else cd.rotate(every, last_asked(conn), s_cfg["keywords_per_run"])
        cursors = last_cursors(conn)
        resumed = sum(1 for p in planned if cursors.get(p["keyword"].lower()))
        say(
            f"\nS1  Community search: not run (reading what run {read_found_by}'s search found)"
            if read_found_by
            else f"\nS1  Community search: {len(planned)} of {len(every)} keyword(s), those "
            f"asked longest ago first, {s_cfg['pages_per_keyword']} page(s) each; {resumed} "
            "continue from last run's page, the rest start at page one"
        )
        c1, s2_why, s2_labels = Counter(), Counter(), Counter()
        fits: list[tuple[str, str, int, int]] = []  # keyword, industry, naming it, found
        seen_run: set[str] = set()
        in_a_row = 0
        for i, p in enumerate(planned, 1):
            # A failed keyword `continue`s with no commit, and its retries wait minutes.
            idle(conn)
            if in_a_row >= int(s_cfg["stop_after_failed_in_a_row"]) > 0:
                c1["not_asked"] = len(planned) - i + 1
                say(
                    f"  STOPPED: {in_a_row} keywords in a row failed; the other "
                    f"{c1['not_asked']} not asked (community_search.stop_after_failed_in_a_row)"
                )
                break
            kw = p["keyword"]
            inds = ", ".join(
                f"{_name(cfg, d)}{' (industry word)' if k == 'industry' else ''}"
                for d, k in p["industries"].items()
            )
            head = f"  [{i}/{len(planned)}] {kw!r} - {inds}:"
            stat = hv.QueryStat(
                key=f"{cd.SEARCH_KEY}{kw.lower()}",
                domain=",".join(p["industries"]),
                platform="reddit_search",
                query=kw,
            )
            cursor = cursors.get(kw.lower())
            got_all: list[dict] = []
            failure = None
            pages = 0
            for _page in range(int(s_cfg["pages_per_keyword"])):
                if out.requests["reddit_search"] + 1 > cap["reddit_search"]:
                    failure = "capped"
                    break
                left = cap["reddit_search"] - out.requests["reddit_search"]
                capped_cfg = {
                    **ccfg,
                    "community_search": {**s_cfg, "retries": min(s_cfg["retries"], left - 1)},
                }
                got, nxt, n_req, failure = cd.search_with_retries(
                    runner, kw, cursor, capped_cfg, pacer, sleep=sleep, say=say
                )
                out.requests["reddit_search"] += n_req
                stat.requests += n_req
                if failure:
                    break
                pages += 1
                got_all += got
                cursor = nxt
                if not nxt:
                    break
            if failure == "capped":
                stat.status, stat.detail = "capped", "not run: this run's search cap reached"
                c1["capped"] += 1
                say(f"{head} not run - search cap reached")
                query_rows.append(_row(stat, cursor=cursors.get(kw.lower())))
                continue
            if failure:
                stat.status, stat.detail = "error", f"{failure} after {stat.requests} request(s)"
                c1["failed"] += 1
                in_a_row += 1
                say(f"{head} FAILED - {stat.detail}")
                query_rows.append(_row(stat, cursor=cursors.get(kw.lower())))
                continue
            stat.items = len(got_all)
            batch, n_watched = {}, 0
            for c in got_all:
                name = c["name"].lower()
                if name in watched:
                    n_watched += 1
                    continue
                batch[name] = {"meta": c, "hits": {kw: dict(p["industries"])}}
            n = record_found(conn, batch, run_id, m, ccfg, in_config)
            conn.commit()
            stored_now = stored(conn, batch)
            k_tiers, k_s2 = Counter(), 0
            for name in batch:
                row = stored_now.get(name) or {}
                cts = row.get("counts") or {}
                at_s2 = cts.get("step") in S2_STEPS
                if name not in seen_run:
                    seen_run.add(name)
                    if at_s2:
                        s2_why.update(row.get("reasons") or [])
                    s2_labels.update(cts.get("labels") or [])
                k_tiers[cts.get("tier")] += 1
                k_s2 += at_s2
            # KEYWORD FIT, a report and never a gate: of the communities a keyword found
            # (watched left out), how many name its industry in name, title or
            # description. The first comm-3 run: "fleet management" 12%, "front desk" 32%.
            fit = {}
            for d in p["industries"]:
                if batch:
                    naming = sum(1 for b in batch.values() if m.names_industry(b["meta"], d))
                    fit[d] = {"naming": naming, "found": len(batch)}
                    fits.append((kw, d, naming, len(batch)))
            c1["ok"] += 1
            in_a_row = 0
            c1["communities"] += len(got_all)
            c1["watched"] += n_watched
            c1.update(n)
            query_rows.append(_row(stat, cursor=cursor, pages=pages, fit=fit))
            say(
                f"{head} {stat.requests} req, {len(got_all)} communities"
                f" ({n['new']} new, {n['seen_before']} seen before, {n_watched} watched)"
                f" | S2 set aside {k_s2} | tiers "
                + " ".join(f"{t}:{k_tiers[t]}" for t in (1, 2, 3, 4))
                + "".join(
                    f" | fit {_name(cfg, d)} {f['naming']}/{f['found']}" for d, f in fit.items()
                )
                + (" | last page" if not cursor else "")
            )
        # THE TIERS AFTER EVERY KEYWORD: a community's tier can change as more keywords
        # find it, so it is counted from the table, not at first sighting (the first
        # comm-3 run's log said 122 in tier 1, the table held 141).
        tiers = Counter(
            {
                int(t): n
                for t, n in conn.execute(
                    "SELECT counts->>'tier', count(*) FROM iai_community WHERE platform = %s "
                    "AND last_seen_run = %s AND NOT COALESCE(counts->>'step', '') = ANY(%s) "
                    "GROUP BY 1",
                    (PLATFORM, run_id, list(S2_STEPS)),
                ).fetchall()
                if t
            }
        )
        counts["search"] = {
            **dict(c1),
            "keywords_asked": len(planned),
            "keywords_in_all": len(every),
            "distinct_communities": len(seen_run),
            "s2_reasons": dict(sorted(s2_why.items())),
            "labels": dict(sorted(s2_labels.items())),
            "tiers": {str(t): tiers[t] for t in (1, 2, 3, 4)},
            "tiers_note": "after every keyword of the run, S2 set-asides left out",
            "pacing_wait_seconds": round(pacer.waited),
            "keyword_fit_weakest": [
                {"keyword": k, "industry": d, "naming": a, "found": b}
                for k, d, a, b in _weakest(fits, ccfg)
            ],
        }
        if c1["failed"] and not c1["ok"]:
            broken.append(f"every search failed ({c1['failed']})")
        say(
            f"  searches: {c1['ok']} ok, {c1['failed']} failed, {c1['capped']} capped | "
            f"communities {c1['communities']} ({len(seen_run)} distinct, {c1['new']} new "
            f"to the table, {c1['watched']} watched left out)"
        )
        say(
            "  S2 set aside: "
            + (", ".join(f"{k} {v}" for k, v in sorted(s2_why.items())) or "none")
            + " | labels: "
            + (", ".join(f"{k} {v}" for k, v in sorted(s2_labels.items())) or "none")
        )
        say(
            "  S2 read tiers of the rest: "
            + ", ".join(
                f"{lbl} {tiers[t]}"
                for t, lbl in (
                    (1, "1 AI + industry"),
                    (2, "2 industry only"),
                    (3, "3 AI only"),
                    (4, "4 neither"),
                )
            )
        )
        weak = counts["search"]["keyword_fit_weakest"]
        say(
            f"  keyword fit (share of a keyword's finds that name its industry; weakest "
            f"{len(weak)} with {s_cfg['fit_report_min_found']}+ finds, a report, not a "
            "gate): "
            + (
                ", ".join(
                    f"{w['keyword']!r} {_name(cfg, w['industry'])} "
                    f"{w['naming']}/{w['found']} ({100 * w['naming'] // w['found']}%)"
                    for w in weak
                )
                or "none"
            )
        )
        log.event("community_step", step="search", **counts["search"])

        # ── S3 to S6: the read queue, listings, gates and grades ──
        per = int(r_cfg["pages"])
        limit = min(int(r_cfg["max_per_run"]), cap["reddit_listing"] // max(per, 1))
        if named:
            picked, missing = pick_named(conn, named)
            picked = picked[:limit]
            if missing:
                (say_item or say)(f"  named, not stored: {', '.join(missing)}")
        else:
            picked = pick(conn, ccfg, now, limit, run_id=read_found_by or run_id)
        by_tier = Counter((p["counts"].get("tier") or 4) for p in picked)
        drawn = sum(1 for p in picked if p["counts"].get("picked") == "drawn")
        say(
            f"\nS3  Read queue: {len(picked)} communit(ies) to read"
            + (
                " ("
                + ", ".join(f"tier {t} {by_tier[t]}" for t in sorted(by_tier))
                + (f"; {drawn} drawn at random from tiers {r_cfg['sample_tiers']}" if drawn else "")
                + ")"
                if by_tier
                else " (none: today's listing cap is used up)"
                if limit <= 0
                else " (none due: each found one is read, set aside at S2, in a tier not "
                f"read, or read within {r_cfg['recheck_days']} days)"
            )
            + f", newest page each, up to {per} while its posts span under "
            + f"{r_cfg['more_pages_while_span_under_days']:g} day(s)"
            + (
                ""
                if named or r_cfg["read_backlog"]
                else f"; only what run {read_found_by}'s search found (no search this run)"
                if read_found_by
                else "; only this run's finds, new or found again (earlier finds not read)"
            )
        )
        say("\nS4-S6  Listings: posts, gates, grade")
        c4, reasons, labels_all = Counter(), Counter(), Counter()
        lsince = cd.listing_since(now)
        for i, p in enumerate(picked, 1):
            # A failed listing `continue`s with no commit; a 429 then waits 60 s.
            idle(conn)
            name = p["name"]
            cts = p["counts"]
            stat = hv.QueryStat(
                key=f"{cd.LISTING_KEY}{name}",
                domain=cts.get("tier_industry") or "",
                platform="reddit_listing",
                query=f"r/{name}",
            )
            pacer.wait()
            before = out.requests["reddit_listing"]
            items, provider = hv._run_query(
                runner,
                f"r/{name}",
                stat,
                budget,
                out,
                "reddit_listing",
                cap_note="this run's Reddit listing cap reached",
            )
            query_rows.append(_row(stat))
            subs = (cts.get("meta") or {}).get("subscribers")
            head = (
                f"  [{i}/{len(picked)}] r/{name} (tier {cts.get('tier')}"
                + (f", {_name(cfg, cts.get('tier_industry'))}" if cts.get("tier_industry") else "")
                + (f", {subs:,} members" if isinstance(subs, int) else "")
                + (", drawn" if cts.get("picked") == "drawn" else "")
                + "):"
            )
            # THE ADAPTER'S RETRIES ARE REQUESTS TOO (#854 review, 7), and so is a second
            # page of a busy community (#861): each request past the first waits its
            # turn, so the run stays under `per_minute` on average.
            for _ in range(max(out.requests["reddit_listing"] - before - 1, 0)):
                pacer.wait()
            if stat.status == "error" and provider is False:
                not_readable(conn, name, cts, stat.detail, run_id, named=bool(named))
                c4["not_readable"] += 1
                if named:
                    (say_item or say)(
                        f"{head} not readable ({stat.detail[:120]}); status unchanged "
                        f"({p['status']})"
                    )
                else:
                    reasons["not_readable"] += 1
                    (say_item or say)(f"{head} set aside: not_readable ({stat.detail[:120]})")
                continue
            if items is None or stat.status == "error":
                c4[f"listing_{stat.status}"] += 1
                (say_item or say)(f"{head} not read - {stat.status} {stat.detail}".rstrip())
                continue
            res = cd.evaluate(items, cfg, since=lsince, is_bot=is_bot, now=now) if items else {}
            lc = cd.listing_counts(items, res, ccfg, now)
            # The evidence is REPLACED: the grade is of the listing read now.
            found = {**p["found"], **cd.evidence_of(items, res, ccfg)}
            ev = cd.evidence_counts(found)
            status, on_list, industry, why, labels = cd.classify(
                name,
                ev,
                lc,
                ccfg,
                tier_industry=cts.get("tier_industry") if cts.get("tier") == 1 else None,
                created_utc=(cts.get("meta") or {}).get("created_utc"),
                now=now,
                subscribers=subs if isinstance(subs, int) else None,
            )
            grade = cd.grade_of(status, on_list, why, read=True)
            keep = [
                x
                for x in (cts.get("labels") or [])
                if x not in cd.LISTING_LABELS and x not in cd.RETIRED_LABELS
            ]
            labels = list(dict.fromkeys([*keep, *labels]))  # no label twice
            new_counts = {**cts, "labels": labels, "evidence": ev, "listing": lc}
            line = (
                f"{head} {lc['posts']} posts over {lc['span_days']} days "
                f"({lc['posts_per_week']}/week), AI {lc['ai_posts']} ({lc['ai_share']:.0%}) "
                f"from {ev['ai_authors']} people, junk {lc['junk_posts']}, removed "
                f"{lc['removed_posts']} | AI posts naming {_name(cfg, ev['top_industry'])} "
                f"{ev['top_posts']} ({ev['top_authors']} people, {ev['top_days']} days); "
                f"any post naming {_name(cfg, ev['named_industry'])} {ev['named_posts']}"
            )
            tail = f" [{', '.join(labels)}]" if labels else ""
            labels_all.update(labels)
            if named:
                # A NAMED READ CHANGES NO STATUS: the evidence, counts and labels are
                # stored; the grade the check would now give is printed beside them.
                conn.execute(
                    "UPDATE iai_community SET found = %s, counts = %s, checked_run = %s, "
                    "checked_at = now() WHERE platform = %s AND name = %s",
                    (
                        json.dumps(found),
                        json.dumps({**new_counts, "rechecked": run_id}),
                        run_id,
                        PLATFORM,
                        name,
                    ),
                )
                conn.commit()
                c4["named_read"] += 1
                graded[grade] += 1
                say(
                    f"{line} -> status unchanged ({p['status']}); the check now says "
                    f"{_verdict(cfg, grade, industry, why)}{tail}"
                )
                continue
            conn.execute(
                "UPDATE iai_community SET status = %s, on_list = %s, industry = %s, "
                "reasons = %s, found = %s, counts = %s, checked_run = %s, checked_at = now() "
                "WHERE platform = %s AND name = %s",
                (
                    status,
                    on_list,
                    industry,
                    why,
                    json.dumps(found),
                    json.dumps(audit_kept({**new_counts, "step": "listing"}, status)),
                    run_id,
                    PLATFORM,
                    name,
                ),
            )
            conn.commit()
            graded[grade] += 1
            reasons.update(why)
            (say_item or say)(f"{line} -> {_verdict(cfg, grade, industry, why)}{tail}")
        counts["listings"] = {
            "picked": len(picked),
            "drawn": drawn,
            "by_tier": {str(t): n for t, n in sorted(by_tier.items())},
            "grades": {g: graded[g] for g in GRADES},
            **dict(c4),
            "reasons": dict(sorted(reasons.items())),
            "labels": dict(sorted(labels_all.items())),
        }
        not_read = c4["listing_error"] + c4["listing_capped"]
        say(
            "\nS6  Grades"
            + (" (named read: what the check says now; no status changed)" if named else "")
            + ": "
            + ", ".join(f"{g} {GRADE_WORDS[g]} {graded[g]}" for g in GRADES)
            + (f", not readable {c4['not_readable']}" if c4["not_readable"] else "")
            + (f", not read {not_read}" if not_read else "")
        )
        for k, v in sorted(reasons.items()):
            say(f"    set aside {k:<26} {v}")
        for k, v in sorted(labels_all.items()):
            say(f"    label     {k:<26} {v}")
        log.event("community_step", step="listings", **counts["listings"])
        if picked and not sum(graded.values()) and c4["listing_error"]:
            broken.append(f"every listing read failed ({c4['listing_error']})")
        if not named:
            counts["audit"] = draw_audit(conn, ccfg, run_id, read_found_by or run_id, say)
            log.event("community_step", step="audit", **counts["audit"])
    finally:
        runner.close()
        q = getattr(runner, "quota", None) or {}
        if q:
            counts["quota"] = q
        share.update(counts, requests=dict(out.requests), query_rows=query_rows)
        made = ", ".join(f"{k} {v}" for k, v in out.requests.items() if v) or "none"
        say("\n" + "=" * 64)
        if broken:
            share["failed"] = "; ".join(broken)
        say(
            f"RUN {'FAILED' if sys.exc_info()[0] or broken else 'OK'}  {run_id}  platform reddit"
            + (f"  ({'; '.join(broken)})" if broken else "")
        )
        say(f"  requests   {made}")
        say(f"  quota      remaining {q.get('quota_remaining')}, limit {q.get('quota_limit')}")
        say("  model      none (no model reads Reddit communities): tokens in 0 out 0, cost $0")
        say(
            "  results    "
            + ", ".join(f"{g} {graded[g]}" for g in GRADES)
            + (" (named read, statuses unchanged)" if named else "")
        )
        say(f"  duration   {time.monotonic() - t_start:.0f} s")
        say(f"  record     var/discovery/{run_id}.jsonl")
        say("=" * 64)

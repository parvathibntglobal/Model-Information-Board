"""The lane's only writer: `iai_item` and `iai_run`, and nothing else.

APPEND, THEN LABEL. A harvested item is inserted once; when a later run finds it
again only `last_seen_at`, its domain hints, query keys and engagement change.
The LABEL columns are rewritten by every run and every `--relabel`, because they
are the current rules' answer about a stored item, not evidence.

FILTERED-OUT ROWS ARE DELETED (anooj, 2026-12-05; contract `retention`). Until then
no row was ever deleted. Now, after labelling, `delete_dropped` removes every row
labelled dropped except the stages the contract keeps (dedupe copies, "not
readable"), and returns what it removed so the run can record it: the pages count
filtered-out posts from those records, not from rows that are gone.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from collect.industry_ai.pipeline import Result
from collect.industry_ai.rules import Item, is_low_engagement

_COLUMNS = (
    "id",
    "platform",
    "external_id",
    "url",
    "title",
    "body",
    "created_at",
    "author_id",
    "lang",
    "engagement",
    "link",
    "discovery_ref",
    "domain_hints",
    "query_keys",
    "first_run_id",
    "media_kind",
    "media_text",
    "media_text_from",
    # The post this one replies to (iai-17, 20261209T1200_iai_item_reply_to_flair.sql).
    "reply_to",
    # A Reddit post's flair (iai-17, same migration).
    "flair",
    # What Reddit said about a removed post (20261214T1000_iai_item_removed_by.sql).
    "removed_by",
    # How many X posts one thread joined (#768, 20261215T1500_iai_x_timeline.sql).
    "thread_parts",
)
#: The stored X user ids (#768, same migration): handle -> id, looked up once.
X_ACCOUNT_COLUMNS = ("handle", "user_id", "screen_name", "looked_up_at")
#: Written by `finish_run` (#769, 20261215T1600_iai_run_log.sql): the run's printed log.
#: Checked by `missing_columns`, so a run refuses before any request without it.
RUN_COLUMNS = ("log",)
#: Written by the picture-text reader, never by the upsert (#679 step 3): a re-found
#: post must not bring a cleared picture text back. Checked by `missing_columns`.
OCR_COLUMNS = ("ocr_text", "ocr_confidence", "ocr_status")
#: Written by `write_labels` only, with the other labels (iai-16). Checked by
#: `missing_columns`, so a run before 20261207T1200_iai_item_score_signals.sql refuses
#: before any request rather than failing at the store.
LABEL_COLUMNS = ("score_signals",)
#: What `delete_dropped` keeps of a deleted row (#720 review, 2026-12-07): table
#: `iai_dropped`, written in the statement that deletes. Checked by `missing_columns`.
DROPPED_COLUMNS = (
    "id", "platform", "url", "query_keys", "created_at", "drop_stage", "drop_reason", "arm",
    "pipeline_version", "text_sha256", "first_deleted_at", "last_deleted_at", "times_deleted",
)


def missing_columns(conn) -> list[str]:
    """The `_COLUMNS` this writer stores that `iai_item` does not have, in order,
    then any `iai_dropped` column missing, named `iai_dropped.<column>`.

    A RUN ASKS BEFORE IT SPENDS (#676 review, Parvathi, 2026-11-26). Since #663
    the store comes after the harvest, so a run started against a database
    whose migration has not been applied spent its X, Reddit and Instagram
    requests and then failed on the missing column. The writer ships as code
    and the migration as a file someone runs (CLAUDE.md, #260), so the gap
    reopens with every new column; this checks all of them, not only the
    newest. A missing table is all of them missing.
    """
    have: dict[str, set[str]] = {"iai_item": set(), "iai_dropped": set(),
                                 "iai_x_account": set(), "iai_run": set()}
    for table, column in conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() "
        "AND table_name IN ('iai_item', 'iai_dropped', 'iai_x_account', 'iai_run')"
    ):
        have[table].add(column)
    item_columns = (*_COLUMNS, *OCR_COLUMNS, *LABEL_COLUMNS)
    return ([c for c in item_columns if c not in have["iai_item"]]
            + [f"iai_dropped.{c}" for c in DROPPED_COLUMNS if c not in have["iai_dropped"]]
            + [f"iai_x_account.{c}" for c in X_ACCOUNT_COLUMNS
               if c not in have["iai_x_account"]]
            + [f"iai_run.{c}" for c in RUN_COLUMNS if c not in have["iai_run"]])


def x_accounts(conn) -> dict[str, str]:
    """The stored X user ids, handle lower-cased -> id (#768): read before an AI
    Watch run, so a listed account's timeline costs no lookup."""
    return {h: uid for h, uid in conn.execute("SELECT handle, user_id FROM iai_x_account")}


def save_x_accounts(conn, found: dict[str, tuple[str, str | None]]) -> int:
    """Store the ids a run looked up (`Harvest.x_ids_found`), handle lower-cased. A
    handle already stored keeps its id (it is the account's, and never changes).
    Returns how many were sent."""
    if not found:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO iai_x_account (handle, user_id, screen_name, looked_up_at) "
            "VALUES (%s, %s, %s, now()) ON CONFLICT (handle) DO NOTHING",
            [(h.lower(), uid, name) for h, (uid, name) in sorted(found.items())])
    return len(found)


def start_run(
    conn, run_id: str, *, mode: str, domains: list[str], platforms: list[str], pipeline_version: str
) -> None:
    conn.execute(
        "INSERT INTO iai_run (id, started_at, mode, status, domains, platforms, pipeline_version) "
        "VALUES (%s, %s, %s, 'running', %s, %s, %s)",
        (run_id, datetime.now(UTC), mode, domains, platforms, pipeline_version),
    )


def settle_runs(conn, live_hours: int) -> tuple[int, list[str]]:
    """BEFORE A RUN WRITES (relabel fix 3, #760; anooj: "first - two relabels writing
    the same rows is the only one of these that can corrupt data"). A run record still
    `running` after `live_hours` (`run.live_run_hours`, the job's own limit) belongs to
    a run that died - its process ended without finishing it, as the first iai-19
    relabel did on 2026-12-14 - so it is marked `error`, saying so. A record still
    `running` and younger than that may be a live run: its ids are returned, and the
    caller refuses to start. Returns (records marked, live run ids)."""
    marked = conn.execute(
        "UPDATE iai_run SET status = 'error', finished_at = now(), "
        "detail = coalesce(detail || ' ', '') || 'Still running after ' || %s || "
        "' hours, so its process ended without finishing it; marked by the next run.' "
        "WHERE status = 'running' AND started_at < now() - make_interval(hours => %s)",
        (str(live_hours), live_hours),
    ).rowcount
    live = [r[0] for r in conn.execute(
        "SELECT id FROM iai_run WHERE status = 'running' ORDER BY started_at").fetchall()]
    return marked, live


#: The advisory lock every writing run takes to check for a live run and claim its own
#: record in one step (`claim_run`; #766 review, point 1). Any fixed number; it only
#: has to be the same for every run of this lane.
RUN_LOCK = 74_020_214


def claim_run(conn, run_id: str, *, mode: str, domains: list[str], platforms: list[str],
              pipeline_version: str, live_hours: int) -> tuple[int, list[str]]:
    """CHECK AND CLAIM IN ONE STEP (#766 review, point 1): under a transaction-wide
    advisory lock, close dead runs (`settle_runs`), and when none is live, insert this
    run's `running` record. Two runs starting together cannot both pass, since the
    second waits for the first's commit and then sees its record. Returns (records
    closed, live run ids); with a live run, nothing is inserted and the caller refuses.
    The CALLER COMMITS, which releases the lock."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (RUN_LOCK,))
    marked, live = settle_runs(conn, live_hours)
    if not live:
        start_run(conn, run_id, mode=mode, domains=domains, platforms=platforms,
                  pipeline_version=pipeline_version)
    return marked, live


def finish_run(
    conn,
    run_id: str,
    *,
    status: str,
    requests: dict,
    quota: dict,
    queries: list[dict],
    counts: dict,
    detail: str | None,
    log: str | None = None,
) -> None:
    """Close this run's record, with its printed log (`log`, #769: `iai_run.log`; None
    where the caller kept none). A RECORD THE NEXT RUN ALREADY MARKED DEAD (`settle_runs`)
    keeps that note (#766 review, point 7): a run that outlived `run.live_run_hours`
    and then finished (a laptop run has no job timeout) takes its own status, with its
    detail after the note, so the record still says another run judged it dead."""
    conn.execute(
        "UPDATE iai_run SET finished_at = %s, status = %s, requests = %s, quota = %s, "
        "queries = %s, counts = %s, log = %s, "
        "detail = CASE WHEN status = 'error' AND detail LIKE "
        "'%%marked by the next run%%' THEN detail || ' Then it finished: ' || "
        "coalesce(%s, '') ELSE %s END WHERE id = %s",
        (
            datetime.now(UTC),
            status,
            json.dumps(requests),
            json.dumps(quota),
            json.dumps(queries),
            json.dumps(counts),
            log,
            detail,
            detail,
            run_id,
        ),
    )


def save_log(conn, run_id: str, log: str) -> None:
    """The run's log so far, on its record (#769 review, point 1): written at each stage
    boundary - once the harvest is saved, once the labels are in - so a run cancelled or
    stopped at the job's time limit keeps everything up to its last finished stage.
    `finish_run` writes the whole log at the end. In the caller's transaction."""
    conn.execute("UPDATE iai_run SET log = %s WHERE id = %s", (log, run_id))


#: A ROW STORED FROM A SHAPE THE ADAPTER COULD NOT READ, seen again readable: it
#: has no date and this copy has one, and retention has not cleared it. On
#: 2026-12-04 X moved the post's text and date (collect/adapters/x.py, module
#: docstring) and that day's run stored 3,181 X posts undated, 1,686 with no text
#: and every media kind as "none" or "link". Only the first insert writes those
#: columns, so without this those rows kept their empty text for good; with it the
#: next run that finds the post refills them, and that run's relabel judges the
#: text. Never on a cleared row: a re-found post must not bring its words back.
_STALE = ("(iai_item.text_cleared_at IS NULL AND ("
          "(iai_item.created_at IS NULL AND EXCLUDED.created_at IS NOT NULL) "
          # NO WORDS AT ALL, AND THE NEW COPY HAS SOME (2026-12-14 review): since iai-17
          # an X post takes its date from its id, so an unreadable X payload no longer
          # leaves the date empty, and the date alone stopped marking a stale row.
          "OR (iai_item.title = '' AND iai_item.body = '' "
          "AND (EXCLUDED.title <> '' OR EXCLUDED.body <> ''))))")
#: The columns a stale row takes from the readable copy.
_REFILLED = ("title", "body", "created_at", "lang", "link", "thread_parts")

#: The upsert, one row's worth. Sent for every item in ONE batched `executemany`.
_UPSERT = (
    f"INSERT INTO iai_item ({', '.join(_COLUMNS)}, verdict, drop_stage, drop_reason, "
    "pipeline_version) "
    f"VALUES ({', '.join(f'%({c})s' for c in _COLUMNS)}, 'dropped', 'pending', "
    "'not_labelled', '') "
    "ON CONFLICT (id) DO UPDATE SET "
    "  last_seen_at = now(), engagement = EXCLUDED.engagement, "
    # A row stored before iai-17 learns what it replies to the next time it is seen.
    "  reply_to = coalesce(iai_item.reply_to, EXCLUDED.reply_to), "
    # A subreddit can re-flair a post: the newest flair wins ('' clears it, when the
    # payload says it is empty); a payload without the field changes nothing.
    "  flair = coalesce(EXCLUDED.flair, iai_item.flair), "
    # REMOVED IS REDDIT'S CURRENT ANSWER (#747 review): set when a later read says a
    # post was removed, cleared when Reddit restored it. Only a Reddit read that CARRIES
    # the field answers it: one without it (NULL here) leaves the stored answer.
    "  removed_by = CASE WHEN EXCLUDED.platform = 'reddit' AND EXCLUDED.removed_by "
    "IS NOT NULL THEN EXCLUDED.removed_by ELSE iai_item.removed_by END, "
    "  domain_hints = ARRAY(SELECT DISTINCT unnest(iai_item.domain_hints || "
    "EXCLUDED.domain_hints) ORDER BY 1), "
    "  query_keys = ARRAY(SELECT DISTINCT unnest(iai_item.query_keys || "
    "EXCLUDED.query_keys) ORDER BY 1), "
    + "".join(f"  {c} = CASE WHEN {_STALE} THEN EXCLUDED.{c} ELSE iai_item.{c} END, "
              for c in _REFILLED)
    # A row stored before media was recorded gets it the next time the post is seen;
    # a recorded kind is never overwritten - except on a stale row, where it was
    # read from the shape the adapter could not read.
    + f"  media_kind = CASE WHEN {_STALE} THEN EXCLUDED.media_kind "
    "    ELSE coalesce(iai_item.media_kind, EXCLUDED.media_kind) END, "
    # The text that came with the media (#679 step 1): filled the same way, and NEVER
    # on a row whose text retention cleared - a re-found post must not bring its
    # words back (test_industry_ai_retention.py).
    "  media_text = CASE WHEN iai_item.text_cleared_at IS NOT NULL THEN iai_item.media_text "
    f"    WHEN {_STALE} THEN EXCLUDED.media_text "
    "    ELSE coalesce(iai_item.media_text, EXCLUDED.media_text) END, "
    "  media_text_from = CASE "
    "    WHEN iai_item.text_cleared_at IS NOT NULL THEN iai_item.media_text_from "
    f"    WHEN {_STALE} THEN EXCLUDED.media_text_from "
    "    WHEN iai_item.media_text IS NOT NULL THEN iai_item.media_text_from "
    "    ELSE EXCLUDED.media_text_from END "
    "RETURNING (xmax = 0)"
)


def upsert_items(conn, items: list[Item], *, run_id: str) -> int:
    """Insert new items; for known ones, widen hints and keys and refresh the
    seen time and engagement. Returns how many were new.

    ONE BATCHED `executemany`, NOT A STATEMENT PER ITEM (2026-11-24). The first real
    run, from a GitHub runner to the shared database, stored and labelled one round
    trip per item for over 30 minutes and ran up against the job's 45-minute limit.
    psycopg sends an `executemany` in pipeline mode: the statements go out together
    and the answers come back together, so the time no longer grows with the round
    trip."""
    rows = []
    for it in items:
        rows.append({
            "id": it.id,
            "platform": it.platform,
            "external_id": it.external_id,
            "url": it.url,
            "title": it.title or "",
            "body": it.body or "",
            "created_at": it.created_at,
            "author_id": it.author_id,
            "lang": it.lang,
            "engagement": json.dumps(it.engagement or {}),
            "link": it.link,
            "discovery_ref": it.discovery_ref,
            "domain_hints": sorted(it.domain_hints),
            "query_keys": sorted(it.query_keys),
            "first_run_id": run_id,
            "media_kind": it.media_kind,
            "media_text": it.media_text or None,
            "media_text_from": sorted(it.media_text_from) if it.media_text else None,
            "reply_to": it.reply_to,
            "flair": it.flair,
            "removed_by": it.removed_by,
            "thread_parts": it.thread_parts,
        })
    if not rows:
        return 0
    new = 0
    with conn.cursor() as cur:
        cur.executemany(_UPSERT, rows, returning=True)
        while True:  # one result per row: true where the row was inserted, not updated
            got = cur.fetchone()
            new += bool(got and got[0])
            if not cur.nextset():
                break
    return new


def load_items(conn, *, ai_watch_only: bool = False) -> list[Item]:
    """Every stored item whose text is still held, for labelling: the whole collection
    on a keyword run, AI Watch posts only on `--relabel` and the AI Watch run
    (`ai_watch_only`, below).

    `ai_watch_only` (iai-20, #760): only rows a watch list found. The old keyword
    search's posts are a hidden archive, so they take no part in labelling AI Watch
    posts - above all in dedupe, where an AI Watch post folded into a kept archive
    post vanished from AI Watch as a copy of a post no page shows (27 such on the
    shared database on 2026-12-15).

    A row whose text RETENTION cleared (`text_cleared_at`) is left out: its empty
    text would be re-judged ("no AI term") and the drop counts would shift, so it
    keeps the labels it had. Its counts stay on the page, which reads `iai_item`."""
    out = []
    for r in conn.execute(
        "SELECT id, platform, external_id, url, title, body, created_at, author_id, lang, "
        "engagement, link, discovery_ref, domain_hints, query_keys, first_seen_at, media_kind, "
        "media_text, media_text_from, ocr_text, ocr_confidence, ocr_status, reply_to, flair, "
        "removed_by FROM iai_item WHERE text_cleared_at IS NULL"
        + (f" AND {_WATCH_FOUND}" if ai_watch_only else "")
    ).fetchall():
        out.append(
            Item(
                id=r[0],
                platform=r[1],
                external_id=r[2],
                url=r[3],
                title=r[4],
                body=r[5],
                created_at=r[6],
                author_id=r[7],
                lang=r[8],
                engagement=r[9] or {},
                link=r[10],
                discovery_ref=r[11],
                domain_hints=set(r[12] or []),
                query_keys=set(r[13] or []),
                # The watch window is measured from first sight (pipeline.evaluate).
                first_seen_at=r[14],
                # A relabel judges "too little text to read" exactly as the run did.
                media_kind=r[15],
                # ...and matches terms on the same text (#679 step 1).
                media_text=r[16] or None,
                media_text_from=tuple(r[17] or ()),
                # ...and sets the picture-text shadow flags from the stored read
                # (#679 step 3), so a relabel keeps them. '' (cleared) reads as none.
                ocr_text=r[18] or None,
                ocr_confidence=tuple(r[19] or ()) if r[18] else (),
                ocr_status=r[20],
                # ...and flags a reply whose parent is not stored (iai-17).
                reply_to=r[21],
                flair=r[22],
                # ...and drops a post Reddit removed (20261214T1000).
                removed_by=r[23],
            )
        )
    return out


#: What a later sighting may change on a stored row (store._UPSERT) and the labels
#: read: a refill of a stale row, Reddit's removal and flair, the parent - and
#: engagement, compared only as the `low_engagement` answer (below).
_REFRESHED = ("title", "body", "created_at", "lang", "link", "media_kind", "media_text",
              "removed_by", "flair", "reply_to")


def refreshed_fields(conn, ids: list[str], *, low_engagement_max: int) -> dict[str, tuple]:
    """For `changed_by_read`: those fields of the stored rows among `ids` that still
    have their text.

    ENGAGEMENT AS THE RULE READS IT (#747 re-review, round 4): likes and scores move
    on nearly every sighting (6,273 and 9,550 older posts seen again in two harvests
    on the shared database on 14 Dec, anooj; both undercounts, since `last_seen_at`
    keeps only the latest sighting), so the raw counts would re-judge almost every
    re-seen post. Only whether `rules.is_low_engagement` holds is compared: a post
    quiet when first read (most are, being read off newest pages) is labelled again
    once a later sighting finds it engaged. It is labelled whole, under the rules of
    that run, so after a rules change it takes them before the announced
    `--relabel`; the run log's `changed` count shows how many."""
    if not ids:
        return {}
    return {r[0]: (*r[1:-1], is_low_engagement(r[-1], low_engagement_max))
            for r in conn.execute(
                f"SELECT id, {', '.join(_REFRESHED)}, engagement FROM iai_item "
                "WHERE id = ANY(%s) AND text_cleared_at IS NULL", (ids,))}


def changed_by_read(before: dict[str, tuple], after: dict[str, tuple]) -> set[str]:
    """Rows stored before this run whose labelled fields THIS RUN'S READ changed
    (#747 re-review, point 1): a stale row refilled, a Reddit post removed or
    restored, a new flair, engagement crossing the `low_engagement` line, a parent
    learnt. Not backlog - this run read them - so the run labels them with its new
    posts."""
    return {i for i, v in before.items() if i in after and after[i] != v}


def labels_of(conn, *, ai_watch_only: bool = False) -> dict[str, tuple[str, list[str]]]:
    """The stored verdict and flags of every row with its text: what a harvest run
    compares its new posts against (#747 re-review, point 2), so an older post counts
    as it is shown, not as today's rules would judge it. `ai_watch_only`: as
    `load_items`, only rows a watch list found."""
    return {r[0]: (r[1], list(r[2] or [])) for r in conn.execute(
        "SELECT id, verdict, flags FROM iai_item WHERE text_cleared_at IS NULL"
        + (f" AND {_WATCH_FOUND}" if ai_watch_only else ""))}


def to_label(conn, since) -> set[str]:
    """The ids a harvest run labels (2026-12-14, Parvathi: no filter reads the
    backlog): rows with their text STORED FIRST at or after `since` (the run's start,
    the database's clock), and rows a failed run left pending (saved, never labelled).
    An older post the run found again is not among them: its labels stay as stored,
    and only an announced `--relabel` applies new rules to it - unless this run's own
    read changed what it is (`changed_by_read`, added by the caller)."""
    return {r[0] for r in conn.execute(
        "SELECT id FROM iai_item WHERE text_cleared_at IS NULL "
        "AND (first_seen_at >= %s OR drop_stage = 'pending')", (since,))}


def ocr_status_of(conn, ids: list[str]) -> dict[str, str | None]:
    """Each stored id's `ocr_status` (None = not tried); ids not stored are absent."""
    return dict(conn.execute(
        "SELECT id, ocr_status FROM iai_item WHERE id = ANY(%s)", (ids,)).fetchall())


def write_picture_reads(conn, reads: dict, flags: dict[str, list[str]]) -> int:
    """Store each picture read (collect/industry_ai/ocr.py PictureRead) and add its
    shadow flags to the row's flags. `over_cap` stores the status only. Returns rows."""
    for item_id, read in reads.items():
        has_text = read.status == "ok"
        conn.execute(
            "UPDATE iai_item SET ocr_status = %s, "
            "ocr_text = CASE WHEN %s THEN %s ELSE ocr_text END, "
            "ocr_confidence = CASE WHEN %s THEN %s::smallint[] ELSE ocr_confidence END, "
            "flags = ARRAY(SELECT DISTINCT unnest(flags || %s::text[]) ORDER BY 1) "
            "WHERE id = %s",
            (read.status, has_text, read.text, has_text, list(read.confidence),
             flags.get(item_id, []), item_id))
    return len(reads)


def clear_picture_text(conn, retention: dict, *, now: datetime | None = None) -> int:
    """Empty `ocr_text` (and its confidences) on every row first stored more than
    `clear_text_after_days` ago, WHATEVER ITS LABEL (CLAUDE.md fourth exception,
    condition 3; #683): picture text is somebody's words. '' where there was text,
    so "cleared" stays distinct from "not read" (NULL, rule 6). Returns how many."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=int(retention["clear_text_after_days"]))
    due = [r[0] for r in conn.execute(
        "SELECT id FROM iai_item WHERE ocr_text <> '' AND first_seen_at < %s", (cutoff,)
    ).fetchall()]
    if due:
        conn.execute("UPDATE iai_item SET ocr_text = '', ocr_confidence = '{}' "
                     "WHERE id = ANY(%s)", (due,))
    return len(due)


#: Which rows `retention` clears, besides age and "not cleared yet". One string,
#: read by `clear_text` and by Admin's "due at the next run" count
#: (judge/industry_ai/view.py industry_ai_admin), so the two cannot disagree.
#: Parameters: %(dropped)s, %(unread)s, %(kept)s.
RETENTION_DUE = (
    "(%(dropped)s AND verdict = 'dropped' "
    " AND (drop_stage IS DISTINCT FROM 'unread' OR %(unread)s)) "
    "OR (verdict = 'kept' AND domains && %(kept)s::text[])"
)


def clear_text(conn, retention: dict, *, now: datetime | None = None) -> int:
    """Empty the title and body of every row `retention` says is due; return how many.

    Due: first stored more than `clear_text_after_days` ago, text not cleared yet,
    and either dropped (when `retention.dropped`) or kept under one of
    `retention.kept_domains`. A "not readable" row (`drop_stage = 'unread'`) is a
    dropped row too, and is cleared only when `retention.unread` says so (#676
    review): the media plan's next step reads its alt or quoted text again. The
    ROW stays - id, platform, dates, verdict, reason,
    labels, flags - because the page's counts are counted from it. Run after
    labelling, so a row is cleared with the labels its text earned.
    """
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=int(retention["clear_text_after_days"]))
    # WHICH ROWS, THEN THE WRITE: a SELECT that READS first_seen_at, verdict and
    # domains, and an UPDATE that writes only what it writes. One UPDATE with
    # that WHERE read to scripts/audit_columns.py as a WRITE of first_seen_at,
    # which the database sets and no code does (contract/column_states.yaml).
    due = [r[0] for r in conn.execute(
        "SELECT id FROM iai_item "
        "WHERE text_cleared_at IS NULL AND first_seen_at < %(cutoff)s "
        f"AND ({RETENTION_DUE})",
        {"cutoff": cutoff, "dropped": bool(retention["dropped"]),
         "unread": bool(retention["unread"]), "kept": list(retention["kept_domains"])},
    ).fetchall()]
    if due:
        # The text that came with the media is someone's words too (an alt text, a
        # quoted post): cleared with the title and body (#679 step 1). '' where there
        # was text, so "cleared" stays distinct from "none found" (NULL, rule 6).
        conn.execute(
            "UPDATE iai_item SET title = '', body = '', "
            "media_text = CASE WHEN media_text IS NULL THEN NULL ELSE '' END, "
            "text_cleared_at = %s WHERE id = ANY(%s)", (now, due))
    return len(due)


#: Which population a row is in, as judge/industry_ai/view.py's KEYWORD_ARM and
#: WATCH_ARM decide it (collect never imports judge, so the predicate is written here
#: too; tests/test_industry_ai_keep_only_kept.py pins the two together). `watch`: a
#: watch list found it, whatever else did (iai-20); `keyword`: only keyword queries
#: did (the old keyword search's archive); `none`: no query key at all.
_WATCH_FOUND = "EXISTS (SELECT 1 FROM unnest(query_keys) AS qk WHERE left(qk, 6) = 'watch:')"
ARM_OF_ROW = (
    f"CASE WHEN {_WATCH_FOUND} THEN 'watch' "
    "WHEN cardinality(query_keys) > 0 THEN 'keyword' ELSE 'none' END"
)


def delete_dropped(conn, retention: dict) -> dict[str, dict[str, int]] | None:
    """Delete every row labelled dropped whose stage the contract does not keep
    (`retention.delete_dropped`, `keep_dropped_stages`; anooj 2026-12-05). Returns
    what went, as {agent: {"stage:reason": n}}, for the run's counts; None when
    `delete_dropped` is false, so "deleted nothing" and "deletes nothing" differ
    (rule 6).

    A row saved but not labelled (`pending`, #663) is never deleted: nobody judged
    it. Run AFTER the labels are written (they decide what goes) and after the
    picture text is read (it reads this run's not-readable rows).

    EVERY DELETED ROW LEAVES A ROW IN `iai_dropped`, WITHOUT ITS TEXT (#720 review,
    Parvathi, 2026-12-07), in the same statement, so no row can go unrecorded: what
    it was dropped for, the queries that found it, and a sha256 of its text. A post
    deleted again updates its row. The text hash is NULL when retention had already
    cleared the text: a hash of nothing would match every cleared post (rule 6)."""
    if not retention["delete_dropped"]:
        return None
    rows = conn.execute(
        "WITH gone AS ("
        "  DELETE FROM iai_item WHERE verdict = 'dropped' AND drop_stage IS NOT NULL "
        "  AND drop_stage <> 'pending' AND NOT (drop_stage = ANY(%(keep)s::text[])) "
        "  RETURNING id, platform, url, query_keys, created_at, drop_stage, drop_reason, "
        f"  {ARM_OF_ROW} AS arm, pipeline_version, "
        "  CASE WHEN title = '' AND body = '' THEN NULL ELSE encode(sha256(convert_to("
        "    title || E'\\n' || body, 'UTF8')), 'hex') END AS text_sha256"
        ") "
        "INSERT INTO iai_dropped AS d (id, platform, url, query_keys, created_at, drop_stage, "
        "  drop_reason, arm, pipeline_version, text_sha256, first_deleted_at, last_deleted_at) "
        "SELECT id, platform, url, query_keys, created_at, drop_stage, drop_reason, arm, "
        "  pipeline_version, text_sha256, now(), now() FROM gone "
        "ON CONFLICT (id) DO UPDATE SET platform = EXCLUDED.platform, url = EXCLUDED.url, "
        "  query_keys = EXCLUDED.query_keys, created_at = EXCLUDED.created_at, "
        "  drop_stage = EXCLUDED.drop_stage, drop_reason = EXCLUDED.drop_reason, "
        "  arm = EXCLUDED.arm, pipeline_version = EXCLUDED.pipeline_version, "
        "  text_sha256 = EXCLUDED.text_sha256, last_deleted_at = EXCLUDED.last_deleted_at, "
        "  times_deleted = d.times_deleted + 1 "
        "RETURNING drop_stage, drop_reason, arm",
        {"keep": list(retention["keep_dropped_stages"])},
    ).fetchall()
    out: dict[str, dict[str, int]] = {}
    for stage, reason, arm in rows:
        by = out.setdefault(arm, {})
        key = f"{stage}:{reason}"
        by[key] = by.get(key, 0) + 1
    return {arm: dict(sorted(by.items())) for arm, by in sorted(out.items())}


def write_labels(conn, results: dict[str, Result], *, pipeline_version: str) -> int:
    """The rules' current answer for every item. Returns the items labelled.

    One batched `executemany`, like `upsert_items` (2026-11-24): `--relabel` labels
    the whole collection, so a round trip per item would grow with everything stored.
    A harvest run passes only its new posts (2026-12-14).

    ONLY A ROW WHOSE LABELS CHANGED IS WRITTEN (2026-12-13): the UPDATE compares the new
    labels with the stored ones and skips an identical row, so a run that changes a few
    hundred labels no longer rewrites every stored row (134,540 rows with text on the
    shared database's AI Watch run of 2026-12-13). `labelled_at` therefore moves only
    when a label did (no reader relies on it moving every run)."""
    now = datetime.now(UTC)
    params = [
        (
            r.verdict,
            r.stage,
            r.reason,
            r.flags,
            r.domains,
            r.groups,
            json.dumps(r.matched_terms),
            r.ai_terms,
            r.content_type,
            r.matched_pattern,
            r.stage_guess,
            r.canonical_of,
            r.share_count,
            r.canonical_url,
            r.score_signals,
            pipeline_version,
            now,
            item_id,
        )
        for item_id, r in results.items()
    ]
    if params:
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE iai_item SET verdict = %s, drop_stage = %s, drop_reason = %s, "
                "flags = %s, domains = %s, groups = %s, matched_terms = %s, ai_terms = %s, "
                "content_type = %s, matched_pattern = %s, stage_guess = %s, "
                "canonical_of = %s, share_count = %s, canonical_url = %s, "
                "score_signals = %s, pipeline_version = %s, labelled_at = %s WHERE id = %s "
                "AND (verdict, drop_stage, drop_reason, flags, domains, groups, matched_terms, "
                "ai_terms, content_type, matched_pattern, stage_guess, canonical_of, "
                "share_count, canonical_url, score_signals, pipeline_version) "
                "IS DISTINCT FROM (%s::text, %s::text, %s::text, %s::text[], %s::text[], "
                "%s::text[], %s::jsonb, %s::text[], %s::text, %s::text, %s::text, %s::text, "
                "%s::int, %s::text, %s::text[], %s::text)",
                [(*p, *p[:16]) for p in params],
            )
    return len(params)

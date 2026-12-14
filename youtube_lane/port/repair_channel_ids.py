"""Repair channel ids stored by the team's page-fetch resolver (team defect #22). OURS.

    .venv/Scripts/python.exe port/repair_channel_ids.py            # dry run: plan only
    .venv/Scripts/python.exe port/repair_channel_ids.py --apply    # one transaction

anooj, 2026-12-11 ("Yes please"): repair the channel rows whose stored id does
not exist, by looking the channel up by its handle through RapidAPI; repair
only, no deletes.

1. Which ids are wrong: every stored UC id is asked of the official API
   (channels.list id=, 50 per call, 1 quota unit each; the backup source,
   read-only). An id it does not return is wrong.
2. Where the handle comes from: the channel row's own `handle`, else the
   `/@handle` in its videos' raw_payload channel_url (only when all of them
   name one handle). When both exist and differ, the row is skipped.
3. The real id: src/services/channel_id_resolver.py (PORT FIX #22), i.e.
   RapidAPI /channel/about with forUsername, accepted only when the answer's
   channelHandle is the handle asked for.
4. The change, per row:
   - rename: the real id is not stored yet, so channels.yt_channel_id is
     updated in place. videos, channel_history_run_items and
     channel_history_metrics_cache follow by ON UPDATE CASCADE.
   - merge: the real id is already a channel row, so the wrong row's videos
     and channel-history items are moved to it (and its metrics-cache row,
     when the real id has none). The wrong row itself is LEFT, now with no
     references, and listed for a person to decide.
   Only ids change: `handle` is not filled in, because one stored handle was
   itself on the wrong row (first apply, 2026-12-11: the row holding
   @statquest has a video linking to @ColeMedin; idx_channels_lower_handle
   refused the fill and the transaction rolled back).
   A row with no handle anywhere is left and listed.
   Every reference table outside those (keyword_channel_targets,
   credibility_review_queue, recommendations, subscription_actions,
   channel_handle_conflicts, monitoring_jobs) is checked first; a wrong id
   referenced there stops the run, since this script does not move them.

The plan and result are written to var/repair_channel_ids/<UTC time>.json.

    .venv/Scripts/python.exe port/repair_channel_ids.py --videos [--apply]

Second step, same defect in a form the existence check cannot see: the first
UC-shaped string on a page is sometimes a REAL channel's id, just not this
channel's. After step 1 (2026-12-11), 26 SUBSCRIPTION videos sat under
Fireship or Lenny's Podcast although the official API names 11 other
channels. For every SUBSCRIPTION video, the stored channel is compared with
the official API's videos.list snippet.channelId (50 per call, 1 unit each).
A true channel that is not stored is created as the subscriptions collector
creates one, through the team's PostgresStorage.upsert_channel with the id
only and is_subscribed=True (its own connection, before the moves). The
videos are then moved in one transaction.

    .venv/Scripts/python.exe port/repair_channel_ids.py --delete-orphans [--apply]

Third step (anooj, 2026-12-11: "yes delete them"): channel rows whose id the
official API does not know AND that nothing references are deleted. Every
referencing table is counted again first, including the two whose rows a
channel delete would cascade away (keyword_channel_targets,
credibility_review_queue); a row with any reference is kept and listed. The
deleted rows are written whole to var/repair_channel_ids/ before the delete.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import src.services.yt_rapidapi_call_logger  # noqa: E402,F401  (one rapidapi_call_log row per call, as in the server)
from src.services.channel_id_resolver import ChannelIdResolver  # noqa: E402

OFFICIAL = "https://www.googleapis.com/youtube/v3/channels"
NOT_MOVED = [
    ("keyword_channel_targets", "yt_channel_id"),
    ("credibility_review_queue", "yt_channel_id"),
    ("recommendations", "yt_channel_id"),
    ("subscription_actions", "channel_id"),
    ("channel_handle_conflicts", "yt_channel_id"),
    ("channel_handle_conflicts", "keeper_channel_id"),
]


def _wrong_ids(conn) -> tuple[list[str], int]:
    key = os.environ["YOUTUBE_API_KEY"]
    ids = [
        r[0]
        for r in conn.execute("select yt_channel_id from channels where yt_channel_id like 'UC%'")
    ]
    found: set[str] = set()
    for i in range(0, len(ids), 50):
        r = httpx.get(
            OFFICIAL,
            params={"part": "id", "id": ",".join(ids[i : i + 50]), "key": key, "maxResults": 50},
            timeout=30,
        )
        r.raise_for_status()
        found |= {it["id"] for it in r.json().get("items", [])}
    if ids and not found:
        raise SystemExit(
            "official API returned none of the stored ids: treating that as a broken check, "
            "not as 'all wrong'"
        )
    return sorted(set(ids) - found), len(ids)


def _handle_of(conn, bad: str) -> tuple[str | None, str]:
    row_handle = conn.execute(
        "select handle from channels where yt_channel_id=%s", (bad,)
    ).fetchone()[0]
    urls = {
        u
        for (u,) in conn.execute(
            "select distinct raw_payload->>'channel_url' from videos where yt_channel_id=%s "
            "and raw_payload->>'channel_url' like '%%/@%%'",
            (bad,),
        )
    }
    url_handles = {"@" + u.split("/@", 1)[1].split("/")[0].split("?")[0] for u in urls}
    if len(url_handles) > 1:
        return None, f"videos name {len(url_handles)} handles"
    url_handle = next(iter(url_handles), None)
    if row_handle and url_handle and row_handle.casefold() != url_handle.casefold():
        return None, f"row handle {row_handle} differs from video link {url_handle}"
    if row_handle:
        return row_handle, "row"
    if url_handle:
        return url_handle, "video link"
    return None, "no handle on the row or in its videos"


def repair_video_channels(apply: bool) -> None:
    from src.storage import PostgresStorage

    key = os.environ["YOUTUBE_API_KEY"]
    url = os.environ["POSTGRES_URL"]
    with psycopg.connect(url) as conn:
        stored = dict(
            conn.execute(
                "select yt_video_id, yt_channel_id from videos where feed_type='SUBSCRIPTION'"
            ).fetchall()
        )
        ids = list(stored)
        official: dict[str, tuple[str, str]] = {}
        for i in range(0, len(ids), 50):
            r = httpx.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={
                    "part": "snippet",
                    "id": ",".join(ids[i : i + 50]),
                    "key": key,
                    "maxResults": 50,
                },
                timeout=30,
            )
            r.raise_for_status()
            official |= {
                it["id"]: (it["snippet"]["channelId"], it["snippet"]["channelTitle"])
                for it in r.json().get("items", [])
            }
        if ids and not official:
            raise SystemExit(
                "official API returned none of the videos: a broken check, not an answer; "
                "nothing changed"
            )
        moves = [
            {"video": v, "from": stored[v], "to": official[v][0], "to_title": official[v][1]}
            for v in ids
            if v in official and official[v][0] != stored[v]
        ]
        new_channels = sorted(
            {m["to"] for m in moves}
            - {
                c
                for (c,) in conn.execute(
                    "select yt_channel_id from channels where yt_channel_id = any(%s)",
                    ([m["to"] for m in moves],),
                )
            }
        )
        print(
            f"SUBSCRIPTION videos {len(ids)}; official API returned {len(official)}; "
            f"under the wrong channel {len(moves)}; "
            f"true channels {len({m['to'] for m in moves})}, "
            f"of which not stored {len(new_channels)}"
        )
        if apply and moves:
            storage = PostgresStorage(url)
            for c in new_channels:
                storage.upsert_channel(
                    yt_channel_id=c,
                    name=None,
                    canonical_url=None,
                    handle=None,
                    subscriber_text=None,
                    is_subscribed=True,
                )
            with conn.transaction():
                for m in moves:
                    conn.execute(
                        "update videos set yt_channel_id=%s where yt_video_id=%s "
                        "and yt_channel_id=%s",
                        (m["to"], m["video"], m["from"]),
                    )
                still = conn.execute(
                    "select count(*) from videos v where v.yt_video_id = any(%s) "
                    "and v.yt_channel_id <> all(%s)",
                    ([m["video"] for m in moves], [m["to"] for m in moves]),
                ).fetchone()[0]
                if still:
                    raise SystemExit(
                        f"{still} videos did not move; rolled back (the channel rows created stay)"
                    )
            print(
                f"created {len(new_channels)} channel rows; "
                f"moved {len(moves)} videos in one transaction"
            )
    out = ROOT / "var" / "repair_channel_ids"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (out / f"{stamp}-videos{'-applied' if apply else '-dry-run'}.json").write_text(
        json.dumps({"new_channels": new_channels, "moves": moves}, indent=1, ensure_ascii=False),
        encoding="utf-8",
    )


ALL_REFS = NOT_MOVED + [
    ("videos", "yt_channel_id"),
    ("channel_history_run_items", "yt_channel_id"),
    ("channel_history_metrics_cache", "yt_channel_id"),
]


def delete_orphans(apply: bool) -> None:
    with psycopg.connect(os.environ["POSTGRES_URL"]) as conn:
        bad_ids, n_stored = _wrong_ids(conn)
        orphans, kept = [], []
        for bad in bad_ids:
            refs = {
                f"{t}.{c}": conn.execute(
                    f"select count(*) from {t} where {c}=%s", (bad,)
                ).fetchone()[0]
                for t, c in ALL_REFS
            }
            refs["monitoring_jobs.channel_ids"] = conn.execute(
                "select count(*) from monitoring_jobs where channel_ids::text like %s",
                (f"%{bad}%",),
            ).fetchone()[0]
            (kept if any(refs.values()) else orphans).append(
                (bad, {k: v for k, v in refs.items() if v})
            )
        print(
            f"stored ids {n_stored}; not found by the official API {len(bad_ids)}; "
            f"with no reference {len(orphans)}; kept {len(kept)}"
        )
        for bad, refs in kept:
            print(f"  kept {bad} {refs}")
        if not (apply and orphans):
            return
        ids = [b for b, _ in orphans]
        with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            rows = cur.execute(
                "select * from channels where yt_channel_id = any(%s)", (ids,)
            ).fetchall()
        out = ROOT / "var" / "repair_channel_ids"
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        (out / f"{stamp}-deleted-channels.json").write_text(
            json.dumps(rows, indent=1, default=str), encoding="utf-8"
        )
        with conn.transaction():
            n = conn.execute("delete from channels where yt_channel_id = any(%s)", (ids,)).rowcount
            if n != len(ids):
                raise SystemExit(f"deleted {n}, expected {len(ids)}; rolled back")
        print(
            f"deleted {n} channel rows in one transaction; their rows are in "
            f"var/repair_channel_ids/{stamp}-deleted-channels.json"
        )


def main() -> None:
    apply = "--apply" in sys.argv[1:]
    if "--delete-orphans" in sys.argv[1:]:
        sys.stdout.reconfigure(encoding="utf-8")
        delete_orphans(apply)
        return
    if "--videos" in sys.argv[1:]:
        sys.stdout.reconfigure(encoding="utf-8")
        repair_video_channels(apply)
        return
    sys.stdout.reconfigure(encoding="utf-8")
    resolver = ChannelIdResolver()
    plan: list[dict] = []
    renamed_to: set[str] = set()
    with psycopg.connect(os.environ["POSTGRES_URL"]) as conn:
        bad_ids, n_stored = _wrong_ids(conn)
        print(f"stored UC ids {n_stored}; not found by the official API {len(bad_ids)}")
        for bad in bad_ids:
            for t, c in NOT_MOVED:
                n = conn.execute(f"select count(*) from {t} where {c}=%s", (bad,)).fetchone()[0]
                if n:
                    raise SystemExit(
                        f"{bad} is referenced by {t}.{c} ({n} rows), "
                        f"which this script does not move; nothing changed"
                    )
            if conn.execute(
                "select count(*) from monitoring_jobs where channel_ids::text like %s",
                (f"%{bad}%",),
            ).fetchone()[0]:
                raise SystemExit(
                    f"{bad} is referenced by monitoring_jobs.channel_ids; nothing changed"
                )
            n_videos = conn.execute(
                "select count(*) from videos where yt_channel_id=%s", (bad,)
            ).fetchone()[0]
            handle, source = _handle_of(conn, bad)
            item = {"bad_id": bad, "videos": n_videos, "handle": handle, "handle_source": source}
            if not handle:
                item["action"] = "left"
            else:
                real = resolver.resolve_uc_from_identifier(handle)
                item["real_id"] = real
                if not real:
                    item["action"] = "left"
                    item["handle_source"] += "; RapidAPI gave no matching channel"
                elif (
                    real in renamed_to
                    or conn.execute(
                        "select 1 from channels where yt_channel_id=%s", (real,)
                    ).fetchone()
                ):
                    # stored already, or an earlier wrong id in this plan is renamed to it
                    # (two wrong ids for one channel: first apply, 2026-12-11)
                    item["action"] = "merge"
                else:
                    item["action"] = "rename"
                    renamed_to.add(real)
            plan.append(item)

        for a in ("rename", "merge", "left"):
            rows = [p for p in plan if p["action"] == a]
            print(f"{a}: {len(rows)} rows, {sum(p['videos'] for p in rows)} videos")
            if a == "left":
                for p in rows:
                    print(f"  left {p['bad_id']} videos={p['videos']} ({p['handle_source']})")

        if apply:
            with conn.transaction():
                for p in plan:
                    bad, real = p["bad_id"], p.get("real_id")
                    if p["action"] == "rename":
                        conn.execute(
                            "update channels set yt_channel_id=%s, updated_at=now() "
                            "where yt_channel_id=%s",
                            (real, bad),
                        )
                    elif p["action"] == "merge":
                        conn.execute(
                            "update videos set yt_channel_id=%s where yt_channel_id=%s", (real, bad)
                        )
                        conn.execute(
                            "update channel_history_run_items set yt_channel_id=%s "
                            "where yt_channel_id=%s",
                            (real, bad),
                        )
                        if not conn.execute(
                            "select 1 from channel_history_metrics_cache where yt_channel_id=%s",
                            (real,),
                        ).fetchone():
                            conn.execute(
                                "update channel_history_metrics_cache set yt_channel_id=%s "
                                "where yt_channel_id=%s",
                                (real, bad),
                            )
                left_videos = conn.execute(
                    "select count(*) from videos where yt_channel_id = any(%s)",
                    ([p["bad_id"] for p in plan if p["action"] != "left"],),
                ).fetchone()[0]
                if left_videos:
                    raise SystemExit(
                        f"{left_videos} videos still point at a repaired wrong id; rolled back"
                    )
            print("applied in one transaction")

    out = ROOT / "var" / "repair_channel_ids"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = out / f"{stamp}{'-applied' if apply else '-dry-run'}.json"
    path.write_text(json.dumps(plan, indent=1), encoding="utf-8")
    print(f"plan written to {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

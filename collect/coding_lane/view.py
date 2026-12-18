"""Stored posts in the order the contract sets (`order:` in contract/coding_lane.yaml).

THE ORDER IS A GROUP, THEN A DATE, AND NO SCORE (anooj, 2026-12-11: "order file
named posts first"). A post that names an instruction or setup file (a `strong`
term) is in `names_a_file`; one filed only by a general word beside a platform
name is in `general_term_with_platform`. Groups follow `order.groups`; within a
group, newest first by the platform's own date, and a post with no date last,
shown as "date unknown" (rule 6), never given the fetch time.

Within a group, platforms in `order.listed_last` (Bluesky, then GitHub) come after
every other post, in that list's order (anooj, 2026-12-11), then the date decides.

The words `order_words` returns say this to whoever reads the listing (rule 3: the
reader is told what the order rewards).
"""

from __future__ import annotations

from datetime import datetime

from collect.coding_lane.config import ORDER_GROUPS, Config

#: The second group's title. The first group's is the topic's own
#: (`topics.<key>.strong_heading`): for `agent_instructions` it is "Names an
#: instruction or setup file", and a second topic's strong terms are not files.
GENERAL_TITLE = "Filed by a general word beside a tool name"
#: The same group for a topic with `beside_ai` terms, which also file beside an AI word.
GENERAL_TITLE_AI = "Filed by a general word beside a tool name or an AI word"


def _general_title(cfg: Config, topic: str) -> str:
    return GENERAL_TITLE_AI if cfg.topics[topic].beside_ai else GENERAL_TITLE


def group_titles(cfg: Config, topic: str) -> dict[str, str]:
    """Each group's heading for one topic's listing."""
    titles = {"names_a_file": cfg.topics[topic].strong_heading,
              "general_term_with_platform": _general_title(cfg, topic)}
    assert set(titles) == set(ORDER_GROUPS)
    return titles


def order_words(cfg: Config, topic: str) -> str:
    """The order in words, from the contract, for the top of every listing."""
    t = cfg.topics[topic]
    last = ", then ".join(cfg.order["listed_last"])
    return (
        f"Posts in the group \"{t.strong_heading}\" ({', '.join(t.strong[:3])}...) come "
        f"first; posts filed only by a general word ({', '.join(t.with_platform[:3])}...) "
        + ("beside a tool name or an AI word" if t.beside_ai else "beside a tool name")
        + " come after. Within each group, long-form posts come first"
        + (f", then {last}" if last else "")
        + "; within that, newest first, and a post whose platform gave no date comes last. "
        "Nothing else moves a post."
    )


def group_of(strong_terms) -> str:
    return "names_a_file" if strong_terms else "general_term_with_platform"


def _tier(platform: str, cfg: Config) -> int:
    """0 for a platform not in `order.listed_last`, else 1 + its position there."""
    last = cfg.order["listed_last"]
    return last.index(platform) + 1 if platform in last else 0


def sort_key(row: dict, cfg: Config) -> tuple:
    """The contract's order as a key: group position, then undated last, then newest."""
    if cfg.order["within_group"] != "newest_first":  # config.py refuses any other
        raise ValueError(f"no order {cfg.order['within_group']!r}")
    when: datetime | None = row["created_at"]
    return (
        cfg.order["groups"].index(group_of(row["strong_terms"])),
        _tier(row["platform"], cfg),
        when is None,
        -(when.timestamp()) if when else 0.0,
        row["id"],
    )


def ordered(conn, cfg: Config, *, topic: str) -> list[dict]:
    """Every stored post of `topic`, in the contract's order, each with its `group`."""
    cur = conn.execute(
        "SELECT id, platform, url, link, title, body, body_source, created_at, words, "
        "flags, signals, strong_terms, general_terms, coding_platforms, query_keys, "
        "engagement, pipeline_version FROM coding_item WHERE topic = %s",
        (topic,),
    )
    names = [d.name for d in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    for r in rows:
        r["group"] = group_of(r["strong_terms"])
    return sorted(rows, key=lambda r: sort_key(r, cfg))

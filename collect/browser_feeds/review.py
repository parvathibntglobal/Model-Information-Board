"""What a PERSON may do by hand to steer the feed, after each session.

Three lists, from the relevance labels already on the session records:

- posts to bookmark or like: this session's posts in `review.bookmark_tiers`;
- posts to mark "Not interested in this post": this session's posts in
  `review.not_interested_tiers`, never an ad;
- accounts to follow or unfollow, counted across EVERY kept session of the
  platform, each with the number of posts it was judged on.

The tool acts on none of it. The page is opened in the trial account's own
Chrome (`hand`), a person decides each item, and `acted` records what they
did, so the trend can be read against it.

The page carries links, accounts and labels only, never a post's words, so it
outlives the 30-day clearing of the text with nothing to clear.

An account is the thing a person follows: `@handle` on X (compared without
case, as X compares handles), `r/name` on Reddit. Accounts are matched against
the seed list, which IS the list of accounts followed.
"""

from __future__ import annotations

import html
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds import guard, sample, verdicts
from collect.browser_feeds.config import Config, Platform
from collect.browser_feeds.state import (
    StateError,
    person_note,
    session_record_paths,
    write_session_file,
)

RELEVANT = ("1", "2")


def account_of(platform: str, post: dict) -> str | None:
    """The followable account behind a post, folded the way the platform folds it."""
    if platform == "x":
        return f"@{post['author'].lower()}" if post.get("author") else None
    if platform == "reddit":
        return post["community"].lower() if post.get("community") else None
    if platform == "dailydev":
        # A source or squad is followed as such; a person by @username.
        if post.get("community"):
            return post["community"].lower()
        return f"@{post['author'].lower()}" if post.get("author") else None
    if platform == "substack":
        # A post's publication, by its address, as the seed list names it; a
        # note's or a chat's writer by @handle.
        if post.get("community"):
            return post["community"].lower()
        return f"@{post['author'].lower()}" if post.get("author") else None
    if platform == "github":
        # The person, or a repository's owner, by @login (the seed list's form).
        return f"@{post['author'].lower()}" if post.get("author") else None
    raise StateError(f"no account rule for {platform!r}")


def followed(plat: Platform) -> set[str]:
    return {a.lower() for a in guard.seed_accounts(plat) or []}


def records(root: Path, platform: str) -> list[dict[str, Any]]:
    """Every kept session of the platform that carries labels, oldest first."""
    out = []
    for p in session_record_paths(root, platform):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("platform") == platform and rec.get("relevance"):
            out.append(rec)
    return out


@dataclass
class AccountTally:
    account: str
    posts: int = 0
    tiers: Counter = field(default_factory=Counter)
    sessions: set = field(default_factory=set)
    example: str | None = None  # the link of its best-tier post, for a person to look at

    @property
    def relevant(self) -> int:
        return sum(self.tiers[t] for t in RELEVANT)


def tally(platform: str, recs: list[dict[str, Any]]) -> dict[str, AccountTally]:
    """Per account: posts shown, by tier. Ads are left out: an advertiser is not
    an account the feed chose for us, and following one steers nothing."""
    out: dict[str, AccountTally] = {}
    order = {"1": 0, "2": 1, "3": 2, "0": 3}
    best: dict[str, int] = {}
    for rec in recs:
        for post in rec["posts"]:
            tier = post.get("relevance", {}).get("tier")
            if tier in (None, "ad", "filtered"):
                continue
            acct = account_of(platform, post)
            if acct is None:
                continue
            t = out.setdefault(acct, AccountTally(acct))
            t.posts += 1
            t.tiers[tier] += 1
            t.sessions.add(rec["session_id"])
            if order.get(tier, 9) < best.get(acct, 99):
                best[acct] = order.get(tier, 9)
                t.example = post["url"]
    return out


def _trend_rows(root: Path, platform: str) -> list[dict[str, Any]]:
    from collect.browser_feeds import trend  # trend reads this module's records

    return trend.rows(root, platform)


def _trend_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return '<p class="none">No labelled session yet.</p>'
    tiers = ("1", "2", "3", "0", "maker")
    body = []
    for i, r in enumerate(rows):
        n = r["organic"]
        s = r["sample"]
        s_txt = "-" if s is None else f"{s['useful']} of {s['judged']} judged ({s['drawn']} drawn)"
        a = r["acted_before"]
        done = (
            "first session"
            if i == 0
            else "nothing recorded"
            if a is None
            else ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in a.items())
        )
        body.append(
            f"<tr><td>{_e(r['session_id'])}{'' if r['same_labels_as_newest'] else ' *'}</td>"
            f"<td class='n'>{n}</td>"
            + "".join(f"<td class='n'>{r['tiers'][t]} of {n}</td>" for t in tiers)
            + f"<td class='n'>{'-' if r['followed'] is None else r['followed']}</td>"
            f"<td>{_e(s_txt)}</td>"
            f"<td>{_e(done)}</td></tr>"
        )
    return (
        "<table><tr><th>session</th><th>organic</th><th>tier 1</th><th>tier 2</th>"
        "<th>tier 3</th><th>tier 0</th><th>maker</th><th>follows</th><th>sample: useful</th>"
        f"<th>done by hand after the session before</th></tr>{''.join(body)}</table>"
    )


def _picture_cell(pic: dict | None) -> str | None:
    """What reading the post's first picture gave, in a few words; no words of it."""
    if pic is None:
        return None
    size = f" ({pic['size']})" if pic.get("size") else ""
    wb = pic.get("would_be")
    if pic["status"] != "ok":
        return f"{pic['status']}{size}"
    if not wb:
        return f"no clear words{size}"
    return f"{wb['kept_words']} words{size}; would be tier {wb['tier']}"


def build(cfg: Config, plat: Platform, root: Path, session: dict[str, Any]) -> dict[str, Any]:
    """The review for one session, as data."""
    rv = cfg.review
    recs = records(root, plat.key)
    follows = followed(plat)
    tallies = tally(plat.key, recs)
    judged = verdicts.load(root, plat.key)

    def listed(tiers: tuple[str, ...] | None) -> list[dict[str, Any]]:
        """Posts of these tiers; None = every post of the session, ads included."""
        return [
            {
                "position": p["position"],
                "account": account_of(plat.key, p),
                "url": p["url"],
                "tier": p["relevance"]["tier"],
                "content_type": p["relevance"].get("content_type"),
                "domains": p["relevance"].get("domains", []),
                "ad_unknown": p.get("promoted") is None,
                "maker": p["relevance"].get("maker"),
                "ai_tier": p["relevance"].get("ai_tier"),
                "maker_check": p["relevance"].get("maker_check"),
                "detail": p["relevance"].get("detail"),
                "verdict": (judged.get(p["post_id"]) or {}).get("verdict"),
                "picture": _picture_cell(p.get("picture")),
                "picture_changes": bool(
                    ((p.get("picture") or {}).get("would_be") or {}).get("changed")
                ),
            }
            for p in session["posts"]
            if tiers is None
            or (
                p.get("promoted") is not True
                and (
                    p.get("relevance", {}).get("tier") in tiers
                    or (tiers == ("exempt",) and p.get("relevance", {}).get("maker_check"))
                )
            )
        ]

    follow = sorted(
        (
            t
            for a, t in tallies.items()
            if a not in follows and t.tiers["1"] >= rv.follow_min_tier1_posts
        ),
        key=lambda t: (-t.tiers["1"], -t.tiers["2"], -len(t.sessions), t.account),
    )
    seen_followed = [t for a, t in tallies.items() if a in follows]
    unfollow = sorted(
        (
            t
            for t in seen_followed
            if t.posts >= rv.unfollow_min_posts and t.relevant <= rv.unfollow_max_relevant_posts
        ),
        key=lambda t: (-t.posts, t.account),
    )
    too_few = sorted(
        (t for t in seen_followed if t.posts < rv.unfollow_min_posts), key=lambda t: t.account
    )
    smp = sample.ensure(root, session, rv.sample)
    drawn = {d["position"]: d for d in smp["drawn"]}
    every = listed(None)
    for row_ in every:
        row_["in_sample"] = row_["position"] in drawn

    def row(t: AccountTally) -> dict[str, Any]:
        return {
            "account": t.account,
            "posts": t.posts,
            "sessions": len(t.sessions),
            "tiers": {k: t.tiers.get(k, 0) for k in ("1", "2", "3", "0")},
            "example": t.example,
        }

    return {
        "session_id": session["session_id"],
        "platform": plat.key,
        "account_label": plat.account_label,
        "made_at": datetime.now().astimezone().isoformat(),
        "relevance": session["relevance"],
        "expand": session.get("expand"),
        "basis": {
            "sessions": len(recs),
            "labelled_posts": sum(t.posts for t in tallies.values()),
            "accounts_seen": len(tallies),
            "followed": len(follows),
            "followed_seen": len(seen_followed),
        },
        "rules": {
            "bookmark_tiers": list(rv.bookmark_tiers),
            "not_interested_tiers": list(rv.not_interested_tiers),
            "follow_min_tier1_posts": rv.follow_min_tier1_posts,
            "unfollow_min_posts": rv.unfollow_min_posts,
            "unfollow_max_relevant_posts": rv.unfollow_max_relevant_posts,
        },
        "bookmark": listed(rv.bookmark_tiers),
        "not_interested": listed(rv.not_interested_tiers),
        "maker": listed(("maker",)),
        "maker_exempt": listed(("exempt",)),
        "all_posts": every,
        "sample": [
            dict(r, drawn_tier=drawn[r["position"]]["tier"]) for r in every if r["in_sample"]
        ],
        "trend": _trend_rows(root, plat.key),
        "pictures": session.get("pictures"),
        "picture_changes": [r for r in every if r["picture_changes"]],
        "sample_rule": smp["rule"],
        "sample_population": smp["population"],
        "judged_in_session": sum(1 for p in session["posts"] if p["post_id"] in judged),
        "follow": [row(t) for t in follow],
        "unfollow": [row(t) for t in unfollow],
        "followed_too_few_posts": [row(t) for t in too_few],
    }


# ── the page ─────────────────────────────────────────────────────────────

_CSS = """
body{font:15px/1.45 system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;
color:#1f2328;background:#fff}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 6px}
p.note{color:#57606a;margin:4px 0 10px}table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid #d0d7de;padding:5px 8px;text-align:left;vertical-align:top}
th{font-weight:600;color:#57606a}td.n{text-align:right;font-variant-numeric:tabular-nums}
.none{color:#57606a;font-style:italic}
td.j{white-space:nowrap}td.j button{margin-right:4px}td.j input{width:9em}
"""


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _link(url: str | None, text: str) -> str:
    if not url:
        return _e(text)
    return f'<a href="{_e(url)}" target="_blank" rel="noreferrer">{_e(text)}</a>'


def _expanded_line(rv: dict) -> str:
    ex = rv.get("expand")
    if not ex:
        return "not used in this session"
    skipped = ", ".join(f"{k} {v}" for k, v in ex["skipped"].items()) or "none"
    return (
        f"{ex['expanded']} expanded of {ex['clicked']} clicked, {len(ex['failed'])} failed; "
        f"cut posts not clicked: {skipped}"
    )


def _pictures_line(s: dict | None) -> str:
    if not s:
        return "Pictures were not read for this session."
    if "status" not in s:
        return f"Pictures not read: {s.get('not_read') or s.get('error')}."
    st = ", ".join(f"{k} {v}" for k, v in s["status"].items()) or "none read"
    return (
        f"{s['with_picture_link']} of {s['organic_posts']} organic posts had a picture; read: "
        f"{st}. With words at confidence {s['min_confidence']}+: {s['ok_with_kept_words']}; "
        f"would change tier: {s['would_change_tier']}."
    )


def _formats(rel: dict) -> str:
    f = rel.get("organic_formats")
    if not f:
        return "not read"
    return ", ".join(f"{k} {v}" for k, v in f.items())


def _detail_cells(d: dict | None) -> str:
    """Format, words ("+" = cut at Show more), figures, age, the lane's signals."""
    if d is None:
        return "<td></td>" * 5
    words = (
        f"{d['words']}{'+' if d.get('truncated') else ''}{' whole' if d.get('expanded') else ''}"
    )
    age = d.get("age_hours")
    age_s = "" if age is None else (f"{age:.0f} h" if age < 48 else f"{age / 24:.0f} d")
    signals = ", ".join(s.replace("_", " ") for s in d.get("signals", []))
    return (
        f"<td>{_e(d.get('format'))}{' +quote' if d.get('quoted') else ''}</td>"
        f"<td class='n'>{_e(words)}</td><td class='n'>{_e(d.get('figures'))}</td>"
        f"<td class='n'>{_e(age_s)}</td><td>{_e(signals)}</td>"
    )


_DETAIL_HEAD = "<th>format</th><th>words</th><th>figures</th><th>age</th><th>signals</th>"


def _judge_cell(position: int) -> str:
    """Buttons for one post; shown only on the page `hand` serves (judge_page.py)."""
    b = "".join(
        f'<button type="button" data-p="{position}" data-v="{v}">{label}</button>'
        for v, label in (("useful", "useful"), ("not_useful", "not useful"), ("clear", "clear"))
    )
    return f'<td class="j">{b}<input class="note" data-p="{position}" placeholder="note"></td>'


def _posts_table(rows: list[dict[str, Any]], empty: str, buttons: bool = False) -> str:
    if not rows:
        return f'<p class="none">{_e(empty)}</p>'
    body = "".join(
        f'<tr><td class="n">{r["position"]}</td><td>{_link(r["url"], "open post")}</td>'
        f"<td>{_e(r['account'])}</td><td>{_e(r['tier'])}</td><td>{_e(r['content_type'])}</td>"
        f"<td>{_e(', '.join(r['domains']))}</td>{_detail_cells(r['detail'])}"
        f"<td>{'not marked either way' if r['ad_unknown'] else ''}</td>"
        f"<td>{_e(r['picture'])}</td>"
        f'<td class="v" data-p="{r["position"]}">{_e(r["verdict"])}</td>'
        f"{_judge_cell(r['position']) if buttons else ''}</tr>"
        for r in rows
    )
    return (
        "<table><tr><th>#</th><th>post</th><th>account</th><th>tier</th><th>type</th>"
        f"<th>sector</th>{_DETAIL_HEAD}<th>ad?</th><th>picture</th><th>your verdict</th>"
        f"{'<th>judge</th>' if buttons else ''}</tr>{body}</table>"
    )


# Posts a verdict to the server that served the page; the token is in the
# page's own path, so `verdict` (relative) reaches /<token>/verdict only.
_JUDGE_JS = """
document.addEventListener('click', async (ev) => {
  const b = ev.target.closest('button[data-v]');
  if (!b) return;
  const p = b.dataset.p, note = document.querySelector('input.note[data-p="' + p + '"]');
  const r = await fetch('verdict', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({position: Number(p), verdict: b.dataset.v,
                          note: note && note.value ? note.value : null})});
  const out = await r.json();
  document.querySelectorAll('td.v[data-p="' + p + '"]').forEach(td => {
    td.textContent = r.ok ? (out.verdict || '') : 'refused: ' + out.error;
  });
});
"""


def _exempt_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return '<p class="none">None in this session.</p>'
    body = "".join(
        f'<tr><td class="n">{r["position"]}</td><td>{_link(r["url"], "open post")}</td>'
        f"<td>{_e(r['account'])}</td><td>{_e(r['maker_check'].get('match'))}</td>"
        f"<td>{_e(', '.join(r['maker_check'].get('names_others', [])))}</td>"
        f"<td>{_e(r['tier'])}</td></tr>"
        for r in rows
    )
    return (
        "<table><tr><th>#</th><th>post</th><th>account</th><th>named itself</th>"
        f"<th>and also named</th><th>tier kept</th></tr>{body}</table>"
    )


def _maker_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return '<p class="none">No maker post in this session.</p>'
    body = "".join(
        f'<tr><td class="n">{r["position"]}</td><td>{_link(r["url"], "open post")}</td>'
        f"<td>{_e(r['account'])}</td><td>{_e(r['maker']['by'])}</td>"
        f"<td>{_e(r['maker'].get('match', ''))}</td><td>{_e(r['ai_tier'])}</td>"
        f"<td>{_e(r['content_type'])}</td></tr>"
        for r in rows
    )
    return (
        "<table><tr><th>#</th><th>post</th><th>account</th><th>known by</th>"
        f"<th>matched words</th><th>would be tier</th><th>type</th></tr>{body}</table>"
    )


def _accounts_table(rows: list[dict[str, Any]], empty: str) -> str:
    if not rows:
        return f'<p class="none">{_e(empty)}</p>'
    body = "".join(
        f"<tr><td>{_e(r['account'])}</td><td class='n'>{r['posts']}</td>"
        f"<td class='n'>{r['sessions']}</td>"
        + "".join(f"<td class='n'>{r['tiers'][k]}</td>" for k in ("1", "2", "3", "0"))
        + f"<td>{_link(r['example'], 'a post')}</td></tr>"
        for r in rows
    )
    return (
        "<table><tr><th>account</th><th>posts</th><th>sessions</th><th>tier 1</th>"
        f"<th>tier 2</th><th>tier 3</th><th>tier 0</th><th>look at</th></tr>{body}</table>"
    )


def _sample_note(rv: dict[str, Any], served: bool) -> str:
    rule, pop = rv["sample_rule"], rv["sample_population"]
    judged = sum(1 for r in rv["sample"] if r["verdict"])
    tiers = ", ".join(f"tier {t}: {n}" for t, n in pop.items()) or "none"
    how = (
        "Click a verdict beside each post; it is saved at once. Add a note first if it helps."
        if served
        else f"To judge with buttons, open this page with <code>hand {_e(rv['platform'])}</code>."
    )
    return (
        f"Drawn by chance, so these posts measure the tiers fairly: judge these first. "
        f"{len(rv['sample'])} posts, at least {rule['min_per_tier']} from each tier the session "
        f"has, the rest at random. Posts in each tier this session: {_e(tiers)}. "
        f"Judged so far: {judged} of {len(rv['sample'])}. {how} "
        "Useful = fresh, really detailed, not AI junk: something an article could be built "
        "from. Not useful covers junk and good posts we have no use for."
    )


def render(rv: dict[str, Any], judge_token: str | None = None) -> str:
    """The page. With `judge_token` (only judge_page.py passes one) it carries
    verdict buttons that post to the local server; the file on disk has none."""
    rel, b, r = rv["relevance"], rv["basis"], rv["rules"]
    tiers = ", ".join(f"{k}: {v}" for k, v in rel["tiers"].items())
    served = judge_token is not None
    script = f"<script>{_JUDGE_JS}</script>" if served else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Review {_e(rv["session_id"])}</title><style>{_CSS}</style></head><body>
<h1>Steering review: {_e(rv["session_id"])} ({_e(rv["account_label"])})</h1>
<p class="note">This session: Tier 1 = {_e(rel["tier1_of_organic"])} organic posts
({_e(tiers)}). {_e(rel["organic_ad_unknown"])} organic posts had no ad marking either way.</p>
<p class="note">Formats of the organic posts: {_e(_formats(rel))}. Cut short at "Show more"
(judged on their opening lines only): {_e(rel.get("organic_cut_short", "not read"))}.
In the tables, "words" with + means the post is longer than the feed showed; "whole"
means the session clicked Show more and read all of it.
Show more this session: {_e(_expanded_line(rv))}.</p>
<p class="note">Everything here is done BY HAND, in this window, by you. The tool likes,
bookmarks, follows and marks nothing. When you are done, close the window and record what you
did with <code>acted</code>.</p>

<h2>Is the feed moving? Every session so far</h2>
<p class="note">Each tier is a count over that session's organic posts; the goal is a feed
whose organic posts are all relevant, Tier 1 first. "Done by hand" is what you recorded
with <code>acted</code> after the session before, which is what could have moved this one.
The feed also moves on its own, so read several sessions, not one step. * = labelled under
other rules than the newest session; reparse it before comparing.</p>
{_trend_table(rv["trend"])}

<h2>Text in pictures (shadow: changes no tier)</h2>
<p class="note">{_e(_pictures_line(rv.get("pictures")))} The "picture" column says what
reading each post's first picture gave. Below: posts whose tier the picture's words WOULD
change. Open each, look at the picture, and tell Claude whether the words read from it are
really there; until enough are checked, picture words count for nothing.</p>
{_posts_table(rv["picture_changes"], "No post's tier would change.", served)}

<h2>Judge this random sample ({len(rv["sample"])} posts)</h2>
<p class="note">{_sample_note(rv, served)}</p>
{_posts_table(rv["sample"], "No post this session could be drawn.", served)}

<h2>Bookmark or like (tier {_e(", ".join(r["bookmark_tiers"]))}, this session)</h2>
<p class="note">Only if the post is something you would want more of.</p>
{_posts_table(rv["bookmark"], "No post of these tiers in this session.")}

<h2>"Not interested in this post" (tier {_e(", ".join(r["not_interested_tiers"]))},
this session)</h2>
<p class="note">Tier 0 means the Industry AI term list found no AI term. It misses model
names, so some of these ARE about AI. Open each one first; mark it only if it is neither AI
nor an industry you want. Leave anything you are unsure about.</p>
{_posts_table(rv["not_interested"], "No post of these tiers in this session.")}

<h2>From the tool's or company's own account (not Tier 1)</h2>
<p class="note">An AI post by the maker of what it is about. "list" = an account you ruled a
maker; "name" = its handle is spelled out in the post (unmeasured: check these). If a "name"
one is a person, not a maker, tell Claude; to rule an account a maker, run
<code>maker {_e(rv["platform"])} @handle</code>. Maker list:
{_e(rel["maker_list"]["accounts"])} accounts{
        "" if rel["maker_list"]["present"] else " (no list file yet)"
    }.</p>
{_maker_table(rv["maker"])}
<p class="note">Named itself but ALSO other models or products, so kept in its tier (a
leaderboard reporting others' scores):</p>
{_exempt_table(rv["maker_exempt"])}

<h2>Follow candidates (not followed; at least {r["follow_min_tier1_posts"]} Tier 1 post,
across all sessions)</h2>
<p class="note">Counted over {b["sessions"]} session(s), {b["labelled_posts"]} labelled
organic posts from {b["accounts_seen"]} accounts. Look at the account before following;
after following, move it into the seed list with <code>seed-move</code> or add it by hand.</p>
{_accounts_table(rv["follow"], "No account qualifies yet.")}

<h2>Unfollow candidates (followed; at least {r["unfollow_min_posts"]} posts shown, at most
{r["unfollow_max_relevant_posts"]} of them Tier 1 or 2)</h2>
<p class="note">{b["followed"]} accounts followed; {b["followed_seen"]} of them have appeared
in the feed at all. An account that has not appeared is not judged.</p>
{_accounts_table(rv["unfollow"], "No followed account qualifies yet.")}

<h2>Followed, too few posts to judge (under {r["unfollow_min_posts"]})</h2>
{_accounts_table(rv["followed_too_few_posts"], "None.")}

<h2>Every post in this session: judge any you would use</h2>
<p class="note">Beyond the sample, judge a post you would build an article from, or one you
want to rule out. These are kept, and counted apart from the sample. {
        "Click a verdict beside the post."
        if served
        else "Judge with the buttons on the page <code>hand</code> opens, or by the post's # in "
        "PowerShell: <code>judge " + _e(rv["platform"]) + " useful &lt;#&gt;</code>."
    }
Judged so far in this session: {rv["judged_in_session"]} of {len(rv["all_posts"])}.
<code>verdicts {_e(rv["platform"])}</code> then counts which recorded signals go with useful.</p>
{_posts_table(rv["all_posts"], "No posts.", served)}
{script}
</body></html>
"""


def write(root: Path, session: dict[str, Any], rv: dict[str, Any]) -> Path:
    return write_session_file(root, session, ".review.html", render(rv).encode("utf-8"))


def latest_session(root: Path, platform: str) -> dict[str, Any]:
    recs = records(root, platform)
    if not recs:
        raise StateError(f"no labelled {platform} session yet; run one first")
    return recs[-1]


def summary_lines(rv: dict[str, Any]) -> list[str]:
    b = rv["basis"]
    return [
        f"  review: {len(rv['bookmark'])} to bookmark, {len(rv['not_interested'])} to check for "
        f"Not interested, {len(rv['maker'])} from makers, "
        f"{len(rv['follow'])} follow and {len(rv['unfollow'])} unfollow "
        f"candidates (over {b['sessions']} sessions, {b['labelled_posts']} labelled posts)",
    ]


def add_maker(plat: Platform, handle: str, note: str | None) -> bool:
    """Rule an account a maker: append it to the platform's maker list.
    Returns False when it is already there (compared as X compares handles)."""
    from collect.browser_feeds.relevance import fold_account, read_maker_list

    if not plat.maker_list:
        raise StateError(f"platforms.{plat.key}.maker_list is empty")
    acct = fold_account(handle)
    if acct == "@":
        raise StateError("no handle given")
    note = person_note(note, required=False)
    if acct in read_maker_list(plat.maker_list)[0]:
        return False
    p = Path(plat.maker_list)
    p.parent.mkdir(parents=True, exist_ok=True)
    head = (
        ""
        if p.is_file()
        else "# Accounts ruled a tool's or company's own (browser_feeds.py maker)\n"
    )
    day = datetime.now().astimezone().date().isoformat()
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{head}{acct}  # {day}{' ' + note if note else ''}\n")
    return True


# ── what a person did ────────────────────────────────────────────────────

ACTIONS = ("bookmarked", "liked", "not_interested", "followed", "unfollowed")


def actions_path(root: Path, platform: str) -> Path:
    return root / "state" / f"{platform}-actions.jsonl"


def record_actions(
    root: Path, platform: str, session_id: str, counts: dict[str, int | None], note: str | None
) -> dict[str, Any]:
    """Append what a person did after a review. A count not given is not
    recorded, never written as 0: "did not say" is not "did none"."""
    given = {k: v for k, v in counts.items() if v is not None}
    if not given:
        raise StateError(f"say what you did: one or more of {', '.join(ACTIONS)}")
    bad = {k: v for k, v in given.items() if k not in ACTIONS or v < 0}
    if bad:
        raise StateError(f"not counts of {ACTIONS}: {bad}")
    note = person_note(note, required=False)
    entry = {
        "at": datetime.now().astimezone().isoformat(),
        "after_session": session_id,
        **given,
        "note": note,
    }
    p = actions_path(root, platform)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry

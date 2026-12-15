"""What a PERSON may do by hand to steer the feed, after each session.

Three lists, from the selection labels already on the session records
(selection.py, SELECTED / SKIPPED since 2026-12-11):

- posts to bookmark or like: this session's SELECTED posts, the
  `review.bookmark_max` with the highest importance, never a maker's own;
- posts to check for "Not interested in this post": this session's SKIPPED
  organic posts;
- accounts to follow or unfollow, counted across EVERY kept session of the
  platform, each with the number of posts it was judged on.

The tool acts on none of it. The page is opened in the trial account's own
Chrome (`hand`), a person decides each item, and `acted` records what they
did, so the trend can be read against it.

The page carries links, accounts and labels only, never a post's words, so it
outlives the 30-day clearing of the text with nothing to clear. That is why
selection's reasons are not on it: a reason may restate the post.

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

from collect.browser_feeds import detail, guard, sample, selection, verdicts
from collect.browser_feeds.config import Config, Platform
from collect.browser_feeds.state import (
    StateError,
    person_note,
    session_record_paths,
    write_session_file,
)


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
    """Every kept session of the platform that selection has labelled, oldest first.
    A session from before selection is not here until `select` labels it."""
    out = []
    for p in session_record_paths(root, platform):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("platform") == platform and rec.get("selection"):
            out.append(rec)
    return out


@dataclass
class AccountTally:
    account: str
    posts: int = 0
    statuses: Counter = field(default_factory=Counter)
    sessions: set = field(default_factory=set)
    example: str | None = None  # its most important SELECTED post, else any, to look at
    maker: bool = False  # on the maker list: never a follow candidate
    _best: float = -1.0

    @property
    def selected(self) -> int:
        return self.statuses["SELECTED"]


def tally(platform: str, recs: list[dict[str, Any]]) -> dict[str, AccountTally]:
    """Per account: posts shown, by status. Ads and posts selection did not label
    are left out: an advertiser is not an account the feed chose for us, and
    following one steers nothing."""
    out: dict[str, AccountTally] = {}
    for rec in recs:
        for post in rec["posts"]:
            status = selection.status_of(post)
            if status is None or not selection.organic(post):
                continue
            acct = account_of(platform, post)
            if acct is None:
                continue
            t = out.setdefault(acct, AccountTally(acct))
            t.posts += 1
            t.statuses[status] += 1
            t.sessions.add(rec["session_id"])
            t.maker = t.maker or post["selection"].get("channel_type") == "official_company"
            rank = (1000.0 if status == "SELECTED" else 0.0) + float(
                post["selection"].get("importance") or 0
            )
            if rank > t._best:
                t._best = rank
                t.example = post["url"]
    return out


def _trend_rows(root: Path, platform: str) -> list[dict[str, Any]]:
    from collect.browser_feeds import trend  # trend reads this module's records

    return trend.rows(root, platform)


def _trend_table(rows: list[dict[str, Any]]) -> str:
    from collect.browser_feeds.trend import by_text

    if not rows:
        return '<p class="none">No selected session yet.</p>'
    body = []
    for i, r in enumerate(rows):
        n = r["organic"]
        s = r["sample"]
        s_txt = (
            "-"
            if s is None
            else f"{s['useful']} of {s['judged']} judged ({s['drawn']} drawn)"
            + (", drawn per tier" if s["by_tier"] else "")
        )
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
            f"<td class='n'>{n}</td><td class='n'>{r['selected']} of {n}</td>"
            f"<td>{_e(by_text(r['by']))}</td>"
            f"<td class='n'>{'-' if r['followed'] is None else r['followed']}</td>"
            f"<td>{_e(s_txt)}</td>"
            f"<td>{_e(done)}</td></tr>"
        )
    return (
        "<table><tr><th>session</th><th>organic</th><th>SELECTED</th><th>decided by</th>"
        "<th>follows</th><th>sample: useful</th>"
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
    if "round1" not in wb:  # read before 2026-12-11 and not selected since
        return f"{wb['kept_words']} words{size}; tier labels, run select to update"
    return f"{wb['kept_words']} words{size}; Round 1 would be {wb['round1']}"


def _row(plat: Platform, p: dict, judged: dict, in_sample: bool) -> dict[str, Any]:
    s = p.get("selection") or {}
    return {
        "position": p["position"],
        "account": account_of(plat.key, p),
        "url": p["url"],
        "status": s.get("status"),
        "importance": s.get("importance"),
        "answered_by": s.get("answered_by"),
        "round1": (s.get("round1") or {}).get("status"),
        "channel_type": s.get("channel_type"),
        "promoted": p.get("promoted"),
        "detail": detail.of(p),
        "verdict": (judged.get(p["post_id"]) or {}).get("verdict"),
        "picture": _picture_cell(p.get("picture")),
        "picture_changes": bool(((p.get("picture") or {}).get("would_be") or {}).get("changed")),
        "in_sample": in_sample,
    }


def _summary(session: dict[str, Any]) -> dict[str, Any]:
    """What the page's head says about the session, counted from its posts."""
    posts = session["posts"]
    org = [p for p in posts if selection.organic(p)]
    with_detail = [d for d in (detail.of(p) for p in org) if d]
    return {
        "posts": len(posts),
        "organic": len(org),
        "ad_unknown": sum(1 for p in org if p.get("promoted") is None),
        "no_text": sum(1 for p in org if p.get("text") is None),
        "formats": dict(Counter(str(d.get("format")) for d in with_detail).most_common()),
        "cut_short": f"{sum(1 for d in with_detail if d.get('truncated'))} of {len(with_detail)}",
    }


def build(cfg: Config, plat: Platform, root: Path, session: dict[str, Any]) -> dict[str, Any]:
    """The review for one session, as data."""
    rv = cfg.review
    recs = records(root, plat.key)
    follows = followed(plat)
    tallies = tally(plat.key, recs)
    judged = verdicts.load(root, plat.key)
    smp = sample.ensure(root, session, rv.sample)
    drawn = {d["position"] for d in smp["drawn"]}
    every = [_row(plat, p, judged, p["position"] in drawn) for p in session["posts"]]
    organic = [
        r
        for r, p in zip(every, session["posts"], strict=True)
        if selection.organic(p) and r["status"]
    ]
    # A maker introducing its own product is not what the board wants more of, a
    # person saying how they use it is (anooj, 2026-12-09): a maker's post is
    # listed apart, never suggested for a bookmark, and its account never for a follow.
    bookmark = sorted(
        (
            r
            for r in organic
            if r["status"] == "SELECTED" and r["channel_type"] != "official_company"
        ),
        key=lambda r: (-(r["importance"] or 0), r["position"]),
    )[: rv.bookmark_max]

    follow = sorted(
        (
            t
            for a, t in tallies.items()
            if a not in follows and not t.maker and t.selected >= rv.follow_min_selected_posts
        ),
        key=lambda t: (-t.selected, -len(t.sessions), t.account),
    )
    seen_followed = [t for a, t in tallies.items() if a in follows]
    unfollow = sorted(
        (
            t
            for t in seen_followed
            if t.posts >= rv.unfollow_min_posts and t.selected <= rv.unfollow_max_selected_posts
        ),
        key=lambda t: (-t.posts, t.account),
    )
    too_few = sorted(
        (t for t in seen_followed if t.posts < rv.unfollow_min_posts), key=lambda t: t.account
    )

    def row(t: AccountTally) -> dict[str, Any]:
        return {
            "account": t.account,
            "posts": t.posts,
            "sessions": len(t.sessions),
            "selected": t.selected,
            "skipped": t.statuses["SKIPPED"],
            "example": t.example,
        }

    return {
        "session_id": session["session_id"],
        "platform": plat.key,
        "account_label": plat.account_label,
        "made_at": datetime.now().astimezone().isoformat(),
        "selection": session["selection"],
        "summary": _summary(session),
        "expand": session.get("expand"),
        "basis": {
            "sessions": len(recs),
            "labelled_posts": sum(t.posts for t in tallies.values()),
            "accounts_seen": len(tallies),
            "followed": len(follows),
            "followed_seen": len(seen_followed),
        },
        "rules": {
            "bookmark_max": rv.bookmark_max,
            "follow_min_selected_posts": rv.follow_min_selected_posts,
            "unfollow_min_posts": rv.unfollow_min_posts,
            "unfollow_max_selected_posts": rv.unfollow_max_selected_posts,
        },
        "bookmark": bookmark,
        "selected_total": sum(1 for r in organic if r["status"] == "SELECTED"),
        "not_interested": [r for r in organic if r["status"] == "SKIPPED"],
        "maker": [r for r in organic if r["channel_type"] == "official_company"],
        "all_posts": every,
        "sample": [r for r in every if r["in_sample"]],
        "trend": _trend_rows(root, plat.key),
        "pictures": session.get("pictures"),
        "picture_changes": [r for r in every if r["picture_changes"]],
        "sample_rule": smp["rule"],
        "sample_method": smp.get("method"),
        "sample_pool": smp.get("pool"),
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
        f"would change Round 1: {s.get('would_change_round1', 'not counted')}."
    )


def _formats(sm: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sm["formats"].items()) or "not read"


def _detail_cells(d: dict | None) -> str:
    """Format, words ("+" = cut at Show more), figures, age."""
    if d is None:
        return "<td></td>" * 4
    words = (
        f"{d['words']}{'+' if d.get('truncated') else ''}{' whole' if d.get('expanded') else ''}"
    )
    age = d.get("age_hours")
    age_s = "" if age is None else (f"{age:.0f} h" if age < 48 else f"{age / 24:.0f} d")
    return (
        f"<td>{_e(d.get('format'))}{' +quote' if d.get('quoted') else ''}</td>"
        f"<td class='n'>{_e(words)}</td><td class='n'>{_e(d.get('figures'))}</td>"
        f"<td class='n'>{_e(age_s)}</td>"
    )


_DETAIL_HEAD = "<th>format</th><th>words</th><th>figures</th><th>age</th>"


def _judge_cell(position: int) -> str:
    """Buttons for one post; shown only on the page `hand` serves (judge_page.py)."""
    b = "".join(
        f'<button type="button" data-p="{position}" data-v="{v}">{label}</button>'
        for v, label in (("useful", "useful"), ("not_useful", "not useful"), ("clear", "clear"))
    )
    return f'<td class="j">{b}<input class="note" data-p="{position}" placeholder="note"></td>'


def _status_cells(r: dict[str, Any], hide: bool) -> str:
    """Status, importance, who decided; hidden for a drawn post, so the label
    cannot steer the verdict that measures it."""
    if hide:
        return "<td colspan='3' class='none'>hidden: in the sample</td>"
    imp = r["importance"]
    return (
        f"<td>{_e(r['status'] or ('ad' if r['promoted'] else 'not selected'))}</td>"
        f"<td class='n'>{'' if imp is None else f'{imp:.0f}'}</td>"
        f"<td>{_e(r['answered_by'])}</td>"
    )


def _posts_table(
    rows: list[dict[str, Any]], empty: str, buttons: bool = False, hide_sample: bool = False
) -> str:
    if not rows:
        return f'<p class="none">{_e(empty)}</p>'
    body = "".join(
        f'<tr><td class="n">{r["position"]}</td><td>{_link(r["url"], "open post")}</td>'
        f"<td>{_e(r['account'])}</td>{_status_cells(r, hide_sample and r['in_sample'])}"
        f"{_detail_cells(r['detail'])}"
        f"<td>{'not marked either way' if r['promoted'] is None else ''}</td>"
        f"<td>{_e(r['picture'])}</td>"
        f'<td class="v" data-p="{r["position"]}">{_e(r["verdict"])}</td>'
        f"{_judge_cell(r['position']) if buttons else ''}</tr>"
        for r in rows
    )
    return (
        "<table><tr><th>#</th><th>post</th><th>account</th><th>status</th><th>importance</th>"
        f"<th>decided by</th>{_DETAIL_HEAD}<th>ad?</th><th>picture</th><th>your verdict</th>"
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


def _accounts_table(rows: list[dict[str, Any]], empty: str) -> str:
    if not rows:
        return f'<p class="none">{_e(empty)}</p>'
    body = "".join(
        f"<tr><td>{_e(r['account'])}</td><td class='n'>{r['posts']}</td>"
        f"<td class='n'>{r['sessions']}</td><td class='n'>{r['selected']}</td>"
        f"<td class='n'>{r['skipped']}</td><td>{_link(r['example'], 'a post')}</td></tr>"
        for r in rows
    )
    return (
        "<table><tr><th>account</th><th>posts</th><th>sessions</th><th>SELECTED</th>"
        f"<th>SKIPPED</th><th>look at</th></tr>{body}</table>"
    )


def _sample_note(rv: dict[str, Any], served: bool) -> str:
    judged = sum(1 for r in rv["sample"] if r["verdict"])
    how = (
        "Click a verdict beside each post; it is saved at once. Add a note first if it helps."
        if served
        else f"To judge with buttons, open this page with <code>hand {_e(rv['platform'])}</code>."
    )
    tiered = (
        " This sample was drawn per Industry AI tier, before 2026-12-11: it is kept, and the "
        "measure of selection leaves it out."
        if rv["sample_method"] != sample.METHOD
        else ""
    )
    return (
        f"Drawn by chance, each organic post with text equally likely, so these posts measure "
        f"how often a SELECTED post is useful and how often a SKIPPED one is useful anyway: "
        f"judge these first, before reading the lists below (they name each post's status). "
        f"{len(rv['sample'])} posts of {_e(rv['sample_pool'])}; the status is hidden here."
        f"{tiered} Judged so far: {judged} of {len(rv['sample'])}. {how} "
        "Useful = fresh, really detailed, not AI junk: something an article could be built "
        "from. Not useful covers junk and good posts we have no use for."
    )


def render(rv: dict[str, Any], judge_token: str | None = None) -> str:
    """The page. With `judge_token` (only judge_page.py passes one) it carries
    verdict buttons that post to the local server; the file on disk has none."""
    sm, b, r = rv["summary"], rv["basis"], rv["rules"]
    head = " ".join(line.strip() for line in selection.report_lines(rv["selection"]))
    served = judge_token is not None
    script = f"<script>{_JUDGE_JS}</script>" if served else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Review {_e(rv["session_id"])}</title><style>{_CSS}</style></head><body>
<h1>Steering review: {_e(rv["session_id"])} ({_e(rv["account_label"])})</h1>
<p class="note">This session, {_e(head)}</p>
<p class="note">{_e(sm["organic"])} organic posts of {_e(sm["posts"])};
{_e(sm["ad_unknown"])} had no ad marking either way, {_e(sm["no_text"])} had no text read.
Formats: {_e(_formats(sm))}. Cut short at "Show more" (judged on their opening lines only):
{_e(sm["cut_short"])}. In the tables, "words" with + means the post is longer than the feed
showed; "whole" means the session clicked Show more and read all of it.
Show more this session: {_e(_expanded_line(rv))}.</p>
<p class="note">Everything here is done BY HAND, in this window, by you. The tool likes,
bookmarks, follows and marks nothing. When you are done, close the window and record what you
did with <code>acted</code>.</p>

<h2>Judge this random sample ({len(rv["sample"])} posts)</h2>
<p class="note">{_sample_note(rv, served)}</p>
{_posts_table(rv["sample"], "No post this session could be drawn.", served, hide_sample=True)}

<h2>Is the feed moving? Every session so far</h2>
<p class="note">SELECTED is a count over that session's organic posts. "Decided by": model =
a Round 3 reply, fallback = the team's code-only composite while a reply waits, trusted = a
trusted account. "Done by hand" is what you recorded with <code>acted</code> after the session
before, which is what could have moved this one. The feed also moves on its own, so read
several sessions, not one step. * = selected under another method, prompt, parser or model
names than the newest session; reparse it before comparing.</p>
{_trend_table(rv["trend"])}

<h2>Text in pictures (shadow: changes no status)</h2>
<p class="note">{_e(_pictures_line(rv.get("pictures")))} The "picture" column says what
reading each post's first picture gave. Below: posts whose Round 1 the picture's words WOULD
change. Open each, look at the picture, and tell Claude whether the words read from it are
really there; until enough are checked, picture words count for nothing.</p>
{_posts_table(rv["picture_changes"], "No post's Round 1 would change.", served, True)}

<h2>Bookmark or like (SELECTED, the {_e(r["bookmark_max"])} most important of
{_e(rv["selected_total"])}, this session)</h2>
<p class="note">Only if the post is something you would want more of. The number of these
is unmeasured: change <code>review.bookmark_max</code> if it is wrong.</p>
{_posts_table(rv["bookmark"], "No SELECTED post in this session.", hide_sample=True)}

<h2>"Not interested in this post" (SKIPPED, this session)</h2>
<p class="note">SKIPPED is selection's answer, and it is not measured yet: some of these ARE
worth having. Open each one first; mark it only if it is neither AI nor an industry you want.
Leave anything you are unsure about.</p>
{_posts_table(rv["not_interested"], "No SKIPPED post in this session.", hide_sample=True)}

<h2>From a tool's or company's own account</h2>
<p class="note">Accounts on the maker list: selection reads their posts as promotional, and
they are never suggested above for a bookmark or below for a follow. To rule an account a
maker, run <code>maker {_e(rv["platform"])} @handle</code>.</p>
{_posts_table(rv["maker"], "No maker post in this session.", hide_sample=True)}

<h2>Follow candidates (not followed; at least {r["follow_min_selected_posts"]} SELECTED
posts, across all sessions)</h2>
<p class="note">Counted over {b["sessions"]} session(s), {b["labelled_posts"]} selected or
skipped organic posts from {b["accounts_seen"]} accounts. Look at the account before
following; after following, move it into the seed list with <code>seed-move</code> or add it
by hand. The threshold is unmeasured.</p>
{_accounts_table(rv["follow"], "No account qualifies yet.")}

<h2>Unfollow candidates (followed; at least {r["unfollow_min_posts"]} posts shown, at most
{r["unfollow_max_selected_posts"]} of them SELECTED)</h2>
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
<code>verdicts {_e(rv["platform"])}</code> then counts which recorded labels go with useful.</p>
{_posts_table(rv["all_posts"], "No posts.", served, hide_sample=True)}
{script}
</body></html>
"""


def write(root: Path, session: dict[str, Any], rv: dict[str, Any]) -> Path:
    return write_session_file(root, session, ".review.html", render(rv).encode("utf-8"))


def latest_session(root: Path, platform: str) -> dict[str, Any]:
    recs = records(root, platform)
    if not recs:
        raise StateError(f"no selected {platform} session yet; run one, or `select {platform}`")
    return recs[-1]


def summary_lines(rv: dict[str, Any]) -> list[str]:
    b = rv["basis"]
    return [
        f"  review: {len(rv['bookmark'])} to bookmark, {len(rv['not_interested'])} SKIPPED to "
        f"check for Not interested, {len(rv['maker'])} from makers, "
        f"{len(rv['follow'])} follow and {len(rv['unfollow'])} unfollow "
        f"candidates (over {b['sessions']} sessions, {b['labelled_posts']} labelled posts)",
    ]


def add_maker(plat: Platform, handle: str, note: str | None) -> bool:
    """Rule an account a maker: append it to the platform's maker list.
    Returns False when it is already there (compared as X compares handles)."""
    from collect.browser_feeds.makers import fold_account, read_maker_list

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

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Badge, Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import {
  decideLaneArticle, decideLaneItem, decideLaneTrust, laneArticle, laneTodo, withdrawLaneArticleDecision,
  withdrawLaneItem, withdrawLaneTrust,
} from '../api'
import { laneConfigured } from './api'
import { ArticleBody } from './markdown'
import '../styles/yt-admin.css'

/**
 * ADMIN -> BROWSER SOURCES -> TO DO (2026-12-15, PROPOSED, feat/browser-sources-admin).
 *
 * The home of Browser sources is the next decision, not a summary. Left, what
 * waits on a person: the platforms one row each at the same size, then the kinds
 * of work. Right, one item read in full and decided, then the next. The
 * platforms take turns in the queue (judge/lane_admin_copy.py todo), so no
 * platform waits behind another's whole backlog.
 *
 * A decision is stored on the board and the lane applies it at its next copy
 * (scripts/sync_lane_admin.py): an article through port/article_review.py, a
 * post's verdict through collect/browser_feeds/verdicts.py, an account to follow
 * or unfollow through collect/browser_feeds/accounts.py (then a person does it in
 * the signed-in browser), a channel to trust or to take trust away from through
 * youtube_lane/port/channel_trust.py (judge/lane_trust.py suggests it). Until then
 * the item says it waits for the lane (rule 4: a stored click is not an applied one).
 *
 * Keys: A approve / useful / follow, R reject / not useful / unfollow, S skip,
 * J next, K back.
 */

const NAMES = {
  youtube: 'YouTube', x: 'X', reddit: 'Reddit', github: 'GitHub', dailydev: 'daily.dev', substack: 'Substack', medium: 'Medium',
}
const WORK = { youtube: 'articles to approve', default: 'posts to judge' }
const WORDS = {
  article: { yes: ['approve', 'Approve'], no: ['reject', 'Reject'], kind: 'article' },
  post: { yes: ['useful', 'Useful'], no: ['not_useful', 'Not useful'], kind: 'post_verdict' },
  account: { yes: ['follow', 'Follow'], no: ['unfollow', 'Unfollow'], kind: 'account' },
}
// A channel's buttons follow its suggestion: the suggested change, or Not now.
const wordsOf = (it) => (it.kind === 'channel'
  ? { yes: [it.suggests, it.suggests === 'untrust' ? 'Remove trust' : 'Trust'], no: ['keep', 'Not now'], kind: 'channel' }
  : WORDS[it.kind])
export const SAID = {
  approve: 'approved', reject: 'rejected', useful: 'useful', not_useful: 'not useful', follow: 'follow', unfollow: 'unfollow',
  trust: 'trust', untrust: 'remove trust', keep: 'not now',
}
const ENG = {
  likes: 'likes', views: 'views', replies: 'replies', reposts: 'reposts', bookmarks: 'bookmarks', score: 'points',
  comments: 'comments', upvotes: 'upvotes', restacks: 'restacks', stars: 'stars', claps: 'claps',
}
export const BY_KEY = 'browserSourcesDecidedBy'

const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : '—')
const fmt = (x) => (x == null ? '—' : Number(x).toLocaleString('en-GB'))
// The selection's format label on an article (#813 review): the home page orders
// its videos by it, so the person approving sees it. Absent, or outside the four the
// article sync stores (judge/video_articles.py FORMATS): "no format label" (rule 6).
const FORMAT_LABELS = ['podcast', 'interview', 'educational', 'other']
const formatOf = (f) => (FORMAT_LABELS.includes(f) ? `format: ${f}` : 'no format label')
const minutes = (sec) => {
  if (!sec) return null
  const m = Math.round(sec / 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`
}
const typing = (el) => el && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName))

export default function BrowserTodo() {
  const [tick, setTick] = useState(0)
  const [st, setSt] = useState({ data: null, err: null })
  useEffect(() => {
    let alive = true
    laneTodo().then((data) => alive && setSt({ data, err: null }))
      .catch((err) => alive && setSt({ data: null, err }))
    return () => { alive = false }
  }, [tick])
  if (st.err) {
    return (
      <Notice icon={<IconAlert />}>
        <b>Could not read what waits on you.</b> {st.err.message}
      </Notice>
    )
  }
  if (!st.data) return <div className="skel" style={{ height: 520 }} />
  return <Deck d={st.data} reload={() => setTick((t) => t + 1)} />
}

function Deck({ d, reload }) {
  const [only, setOnly] = useState('')
  const [at, setAt] = useState(0)
  // Decided in this visit: key -> {decision, error}. The rail's counts fall
  // with it, before the next read of the copy.
  const [done, setDone] = useState({})
  const [last, setLast] = useState(null)
  const [by, setBy] = useState(() => localStorage.getItem(BY_KEY) || '')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  useEffect(() => { localStorage.setItem(BY_KEY, by) }, [by])

  const queue = useMemo(
    () => d.items.filter((it) => !done[it.key] && (!only || it.platform === only)),
    [d.items, done, only],
  )
  const total = d.items.filter((it) => !only || it.platform === only).length
  const item = queue[Math.min(at, Math.max(queue.length - 1, 0))] || null
  const decidedNow = Object.keys(done).length
  const left = (p) => d.items.filter((it) => it.platform === p && !done[it.key]).length
  const kindLeft = (k) => d.items.filter((it) => it.kind === k && !done[it.key]).length
  const paused = d.platforms.filter((p) => p.state === 'paused' || p.state === 'switched_off')
  const cannot = d.decides_reason   // a migration not run here: which kind cannot be decided, and why
  const canDecide = (it) => !laneConfigured && it && d.decides[wordsOf(it).kind]
  const byHand = d.platforms.reduce((n, p) => n + (p.by_hand || 0), 0)

  const decide = useCallback((word) => {
    if (!item || busy || !by.trim() || !canDecide(item)) return
    setBusy(true); setMsg(null)
    const call = item.kind === 'article'
      ? decideLaneArticle(item.article_id, word, by.trim(), note)
      : item.kind === 'channel'
        ? decideLaneTrust(item.platform, item.target, word, by.trim(), note)
        : decideLaneItem(WORDS[item.kind].kind, item.platform, item.target, word, by.trim(), note)
    call.then(() => {
      setDone((m) => ({ ...m, [item.key]: word }))
      setLast({ item, word })
      setNote('')
    }).catch((e) => setMsg(e.message)).finally(() => setBusy(false))
  }, [item, busy, by, note]) // eslint-disable-line react-hooks/exhaustive-deps

  const undo = () => {
    if (!last || busy) return
    setBusy(true); setMsg(null)
    const it = last.item
    const call = it.kind === 'article'
      ? withdrawLaneArticleDecision(it.article_id)
      : it.kind === 'channel'
        ? withdrawLaneTrust(it.platform, it.target)
        : withdrawLaneItem(WORDS[it.kind].kind, it.platform, it.target)
    call.then(() => {
      setDone((m) => { const c = { ...m }; delete c[it.key]; return c })
      const i = queue.findIndex((x) => x.key === it.key)
      setAt(i < 0 ? 0 : i)
      setLast(null)
    }).catch((e) => setMsg(e.message)).finally(() => setBusy(false))
  }

  const move = useCallback((step) => {
    setMsg(null)
    setAt((i) => Math.min(Math.max(i + step, 0), Math.max(queue.length - 1, 0)))
  }, [queue.length])

  const keys = useRef({})
  keys.current = { decide, move, item }
  useEffect(() => {
    const onKey = (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || typing(document.activeElement)) return
      const { decide: dec, move: mv, item: it } = keys.current
      const k = e.key.toLowerCase()
      if (k === 'j' || k === 's') { mv(1); e.preventDefault() }
      else if (k === 'k') { mv(-1); e.preventDefault() }
      else if (it && (k === 'a' || k === 'r')) {
        const w = wordsOf(it)
        dec((k === 'a' ? w.yes : w.no)[0]); e.preventDefault()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const pick = (p) => { setOnly(p); setAt(0); setMsg(null) }

  return (
    <div className="bs-todo">
      <aside className="bs-rail" aria-label="Waiting on you">
        <h2 className="bs-rail-h">Waiting on you</h2>
        <div className="bs-rail-list" role="group" aria-label="Show one platform">
          <button type="button" className="bs-row" aria-pressed={!only} onClick={() => pick('')}>
            <span className="bs-row-name">Every platform</span>
            <span className="bs-row-n tnum">{fmt(d.items.length - decidedNow)}</span>
          </button>
          {d.platforms.map((p) => {
            const n = left(p.platform)
            const off = p.state === 'paused' || p.state === 'switched_off'
            return (
              <button key={p.platform} type="button" className={`bs-row${n ? ' has' : ''}`} aria-pressed={only === p.platform}
                onClick={() => pick(p.platform)}>
                <span className="bs-row-name">{NAMES[p.platform] || p.platform}</span>
                <span className="bs-row-n tnum">{fmt(n)}</span>
                <span className="bs-row-sub">
                  {WORK[p.platform] || WORK.default}
                  {p.channels > 0 && <> · {p.channels} channel{p.channels === 1 ? '' : 's'} to trust or not</>}
                  {p.accounts > 0 && <> · {p.accounts} account{p.accounts === 1 ? '' : 's'}</>}
                  {p.waiting_lane > 0 && <> · {p.waiting_lane} waiting for the lane</>}
                  {p.by_hand > 0 && <> · {p.by_hand} to do by hand</>}
                  {p.cleared > 0 && <> · {p.cleared} too old to read</>}
                  {p.outside_quota > 0 && <> · {p.outside_quota} more not in a weekly quota</>}
                  {p.judged_outside > 0 && <> · {p.judged_outside} judged outside the quota, set aside by the measure</>}
                  {p.unmarked > 0 && <> · <span className="bs-amber">{p.unmarked} not marked in or out of the quota in this copy</span></>}
                  {off && <> · <span className="bs-amber">{p.state === 'paused' ? 'paused' : 'switched off'}</span></>}
                  {p.state == null && <> · state not copied</>}
                </span>
              </button>
            )
          })}
        </div>

        <h3 className="bs-rail-h2">By kind of work</h3>
        <dl className="bs-kinds">
          <div><dt>Articles to approve</dt><dd className="tnum">{fmt(kindLeft('article'))}</dd></div>
          <div><dt>Channels to trust or not</dt>
            {d.trust?.available === false
              ? <><dd className="bs-notyet">not in this copy</dd><p className="bs-kind-why">{d.trust.why}.</p></>
              : <dd className="tnum">{fmt(kindLeft('channel'))}</dd>}
            <p className="bs-kind-why">YouTube channels whose articles you approve often enough, and most of whose videos
              {' '}selection already picks, to trust; or a trusted one whose articles you reject often enough to take trust
              {' '}away. Nothing changes until you answer.</p>
            {d.trust?.selection_why && <p className="bs-kind-why">No trust suggestions: {d.trust.selection_why}.</p>}
            {(d.trust?.withheld || []).filter((w) => w.why === 'below_floor').map((w) => (
              <p key={w.key} className="bs-kind-why"><b>{w.channel || w.target}</b>: {w.approved} of {w.approved + w.rejected}
                {' '}articles approved, but selection picked {w.selection.selected} of the {w.selection.scored} videos it scored,
                {' '}too few to trust it yet.</p>
            ))}</div>
          <div><dt>Posts to judge</dt><dd className="tnum">{fmt(kindLeft('post'))}</dd>
            <p className="bs-kind-why">
              {d.quota
                ? <>Each week, per platform, a fixed random {d.quota.selected} posts selection kept and {d.quota.skipped} it skipped, not yet judged.</>
                : <>This copy does not say which posts the weekly quota holds, so no post is listed here; it will after the lane’s next copy.</>}
              {' '}A verdict measures selection; it changes no status. Any other post can be judged on its platform’s Select stage.</p></div>
          <div><dt>Accounts to decide</dt><dd className="tnum">{fmt(kindLeft('account'))}</dd>
            <p className="bs-kind-why">Accounts the trust rule suggests following or unfollowing, and accounts not followed whose
              {' '}posts keep being selected (worth a look). Any account can be decided under its platform’s Accounts.</p></div>
          <div><dt>Follows to do by hand</dt><dd className="tnum">{fmt(byHand)}</dd>
            <p className="bs-kind-why">Decided and recorded on the lane’s machine; someone follows or unfollows each in the feed’s
              {' '}signed-in browser, and it leaves this count when the seed list says so.</p></div>
          <div><dt>Keywords to accept</dt><dd className="bs-notyet">not here yet</dd>
            <p className="bs-kind-why">YouTube mines candidates by hand with <code>port/keyword_mining_by_hand.py</code>.
              The feeds mine none: not built.</p></div>
          <div><dt>Paused platforms</dt><dd className="tnum">{fmt(paused.length)}</dd>
            {paused.map((p) => (
              <p key={p.platform} className="bs-kind-why"><b>{NAMES[p.platform]}</b>{p.paused_reason ? `: ${p.paused_reason}` : ''}.
                {' '}Resumed on the lane’s machine, by a person who checked its profile.</p>
            ))}</div>
        </dl>
        <p className="bs-rail-copy">Copied from the lane’s machine at {when(d.copy?.read_at)}; feed posts at {when(d.posts_copy?.read_at)}.
          {' '}A decision applies at the next copy.</p>
      </aside>

      <section className="bs-work" aria-label="The item to decide">
        <div className="bs-work-head">
          <p className="bs-progress" aria-live="polite">
            {item
              ? <>Item <b className="tnum">{Math.min(at, queue.length - 1) + 1}</b> of <span className="tnum">{queue.length}</span>
                {only ? ` on ${NAMES[only]}` : ''}{decidedNow ? ` · ${decidedNow} decided this visit` : ''}</>
              : <>Nothing waits on you{only ? ` on ${NAMES[only]}` : ''}.</>}
          </p>
          <label className="bs-by">
            <span>Your name</span>
            <input className="input" value={by} onChange={(e) => setBy(e.target.value)} placeholder="Recorded with each decision"
              aria-describedby={by.trim() ? undefined : 'bs-by-why'} />
          </label>
        </div>

        {last && (
          <div className="bs-last" role="status">
            {last.word === 'keep'
              ? <Badge tone="info">not now, recorded</Badge>
              : <Badge tone="info">{SAID[last.word]}, waiting for the lane</Badge>}
            <span className="bs-last-what">{label(last.item)}</span>
            {last.word !== 'keep' && <button type="button" className="btn btn-ghost" onClick={undo} disabled={busy}>Take back</button>}
          </div>
        )}

        {cannot && <p className="yta-warn">{cannot}</p>}
        {laneConfigured && (
          <p className="yta-warn">This page reads the lane directly here, so it decides nothing: decide in the deployed Admin.</p>
        )}

        {item ? (
          <>
            <Item key={item.key} it={item} rule={d.trust?.rule} />
            <div className="bs-decide">
              <input className="input bs-note" placeholder="Note (optional): what you saw" value={note} maxLength={1000}
                onChange={(e) => setNote(e.target.value)} aria-label="Note" />
              <div className="bs-buttons">
                <button type="button" className="btn btn-primary" disabled={busy || !by.trim() || !canDecide(item)}
                  onClick={() => decide(wordsOf(item).yes[0])}>{wordsOf(item).yes[1]} <kbd>A</kbd></button>
                <button type="button" className="btn btn-ghost" disabled={busy || !by.trim() || !canDecide(item)}
                  onClick={() => decide(wordsOf(item).no[0])}>{wordsOf(item).no[1]} <kbd>R</kbd></button>
                <button type="button" className="btn btn-ghost" onClick={() => move(1)}>Skip <kbd>S</kbd></button>
                <button type="button" className="btn btn-ghost bs-back" onClick={() => move(-1)} disabled={at === 0}>Back <kbd>K</kbd></button>
              </div>
              {!by.trim() && <p id="bs-by-why" className="dim bs-hint">Type your name above to decide; every decision records who made it.</p>}
              {msg && <p className="yta-warn" role="alert">{msg}</p>}
            </div>
          </>
        ) : (
          <Decided d={d} done={done} total={total} reload={reload} />
        )}
        {item && d.decided.length > 0 && (
          <details className="bs-decided-more">
            <summary>Decided here in the last 7 days · {d.decided.length}</summary>
            <DecidedList items={d.decided} />
          </details>
        )}
      </section>
    </div>
  )
}

const label = (it) => (it.kind === 'article' ? it.title
  : it.kind === 'channel' ? `YouTube channel ${it.channel || it.target}`
    : it.kind === 'account' ? `${NAMES[it.platform]} account ${it.target}`
      : `${NAMES[it.platform]} post by ${it.author || 'an unknown author'}`)

function Item({ it, rule }) {
  if (it.kind === 'article') return <ArticleItem it={it} />
  if (it.kind === 'channel') return <ChannelItem it={it} rule={rule} />
  if (it.kind === 'account') return <AccountItem it={it} />
  return <PostItem it={it} />
}

/** "3 useful of 20 judged": the count and its denominator, never a rate alone. */
export function Record({ pair, what }) {
  const [u, n] = pair || [0, 0]
  if (!n) return <span className="dim">none {what}</span>
  return <span className="tnum">{u} useful of {n} {what}</span>
}

function AccountItem({ it }) {
  const name = NAMES[it.platform] || it.platform
  return (
    <article className="bs-item">
      <p className="bs-item-meta">
        <b>{name}</b> · account · {it.followed ? 'followed now' : 'not followed'} · {fmt(it.seen)} post{it.seen === 1 ? '' : 's'} in kept sessions
      </p>
      <h2 className="bs-item-title bs-item-who">{it.target}</h2>
      <Again d={it.decision} />
      <div className="bs-item-body">
        {it.suggests_from === 'look'
          ? <p>Worth a look: it is not followed, and the feed keeps showing posts of it that were selected. Below the trust rule’s bar, so this is a count and not a rate.</p>
          : <p>The trust rule suggests you <b>{it.suggests}</b> it, from {it.suggests_from === 'selection'
            ? 'the feed’s own selection of its posts' : 'people’s verdicts on its posts'}.</p>}
        <dl className="bs-record">
          <div><dt>People’s verdicts</dt><dd><Record pair={it.verdicts} what="judged" /></dd></div>
          <div><dt>Jev’s reading (shadow)</dt><dd><Record pair={it.jev} what="read" /></dd></div>
          {it.selection != null && <div><dt>Selection</dt><dd>{it.selection[1]
            ? <span className="tnum">{it.selection[0]} selected of {it.selection[1]} the model judged</span>
            : <span className="dim">none judged by the model</span>}</dd></div>}
          {it.quoted_by?.length > 0 && <div><dt>Quoted by</dt><dd>{it.quoted_by.join(', ')}</dd></div>}
        </dl>
        <p className="dim bs-hint">Follow and Unfollow are recorded on the lane’s machine at its next copy; someone then does it in
          {' '}{name}’s signed-in browser. Nothing here follows anyone.</p>
      </div>
    </article>
  )
}

const pct = (x) => (x == null ? '—' : `${Math.round(x * 100)}%`)

function ChannelItem({ it, rule }) {
  const up = it.suggests === 'trust'
  const n = it.approved + it.rejected
  return (
    <article className="bs-item">
      <p className="bs-item-meta"><b>YouTube</b> · channel · tagged <b>{it.tag}</b> now</p>
      <h2 className="bs-item-title bs-item-who">{it.channel || it.target}</h2>
      <p className="bs-item-links">
        <a className="mb-link" href={`https://www.youtube.com/channel/${encodeURIComponent(it.target)}`} target="_blank" rel="noopener noreferrer">Open the channel ↗</a>
      </p>
      <Again d={it.decision} />
      <div className="bs-item-body">
        <p>{up
          ? <>Suggested: <b>trust</b> this channel, from your decisions on its articles.</>
          : <>Suggested: <b>take trust away</b> from this channel, from your decisions on its articles.</>}</p>
        <dl className="bs-record">
          <div><dt>Its articles</dt><dd className="tnum">{it.approved} approved of {n} decided</dd></div>
          <div><dt>Rejected</dt><dd className="tnum">{it.rejected}</dd></div>
          {up && <div><dt>Selection’s picks</dt><dd><Picked sel={it.selection} /></dd></div>}
        </dl>
        {rule && (
          <p className="dim bs-hint">
            {up
              ? <>Trusted means selection takes every upload from this channel without asking the model. Each article is
                {' '}still approved here, so trust adds work rather than removing it. Suggested when at least {rule.min_decided} of
                {' '}its articles are decided and approvals are high enough that the cautious estimate of its approval rate
                {' '}(the Wilson lower bound) is {pct(rule.promote_at)} or more, and selection already picks enough of the
                {' '}videos it scored that the cautious estimate of that share is {pct(rule.min_selected_share)} or more.</>
              : <>Taking trust away tags it <b>{rule.untrust_to}</b>: selection asks the model about each video again.
                {' '}Suggested when at least {rule.min_decided} of its articles are decided and rejections are frequent enough
                {' '}that even the generous estimate of its approval rate (the Wilson upper bound) is under {pct(rule.demote_below)}.</>}
            {' '}Not now changes nothing and hides it until {rule.min_decided} more of its articles are decided.
            {' '}The rule is in contract/lane_trust.yaml.
          </p>
        )}
      </div>
    </article>
  )
}

/** "9 of the 11 videos it scored (14 collected since 11 Dec; 3 not scored yet)". */
function Picked({ sel }) {
  if (!sel) return <span className="dim">not in this copy</span>
  const waiting = sel.collected - sel.scored
  const since = sel.first_collected
    ? ` since ${new Date(sel.first_collected).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}`
    : ''
  return (
    <span className="tnum">{sel.selected} of the {sel.scored} videos it scored ({sel.collected} collected{since}
      {waiting > 0 ? `; ${waiting} not scored yet` : ''})</span>
  )
}

function Again({ d }) {
  if (!d || d.waiting || !d.apply_error) return null
  return (
    <p className="yta-warn">Decided {SAID[d.decision]} by {d.decided_by}, but the lane could not apply it: {d.apply_error}. Decide again.</p>
  )
}

function ArticleItem({ it }) {
  const [st, setSt] = useState({ data: null, err: null })
  useEffect(() => {
    let alive = true
    laneArticle(it.article_id).then((data) => alive && setSt({ data, err: null }))
      .catch((err) => alive && setSt({ data: null, err }))
    return () => { alive = false }
  }, [it.article_id])
  const t = st.data?.text
  return (
    <article className="bs-item">
      <p className="bs-item-meta">
        <b>YouTube</b> · article from {it.channel || 'a channel without a name'}
        {minutes(it.duration_sec) ? ` · ${minutes(it.duration_sec)} video` : ''} · {formatOf(it.video_format)} · written {when(it.created_at)}
        {it.skip_sample && <> · <span title="Skipped by selection, drawn at random to be written anyway, so a wrong skip can be seen">skip sample</span></>}
      </p>
      <h2 className="bs-item-title">{it.title}</h2>
      <p className="bs-item-links">
        <a className="mb-link" href={`https://www.youtube.com/watch?v=${encodeURIComponent(it.yt_video_id || '')}`} target="_blank" rel="noopener noreferrer">Watch the video ↗</a>
      </p>
      <Again d={it.decision} />
      <div className="bs-item-body bs-article">
        {st.err && <p className="yta-warn">Could not read the article: {st.err.message}</p>}
        {!st.data && !st.err && <div className="skel" style={{ height: 240 }} />}
        {st.data && t == null && <p className="yta-warn">This copy carries no article text yet; it appears after the lane’s next copy.</p>}
        {t && (
          <>
            {t.summary ? <p className="bs-summary">{t.summary}</p> : <p className="dim">No summary.</p>}
            {Array.isArray(t.key_takeaways) && t.key_takeaways.length > 0 && (
              <><h3>Key takeaways</h3><ul>{t.key_takeaways.map((k, i) => <li key={i}>{k}</li>)}</ul></>
            )}
            {t.body ? <ArticleBody text={t.body} /> : <p className="dim">No body.</p>}
          </>
        )}
      </div>
    </article>
  )
}

function PostItem({ it }) {
  const name = NAMES[it.platform] || it.platform
  return (
    <article className="bs-item">
      <p className="bs-item-meta">
        <b>{name}</b> · {it.post_kind ? String(it.post_kind).replace(/_/g, ' ') : 'post'}
        {it.community ? ` in ${it.community}` : ''} · {it.created_at ? when(it.created_at) : it.time_text || `seen ${when(it.started_at)}`}
      </p>
      <h2 className="bs-item-title bs-item-who">{it.author || 'No author read'}</h2>
      <Again d={it.decision} />
      <div className="bs-item-body">
        <p className="bs-post-text">{it.text || <i className="dim">No text was read from this post.</i>}{it.text_cut ? '…' : ''}</p>
        {it.text_cut && <p className="dim bs-hint">The board keeps the first 700 characters; the rest is on {name}.</p>}
      </div>
      <p className="bs-item-links dim tnum">
        {Object.entries(it.engagement || {}).map(([k, v]) => <span key={k}>{fmt(v)} {ENG[k] || k.replace(/_/g, ' ')}</span>)}
        {it.url && <a className="mb-link" href={it.url} target="_blank" rel="noopener noreferrer">Open on {name} ↗</a>}
      </p>
      {/* No status and no reason (2026-12-15): this post is in the week's random
          quota, selected or skipped, and the verdict measures selection. */}
      <p className="bs-why dim">Is this post useful to us? Selection’s answer is hidden so it does not steer yours.</p>
    </article>
  )
}

function Decided({ d, done, total, reload }) {
  const n = Object.keys(done).length
  return (
    <div className="bs-empty">
      <p className="bs-empty-lead">
        {total === 0 ? 'Nothing here needs a person right now.' : `All ${total} decided or skipped.`}
        {n > 0 && ` ${n} decided this visit wait for the lane’s next copy.`}
      </p>
      <button type="button" className="btn btn-ghost" onClick={reload}>Read again</button>
      {d.decided.length > 0 && (
        <>
          <h3 className="bs-rail-h2">Decided here in the last 7 days</h3>
          <DecidedList items={d.decided} />
        </>
      )}
    </div>
  )
}

function DecidedList({ items }) {
  return (
    <ol className="bs-decided">
      {items.map((it) => {
        const x = it.decision
        return (
          <li key={it.key}>
            <span className="bs-decided-what">
              <b>{NAMES[it.platform]}</b> · {it.kind === 'article' ? it.title
                : it.kind === 'channel' ? `channel ${it.channel || it.target}`
                  : it.kind === 'account' ? `account ${it.target}` : `post by ${it.author || 'an unknown author'}`}
            </span>
            <span className="bs-decided-state">
              {x.waiting ? <Badge tone="info">{SAID[x.decision]}, waiting for the lane</Badge>
                : x.decision === 'keep' ? <Badge tone="info">not now</Badge>
                : x.apply_error ? <Badge tone="fail" title={x.apply_error}>{SAID[x.decision]}, not applied</Badge>
                  : <Badge tone="pass">{SAID[x.decision]}, applied</Badge>}
              <span className="dim tnum"> {x.decided_by}, {when(x.decided_at)}</span>
            </span>
          </li>
        )
      })}
    </ol>
  )
}

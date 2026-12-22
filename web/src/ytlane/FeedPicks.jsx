import { useCallback, useEffect, useState } from 'react'
import { Badge, Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { adminFeedDiscussions, decideFeedDiscussion } from '../api'
import { BY_KEY } from './Todo'
import '../styles/feed-discussions.css'

/**
 * ADMIN -> BROWSER SOURCES -> TO DO -> FEED PICKS (2026-12-21, PROPOSED,
 * feat/public-discussions; judge/feed_discussions.py admin_view and decide).
 *
 * Today's candidates for /ai-discussions, by platform: posts a feed SELECTED,
 * with the selection's reason and the post's first 280 characters, which are
 * for the person picking and never reach the public page. Ordered by the
 * selection's importance HERE ONLY (rule 3: the public page is newest first).
 *
 * Pick puts a post on the page at once (the write empties the public cache);
 * Strike takes a picked post off; Withdraw, with the poster's request as the
 * reason, takes any post off for good. Up to `daily_cap` picks a UTC day.
 * Posts with no official source are listed with why, and cannot be picked.
 *
 * Named "Feed picks", not "Discussions": Admin -> Discussions is readers' own
 * posts (contract/discussions.yaml).
 */

const PLATFORM = { x: 'X', reddit: 'Reddit', substack: 'Substack', github: 'GitHub', dailydev: 'daily.dev' }
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : '—')
const STATE = { picked: 'on the page', struck: 'struck', withdrawn: 'withdrawn' }
const TIME_FROM = {
  x_post_id: 'time from the post id', feed_record: 'time from the feed page',
  rss: 'time from RSS', github_api: 'last push, from GitHub',
  dailydev_api: 'time on daily.dev, from its API',
}

export default function FeedPicks() {
  const [tick, setTick] = useState(0)
  const [st, setSt] = useState({ data: null, err: null })
  const [by, setBy] = useState(() => localStorage.getItem(BY_KEY) || '')
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState(null)
  useEffect(() => { localStorage.setItem(BY_KEY, by) }, [by])
  useEffect(() => {
    let alive = true
    adminFeedDiscussions().then((data) => alive && setSt({ data, err: null }))
      .catch((err) => alive && setSt({ data: null, err }))
    return () => { alive = false }
  }, [tick])

  const act = useCallback(async (row, action) => {
    let note = null
    if (action === 'withdraw') {
      // eslint-disable-next-line no-alert -- one short reason, asked at the moment of the act
      note = window.prompt('Why is it withdrawn? If the poster asked, say so.')
      if (!note || !note.trim()) return
    }
    if (!by.trim()) { setMsg({ bad: true, text: 'Write your name first: every pick says who made it.' }); return }
    setBusy(`${row.platform}|${row.post_id}`)
    setMsg(null)
    try {
      await decideFeedDiscussion(row.platform, row.post_id, action, by.trim(), note)
      setMsg({ bad: false, text: `${PLATFORM[row.platform]} post ${action === 'pick' ? 'picked: it is on the page now' : action === 'strike' ? 'struck: it is off the page now' : 'withdrawn'}.` })
      setTick((t) => t + 1)
    } catch (e) {
      setMsg({ bad: true, text: e.message })
    } finally {
      setBusy('')
    }
  }, [by])

  if (st.err) {
    return <Notice icon={<IconAlert />}><b>Could not read the feed picks.</b> {st.err.message}</Notice>
  }
  if (!st.data) return <div className="skel" style={{ height: 200 }} />
  const d = st.data
  if (d.reason) return <Notice icon={<IconAlert />}><b>Feed picks.</b> {d.reason}</Notice>
  const full = d.today.picked >= d.today.cap
  const platforms = Object.keys(d.platforms || {})

  return (
    <section className="fp" aria-labelledby="fp-h">
      <header>
        <h2 id="fp-h" className="fp-h">Feed picks for What&apos;s being discussed</h2>
        <p className="fp-sub">
          <span className="tnum">{d.today.picked} of {d.today.cap}</span> picked today (UTC).{' '}
          {d.feeds.last_read_at
            ? <>The feeds last read {when(d.feeds.last_read_at)}{d.feeds.stale && <b className="fp-bad"> - more than {d.feeds.stale_after_hours} hours ago</b>}.</>
            : <b className="fp-bad">The feeds have not written a session yet.</b>}
          {' '}Candidates are posts from the last {d.max_age_days} days; the reason and excerpt are yours only and never on the page.
        </p>
        <label className="fp-by">Your name <input value={by} onChange={(e) => setBy(e.target.value)} placeholder="who picks" /></label>
        {msg && <p className={msg.bad ? 'fp-msg fp-bad' : 'fp-msg'} role="status">{msg.text}</p>}
      </header>

      {platforms.map((p) => {
        const rows = d.candidates[p] || []
        const none = d.no_official_source[p] || []
        return (
          <div key={p} className="fp-plat">
            <h3 className="fp-h3">{PLATFORM[p] || p} <Badge>{rows.length} to pick from</Badge>
              {none.length > 0 && <Badge tone="warn">{none.length} with no official source</Badge>}</h3>
            {rows.length === 0 && <p className="fp-dim">Nothing to pick from {PLATFORM[p] || p} in the last {d.max_age_days} days.</p>}
            <ol className="fp-list">
              {rows.map((r) => (
                <li key={r.post_id} className="fp-row">
                  <div className="fp-main">
                    <p className="fp-meta">
                      {r.form === 'official'
                        ? <><b>{r.official_title}</b> · {r.official_author ? `${r.official_author}, ` : 'no author named, '}{r.official_source_name} (asked {when(r.official_fetched_at)})</>
                        : <span>Shown as {PLATFORM[p]}&apos;s embed</span>}
                      {' '}· posted {when(r.posted_at)} ({TIME_FROM[r.posted_at_from] || r.posted_at_from})
                      {r.importance != null && <> · importance {Math.round(r.importance)}</>}
                      {' '}· selected by {r.session_id}, {when(r.selected_at)}
                      {' '}· <a href={r.url} target="_blank" rel="noopener noreferrer">open ↗</a>
                      {r.official_source_url && (
                        <>{' '}· <a href={r.official_source_url} target="_blank" rel="noopener noreferrer">original ↗</a></>
                      )}
                    </p>
                    {r.candidate_reason && <p className="fp-why">{r.candidate_reason}</p>}
                    {r.candidate_excerpt && <p className="fp-ex">{r.candidate_excerpt}</p>}
                    {!r.candidate_reason && !r.candidate_excerpt && <p className="fp-dim">Reason and excerpt cleared after {d.retention_days} days.</p>}
                  </div>
                  <div className="fp-acts">
                    <button type="button" className="btn btn-primary" disabled={full || busy !== ''} onClick={() => act(r, 'pick')}
                            title={full ? `Today's ${d.today.cap} picks are taken` : 'Put it on the page now'}>Pick</button>
                    <button type="button" className="btn btn-ghost" disabled={busy !== ''} onClick={() => act(r, 'withdraw')}>Withdraw</button>
                  </div>
                </li>
              ))}
            </ol>
            {none.length > 0 && (
              <details className="fp-none">
                <summary>{none.length} not offered: no official source</summary>
                <ul>{none.map((r) => <li key={r.post_id}><a href={r.url} target="_blank" rel="noopener noreferrer">{r.post_id}</a> - {r.no_source_reason}</li>)}</ul>
              </details>
            )}
          </div>
        )
      })}

      <div className="fp-plat">
        <h3 className="fp-h3">Decided in the last 14 days</h3>
        {d.decided.length === 0 && <p className="fp-dim">Nothing picked yet.</p>}
        <ol className="fp-list">
          {d.decided.map((r) => (
            <li key={`${r.platform}|${r.post_id}`} className="fp-row">
              <div className="fp-main">
                <p className="fp-meta">
                  <Badge tone={r.state === 'picked' ? 'pass' : 'mute'}>{STATE[r.state] || r.state}</Badge>{' '}
                  {PLATFORM[r.platform]} · {r.form === 'official' ? r.official_title : r.post_id} · by {r.decided_by}, {when(r.decided_at)}
                  {r.note && <> · {r.note}</>}{' '}· <a href={r.url} target="_blank" rel="noopener noreferrer">open ↗</a>
                </p>
              </div>
              <div className="fp-acts">
                {r.state === 'picked' && <button type="button" className="btn btn-ghost" disabled={busy !== ''} onClick={() => act(r, 'strike')}>Strike</button>}
                {r.state !== 'withdrawn' && <button type="button" className="btn btn-ghost" disabled={busy !== ''} onClick={() => act(r, 'withdraw')}>Withdraw</button>}
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}

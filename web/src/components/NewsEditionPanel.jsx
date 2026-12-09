import { useCallback, useEffect, useMemo, useState } from 'react'
import { adminNewsEditions, approveNewsEdition } from '../api'
import '../styles/blog-live.css'
import '../styles/evidence.css'

/**
 * ADMIN -> NEWS EDITION (2026-11-30, PROPOSED with feat/data-representation).
 *
 * The editor-in-chief proposes an edition for the public News page once a day
 * (judge/news_edition.py): a paragraph per story, the order of Most discussed,
 * groups to join, community posts to attach or take off, and pairs of opposite
 * views. Code has already checked each item and refused the ones that fail -
 * a number its sources do not carry, words copied from a source, a post that
 * was not the story's candidate or cannot be shown publicly, two reports on the
 * same side. A refused item is shown with its reasons and can never be used.
 *
 * What code cannot judge is the approver's: whether a paragraph says what its
 * sources say, whether two groups are one event, whether a post is about the
 * story. So every passing item is listed in the form a reader would see it,
 * with a box to keep it; untick any to strike it, then approve the edition
 * once, with your name. Only approved, unstruck items reach /ai-news.
 */

const day = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }) + ' UTC' : '')

const KIND = {
  order: 'Order of Most discussed',
  paragraph: 'Paragraph',
  merge: 'Join groups',
  split: 'Take headlines out',
  attach: 'Attach posts',
  detach: 'Take posts off',
  debate: 'Two views',
}

function Pointer({ p }) {
  if (p.kind === 'embed') {
    const url = p.platform === 'x'
      ? `https://x.com/i/status/${p.status_id}`
      : `https://www.reddit.com/comments/${p.post_id}`
    return <a href={url} target="_blank" rel="noopener noreferrer">{p.platform === 'x' ? 'X' : 'Reddit'} post {p.post_id || p.status_id} ↗</a>
  }
  return <a href={p.url} target="_blank" rel="noopener noreferrer">{p.title} <span className="dim">({p.platform}) ↗</span></a>
}

/** What a passing item would put on the page. */
function Preview({ item, titles }) {
  const p = item.public
  if (!p) return null
  switch (item.kind) {
    case 'order':
      return (
        <ol className="ev-text" style={{ margin: 0, paddingLeft: 20 }}>
          {p.order.map((k) => <li key={k}>{titles[k] || <span className="mono">{k}</span>}</li>)}
        </ol>
      )
    case 'paragraph':
      return <p className="ev-text">{p.text} <span className="dim">(checked against {p.from} {p.from === 1 ? 'headline' : 'headlines'})</span></p>
    case 'merge':
      return <p className="ev-text">Folds in: {p.keys.map((k) => titles[k] || k).join(' · ')}</p>
    case 'split':
      return <p className="ev-text">Takes out, as stories of their own: {p.titles.map((t, i) => t || p.headlines[i]).join(' · ')}</p>
    case 'attach':
    case 'detach':
      return <ul className="ev-text" style={{ margin: 0, paddingLeft: 20 }}>{p.map((x, i) => <li key={i}><Pointer p={x} /></li>)}</ul>
    case 'debate':
      return (
        <div className="stack stack-1">
          <p className="ev-text"><b>{p.label}</b></p>
          {p.sides.map((s, i) => (
            <p key={i} className="ev-text">
              {s.kind === 'feed'
                ? <>{s.polarity === 'negative' ? 'Problems' : 'Working'} · {s.model_name}: {s.paraphrase} <span className="dim">({s.source?.platform})</span></>
                : <>Community post: <Pointer p={s.pointer} /></>}
            </p>
          ))}
        </div>
      )
    default:
      return null
  }
}

function Edition({ ed, onApproved }) {
  const proposed = ed.status === 'proposed'
  const [kept, setKept] = useState(() => new Set(ed.items.filter((i) => i.ok).map((i) => i.id)))
  const [by, setBy] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const titles = useMemo(() => Object.fromEntries(ed.items.filter((i) => i.story && i.story_title).map((i) => [i.story, i.story_title])), [ed])
  const struckBefore = new Set(ed.struck || [])
  const passing = ed.items.filter((i) => i.ok)
  const refused = ed.items.filter((i) => !i.ok)

  const toggle = (id) => setKept((k) => {
    const n = new Set(k)
    if (n.has(id)) n.delete(id)
    else n.add(id)
    return n
  })

  const approve = async () => {
    setBusy(true)
    setErr(null)
    try {
      const struck = passing.map((i) => i.id).filter((id) => !kept.has(id))
      await approveNewsEdition(ed.id, struck, by.trim())
      onApproved()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="qb-item">
      <div className="qb-meta">
        <b>Edition of {ed.edition_date}</b>
        <span className="dim">{ed.status}{ed.approved_by ? ` by ${ed.approved_by}, ${day(ed.approved_at)}` : ''}</span>
        <span className="dim">written by <span className="mono">{ed.writer}</span>, {day(ed.created_at)}</span>
        <span className="dim">{passing.length} of {ed.items.length} items passed the checks</span>
      </div>

      <div className="ev-list">
        {passing.map((i) => {
          const live = proposed ? kept.has(i.id) : !struckBefore.has(i.id)
          return (
            <div key={i.id} className="ev-item" style={live ? undefined : { opacity: 0.55 }}>
              <div className="ev-meta">
                <label style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                  <input type="checkbox" checked={live} disabled={!proposed} onChange={() => toggle(i.id)} />
                  <b>{KIND[i.kind] || i.kind}</b>
                </label>
                {i.story_title && <span>{i.story_title}</span>}
                {!proposed && !live && <span className="dim">struck</span>}
              </div>
              <Preview item={i} titles={titles} />
              {i.reviewer_note && <span className="ev-flag">⚑ {i.reviewer_note}</span>}
            </div>
          )
        })}
      </div>

      {refused.length > 0 && (
        <details>
          <summary className="dim">{refused.length} {refused.length === 1 ? 'item' : 'items'} refused by the checks (never shown, never corrected)</summary>
          <div className="ev-list" style={{ marginTop: 8 }}>
            {refused.map((i) => (
              <div key={i.id} className="ev-item ev-flagged">
                <div className="ev-meta"><b>{KIND[i.kind] || i.kind}</b>{i.story_title && <span>{i.story_title}</span>}</div>
                <p className="ev-text ev-dim">{i.problems.join('; ')}</p>
              </div>
            ))}
          </div>
        </details>
      )}

      {proposed && (
        <div className="qb-actions">
          <input className="lv-search qb-note" placeholder="Your name (required)" value={by} onChange={(e) => setBy(e.target.value)} />
          <button type="button" className="btn" disabled={busy || !by.trim()} onClick={approve}>
            Approve {kept.size} of {passing.length} items
          </button>
          {err && <span className="lv-note lv-warn">{err}</span>}
        </div>
      )}
    </div>
  )
}

export default function NewsEditionPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const load = useCallback(() => {
    setErr(null)
    adminNewsEditions().then(setData).catch((e) => setErr(e.message))
  }, [])
  useEffect(load, [load])

  if (err && !data) return <p className="dim">The editions could not be read: {err}</p>
  if (!data) return <div className="skel" style={{ height: 160 }} />

  return (
    <div className="stack stack-3">
      <p className="dim qb-intro">
        The editor proposes one edition a day for the public News page; code has checked every item. Read each one as a
        reader would, untick any you would not publish, and approve once with your name. Only the newest approved edition
        is used, and only its ticked items.
      </p>
      {data.editions.length === 0
        ? <p className="dim">No edition has been proposed yet.</p>
        : data.editions.map((ed) => <Edition key={ed.id} ed={ed} onApproved={load} />)}
    </div>
  )
}

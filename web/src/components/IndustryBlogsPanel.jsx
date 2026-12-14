import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminIndustryBlogs, decideIndustryBlog } from '../api'
import '../styles/blog-live.css'
import '../styles/evidence.css'
import { KitePulseTag } from './KitePulseNote'

/**
 * ADMIN -> AI IN INDUSTRIES BLOGS (2026-12-01, PROPOSED with feat/industry-blogs).
 *
 * Stories about AI in one industry each, shown under Blogs -> AI in industries
 * once approved here (judge/industry_blogs.py). They are written by hand for now
 * and stored with `scripts/industry_blogs.py ingest`, which has already checked
 * each one for missing fields and for markup a page must not run. What code
 * cannot judge is the approver's: whether the story is fair and says what its
 * sources say. So each story opens as a reader will see it (Preview), and is
 * approved, rejected or moved back with the approver's name.
 */

const TABS = [['pending', 'Waiting'], ['approved', 'Approved'], ['rejected', 'Rejected']]
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '')
const storyPath = (p) => `/blogs/ai-in-industries/${encodeURIComponent(p.domain)}/${encodeURIComponent(p.slug)}`

function Row({ p, by, onDecided }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const decide = async (decision) => {
    setBusy(true)
    setErr(null)
    try {
      await decideIndustryBlog(p.slug, decision, by.trim(), note.trim() || null)
      onDecided()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="qb-item">
      <div className="qb-meta">
        <b>{p.title}</b>
        <KitePulseTag piece={p} />
        <span className="dim">{p.kind} · written by <span className="mono">{p.writer}</span>, stored {when(p.stored)}</span>
        {p.status !== 'pending' && p.decided_by && <span className="dim">{p.status} by {p.decided_by}, {when(p.decided_at)}</span>}
      </div>
      {/* A story moved back keeps its earlier decision here (judge/industry_blogs.py decide). */}
      {p.decision_note && <p className="dim qb-why">Note: {p.decision_note}</p>}
      <div className="qb-actions">
        {/* SAME TAB, ON PURPOSE (2026-12-02): the preview reads Admin's endpoint with the
            sign-in, which is kept per tab (sessionStorage, src/auth.js). A new tab opened
            with rel="noopener" starts without it and the API refuses the preview. */}
        <Link className="btn btn-ghost" to={`${storyPath(p)}?preview=1`}>Preview</Link>
        {p.status === 'pending' ? (
          <>
            <input className="lv-search qb-note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            <button type="button" className="btn" disabled={busy || !by.trim()} onClick={() => decide('approve')}>Approve</button>
            <button type="button" className="btn btn-ghost" disabled={busy || !by.trim()} onClick={() => decide('reject')}>Reject</button>
          </>
        ) : (
          <>
            <input className="lv-search qb-note" placeholder="Why (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            <button type="button" className="btn btn-ghost" disabled={busy || !by.trim()} onClick={() => decide('move_back')}>Move back to waiting</button>
          </>
        )}
        {/* Why the buttons are grey: every decision records who made it. */}
        {!by.trim() && <span className="dim">Type your name above to {p.status === 'pending' ? 'approve or reject' : 'move it back'}.</span>}
        {err && <span className="lv-note lv-warn">{err}</span>}
      </div>
    </div>
  )
}

export default function IndustryBlogsPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [tab, setTab] = useState('pending')
  const [by, setBy] = useState('')
  const load = useCallback(() => {
    setErr(null)
    adminIndustryBlogs().then(setData).catch((e) => setErr(e.message))
  }, [])
  useEffect(load, [load])

  const byDomain = useMemo(() => {
    const groups = new Map()
    for (const p of (data?.posts || []).filter((x) => x.status === tab)) {
      if (!groups.has(p.domain)) groups.set(p.domain, { name: p.domain_name, posts: [] })
      groups.get(p.domain).posts.push(p)
    }
    return [...groups.entries()]
  }, [data, tab])

  if (err && !data) return <p className="dim">The stories could not be read: {err}</p>
  if (!data) return <div className="skel" style={{ height: 160 }} />
  if (data.reason) return <p className="dim">{data.reason}</p>

  return (
    <div className="stack stack-3">
      <p className="dim qb-intro">
        Stories for Blogs → AI in industries, one industry each. They are written by hand for now and stored
        with <span className="mono">scripts/industry_blogs.py ingest</span>, which checks every field and the
        markup first. Open each one with Preview, read it as a reader would, then approve or reject it with your
        name. Only approved stories are shown.
      </p>
      <div className="qb-actions">
        <input className="lv-search qb-note" placeholder="Your name (required to approve or reject)" value={by} onChange={(e) => setBy(e.target.value)} />
        <Link className="btn btn-ghost" to="/blogs/ai-in-industries" target="_blank" rel="noopener">Open the public page ↗</Link>
      </div>
      <div className="qb-stats">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" className={`btn${tab === k ? '' : ' btn-ghost'}`} onClick={() => setTab(k)}>
            {label} ({data.posts.filter((p) => p.status === k).length})
          </button>
        ))}
      </div>
      {byDomain.length === 0
        ? <p className="dim">Nothing here.</p>
        : byDomain.map(([key, g]) => (
          <section key={key} className="stack stack-2">
            <h3 style={{ margin: '8px 0 0' }}>{g.name} <span className="dim">({g.posts.length})</span></h3>
            {g.posts.map((p) => <Row key={p.slug} p={p} by={by} onDecided={load} />)}
          </section>
        ))}
    </div>
  )
}

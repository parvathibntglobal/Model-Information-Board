import { useCallback, useEffect, useState } from 'react'
import { adminNewsReportPictureBlob, adminNewsReports, decideNewsReport } from '../api'
import { ReportBody, ReportPicture } from '../news/reports'
import '../styles/blog-live.css'
import '../styles/evidence.css'
import '../styles/news-stories.css'

/**
 * ADMIN -> OUR REPORTS (2026-11-30, PROPOSED with feat/data-representation).
 *
 * The reporter (Claude Code) writes reports for the News page's third column
 * from everything the board holds (judge/news_reports.py). Code has checked
 * every part: each paragraph's numbers against the sources it cites, quotes
 * word for word, no copying from a source, posts only as the public pages may
 * show them. A report with any failing part was refused and is listed with its
 * reasons; it can never be approved.
 *
 * What code cannot judge is the approver's: whether each paragraph says what
 * its sources say, and whether the report is fair. So each report is shown as
 * a reader will see it, with every paragraph's sources beside it.
 */

const TABS = [['proposed', 'Waiting'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['refused', 'Refused by the checks']]

const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '')

/** A draft's generated picture: fetched with the sign-in token (a draft's
 *  picture is not public until its report is approved), with what made it. */
function GeneratedPicture({ pic, made, label }) {
  const [src, setSrc] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let live = true
    let url = null
    adminNewsReportPictureBlob(pic.id)
      .then((b) => { url = URL.createObjectURL(b); if (live) setSrc(url) })
      .catch((e) => { if (live) setErr(e.message) })
    return () => { live = false; if (url) URL.revokeObjectURL(url) }
  }, [pic.id])
  return (
    <div className="stack stack-1">
      {err && <p className="lv-note lv-warn">The picture could not be read: {err}</p>}
      {src && <ReportPicture pic={pic} label={label} src={src} lead />}
      {made && (
        <p className="dim" style={{ fontSize: 12 }}>
          Made by <span className="mono">{made.model}</span>, {made.width}×{made.height},{' '}
          {made.usd == null ? 'cost not reported' : `$${made.usd.toFixed(4)}`}. Prompt as sent: “{made.prompt}”
        </p>
      )}
      <span className="ev-flag">⚑ Look at the picture: no real person, logo, readable text or event shown as if photographed.</span>
    </div>
  )
}

function Report({ r, onDecided, label }) {
  const [by, setBy] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  const decide = async (decision) => {
    setBusy(true)
    setErr(null)
    try {
      await decideNewsReport(r.id, decision, by.trim(), note.trim() || null)
      onDecided()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const failing = r.checks.filter((p) => !p.ok)
  return (
    <div className="qb-item">
      <div className="qb-meta">
        <b>{r.public?.headline || r.report.headline}</b>
        <span className="dim">{r.status}{r.decided_by ? ` by ${r.decided_by}, ${when(r.decided_at)}` : ''}</span>
        <span className="dim">written by <span className="mono">{r.writer}</span>, {when(r.created_at)}</span>
        {/* contract/kite_pulse_mix.yaml: 1-2 in every 5 reports end on our product. */}
        {r.public?.kite_pulse && <span className="dim">Kite Pulse report: ends with a section on the product</span>}
      </div>
      {r.public ? (
        <details open={r.status === 'proposed'}>
          <summary className="dim">The report as a reader will see it ({r.public.words} words, {r.public.sources.length} sources)</summary>
          <div style={{ marginTop: 8 }}>
            <p className="nx-story-excerpt" style={{ fontSize: 16 }}>{r.public.standfirst}</p>
            {r.public.picture?.kind === 'generated'
              ? <GeneratedPicture pic={r.public.picture} made={r.generated_picture} label={label} />
              : <ReportPicture pic={r.public.picture} label={label} lead />}
            <ReportBody r={r.public} />
          </div>
        </details>
      ) : (
        <div className="ev-list">
          {failing.map((p) => (
            <div key={p.id} className="ev-item ev-flagged">
              <div className="ev-meta"><b>{p.id}</b></div>
              <p className="ev-text ev-dim">{p.problems.join('; ')}</p>
            </div>
          ))}
        </div>
      )}
      {r.decision_note && <p className="dim qb-why">Note: {r.decision_note}</p>}
      {r.status === 'proposed' && (
        <>
          <span className="ev-flag">⚑ Code checked numbers, quotes, copying and posts. Read it for faithfulness and fairness.</span>
          <div className="qb-actions">
            <input className="lv-search qb-note" placeholder="Your name (required)" value={by} onChange={(e) => setBy(e.target.value)} />
            <input className="lv-search qb-note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            <button type="button" className="btn" disabled={busy || !by.trim()} onClick={() => decide('approve')}>Approve</button>
            <button type="button" className="btn btn-ghost" disabled={busy || !by.trim()} onClick={() => decide('reject')}>Reject</button>
            {err && <span className="lv-note lv-warn">{err}</span>}
          </div>
        </>
      )}
    </div>
  )
}

export default function NewsReportsPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [tab, setTab] = useState('proposed')
  const load = useCallback(() => {
    setErr(null)
    adminNewsReports().then(setData).catch((e) => setErr(e.message))
  }, [])
  useEffect(load, [load])

  if (err && !data) return <p className="dim">The reports could not be read: {err}</p>
  if (!data) return <div className="skel" style={{ height: 160 }} />

  const shown = data.reports.filter((r) => r.status === tab)
  return (
    <div className="stack stack-3">
      <p className="dim qb-intro">
        Our reporter writes 3 to 5 analysis pieces a day for the News page&apos;s first column, each with a
        publisher&apos;s picture or a generated one. Read each one as a reader would, look at its picture, and
        approve or reject it with your name. Only approved pieces are published.
      </p>
      <div className="qb-stats">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" className={`btn${tab === k ? '' : ' btn-ghost'}`} onClick={() => setTab(k)}>
            {label} ({data.reports.filter((r) => r.status === k).length})
          </button>
        ))}
      </div>
      {shown.length === 0
        ? <p className="dim">Nothing here.</p>
        : shown.map((r) => <Report key={r.id} r={r} onDecided={load} label={data.picture_label} />)}
    </div>
  )
}

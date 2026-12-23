import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminIndustryAi, adminIndustryAiRunLog, adminJevHidden, adminSchedules } from '../api'
import { Badge, Notice } from './ui'
import { IconAlert, IconGrid } from './Icons'
import { when } from '../scheduleWords'
import { PLATFORM_LABEL } from '../industry-ai/parts'

/**
 * Admin -> Board & content -> AI in industries (2026-11-25, Parvathi): the state
 * of the Industry AI data, for the team. A signed-in page, so this is not "what
 * the public page holds" like the two panels beside it, but what the stored data
 * is and whether it needs a hand:
 *
 *   rules       which rules version the stored labels carry, against the
 *               contract's - a mismatch means a `--relabel` is owed
 *   waiting     posts saved but not labelled (a labelling that failed)
 *   unread      posts counted "not readable": a picture or video with too few
 *               words to judge (#676), apart from kept and filtered out
 *   switches    the contract's harvest and observer switches, and the scheduled
 *               run's on/off switch (read from GitHub, as Scheduler does)
 *   runs        the last runs, with requests against each platform's cap
 *   jev hidden  the kept posts Jev's hide rule leaves out of AI Watch's list, each with
 *               the confidence it was hidden at (Anooj's condition 3, #760, 2026-12-21)
 *   retention   text cleared so far, and due at the next run
 *
 * WIRED to GET /admin/industry-ai (judge/industry_ai/view.py industry_ai_admin),
 * GET /admin/industry-ai/jev-hidden (`jev_hidden_posts`) and GET /admin/schedules. Read-only. Every number comes from them (rule 11).
 *
 * AI WATCH ONLY (2026-12-15, anooj on #760): the old "AI in industries" section went
 * with its pages. The panel shows AI Watch's switch, posts (`arms.watch`), labels by
 * rules version, text retention and requests per run, and counts the old keyword
 * search's archive in one cell (`arms.keyword`): hidden, never relabelled.
 */

// One set of platform labels for every AI in industries view (#668 review).
const PLATFORM = PLATFORM_LABEL
const n = (v) => (v ?? 0).toLocaleString('en-GB')

function Cell({ k, v, sub }) {
  return (
    <div className="adm-plan-cell">
      <span className="label">{k}</span>
      <span className="adm-plan-v">{v}</span>
      {sub && <span className="dim" style={{ fontSize: 11 }}>{sub}</span>}
    </div>
  )
}

function onOff(v) {
  if (v === true) return <span className="run-ok">● on</span>
  if (v === false) return <Badge tone="fail">off</Badge>
  return 'not set'
}

/** Requests a run's watch queries used against AI Watch's caps, per platform. */
function Requests({ used, caps }) {
  const keys = Object.keys(used || {}).filter((k) => used[k])
  if (!keys.length) return <span className="dim">none</span>
  return keys.map((k) => (
    <span key={k} className="iai-adm-req">
      {PLATFORM[k] || k} <span className="tnum">{n(used[k])}</span>
      {caps?.[k] != null && <span className="dim tnum"> / {caps[k]}</span>}
    </span>
  ))
}

/** One run's printed log (#769), read when it is opened, never with the list. */
function RunLog({ runId }) {
  const [got, setGot] = useState({ log: undefined, err: null })
  useEffect(() => {
    let live = true
    adminIndustryAiRunLog(runId)
      .then((r) => live && setGot({ log: r.log, err: null }))
      .catch((e) => live && setGot({ log: undefined, err: e.message || 'could not be read' }))
    return () => { live = false }
  }, [runId])
  if (got.err) return <span className="dim" style={{ fontSize: 11 }}>The log could not be read: {got.err}</span>
  if (got.log === undefined) return <span className="dim" style={{ fontSize: 11 }}>Reading the log…</span>
  if (got.log === null) return <span className="dim" style={{ fontSize: 11 }}>This run kept no log.</span>
  return (
    <pre className="mono" style={{ fontSize: 11, maxHeight: 480, overflow: 'auto', whiteSpace: 'pre-wrap', margin: 0 }}>
      {got.log}
    </pre>
  )
}

/** THE POSTS JEV HIDES (2026-12-21): AI Watch's list leaves these kept posts out and says
 *  how many; this is where a person reads them. Each carries the confidence Jev gave it.
 *  Paged, newest first. The count and its denominator come from the server (rule 7). */
function JevHidden() {
  const [st, setSt] = useState({ d: null, items: [], err: null, busy: true })
  const load = (offset) => {
    setSt((s) => ({ ...s, busy: true }))
    adminJevHidden(offset, 25)
      .then((d) => setSt((s) => ({ d, items: offset ? [...s.items, ...d.items] : d.items, err: null, busy: false })))
      .catch((e) => setSt((s) => ({ ...s, err: e.message || 'could not be read', busy: false })))
  }
  useEffect(() => { load(0) }, [])
  const { d, items, err, busy } = st
  const kinds = (d?.kinds || []).join(', ')
  return (
    <div className="stack stack-1" id="jev-hidden">
      <span className="label">Posts Jev hid from AI Watch&apos;s list</span>
      {err && <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>}
      {d?.error && <Notice icon={<IconAlert />}>Jev&apos;s hide rule cannot be read, so AI Watch hides nothing: {d.error}</Notice>}
      {d && !d.error && (
        <span className="dim" style={{ fontSize: 11 }}>
          <b className="tnum">{n(d.hidden)}</b> of <span className="tnum">{n(d.of)}</span> kept posts with an answer: Jev read
          them as {kinds} and was at least <span className="tnum">{Math.round(d.min_confidence * 100)}%</span> sure.
          {d.deciding
            ? ' AI Watch’s list leaves them out and says how many; they stay stored and counted in every total.'
            : ' Jev is in shadow: these are the posts it would hide, and AI Watch’s list still shows them.'}
        </span>
      )}
      {items.length > 0 && (
        <div className="tablewrap"><table>
          <thead><tr><th>Posted</th><th>Platform</th><th>Sure</th><th>Found in run</th><th>Post</th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id}>
                <td style={{ whiteSpace: 'nowrap' }}>{when(p.created_at)}</td>
                <td>{PLATFORM[p.platform] || p.platform}</td>
                <td className="tnum">{Math.round(p.confidence * 100)}%</td>
                <td className="mono" style={{ fontSize: 11 }}>{p.run}</td>
                <td style={{ fontSize: 12 }}>
                  {p.excerpt}{' '}
                  {p.url && <a href={p.url} target="_blank" rel="noopener noreferrer">open</a>}
                </td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      {d && !d.error && items.length < d.hidden && (
        <div><button type="button" className="btn btn-ghost" disabled={busy} onClick={() => load(items.length)}>
          {busy ? 'Reading…' : `Show more (${n(d.hidden - items.length)} left)`}</button></div>
      )}
      {d && !d.error && d.hidden === 0 && <span className="dim" style={{ fontSize: 11 }}>No kept post is hidden yet.</span>}
    </div>
  )
}

export default function IndustryAiAdminPanel() {
  const [state, setState] = useState({ data: null, err: null })
  const [openLog, setOpenLog] = useState(null)
  const [sched, setSched] = useState(null)
  useEffect(() => {
    let alive = true
    adminIndustryAi()
      .then((d) => alive && setState({ data: d, err: null }))
      .catch((e) => alive && setState({ data: null, err: e.message }))
    adminSchedules().then((d) => alive && setSched(d)).catch(() => alive && setSched({ feeds: [] }))
    return () => { alive = false }
  }, [])

  const { data, err } = state
  const feed = sched?.feeds?.find((f) => f.key === 'industry-ai')
  const sw = feed?.switch?.state
  const items = data?.items
  const arm = data?.arms?.watch
  const archive = data?.arms?.keyword
  // AI Watch lists its own runs only: a keyword-only or relabel run read no
  // watch list (#673 review, point 1).
  const runs = data?.watch_runs || []
  const versions = Object.entries(data?.versions || {})
  const behind = versions.filter(([v]) => v !== data?.rules_version).reduce((s, [, c]) => s + c, 0)
  const r = data?.retention || {}

  return (
    <section className="card card-flush">
      <div className="card-head">
        <div className="row" style={{ gap: 8 }}>
          <IconGrid width={14} height={14} style={{ color: 'var(--text-3)' }} />
          <span className="label">AI Watch — the stored data</span>
        </div>
        <span className="label">read-only</span>
      </div>
      <div className="card-intro">
        <p className="dim" style={{ fontSize: 'var(--fs-xs)', maxWidth: '78ch', margin: 0, lineHeight: 1.6 }}>
          What the AI Watch pipeline has stored from its watch lists, and whether it needs a hand: its switch,
          posts saved but not labelled, labels by rules version, text retention, and the last runs against its own
          request caps.
          {' '}The page itself is signed in; when the run is scheduled is under Scheduler → AI Watch.
        </p>
      </div>
      <div className="card-body stack stack-4">
        {err && <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>}
        {!data && !err && <div className="skel" style={{ height: 160 }} />}
        {data?.unreadable && <Notice icon={<IconAlert />}>{data.unreadable}</Notice>}

        {data && (
          <div className="adm-plan-grid">
            <Cell k="Harvest (contract)" v={onOff(data.harvest_enabled)} sub="run.enabled: refuses every harvest when off" />
            <Cell k="AI Watch (contract)" v={onOff(data.watch_enabled)} sub="watch.enabled: a hand-started run can still add it" />
            <Cell k="Scheduled runs"
                  v={sw === 'on' ? onOff(true) : sw === 'off' ? onOff(false) : 'can’t be read here'}
                  sub={feed?.next_run ? `next due ${when(feed.next_run)}` : null} />
          </div>
        )}

        {items && (
          <>
            <div className="adm-plan-grid iai-adm-four">
              <Cell k="Posts stored" v={n(arm?.stored)}
                    sub={`${n(arm?.kept)} kept · ${n(arm?.unread)} not readable (picture or video)`} />
              <Cell k="Rules version" v={<span className="mono">{data.rules_version || '–'}</span>}
                    sub={behind ? `${n(behind)} stored post(s) labelled with older rules` : 'every stored label is on it'} />
              <Cell k="Saved, not labelled" v={n(arm?.pending)}
                    sub={arm?.pending ? 'a labelling failed; the next run or --relabel labels them' : 'none waiting'} />
              <Cell k="Text cleared (whole table)" v={n(items.text_cleared)}
                    sub={items.text_due == null ? 'retention not set'
                      : `${n(items.text_due)} due at the next run (after ${r.clear_text_after_days} days)`} />
              {/* THE OLD KEYWORD SEARCH'S POSTS (2026-12-15): kept in the table, shown
                  on no page, never relabelled (judge/industry_ai/view.py KEYWORD_ARM). */}
              <Cell k="Keyword archive" v={n(archive?.stored)}
                    sub="the old keyword search's posts: kept, hidden from every page, not relabelled" /> 
            </div>
            {behind > 0 && (
              <Notice icon={<IconAlert />}>
                {n(behind)} stored post(s) carry labels from older rules than the contract&apos;s{' '}
                <span className="mono">{data.rules_version}</span>, so the page counts them by the old rules.
                A <code>--relabel</code> run (no requests) brings them up to date.
              </Notice>
            )}
            {versions.length > 0 && (
              <span className="dim" style={{ fontSize: 11 }}>
                AI Watch posts&apos; labels, by the rules that made them — {versions.map(([v, c]) => `${v} ${n(c)}`).join(' · ')}
              </span>
            )}

            <div className="stack stack-1">
              <span className="label">The last runs that read the watch lists</span>
              <div className="tablewrap"><table>
                <thead><tr><th>Started</th><th>Run</th><th>Result</th><th>AI Watch: used / cap</th><th>Rules</th><th>Detail</th><th>Log</th></tr></thead>
                <tbody>
                  {runs.length === 0 ? (
                    <tr><td colSpan={7} className="dim">No run has read the watch lists yet.</td></tr>
                  ) : runs.map((run) => (
                    <Fragment key={run.started_at}>
                    <tr>
                      <td>{when(run.started_at)}</td>
                      <td className="dim">{run.mode}</td>
                      <td>{run.status === 'ok' ? <span className="run-ok">✓ ok</span>
                        : <Badge tone={run.status === 'running' ? 'info' : 'fail'}>{run.status}</Badge>}</td>
                      {/* AGAINST AI WATCH'S OWN CAP (#668 review, point 6, rule 7): the
                          run's total per platform split by AI Watch's own queries. */}
                      <td><Requests used={run.requests_watch} caps={data.watch_caps} /></td>
                      <td className="mono" style={{ whiteSpace: 'nowrap' }}>{run.rules_version}</td>
                      <td className="dim" style={{ fontSize: 11 }}>{run.detail || '—'}</td>
                      <td>{run.has_log
                        ? <button type="button" className="btn btn-ghost" style={{ fontSize: 11 }}
                            onClick={() => setOpenLog(openLog === run.id ? null : run.id)}>
                            {openLog === run.id ? 'Hide' : 'Log'}</button>
                        : <span className="dim" style={{ fontSize: 11 }}>not kept</span>}</td>
                    </tr>
                    {openLog === run.id && (
                      <tr><td colSpan={7}><RunLog runId={run.id} /></td></tr>
                    )}
                    </Fragment>
                  ))}
                </tbody>
              </table></div>
              <span className="dim" style={{ fontSize: 11 }}>
                Each run&apos;s log is what it printed, kept on its record (runs from before this change kept none).
                {' '}AI Watch&apos;s requests are its own watch queries, against its own caps (watch.max_requests).
                {' '}Reddit and X are metered.
              </span>
            </div>
          </>
        )}

        <JevHidden />

        <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <Link className="btn btn-ghost" to="/ai-watch">AI Watch →</Link>
          <Link className="btn btn-ghost" to="/ai-watch?view=info">Info: watch lists and rules →</Link>
        </div>
      </div>
    </section>
  )
}

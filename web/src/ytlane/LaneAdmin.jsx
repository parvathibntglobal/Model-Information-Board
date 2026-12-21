import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Notice, Stat } from '../components/ui'
import { IconAlert } from '../components/Icons'
import {
  laneArticles, laneBrowser, laneChannels, laneConfigured, laneFeedPosts, laneOverview, laneTrustList, laneVideos,
} from './api'
import { decideLaneArticle, laneArticle, withdrawLaneArticleDecision } from '../api'
import { ArticleBody } from './markdown'
import '../styles/yt-admin.css'

/**
 * ADMIN -> YOUTUBE LANE (2026-12-14, local branch feat/youtube-lane-build).
 *
 * The lane's own admin, modelled on the team's admin app
 * (team docs/client/05_admin_app_analysis.md): a Dashboard (their processing
 * funnel, job status, errors), a Video list (filters, Selected / Skipped), a
 * Channel list (trust tags, subscriptions), Articles, and - ours - the shared
 * browser that YouTube now uses with the five browser feeds.
 *
 * READ ONLY. Every figure comes from youtube_lane/port/lane_admin.py, plain
 * GETs in READ ONLY transactions served by the localhost launcher. Approving
 * an article locally stays with port/article_review.py; on the deployed board
 * it is a decision stored on the board that the lane applies at its next copy
 * (LaneArticles). Resuming a platform stays with the command line, where a
 * person writes what they checked.
 */

function useLoad(fn, deps) {
  const [st, setSt] = useState({ data: null, err: null, loading: true })
  useEffect(() => {
    let alive = true
    setSt((s) => ({ ...s, loading: true, err: null }))
    fn().then((data) => alive && setSt({ data, err: null, loading: false }))
      .catch((err) => alive && setSt({ data: null, err, loading: false }))
    return () => { alive = false }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  return st
}

function Unread({ err }) {
  if (!laneConfigured) {
    return (
      <Notice icon={<IconAlert />}>
        <b>Could not read the board’s copy of the YouTube lane.</b> {err.message}
      </Notice>
    )
  }
  return (
    <Notice icon={<IconAlert />}>
      <b>Could not read the YouTube lane.</b> {err.message}
      {err.unreachable && (
        <> Start it with <code>youtube_lane/port/serve_read_only.py 8010</code> and set <code>YT_LANE_URL</code> in
          {' '}the repo’s .env, then restart the web dev server.</>
      )}
    </Notice>
  )
}

/* ON THE DEPLOYED BOARD every section reads the board's copy
   (judge/lane_admin_copy.py), so each says when the lane's machine read it:
   an old copy must not read as now (rule 4). */
function CopyNote({ copy }) {
  if (!copy) return null
  return (
    <p className="dim yta-note">
      A copy, read on the lane’s machine at {when(copy.read_at)} and copied here by
      {' '}<code>scripts/sync_lane_admin.py</code>. It changes only at the next copy.
    </p>
  )
}

function Frame({ children }) {
  return <div className="stack stack-3">{children}</div>
}

/* An approved article opens in Admin -> Reader, which reads the lane and so
   exists only where the lane does; on the deployed board its title is plain. */
function ArticleLink({ id, children }) {
  if (!laneConfigured) return children
  return <Link className="mb-link" to={`/admin?p=browser-sources&s=yt-reader&a=${id}`}>{children}</Link>
}

const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : '—')
const dayOf = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '—')
const len = (sec) => {
  if (!sec) return '—'
  const m = Math.round(sec / 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`
}
const n = (x) => (x == null ? '—' : Number(x).toLocaleString('en-GB'))

const SOURCES = {
  HOME: 'Home feed', SUBSCRIPTION: 'Subscriptions', NEW_TO_YOU: 'New to you (chips)',
  KEYWORD: 'Keyword search', HISTORY_COLLECTION: 'Channel history',
}
/* ingestion_runs.source is a different enum from videos.feed_type */
const RUN_SOURCES = {
  HOME: 'Home feed', SUBSCRIPTIONS: 'Subscriptions', KEYWORDS: 'Keyword search',
  NEW_TO_YOU: 'New to you (chips)', CHIP_ROTATION: 'Chip rotation', CHANNEL_HISTORY: 'Channel history',
  AI_FILTERED: 'AI-filtered search',
}
const JOBS = { srt_backfill: 'Caption fetch', publish_video_articles: 'Publish approved write-ups' }
const runName = (r) => (r.kind === 'ingestion'
  ? (RUN_SOURCES[r.name] || r.name)
  : (JOBS[r.name] || r.name.replace(/_/g, ' ')))
const STATUS = {
  SELECTED: ['pass', 'Selected'], SKIPPED: ['mute', 'Skipped'], NEW: ['info', 'Not scored'],
}
const ARTICLE = { approved: 'pass', waiting: 'warn', rejected: 'fail' }
// The selection's format label, beside the title where a person approves (#813
// review): the home page orders its videos by it. Absent, or outside the four the
// article sync stores (judge/video_articles.py FORMATS), it is "no format label":
// unknown, never "other" (rule 6).
const FORMAT_LABELS = ['podcast', 'interview', 'educational', 'other']
const formatOf = (f) => (FORMAT_LABELS.includes(f) ? `format: ${f}` : 'no format label')

function StatusBadge({ s }) {
  const [tone, label] = STATUS[s] || ['mute', s || '—']
  return <Badge tone={tone}>{label}</Badge>
}

/* #748 point 2: a SKIPPED video drawn at random to go on to captions and an
   article anyway, so a person's verdict on it shows whether the skip was right
   (youtube_lane/src/agents/skip_audit.py). */
function SkipSample() {
  return (
    <>
      {' '}
      <span title="Skipped by selection, drawn at random to be processed anyway, so a wrong skip can be seen. Mark its verdict in the export.">
        <Badge tone="mute">skip sample</Badge>
      </span>
    </>
  )
}

function Pager({ total, limit, offset, set }) {
  if (total <= limit) return null
  const page = Math.floor(offset / limit) + 1
  const pages = Math.ceil(total / limit)
  return (
    <div className="yta-pager">
      <button type="button" className="btn btn-ghost" disabled={page <= 1} onClick={() => set(offset - limit)}>← Previous</button>
      <span className="dim tnum">Page {page} of {pages}</span>
      <button type="button" className="btn btn-ghost" disabled={page >= pages} onClick={() => set(offset + limit)}>Next →</button>
    </div>
  )
}

/* ------------------------------------------------------------- dashboard */

export function LaneDashboard() {
  const { data, err } = useLoad(laneOverview, [])
  return (
    <Frame>
      {err && <Unread err={err} />}
      {!data && !err && <div className="skel" style={{ height: 260 }} />}
      <CopyNote copy={data?.copy} />
      {data && <Dashboard d={data} />}
    </Frame>
  )
}

function Dashboard({ d }) {
  const t = d.totals
  const a = d.articles
  const stages = [
    ['Collected', t.videos, 'videos stored'],
    ['Selected', t.selected, `${t.skipped} skipped, ${t.not_scored} not scored`],
    ['Captions', t.captions, `of ${t.selected_in_window} selected videos of 10 min to 3.5 h`],
    ['Audio', null, `not built: OpenAI whisper-1 waits for access (${Math.round(t.selected_in_window_sec / 60)} min waiting)`],
    ['Articles', (a.approved || 0) + (a.rejected || 0) + (a.waiting || 0), 'written from captions'],
    ['Approved', a.approved || 0, `${a.rejected || 0} rejected, ${a.waiting || 0} waiting`],
  ]
  const sources = Object.keys(SOURCES).filter((s) => d.by_source.some((r) => r.source === s))
  const cell = (src, st) => d.by_source.find((r) => r.source === src && r.status === st)?.n || 0
  const hourAgo = Date.now() - 3600e3
  return (
    <>
      <ol className="yta-line" aria-label="The pipeline, stage by stage">
        {stages.map(([name, count, note]) => (
          <li key={name} className={count == null ? 'off' : ''}>
            <span className="yta-line-n tnum">{count == null ? '0' : n(count)}</span>
            <span className="yta-line-t">{name}</span>
            <span className="yta-line-d">{note}</span>
          </li>
        ))}
      </ol>

      <Waiting rows={d.waiting} />

      <section className="stack stack-1">
        <span className="label">Where the videos came from, and what selection made of them</span>
        <div className="tablewrap"><table>
          <thead><tr><th>Source</th><th className="r">Not scored</th><th className="r">Selected</th><th className="r">Skipped</th><th className="r">All</th></tr></thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s}>
                <th scope="row">{SOURCES[s]}</th>
                <td className="r tnum">{cell(s, 'NEW')}</td>
                <td className="r tnum">{cell(s, 'SELECTED')}</td>
                <td className="r tnum">{cell(s, 'SKIPPED')}</td>
                <td className="r tnum">{cell(s, 'NEW') + cell(s, 'SELECTED') + cell(s, 'SKIPPED')}</td>
              </tr>
            ))}
            <tr className="tbl-total"><th scope="row">All sources</th><td className="r tnum">{t.not_scored}</td>
              <td className="r tnum">{t.selected}</td><td className="r tnum">{t.skipped}</td><td className="r tnum">{t.videos}</td></tr>
          </tbody>
        </table></div>
      </section>

      <ByDay rows={d.by_day} />

      <ModelUse rows={d.llm_by_step} all={d.llm} rapid={d.rapidapi} />

      <section className="stack stack-1">
        <span className="label">Latest runs, collection and jobs
          {d.runs_failed_7d != null && <> · {d.runs_failed_7d === 0 ? 'none failed in the last 7 days'
            : <span className="bs-amber">{d.runs_failed_7d} failed or never finished in the last 7 days</span>}</>}</span>
        <div className="tablewrap"><table>
          <thead><tr><th>Started</th><th>What</th><th>Result</th><th>Ended</th></tr></thead>
          <tbody>
            {d.runs.map((r, i) => {
              const dead = !r.ended_at && new Date(r.started_at).getTime() < hourAgo
              return (
                <tr key={i}>
                  <td className="tnum">{when(r.started_at)}</td>
                  <td>{runName(r)}{r.chip_label ? <span className="dim"> · {r.chip_label}</span> : null}</td>
                  <td>{dead ? <Badge tone="warn" title="No end was recorded; the run stopped without finishing">never finished</Badge>
                    : r.status === 'SUCCESS' ? <Badge tone="pass">done</Badge>
                      : <Badge tone={r.status === 'FAILED' ? 'fail' : 'info'}>{String(r.status).toLowerCase().replace('_', ' ')}</Badge>}
                    {r.error_summary ? <span className="dim"> {String(r.error_summary).slice(0, 120)}</span> : null}</td>
                  <td className="tnum dim">{r.ended_at ? when(r.ended_at) : '—'}</td>
                </tr>
              )
            })}
          </tbody>
        </table></div>
      </section>
      <p className="dim yta-note">Read from the lane’s local database at {when(d.read_at)}. Counts are rows, not estimates.</p>
    </>
  )
}

/* WHAT IS WAITING, AND SINCE WHEN (2026-12-17). The team's dashboard answers
   "where is it stuck" with a queue depth per stage and the oldest item in it,
   and a daily row of videos with no article (team docs/dashboard_api_spec.md
   3.3; admin_observability_api.md). Counted by youtube_lane/port/lane_admin.py
   (waiting, by_day, llm_by_step). A board copy taken before these existed
   lacks them, and says so rather than showing zeros (rule 4). */

const daysAgo = (iso) => (iso ? Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 864e5)) : null)
const age = (iso) => {
  const d = daysAgo(iso)
  return d == null ? '' : d === 0 ? 'today' : d === 1 ? '1 day ago' : `${d} days ago`
}

function NotInCopy({ what }) {
  return (
    <p className="dim yta-note">
      {what}: not in this copy. It is read from the lane at the next copy
      {' '}(<code>scripts/sync_lane_admin.py</code>).
    </p>
  )
}

const WAIT = {
  selection: ['Selection', 'collected, not yet selected or skipped'],
  captions: ['Captions', 'selected, 10 min to 3.5 h long, no captions yet'],
  article: ['An article', 'captions in hand, no article written'],
  person: ['A person', 'article written, not yet approved or rejected'],
}
const LAST = { captions: 'last caption attempt', article: 'last article written' }

function waitNote(r) {
  if (r.stage === 'selection' && r.of_which_history) {
    return `${n(r.of_which_history)} of them from channel history`
  }
  if (r.stage === 'captions') {
    const bits = [`${n(r.tried ?? 0)} have had a caption attempt`]
    if (r.outside_window) bits.push(`${n(r.outside_window)} more selected videos are outside the length window and never get captions`)
    return bits.join('; ')
  }
  return null
}

function Waiting({ rows }) {
  if (!rows) return <NotInCopy what="What is waiting" />
  return (
    <section className="stack stack-1">
      <span className="label">What is waiting, stage by stage</span>
      <div className="tablewrap"><table className="yta-wait">
        <thead><tr><th>Waiting for</th><th className="r">Waiting</th><th>Oldest, by the day it was collected</th><th>Stage last did its work</th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const [name, what] = WAIT[r.stage] || [r.stage, '']
            const note = waitNote(r)
            return (
              <tr key={r.stage}>
                <th scope="row">{name}<div className="dim yta-sub">{what}</div>
                  {note && <div className="dim yta-sub">{note}</div>}</th>
                <td className={`r tnum yta-wait-n${r.n > 0 ? ' has' : ''}`}>{n(r.n)}</td>
                <td className="tnum">{r.oldest ? <>{dayOf(r.oldest)} <span className="dim">· {age(r.oldest)}</span></> : <span className="dim">—</span>}</td>
                <td className="tnum">{LAST[r.stage]
                  ? (r.last ? <>{when(r.last)} <span className="dim">· {LAST[r.stage]}, {age(r.last)}</span></> : <span className="dim">never</span>)
                  : <span className="dim" title="No column records when this stage last acted">not recorded</span>}</td>
              </tr>
            )
          })}
        </tbody>
      </table></div>
    </section>
  )
}

function ByDay({ rows }) {
  if (!rows) return <NotInCopy what="Day by day" />
  const tot = (k) => rows.reduce((s, r) => s + (r[k] || 0), 0)
  const cols = [['collected', 'Collected'], ['selected', 'Selected'], ['skipped', 'Skipped'], ['not_scored', 'Not scored'],
    ['with_article', 'With an article'], ['approved', 'Approved'], ['selected_no_article', 'Selected, no article']]
  return (
    <section className="stack stack-1">
      <span className="label">Day by day: the videos collected each day, and what has become of them since (last 14 days)</span>
      <div className="tablewrap"><table className="yta-days">
        <thead><tr><th>Collected on</th>{cols.map(([k, l]) => <th key={k} className="r">{l}</th>)}</tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={cols.length + 1} className="dim">Nothing collected in the last 14 days.</td></tr>}
          {rows.map((r) => (
            <tr key={r.day}>
              {/* a bare date is the lane's calendar day: read it as local midnight, not UTC */}
              <th scope="row" className="tnum">{dayOf(`${r.day}T00:00`)}</th>
              {cols.map(([k]) => <td key={k} className={`r tnum${r[k] ? '' : ' dim'}`}>{n(r[k])}</td>)}
            </tr>
          ))}
          {rows.length > 1 && (
            <tr className="tbl-total"><th scope="row">{rows.length} days</th>
              {cols.map(([k]) => <td key={k} className="r tnum">{n(tot(k))}</td>)}</tr>
          )}
        </tbody>
      </table></div>
      <p className="dim yta-note">A day appears only when something was collected on it, by the lane database’s clock.</p>
    </section>
  )
}

const money = (x) => (x == null ? null : `$${Number(x).toFixed(4)}`)

function ModelUse({ rows, all, rapid }) {
  return (
    <section className="stack stack-1">
      <span className="label">Model use, last 7 days, one row per step</span>
      {!rows ? <NotInCopy what="Model use by step" /> : (
        <div className="tablewrap"><table className="yta-llm">
          <thead><tr><th>Step</th><th className="r">Calls</th><th className="r">By hand</th><th className="r">Failed</th>
            <th className="r">Tokens</th><th className="r">Cost logged</th><th>Last call</th></tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={7} className="dim">No model call in the last 7 days.</td></tr>}
            {rows.map((r) => (
              <tr key={`${r.module}/${r.step}`}>
                <th scope="row">{r.module.replace(/_/g, ' ')}<div className="dim yta-sub">{r.step || <i>no step name</i>}</div></th>
                <td className="r tnum">{n(r.calls)}</td>
                <td className="r tnum">{n(r.by_hand)}</td>
                <td className={`r tnum${r.errors ? ' yta-wait-n has' : ' dim'}`}>{n(r.errors)}</td>
                <td className="r tnum">{r.tokens == null ? <span className="dim">—</span> : n(r.tokens)}</td>
                <td className="r tnum">{r.cost_usd == null ? <span className="dim">none</span> : money(r.cost_usd)}
                  {r.unpriced > 0 && r.cost_usd != null && <div className="dim yta-sub">{n(r.unpriced)} without a cost</div>}</td>
                <td className="tnum">{when(r.last_at)}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      <p className="dim yta-note">
        From the lane’s <code>llm_usage_log</code>. Failed: the row records an error or an HTTP status of 400 or more.
        {' '}Cost logged is that table’s own column, which the team’s code can fill with its token estimate; a blank is
        {' '}unknown, not $0. All time: {n(all.calls)} model answers, {n(all.by_hand)} of them written by hand in Claude Code,
        {' '}{money(all.cost_usd)} logged. RapidAPI: {n(rapid.calls_7d)} calls in the last 7 days
        {rapid.last_at ? `, the last ${when(rapid.last_at)}` : ''}.
      </p>
    </section>
  )
}

/* ---------------------------------------------------------------- videos */

export function LaneVideos() {
  const [status, setStatus] = useState('SELECTED')
  const [source, setSource] = useState('')
  const [q, setQ] = useState('')
  const [typed, setTyped] = useState('')
  const [offset, setOffset] = useState(0)
  useEffect(() => { const t = setTimeout(() => { setQ(typed.trim()); setOffset(0) }, 350); return () => clearTimeout(t) }, [typed])
  const { data, err, loading } = useLoad(() => laneVideos({ status, source, q, limit: 25, offset }), [status, source, q, offset])
  return (
    <Frame>
      <div className="yta-tools">
        <div className="row adm-chiptabs" role="group" aria-label="Selection status">
          {[['SELECTED', 'Selected'], ['SKIPPED', 'Skipped'], ['NEW', 'Not scored'], ['', 'All']].map(([v, l]) => (
            <button key={l} type="button" className={`btn ${status === v ? 'btn-primary' : 'btn-ghost'}`} aria-pressed={status === v}
              onClick={() => { setStatus(v); setOffset(0) }}>{l}</button>
          ))}
        </div>
        <select className="input" value={source} onChange={(e) => { setSource(e.target.value); setOffset(0) }} aria-label="Source">
          <option value="">Every source</option>
          {Object.entries(SOURCES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input className="input" type="search" placeholder="Title or channel" value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Search videos" />
      </div>
      {err && <Unread err={err} />}
      <CopyNote copy={data?.copy} />
      {data && (
        <>
          <span className="dim tnum">{n(data.total)} video{data.total === 1 ? '' : 's'}{loading ? ' · reading…' : ''}</span>
          <div className="tablewrap"><table className="yta-videos">
            <thead><tr><th>Video</th><th>Source</th><th>Status</th><th className="r">Length</th><th>Uploaded</th><th>Captions</th><th>Article</th></tr></thead>
            <tbody>
              {data.items.length === 0 && <tr><td colSpan={7} className="dim">No video matches.</td></tr>}
              {data.items.map((v) => (
                <tr key={v.yt_video_id}>
                  <td>
                    <a className="mb-link" href={`https://www.youtube.com/watch?v=${encodeURIComponent(v.yt_video_id)}`} target="_blank" rel="noopener noreferrer">{v.title}</a>
                    <div className="dim yta-sub">{v.channel || <i>channel without a name</i>}</div>
                    {(v.reason || v.skip_reason) && <div className="dim yta-reason" title={v.reason || v.skip_reason}>{v.reason || v.skip_reason}</div>}
                  </td>
                  <td className="dim">{SOURCES[v.source] || v.source}</td>
                  <td><StatusBadge s={v.status} />{v.skip_sample && <SkipSample />}</td>
                  <td className="r tnum">{len(v.duration_sec)}</td>
                  <td className="tnum">{dayOf(v.published_at)}</td>
                  <td>{v.has_captions ? '✓' : <span className="dim">—</span>}</td>
                  <td>{v.article_status ? (
                    v.article_status === 'approved'
                      ? <ArticleLink id={v.article_id}>approved</ArticleLink>
                      : <Badge tone={ARTICLE[v.article_status] || 'mute'}>{v.article_status}</Badge>
                  ) : <span className="dim">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <Pager total={data.total} limit={25} offset={offset} set={setOffset} />
        </>
      )}
      {!data && !err && <div className="skel" style={{ height: 300 }} />}
    </Frame>
  )
}

/* -------------------------------------------------------------- channels */

export function LaneChannels() {
  const [view, setView] = useState('trust')
  return (
    <Frame>
      <div className="row adm-chiptabs" role="group" aria-label="Channel view">
        {[['trust', 'Trust list'], ['all', 'Every channel']].map(([v, l]) => (
          <button key={v} type="button" className={`btn ${view === v ? 'btn-primary' : 'btn-ghost'}`} aria-pressed={view === v}
            onClick={() => setView(v)}>{l}</button>
        ))}
      </div>
      {view === 'trust' ? <TrustList /> : <AllChannels />}
    </Frame>
  )
}

const TAG_TONE = { trusted: 'pass', reliable: 'info', unknown: 'mute', untrusted: 'fail', mixed: 'warn', dubious: 'warn' }
const GROUPS = [
  ['trusted', 'Trusted: every upload selected, no model check', (c) => c.kind !== 'news' && c.proposed_tag === 'trusted'],
  ['reliable', 'Reliable: credible, but selection still checks each video', (c) => c.kind !== 'news' && c.proposed_tag === 'reliable'],
  ['unknown', 'Left to selection: short-form, vendor or too few uploads', (c) => c.kind !== 'news' && c.proposed_tag === 'unknown'],
  ['news', 'News channels: hidden from the channel list', (c) => c.kind === 'news'],
]

function TrustList() {
  const { data, err } = useLoad(laneTrustList, [])
  const [showNews, setShowNews] = useState(false)
  if (err) return <Unread err={err} />
  if (!data) return <div className="skel" style={{ height: 300 }} />
  const approved = data.status === 'approved'
  const chans = data.channels || []
  return (
    <>
      <CopyNote copy={data.copy} />
      <Notice>
        <b>{approved ? `Approved by ${data.approved_by} on ${data.approved_on}.` : 'A proposal, not applied.'}</b>
        {' '}Built from the {chans.filter((c) => c.subscribed).length} channels this account subscribes to, judged on
        {' '}what they publish: the uploads the lane holds for each (mostly one page of up to 30), counted for length,
        {' '}news and hype titles and AI titles, then read. Channels met only through one selected video are not
        {' '}candidates. {approved ? '' : <>Nothing reaches the database until a person approves the list in
        {' '}<code>youtube_lane/config/trusted_channels.yaml</code> and runs <code>port/apply_trust_list.py --apply</code>.</>}
      </Notice>
      <details className="yta-rule"><summary>The rule, as written in the list</summary>
        <dl>{Object.entries(data.rule || {}).map(([k, v]) => (
          <div key={k}><dt>{k.replace(/_/g, ' ')}</dt><dd>{v}</dd></div>))}</dl>
      </details>
      {GROUPS.map(([key, title, pick]) => {
        const rows = chans.filter(pick)
        if (key === 'news' && !showNews) {
          return (
            <button key={key} type="button" className="btn btn-ghost yta-shownews" onClick={() => setShowNews(true)}>
              Show the {rows.length} news channels
            </button>
          )
        }
        return (
          <section key={key} className="stack stack-1">
            <span className="label">{title} · {rows.length}</span>
            <div className="tablewrap"><table className="yta-trust">
              <thead><tr><th>Channel</th><th>Proposed</th><th>Why</th><th>Now in the database</th></tr></thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.channel_id}>
                    <td><a className="mb-link" href={c.url} target="_blank" rel="noopener noreferrer">{c.name}</a>
                      <div className="dim yta-sub mono">{c.handle || c.channel_id}</div>
                      <div className="dim yta-sub">{c.subscribed ? 'subscribed' : 'not subscribed'}</div></td>
                    <td><Badge tone={TAG_TONE[c.kind === 'news' ? 'unknown' : c.proposed_tag]}>{c.kind === 'news' ? 'news' : c.proposed_tag}</Badge>
                      {c.rule_said !== c.proposed_tag && c.kind !== 'news' && (
                        <div className="dim yta-sub" title="The counting rule's answer; the reading below changed it">rule said {c.rule_said}</div>)}</td>
                    <td><div>{c.rule_said !== c.proposed_tag && c.kind !== 'news' ? <span className="dim">Counting rule: </span> : null}{c.rule_because}</div>
                      {c.reading && <div className="yta-reading">{c.reading}</div>}
                      <div className="dim yta-sub">{c.evidence}</div>
                      {c.examples?.length > 0 && (
                        <details className="yta-ex"><summary className="dim">Longest uploads</summary>
                          <ul>{c.examples.map((e) => <li key={e}>{e}</li>)}</ul></details>)}</td>
                    <td className="dim">{c.db_tag || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          </section>
        )
      })}
    </>
  )
}

function AllChannels() {
  const [onlySelected, setOnlySelected] = useState(false)
  const [sub, setSub] = useState('')
  const [typed, setTyped] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [copied, setCopied] = useState('')
  useEffect(() => { const t = setTimeout(() => { setQ(typed.trim()); setOffset(0) }, 350); return () => clearTimeout(t) }, [typed])
  const { data, err, loading } = useLoad(
    () => laneChannels({ with_selected: onlySelected, subscribed: sub, q, limit: 100, offset }),
    [onlySelected, sub, q, offset],
  )
  const notSubscribed = (data?.items || []).filter((c) => !c.is_subscribed)
  const copy = async () => {
    const text = notSubscribed.map((c) => `${c.name || c.yt_channel_id}\t${c.url}`).join('\n')
    try { await navigator.clipboard.writeText(text); setCopied(`${notSubscribed.length} copied`) } catch { setCopied('could not copy') }
  }
  return (
    <>
      <p className="dim yta-note">Every channel the lane has met, news channels hidden
        {data?.news_hidden ? ` (${data.news_hidden}, listed in the trust list)` : ''}. Tags in the database now:
        {' '}{Object.entries(data?.trust_tags || {}).map(([k, v]) => `${k} ${v}`).join(', ') || '…'}. The team’s own
        {' '}trusted channels are not here: their tags live only in their production database.</p>
      <div className="yta-tools">
        <label className="row yta-check"><input type="checkbox" checked={onlySelected} onChange={(e) => { setOnlySelected(e.target.checked); setOffset(0) }} /> Only channels behind selected videos</label>
        <select className="input" value={sub} onChange={(e) => { setSub(e.target.value); setOffset(0) }} aria-label="Subscribed">
          <option value="">Subscribed or not</option><option value="false">Not subscribed</option><option value="true">Subscribed</option>
        </select>
        <input className="input" type="search" placeholder="Name or handle" value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Search channels" />
        <button type="button" className="btn btn-ghost" disabled={!notSubscribed.length} onClick={copy}
          title="Copies name and link of each channel on this page that the lane's account does not follow">
          Copy the {notSubscribed.length} not subscribed
        </button>
        {copied && <span className="dim" role="status">{copied}</span>}
      </div>
      {err && <Unread err={err} />}
      <CopyNote copy={data?.copy} />
      {data && (
        <>
          <span className="dim tnum">{n(data.total)} channel{data.total === 1 ? '' : 's'}{loading ? ' · reading…' : ''}</span>
          <div className="tablewrap"><table>
            <thead><tr><th>Channel</th><th>Subscribed</th><th>Trust tag</th><th className="r">Videos</th><th className="r">Selected</th><th className="r">Approved articles</th></tr></thead>
            <tbody>
              {data.items.length === 0 && <tr><td colSpan={6} className="dim">No channel matches.</td></tr>}
              {data.items.map((c) => (
                <tr key={c.yt_channel_id}>
                  <td><a className="mb-link" href={c.url} target="_blank" rel="noopener noreferrer">{c.name || <i>no name stored</i>}</a>
                    <div className="dim yta-sub mono">{c.handle || c.yt_channel_id}</div></td>
                  <td>{c.is_subscribed ? <Badge tone="pass">yes</Badge> : <span className="dim">no</span>}</td>
                  <td className="dim">{c.trust_tag || '—'}</td>
                  <td className="r tnum">{c.videos}</td>
                  <td className="r tnum">{c.selected}</td>
                  <td className="r tnum">{c.approved_articles}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <Pager total={data.total} limit={100} offset={offset} set={setOffset} />
        </>
      )}
      {!data && !err && <div className="skel" style={{ height: 300 }} />}
    </>
  )
}

/* -------------------------------------------------------------- articles */

const CAPTION_CUT = 30000

/* ON THE DEPLOYED BOARD a person approves or rejects here: the click is stored on
   the board (lane_article_decision) and the lane applies it at its next copy,
   through its own port/article_review.py. Until then the article keeps its
   status and says the decision is waiting (rule 4: a stored click is not an
   approved article). */
function Decision({ d }) {
  if (!d) return null
  const verb = d.decision === 'approve' ? 'approved' : 'rejected'
  if (d.waiting) {
    return <div className="yta-sub" title={d.note || ''}><Badge tone="info">{verb} here, waiting for the lane</Badge>
      <div className="dim">by {d.decided_by}, {when(d.decided_at)}</div></div>
  }
  if (d.apply_error) {
    return <div className="yta-sub"><Badge tone="fail">{verb} here, not applied</Badge>
      <div className="yta-warn">{d.apply_error}</div></div>
  }
  return <div className="dim yta-sub">{verb} by {d.decided_by}, {when(d.decided_at)}</div>
}

function ArticleReview({ id, by, onDecided, onClose }) {
  const [tick, setTick] = useState(0)
  const { data, err } = useLoad(() => laneArticle(id), [id, tick])
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)
  const act = (fn) => {
    setBusy(true); setMsg(null)
    fn().then(() => { setTick((t) => t + 1); onDecided() })
      .catch((e) => setMsg(e.message)).finally(() => setBusy(false))
  }
  const d = data?.decision
  const t = data?.text
  return (
    <section className="yta-review stack stack-2" aria-label={`Article ${id}`}>
      <div className="row yta-review-head">
        <h3>{data?.item?.title || `Article ${id}`}</h3>
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      </div>
      {err && <Unread err={err} />}
      {data && (
        <>
          <div className="dim yta-sub">
            {data.item.channel || 'channel without a name'} · <a className="mb-link" href={`https://www.youtube.com/watch?v=${data.item.yt_video_id}`} target="_blank" rel="noopener noreferrer">the video ↗</a>
            {' '}· status <Badge tone={ARTICLE[data.item.status] || 'mute'}>{data.item.status}</Badge>
          </div>
          {t == null && <p className="yta-warn">This copy carries no article text: it was made before texts were copied. It appears after the lane’s next copy.</p>}
          {t && (
            <div className="essay yta-review-text">
              {t.summary ? <p><i>{t.summary}</i></p> : <p className="dim">No summary.</p>}
              {Array.isArray(t.key_takeaways) && t.key_takeaways.length > 0 && (
                <><b>Key takeaways</b><ul>{t.key_takeaways.map((k, i) => <li key={i}>{k}</li>)}</ul></>
              )}
              {t.body ? <ArticleBody text={t.body} /> : <p className="dim">No body.</p>}
            </div>
          )}
          <Decision d={d} />
          {!data.decisions && <p className="yta-warn">{data.decisions_reason}</p>}
          {data.decisions && (
            <div className="yta-tools">
              <input className="input" placeholder="Note (optional)" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
              <button type="button" className="btn btn-primary" disabled={busy || !by.trim()}
                onClick={() => act(() => decideLaneArticle(id, 'approve', by, note))}>Approve</button>
              <button type="button" className="btn btn-ghost" disabled={busy || !by.trim()}
                onClick={() => act(() => decideLaneArticle(id, 'reject', by, note))}>Reject</button>
              {d?.waiting && <button type="button" className="btn btn-ghost" disabled={busy}
                onClick={() => act(() => withdrawLaneArticleDecision(id))}>Take back</button>}
              {!by.trim() && <span className="dim yta-sub">Type your name above to approve or reject.</span>}
            </div>
          )}
          {msg && <p className="yta-warn">{msg}</p>}
        </>
      )}
      {!data && !err && <div className="skel" style={{ height: 200 }} />}
    </section>
  )
}

export function LaneArticles() {
  const [status, setStatus] = useState('')
  const [tick, setTick] = useState(0)
  const [open, setOpen] = useState(null)
  const [by, setBy] = useState('')
  const [q, setQ] = useState('')
  const [from, setFrom] = useState('')
  const [order, setOrder] = useState('new')
  const { data, err } = useLoad(() => laneArticles({}), [tick])
  const all = data?.items || []
  const count = (s) => all.filter((a) => a.status === s).length
  /* Filters after the team's admin article list (title, channel, source, date
     order: team src/api/routes/admin_articles.py). Every article is already in
     the answer on both the lane and the board's copy, so they filter here. */
  const froms = [...new Set(all.map((a) => a.source).filter(Boolean))].sort()
  const ql = q.trim().toLowerCase()
  const shown = all
    .filter((a) => !status || a.status === status)
    .filter((a) => !from || a.source === from)
    .filter((a) => !ql || [a.title, a.video_title, a.channel].some((f) => (f || '').toLowerCase().includes(ql)))
    .sort(order === 'new'
      ? (x, y) => String(y.created_at || '').localeCompare(String(x.created_at || '')) || y.article_id - x.article_id
      : (x, y) => String(x.created_at || '').localeCompare(String(y.created_at || '')) || x.article_id - y.article_id)
  const narrowed = Boolean(ql || from)
  const decides = !laneConfigured
  return (
    <Frame>
      {decides
        ? <p className="dim yta-note">Every article the lane has written, in every state. Read one, then approve or reject it with
          {' '}your name. The decision is stored here and the lane applies it at its next copy; until then the article keeps
          {' '}its status. Only approved articles reach the Reader.</p>
        : <p className="dim yta-note">Every article the lane has written, in every state. A person approves or rejects each one with
          {' '}<code>port/article_review.py</code>, or in the deployed Admin; only approved ones reach the Reader.</p>}
      {decides && (
        <input className="input yta-by" placeholder="Your name (required to approve or reject)" value={by} onChange={(e) => setBy(e.target.value)} />
      )}
      {open != null && decides && (
        <ArticleReview id={open} by={by} onDecided={() => setTick((t) => t + 1)} onClose={() => setOpen(null)} />
      )}
      <div className="row adm-chiptabs" role="group" aria-label="Article status">
        {[['', `All ${all.length}`], ['waiting', `Waiting ${count('waiting')}`], ['approved', `Approved ${count('approved')}`], ['rejected', `Rejected ${count('rejected')}`]].map(([v, l]) => (
          <button key={v || 'all'} type="button" className={`btn ${status === v ? 'btn-primary' : 'btn-ghost'}`} aria-pressed={status === v} onClick={() => setStatus(v)}>{l}</button>
        ))}
      </div>
      <div className="yta-tools">
        <input className="input" type="search" placeholder="Title, video or channel" value={q}
          onChange={(e) => setQ(e.target.value)} aria-label="Search articles" />
        <select className="input" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Written from">
          <option value="">Written from anything</option>
          {froms.map((f) => <option key={f} value={f}>{f === 'srt' ? 'Captions' : f}</option>)}
        </select>
        <select className="input" value={order} onChange={(e) => setOrder(e.target.value)} aria-label="Order">
          <option value="new">Newest written first</option>
          <option value="old">Oldest written first</option>
        </select>
      </div>
      {err && <Unread err={err} />}
      <CopyNote copy={data?.copy} />
      {data && narrowed && (
        <span className="dim tnum yta-count">{n(shown.length)} of {n(status ? count(status) : all.length)} match
          {' '}<button type="button" className="btn btn-ghost" onClick={() => { setQ(''); setFrom('') }}>Clear</button></span>
      )}
      {data && (
        <div className="tablewrap"><table>
          <thead><tr><th className="r">#</th><th>Article</th><th>Status</th><th className="r">Video</th><th>Written from</th><th>Written</th></tr></thead>
          <tbody>
            {shown.length === 0 && <tr><td colSpan={6} className="dim">{narrowed ? 'No article matches.' : 'None.'}</td></tr>}
            {shown.map((a) => {
              const cut = a.caption_chars > CAPTION_CUT
              return (
                <tr key={a.article_id}>
                  <td className="r tnum dim">{a.article_id}</td>
                  <td>{decides
                    ? <button type="button" className="mb-link yta-open" aria-expanded={open === a.article_id}
                      onClick={() => setOpen(a.article_id)}>{a.title}</button>
                    : a.status === 'approved'
                      ? <ArticleLink id={a.article_id}>{a.title}</ArticleLink>
                      : a.title}
                    <div className="dim yta-sub">{a.channel || <i>channel without a name</i>} · {formatOf(a.video_format)}</div></td>
                  <td><Badge tone={ARTICLE[a.status] || 'mute'}>{a.status}</Badge>{a.skip_sample && <SkipSample />}
                    <Decision d={a.decision} /></td>
                  <td className="r tnum">{len(a.duration_sec)}</td>
                  <td>{a.source === 'srt' ? 'captions' : a.source}
                    {cut && <div className="yta-warn" title={`${n(a.caption_chars)} caption characters; the writer reads the first ${n(CAPTION_CUT)}`}>
                      first {Math.round((CAPTION_CUT / a.caption_chars) * 100)}% of the captions</div>}</td>
                  <td className="tnum">{dayOf(a.created_at)}</td>
                </tr>
              )
            })}
          </tbody>
        </table></div>
      )}
      {!data && !err && <div className="skel" style={{ height: 300 }} />}
    </Frame>
  )
}

/* --------------------------------------------------------- the browser */

const PLATFORMS = {
  youtube: 'YouTube', x: 'X', reddit: 'Reddit', github: 'GitHub', dailydev: 'daily.dev', substack: 'Substack', medium: 'Medium',
}
const ORDER = ['youtube', 'x', 'reddit', 'github', 'dailydev', 'substack', 'medium']

const RUN_TONE = { ran: 'pass', 'not run': 'mute', refused: 'fail', 'stopped before it finished': 'warn' }

/** The wrapper's log, not the state file: a refused or stopped run never reaches the state. */
function LastRun({ attempts }) {
  const a = attempts?.[0]
  if (!a) return <span className="dim">no run log</span>
  const list = attempts.map((x) => `${when(x.at)}: ${x.result}${x.refused ? ` (${x.refused.slice(0, 80)})` : ''}`).join('\n')
  return (
    <div title={`The last ${attempts.length} runs, newest first:\n${list}`}>
      <Badge tone={RUN_TONE[a.result] || 'info'}>{a.result}</Badge>
      <div className="dim yta-sub tnum">{when(a.at)}</div>
      {a.refused && <div className="dim yta-reason">{a.refused}</div>}
      {!a.refused && a.not_run?.length > 0 && <div className="dim yta-reason">{a.not_run.join('; ')}</div>}
    </div>
  )
}

export function LaneBrowser() {
  const [tick, setTick] = useState(0)
  const { data, err, loading } = useLoad(laneBrowser, [tick])
  const rows = (data?.platforms || []).slice().sort((a, b) => {
    const i = (p) => { const k = ORDER.indexOf(p.platform); return k < 0 ? 99 : k }
    return i(a) - i(b)
  })
  return (
    <Frame>
      <p className="dim yta-note">One browser for every platform: YouTube’s collectors and the five browser feeds take the same lock, so
        {' '}only one Chrome runs at a time, and a platform that hits anything but a clean session pauses until a person
        {' '}resumes it. Read from <code>{data?.root || 'BROWSER_FEEDS_DIR'}</code>{laneConfigured ? '' : ' on the lane’s machine'}.</p>
      {err && <Unread err={err} />}
      <CopyNote copy={data?.copy} />
      {data && (
        <>
          <div className="row yta-lock">
            {data.lock ? (
              <Badge tone={data.lock.pid_alive === false ? 'fail' : 'warn'}>
                {data.lock.pid_alive === false ? 'Lock left by a run that died' : 'Browser in use'}
              </Badge>
            ) : <Badge tone="pass">Browser free</Badge>}
            {data.lock && <span className="dim">{data.lock.holder} since {when(data.lock.at)}{data.lock.pid_alive === false ? ` · process ${data.lock.pid} is gone; delete the lock file by hand` : ''}</span>}
            <button type="button" className="btn btn-ghost" onClick={() => setTick((x) => x + 1)} disabled={loading}>{loading ? 'Reading…' : 'Read again'}</button>
          </div>
          <div className="tablewrap"><table>
            <thead><tr><th>Platform</th><th>State</th><th>Last session</th><th className="r">Posts</th><th className="r">Sessions, 7 days</th><th>Last scheduled run</th><th>Signed-in profile</th></tr></thead>
            <tbody>
              {rows.map((p) => {
                const last = p.last_session
                return (
                  <tr key={p.platform}>
                    <th scope="row">{PLATFORMS[p.platform] || p.platform}</th>
                    <td>{p.state === 'switched_off' ? <Badge tone="fail">switched off</Badge>
                      : p.state === 'paused' ? <Badge tone="warn">paused</Badge> : <Badge tone="pass">ready</Badge>}
                      {p.paused && <div className="dim yta-reason" title={p.paused.reason}>{p.paused.reason}</div>}</td>
                    <td className="tnum">{last ? <>{when(last.started_at)} <span className="dim">· {String(last.outcome).replace('_', ' ')}</span></>
                      : <span className="dim">{p.platform === 'youtube' ? 'none since it joined the shared lock (14 Dec)' : 'never run'}</span>}</td>
                    <td className="r tnum">{p.last_record?.posts ?? '—'}</td>
                    <td className="r tnum" title={Object.entries(p.outcomes_7d).map(([k, v]) => `${k}: ${v}`).join(', ') || undefined}>{p.sessions_7d}</td>
                    <td><LastRun attempts={p.attempts} /></td>
                    <td>{p.profile_exists ? 'present' : <span className="yta-warn">missing</span>}</td>
                  </tr>
                )
              })}
            </tbody>
          </table></div>
          <p className="dim yta-note">Resume YouTube after checking its profile: <code>youtube_lane/port/browser_control.py resume youtube --note "what you checked"</code>.
            {' '}The feeds resume with <code>scripts/browser_feeds.py resume</code>, which also applies their halt rule. Read at {when(data.read_at)}.</p>
        </>
      )}
      {!data && !err && <div className="skel" style={{ height: 260 }} />}
    </Frame>
  )
}

/* ------------------------------------------------------- the browser feeds */

/** One Admin section per browser feed (anooj 2026-12-14). [platform, nav title, blurb] */
export const FEED_TABS = [
  ['x', 'X', 'Posts from the X feed, what selection kept and why'],
  ['reddit', 'Reddit', 'Posts from the Reddit feed, what selection kept and why'],
  ['github', 'GitHub', 'Activity from the GitHub feed, what selection kept and why'],
  ['dailydev', 'daily.dev', 'Articles from the daily.dev feed, what selection kept and why'],
  ['substack', 'Substack', 'Notes and posts from the Substack feed, what selection kept and why'],
  ['medium', 'Medium', 'Stories from the Medium feed (paused since 10 Dec)'],
]

const FEED_STATUS = [['SELECTED', 'Selected'], ['SKIPPED', 'Skipped'], ['NOT_JUDGED', 'Not judged'], ['', 'All']]
const FEED_BADGE = { SELECTED: ['pass', 'Selected'], SKIPPED: ['mute', 'Skipped'], NOT_JUDGED: ['info', 'Not judged'] }
const VERDICT_TONE = { useful: 'pass', not_useful: 'fail' }
const ENG_LABEL = {
  likes: 'likes', views: 'views', replies: 'replies', reposts: 'reposts', bookmarks: 'bookmarks', score: 'points',
  comments: 'comments', upvotes: 'upvotes', restacks: 'restacks', stars: 'stars', claps: 'claps',
}

export function LaneFeed({ platform }) {
  const name = PLATFORMS[platform] || platform
  const [status, setStatus] = useState('SELECTED')
  const [session, setSession] = useState('')
  const [typed, setTyped] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  useEffect(() => { setStatus('SELECTED'); setSession(''); setTyped(''); setQ(''); setOffset(0) }, [platform])
  useEffect(() => { const t = setTimeout(() => { setQ(typed.trim()); setOffset(0) }, 350); return () => clearTimeout(t) }, [typed])
  const { data, err, loading } = useLoad(
    () => laneFeedPosts({ platform, status, session, q, limit: 25, offset }),
    [platform, status, session, q, offset],
  )
  const c = data?.counts || {}
  const all = (c.SELECTED || 0) + (c.SKIPPED || 0) + (c.NOT_JUDGED || 0)
  const withPosts = (data?.sessions || []).filter((s) => s.posts > 0)
  return (
    <Frame>
      <p className="dim yta-note">What the {name} feed collected in the browser, session by session, and what selection made of
        {' '}each post: the YouTube lane’s selection, answered by hand in Claude Code. “Not judged” is an ad or a post the
        {' '}feed filtered before selection. A verdict is a person’s. Read from the feeds’ session records.</p>
      {err && <Unread err={err} />}
      <CopyNote copy={data?.copy} />
      {data && (
        <>
          <div className="grid g3">
            <Stat n={n(all)} l={`posts in ${withPosts.length} session${withPosts.length === 1 ? '' : 's'} with posts, of ${data.sessions.length} kept`} />
            <Stat n={n(c.SELECTED || 0)} l={`selected · ${n(c.SKIPPED || 0)} skipped · ${n(c.NOT_JUDGED || 0)} not judged`} />
            <Stat n={withPosts[0] ? dayOf(withPosts[0].started_at) : '—'} l="last session with posts" />
          </div>
          <div className="yta-tools">
            <div className="row adm-chiptabs" role="group" aria-label="Selection status">
              {FEED_STATUS.map(([v, l]) => (
                <button key={l} type="button" className={`btn ${status === v ? 'btn-primary' : 'btn-ghost'}`} aria-pressed={status === v}
                  onClick={() => { setStatus(v); setOffset(0) }}>{l}</button>
              ))}
            </div>
            <select className="input" value={session} onChange={(e) => { setSession(e.target.value); setOffset(0) }} aria-label="Session">
              <option value="">Every session</option>
              {data.sessions.map((s) => (
                <option key={s.session_id} value={s.session_id}>{when(s.started_at)} · {s.posts} posts{s.outcome && s.outcome !== 'ok' ? ` · ${String(s.outcome).replace('_', ' ')}` : ''}</option>
              ))}
            </select>
            <input className="input" type="search" placeholder="Text, author or community" value={typed} onChange={(e) => setTyped(e.target.value)} aria-label={`Search ${name} posts`} />
          </div>
          <span className="dim tnum">{n(data.total)} post{data.total === 1 ? '' : 's'}{loading ? ' · reading…' : ''}</span>
          {all === 0 && (
            <Notice>No post kept from {name} yet. {data.sessions.length ? `Its ${data.sessions.length} session${data.sessions.length === 1 ? '' : 's'} ended before collecting any (see Browser control).` : 'It has never run.'}</Notice>
          )}
          <ol className="yta-posts">
            {data.items.map((p) => {
              const [tone, label] = FEED_BADGE[p.status] || ['mute', p.status]
              return (
                <li key={`${p.session_id}-${p.position}`} className="yta-post">
                  <div className="yta-post-head">
                    <span className="yta-post-who">{p.author || <i>no author read</i>}</span>
                    {p.community && <span className="dim">{p.community}</span>}
                    {p.kind && <span className="dim">· {String(p.kind).replace(/_/g, ' ')}</span>}
                    <span className="dim tnum">· {p.created_at ? when(p.created_at) : p.time_text || when(p.started_at)}</span>
                    {p.promoted && <Badge tone="warn">ad</Badge>}
                    <span className="yta-post-st"><Badge tone={tone}>{label}</Badge></span>
                  </div>
                  <p className="yta-post-text">{p.text || <i className="dim">no text</i>}{p.text_cut ? '…' : ''}</p>
                  <div className="yta-post-meta dim tnum">
                    {Object.entries(p.engagement || {}).map(([k, v]) => <span key={k}>{n(v)} {ENG_LABEL[k] || k.replace(/_/g, ' ')}</span>)}
                    {p.url && <a className="mb-link" href={p.url} target="_blank" rel="noopener noreferrer">Open on {name} ↗</a>}
                  </div>
                  {p.reason && (
                    <div className="yta-post-why"><span className="dim">Selection{p.answered_by?.startsWith('fallback') ? ' (code’s fallback, no model answer)' : ''}:</span> {p.reason}</div>
                  )}
                  {p.verdict && (
                    <div className="yta-post-why"><Badge tone={VERDICT_TONE[p.verdict.verdict] || 'info'}>{String(p.verdict.verdict).replace('_', ' ')}</Badge>
                      {p.verdict.note && <span className="dim"> {p.verdict.note}</span>}</div>
                  )}
                </li>
              )
            })}
          </ol>
          <Pager total={data.total} limit={25} offset={offset} set={setOffset} />
        </>
      )}
      {!data && !err && <div className="skel" style={{ height: 320 }} />}
    </Frame>
  )
}

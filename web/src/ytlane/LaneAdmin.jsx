import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge, Notice, Stat } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { laneArticles, laneBrowser, laneChannels, laneConfigured, laneOverview, laneVideos } from './api'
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
 * an article stays with port/article_review.py; resuming a platform stays
 * with the command line, where a person writes what they checked.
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

function Frame({ children }) {
  if (!laneConfigured) {
    return (
      <Notice icon={<IconAlert />}>
        <b>No address for the YouTube lane.</b> <code>YT_LANE_URL</code> is not set, so these pages cannot read it.
      </Notice>
    )
  }
  return <div className="yta stack stack-3">{children}</div>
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
const JOBS = { srt_backfill: 'Caption fetch' }
const runName = (r) => (r.kind === 'ingestion'
  ? (RUN_SOURCES[r.name] || r.name)
  : (JOBS[r.name] || r.name.replace(/_/g, ' ')))
const STATUS = {
  SELECTED: ['pass', 'Selected'], SKIPPED: ['mute', 'Skipped'], NEW: ['info', 'Not scored'],
}
const ARTICLE = { approved: 'pass', waiting: 'warn', rejected: 'fail' }

function StatusBadge({ s }) {
  const [tone, label] = STATUS[s] || ['mute', s || '—']
  return <Badge tone={tone}>{label}</Badge>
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

      <div className="grid g3">
        <Stat n={n(d.llm.calls)} l={`model answers, ${n(d.llm.by_hand)} written by hand in Claude Code`}
          title="Rows in the lane's llm_usage_log; by-hand answers cost nothing" />
        <Stat n={`$${Number(d.llm.cost_usd || 0).toFixed(4)}`} l="paid to a model, all time" />
        <Stat n={n(d.rapidapi.calls_7d)} l={`RapidAPI calls in the last 7 days${d.rapidapi.last_at ? `, last ${when(d.rapidapi.last_at)}` : ''}`} />
      </div>

      <section className="stack stack-1">
        <span className="label">Latest runs (collection and jobs, all started by hand; every schedule is off)</span>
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
                  <td><StatusBadge s={v.status} /></td>
                  <td className="r tnum">{len(v.duration_sec)}</td>
                  <td className="tnum">{dayOf(v.published_at)}</td>
                  <td>{v.has_captions ? '✓' : <span className="dim">—</span>}</td>
                  <td>{v.article_status ? (
                    v.article_status === 'approved'
                      ? <Link className="mb-link" to={`/admin?p=youtube-lane&s=yt-reader&a=${v.article_id}`}>approved</Link>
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
  const [onlySelected, setOnlySelected] = useState(true)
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
    <Frame>
      <Notice>
        <b>The team’s trusted channels are not here.</b> Their trust tags are set by hand in their admin and live only in
        {' '}their production database; their repository holds no list (checked 14 Dec 2026). Every channel in this
        {' '}database is tagged {Object.entries(data?.trust_tags || {}).map(([k, v]) => `${k} (${v})`).join(', ') || '…'}.
        {' '}Below by default: the channels behind the videos our own selection picked, to subscribe to by hand.
      </Notice>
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
    </Frame>
  )
}

/* -------------------------------------------------------------- articles */

const CAPTION_CUT = 30000

export function LaneArticles() {
  const [status, setStatus] = useState('')
  const { data, err } = useLoad(() => laneArticles({}), [])
  const all = data?.items || []
  const count = (s) => all.filter((a) => a.status === s).length
  const shown = status ? all.filter((a) => a.status === status) : all
  return (
    <Frame>
      <p className="dim yta-note">Every article the lane has written, in every state. A person approves or rejects each one with
        {' '}<code>port/article_review.py</code>; only approved ones reach the Reader.</p>
      <div className="row adm-chiptabs" role="group" aria-label="Article status">
        {[['', `All ${all.length}`], ['waiting', `Waiting ${count('waiting')}`], ['approved', `Approved ${count('approved')}`], ['rejected', `Rejected ${count('rejected')}`]].map(([v, l]) => (
          <button key={v || 'all'} type="button" className={`btn ${status === v ? 'btn-primary' : 'btn-ghost'}`} aria-pressed={status === v} onClick={() => setStatus(v)}>{l}</button>
        ))}
      </div>
      {err && <Unread err={err} />}
      {data && (
        <div className="tablewrap"><table>
          <thead><tr><th className="r">#</th><th>Article</th><th>Status</th><th className="r">Video</th><th>Written from</th><th>Written</th></tr></thead>
          <tbody>
            {shown.length === 0 && <tr><td colSpan={6} className="dim">None.</td></tr>}
            {shown.map((a) => {
              const cut = a.caption_chars > CAPTION_CUT
              return (
                <tr key={a.article_id}>
                  <td className="r tnum dim">{a.article_id}</td>
                  <td>{a.status === 'approved'
                    ? <Link className="mb-link" to={`/admin?p=youtube-lane&s=yt-reader&a=${a.article_id}`}>{a.title}</Link>
                    : a.title}
                    <div className="dim yta-sub">{a.channel || <i>channel without a name</i>}</div></td>
                  <td><Badge tone={ARTICLE[a.status] || 'mute'}>{a.status}</Badge></td>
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
        {' '}resumes it. Read from <code>{data?.root || 'BROWSER_FEEDS_DIR'}</code>.</p>
      {err && <Unread err={err} />}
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
            <thead><tr><th>Platform</th><th>State</th><th>Last session</th><th className="r">Posts</th><th className="r">Sessions, 7 days</th><th>Signed-in profile</th></tr></thead>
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

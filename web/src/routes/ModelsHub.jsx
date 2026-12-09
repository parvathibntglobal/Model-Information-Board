import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { nearestPoint } from '../models/nearest'
import { approvedUpdates, assistantsPage, benchmarkAxes, fmtPrice, fmtTokens, modelCatalog, modelPath, modelsHubJobs } from '../api'
import { modelPagePath } from '../catalog/format'
import Freshness from '../components/Freshness'
import { comparePath } from '../compare/path'
import { boardOrder } from '../models/BenchmarkBoards'
import HubTools from '../models/HubTools'
import { Sides } from '../news/stories'
import { useHead } from '../seo/head'
import { modelsHub } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/models-hub.css'

/**
 * THE MODELS HUB (/ai-models, 2026-11-30, anooj; feat/data-representation).
 * Where the Models, Tools and Insights menus meet, arranged the way Artificial
 * Analysis arranges model data - not the site's page template:
 *
 *   masthead      name, counts, when prices were read; the type switch
 *   panels        most reported · cheapest · largest context (top N each)
 *   what changed  launches, retirements, benchmark results a person approved
 *   scatter       output price against ONE named benchmark, as its source
 *                 prints it, with the frontier line (cheaper-and-better)
 *   jobs          each job's leading models in the board's own order
 *   assistants    the assistants page's groups, briefly
 *   all models    the catalogue as one table with a compare tray
 *   tools         the calculators and the picker, one click away
 *
 * RULE 3 HOLDS: no blended score anywhere. Figures are counts (people,
 * reports), measured values (price, context) or a benchmark as its source
 * prints it, beside its source. Every threshold comes from
 * contract/models_hub.yaml through the API (rule 12: none defaulted here).
 */

const TYPE_LABEL = { text: 'Text', image: 'Image', video: 'Video', speech: 'Speech', audio: 'Audio', transcription: 'Transcription', decisions: 'Decisions' }
const PAGE = 40

function useAll() {
  const [s, setS] = useState({ catalog: null, jobs: null, axes: null, updates: null, assistants: null, errors: {} })
  useEffect(() => {
    let live = true
    const take = (key, p) => p.then((v) => { if (live) setS((o) => ({ ...o, [key]: v })) })
      .catch((e) => { if (live) setS((o) => ({ ...o, errors: { ...o.errors, [key]: e } })) })
    take('catalog', modelCatalog())
    take('jobs', modelsHubJobs())
    take('axes', benchmarkAxes())
    take('updates', approvedUpdates())
    take('assistants', assistantsPage())
    return () => { live = false }
  }, [])
  return s
}

// UTC, as every other date on the site (web/src/dates.js, 2026-12-07): `short`
// reads a date-only "YYYY-MM-DD", which a local timezone west of UTC turned into
// the day before, and `time` disagreed with the footer's UTC "model list read".
const time = (iso) => (iso
  ? `${new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' })} UTC`
  : 'date not recorded')
const short = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')
const nameOf = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]

/** How many of one board's leaders the list shows and the chart rings. */
const TOP_LIST = 10

/** One headline panel: a ranked list with the value it is ranked by. */
function Panel({ title, note, rows, value }) {
  return (
    <section className="mh-panel">
      <h2 className="mh-panel-h">{title}</h2>
      <p className="mh-panel-note">{note}</p>
      {rows.length === 0 ? <p className="nx-dim">None in this view.</p> : (
        <ol>
          {rows.map((m, i) => (
            <li key={m.id}>
              <span className="mh-rank">{i + 1}</span>
              <Link to={modelPagePath(m.id)} className="mh-panel-name">{nameOf(m)}<span className="mh-prov">{m.provider}</span></Link>
              <span className="mh-panel-val">{value(m)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

/** The frontier: the models no other model beats on both price and score -
 *  cheaper-and-better. Read off the plotted points; nothing is scored. */
function frontier(points, better) {
  const sorted = [...points].sort((a, b) => a.x - b.x || (better === 'lower' ? a.y - b.y : b.y - a.y))
  const out = []
  let best = better === 'lower' ? Infinity : -Infinity
  for (const p of sorted) {
    if (better === 'lower' ? p.y < best : p.y > best) { out.push(p); best = p.y }
  }
  return out
}

/** Names that do not collide, placed IN PRIORITY ORDER: the caller passes the
 *  board's leaders first, then the frontier. A name too close to one already
 *  placed is left to the point's ring and hover text. A name sits above its
 *  point, or below it when above would leave the plot or collide, and reads
 *  leftwards near the right edge. */
function labelled(points, sx, sy, { right, top }) {
  const placed = []
  const seen = new Set()
  for (const p of points) {
    if (seen.has(p.v.id)) continue
    seen.add(p.v.id)
    const x = sx(p.x), y = sy(p.y)
    const width = nameOf(p.m).length * 6.2
    const anchor = x + 8 + width > right ? 'end' : 'start'
    const lx = anchor === 'end' ? x - 8 : x + 8
    const box = anchor === 'end' ? [lx - width, lx] : [lx, lx + width]
    const clash = (ly) => placed.some((q) => Math.abs(q.ly - ly) < 14 && box[0] < q.box[1] && q.box[0] < box[1])
    const above = y - 9, below = y + 17
    const ly = above > top + 10 && !clash(above) ? above : !clash(below) ? below : null
    if (ly == null) continue
    placed.push({ p, x: lx, y: ly, ly, anchor, box })
  }
  return placed
}

/** The leaderboards behind one benchmark, most values first. */
function boardsOf(axis) {
  const n = {}
  for (const v of axis.values) n[v.source_label] = (n[v.source_label] || 0) + 1
  return Object.entries(n).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([label, count]) => ({ label, count }))
}

/** ONE BOARD'S VALUES IN THAT BOARD'S ORDER - its printed position, else its
 *  own score in the direction it says is better (the Benchmarks exception,
 *  condition 4). Never across two boards: a benchmark run by two boards is two
 *  harnesses, and an order across them would be a rank of ours. */
function inBoardOrder(values, better) {
  return [...values].sort(boardOrder(better))
}

/** The list beside the chart: one board's leaders, each value as the board
 *  prints it, with the board's OWN printed position where it prints one - no
 *  number of ours. A model with no listed price is listed and marked: it cannot
 *  be placed on the price axis, but it still scored. */
function TopList({ axis, board, rows, total, byId, plotted, hover, setHover }) {
  return (
    <div className="mh-top">
      <h3 className="mh-top-h">Highest on {axis.label}</h3>
      <p className="mh-top-note">
        {board} · in the board&apos;s own order, {axis.better === 'lower' ? 'lower' : 'higher'} is better ·
        the {rows.length} highest of the {total} models it lists that we track
      </p>
      <ol>
        {rows.map((v) => {
          const m = byId.get(v.id)
          const pt = plotted.get(v.id)
          return (
            <li key={v.id} className={hover?.v.id === v.id ? 'is-hover' : ''}
                onMouseEnter={() => pt && setHover(pt)} onMouseLeave={() => setHover(null)}>
              <span className={`mh-ring${pt ? '' : ' is-off'}`} aria-hidden="true" />
              <Link to={modelPagePath(v.id)} className="mh-top-name" title={nameOf(m || v)}>{nameOf(m || v)}</Link>
              <span className="mh-top-val">
                <a href={v.url} target="_blank" rel="noopener noreferrer" title={v.source_label}>{v.display}</a>
              </span>
              <span className="mh-top-price">
                {v.board_rank ? `#${v.board_rank}${v.board_out_of ? ` of ${v.board_out_of}` : ''} on the board · ` : ''}
                {m && m.price_out > 0 ? `${fmtPrice(m.price_out)} per 1M out` : m && m.price_out === 0 ? 'free · not plotted' : 'no listed price · not plotted'}
              </span>
            </li>
          )
        })}
      </ol>
      <Link className="mh-top-more" to={`/ai-benchmarks?${new URLSearchParams({ b: axis.key, board })}`}>
        All {total} on this board, and every other benchmark →
      </Link>
    </div>
  )
}

function Scatter({ axes, catalog, minValues }) {
  const usable = useMemo(() => (axes?.axes || []).filter((a) => a.values.length >= minValues), [axes, minValues])
  const [key, setKey] = useState(null)
  const [boardPick, setBoardPick] = useState(null)
  const [hover, setHover] = useState(null)
  const navigate = useNavigate()
  const svgRef = useRef(null)
  const axis = usable.find((a) => a.key === key) || usable[0]
  const byId = useMemo(() => new Map((catalog?.models || []).map((m) => [m.id, m])), [catalog])
  if (!axis) return <p className="nx-dim">Not enough benchmark values to plot yet.</p>
  // ONE BOARD AT A TIME (2026-11-30). 6 of the 21 charted benchmarks were on
  // two or three boards that day (SWE-bench Verified: the SWE-bench board and
  // Vals AI's run), and one chart over both put two harnesses on one axis.
  const boards = boardsOf(axis)
  const board = boards.find((b) => b.label === boardPick) || boards[0]
  const values = axis.values.filter((v) => v.source_label === board.label)
  // A MODEL WITH NO LISTED PRICE IS NOT PLOTTED, AND COUNTED (rule 6): no
  // price is not free, and not the cheapest point.
  const all = values.map((v) => ({ v, m: byId.get(v.id) }))
  const pts = all.filter(({ m }) => m && m.price_out > 0).map(({ v, m }) => ({ x: m.price_out, y: v.percent, v, m }))
  const plotted = new Map(pts.map((p) => [p.v.id, p]))
  const free = all.filter(({ m }) => m && m.price_out === 0).length
  const noPrice = all.length - pts.length - free
  const W = 720, H = 380, L = 52, R = 16, T = 22, B = 44
  const xs = pts.map((p) => Math.log10(p.x))
  const x0 = Math.floor(Math.min(...xs)), x1 = Math.ceil(Math.max(...xs))
  const ys = pts.map((p) => p.y)
  const y0 = Math.max(0, Math.floor(Math.min(...ys) / 10) * 10), y1 = Math.min(100, Math.ceil(Math.max(...ys) / 10) * 10)
  const sx = (x) => L + ((Math.log10(x) - x0) / Math.max(1e-9, x1 - x0)) * (W - L - R)
  const sy = (y) => T + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - T - B)
  const front = frontier(pts, axis.better)
  const onFront = new Set(front.map((p) => p.v.id))
  // 2026-11-30 (anooj): the chart named frontier points only, so the leaders
  // went unnamed. The board's TOP_LIST leaders are ringed and named first,
  // then the frontier; the list beside the chart names every one of them.
  const top = inBoardOrder(values, axis.better).slice(0, TOP_LIST)
  const topIds = new Set(top.map((v) => v.id))
  const leaders = top.map((v) => plotted.get(v.id)).filter(Boolean)
  const ticksX = []
  for (let e = x0; e <= x1; e += 1) ticksX.push(10 ** e)
  const ticksY = []
  for (let y = y0; y <= y1; y += 10) ticksY.push(y)
  const enter = (p) => () => setHover(p)
  const leave = () => setHover(null)
  return (
    <div className="mh-scatter">
      <div className="mh-scatter-bar">
        <label>
          <span className="nx-dim">Benchmark</span>{' '}
          <select value={axis.key} onChange={(e) => { setKey(e.target.value); setBoardPick(null) }}>
            {usable.map((a) => <option key={a.key} value={a.key}>{a.label} · {a.section} ({a.values.length})</option>)}
          </select>
        </label>
        {boards.length > 1 && (
          <span className="mh-boards" role="group" aria-label="Leaderboard">
            {boards.map((b) => (
              <button key={b.label} type="button" className={`mh-board${b.label === board.label ? ' is-on' : ''}`}
                      aria-pressed={b.label === board.label} onClick={() => setBoardPick(b.label)}>
                {b.label} <span className="nx-dim">{b.count}</span>
              </button>
            ))}
          </span>
        )}
        <span className="nx-dim mh-count">
          {pts.length} of {values.length} models on this board have a price
          {free > 0 && ` · ${free} free, not plotted`}{noPrice > 0 && ` · ${noPrice} with no listed price, not plotted`}
          {boards.length > 1 && ` · ${axis.label} is on ${boards.length} boards; one is shown at a time`}
        </span>
      </div>
      <div className="mh-scatter-grid">
        <div className="mh-scatter-plot">
          <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${axis.label} on ${board.label} against output price per million tokens`}
               onMouseLeave={leave}>
            {ticksY.map((y) => <g key={`y${y}`}><line x1={L} x2={W - R} y1={sy(y)} y2={sy(y)} className="mh-grid" /><text x={L - 8} y={sy(y) + 4} className="mh-tick" textAnchor="end">{y}</text></g>)}
            {ticksX.map((x) => <g key={`x${x}`}><line x1={sx(x)} x2={sx(x)} y1={T} y2={H - B} className="mh-grid" /><text x={sx(x)} y={H - B + 16} className="mh-tick" textAnchor="middle">{fmtPrice(x)}</text></g>)}
            <text x={(L + W - R) / 2} y={H - 6} className="mh-axis" textAnchor="middle">Output price, USD per 1M tokens (log scale) · cheaper to the left</text>
            <text x={14} y={(T + H - B) / 2} className="mh-axis" textAnchor="middle" transform={`rotate(-90 14 ${(T + H - B) / 2})`}>{axis.label} ({axis.better === 'lower' ? 'lower' : 'higher'} is better)</text>
            {/* Nearest point within reach, under the dots (dataviz: no pinpoint targets). */}
            <rect className="mh-hit" x={L} y={T} width={W - L - R} height={H - T - B}
                  onMouseMove={(e) => setHover(nearestPoint(e, svgRef.current, W, H, pts, sx, sy))}
                  onClick={() => hover && navigate(modelPagePath(hover.v.id))} />
            <polyline className="mh-front" points={front.map((p) => `${sx(p.x)},${sy(p.y)}`).join(' ')} />
            {pts.map((p) => (
              <circle key={p.v.id} cx={sx(p.x)} cy={sy(p.y)} r={onFront.has(p.v.id) || topIds.has(p.v.id) ? 5.5 : 4}
                      className={`mh-dot${onFront.has(p.v.id) ? ' is-front' : ''}${topIds.has(p.v.id) ? ' is-top' : ''}${hover?.v.id === p.v.id ? ' is-hover' : ''}`}
                      onMouseEnter={enter(p)} onClick={() => navigate(modelPagePath(p.v.id))}>
                <title>{`${nameOf(p.m)}: ${p.v.display} on ${axis.label} (${p.v.source_label}), ${fmtPrice(p.x)} per 1M output tokens`}</title>
              </circle>
            ))}
            {labelled([...leaders, ...front], sx, sy, { right: W - R, top: T }).map(({ p, x, y, anchor }) => (
              <text key={`l${p.v.id}`} x={x} y={y} className={`mh-label${topIds.has(p.v.id) ? ' is-top' : ''}`} textAnchor={anchor}>{nameOf(p.m)}</text>
            ))}
          </svg>
          <p className="mh-scatter-foot">
            {hover
              ? <><b>{nameOf(hover.m)}</b> · {hover.v.display} on {axis.label}{hover.v.board_rank ? `, #${hover.v.board_rank} on the board` : ''} · {fmtPrice(hover.x)} per 1M output tokens · <a href={hover.v.url} target="_blank" rel="noopener noreferrer">{hover.v.source_label} ↗</a></>
              : <>Ringed: the {top.length} highest on this board, listed beside the chart; names are shown where there is room. The line joins the models no other plotted model beats on both price and score.</>}
          </p>
        </div>
        <TopList axis={axis} board={board.label} rows={top} total={values.length} byId={byId}
                 plotted={plotted} hover={hover} setHover={setHover} />
      </div>
    </div>
  )
}

export default function ModelsHub() {
  useHead(modelsHub())
  const { catalog, jobs, axes, updates, assistants, errors } = useAll()
  // A LINK TO A SECTION LANDS ON IT (2026-11-30): /tools forwards to #tools, and
  // the section exists only once the catalogue has loaded, so scroll then.
  const { hash } = useLocation()
  useEffect(() => {
    if (!catalog || !hash) return
    document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView({ block: 'start' })
  }, [catalog, hash])
  const [params, setParams] = useSearchParams()
  const type = params.get('type') || 'text'
  const [jobKey, setJobKey] = useState(null)
  const [sort, setSort] = useState('reports')
  const [shown, setShown] = useState(PAGE)
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState([])
  const navigate = useNavigate()
  const rules = jobs?.rules

  const models = useMemo(() => (catalog?.models || []).filter((m) => (m.types || []).includes(type)), [catalog, type])
  const panels = useMemo(() => {
    if (!rules) return null
    const n = rules.panel_max
    return {
      reported: models.filter((m) => m.voices >= rules.panel_min_voices).sort((a, b) => b.voices - a.voices || b.reports - a.reports).slice(0, n),
      cheapest: models.filter((m) => m.price_out > 0).sort((a, b) => a.price_out - b.price_out || a.price_in - b.price_in).slice(0, n),
      // NOT THE ROUTERS: a model with no rate (fmtPrice's `null`) dispatches to
      // other models, so its "context" is theirs, not its own.
      context: models.filter((m) => m.context && m.price_out != null).sort((a, b) => b.context - a.context).slice(0, n),
      routers: models.filter((m) => m.price_out == null).length,
      free: models.filter((m) => m.price_out === 0).length,
      priced: models.filter((m) => m.price_out > 0).length,
    }
  }, [models, rules])
  const changes = useMemo(() => (updates?.updates || []).slice()
    .sort((a, b) => Number(b.upcoming) - Number(a.upcoming) || (b.date || '').localeCompare(a.date || ''))
    .slice(0, rules?.changelog_max || 0), [updates, rules])

  const table = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const rows = models.filter((m) => !needle || `${m.name} ${m.provider} ${m.id}`.toLowerCase().includes(needle))
    const by = {
      reports: (a, b) => b.voices - a.voices || b.reports - a.reports || nameOf(a).localeCompare(nameOf(b)),
      cheap: (a, b) => (a.price_out ?? Infinity) - (b.price_out ?? Infinity),
      context: (a, b) => (b.context || 0) - (a.context || 0),
      newest: (a, b) => (b.listed_at || '').localeCompare(a.listed_at || ''),
    }[sort]
    // NO REPORTS YET IS ITS OWN GROUP, AT THE BOTTOM, under the reports order
    // (rule 4): never mixed in as if it were a low count.
    if (sort === 'reports') {
      return [...rows.filter((m) => m.voices > 0).sort(by), ...rows.filter((m) => !m.voices).sort((a, b) => nameOf(a).localeCompare(nameOf(b)))]
    }
    return rows.sort(by)
  }, [models, q, sort])

  const jobList = jobs?.jobs || []
  const job = jobList.find((j) => j.slug === jobKey) || jobList[0]
  const togglePick = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length >= 3 ? p : [...p, id]))
  const types = Object.entries(catalog?.types || {}).filter(([, n]) => n > 0)

  return (
    <div className="nx">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <h1 className="nx-name">Models</h1>
          {catalog && (
            <span className="nx-mast-meta">
              {catalog.listed} models · {catalog.voiced} with engineer reports · prices read {time(catalog.polled_at)}
            </span>
          )}
          <nav className="mh-types" aria-label="Model type">
            {types.map(([t, n]) => (
              <button key={t} type="button" aria-pressed={t === type} className={t === type ? 'on' : ''}
                      onClick={() => { setParams(t === 'text' ? {} : { type: t }, { replace: true }); setShown(PAGE) }}>
                {TYPE_LABEL[t] || t} <span className="nx-dim">{n}</span>
              </button>
            ))}
          </nav>
        </div>
      </header>

      {errors.catalog && <p className="shell nx-quiet" role="alert">The models couldn&apos;t be loaded: {errors.catalog.message}</p>}
      {!catalog && !errors.catalog && <div className="shell nx-loading" role="status">Loading models…</div>}

      {catalog && (
        <>
          {panels && (
            <div className="shell mh-panels">
              <Panel title="Most reported" note={`by distinct people who reported on it; ${rules.panel_min_voices} or more`}
                     rows={panels.reported} value={(m) => <><b>{m.voices}</b> people</>} />
              <Panel title="Cheapest output" note={`USD per 1M output tokens, lower is cheaper; of ${panels.priced} priced${panels.free ? `, ${panels.free} free not ranked` : ''}`}
                     rows={panels.cheapest} value={(m) => <b>{fmtPrice(m.price_out)}</b>} />
              <Panel title="Largest context" note={`tokens a request can hold, as listed${panels.routers ? `; ${panels.routers} routers with no rate of their own left out` : ''}`}
                     rows={panels.context} value={(m) => <b>{fmtTokens(m.context)}</b>} />
            </div>
          )}

          {changes.length > 0 && (
            <div className="shell mh-changes">
              <span className="nx-tag">What changed</span>
              <ul>
                {changes.map((u) => (
                  <li key={u.key} className={`is-${u.kind}`}>
                    <span className="mh-kind">{u.label}</span>
                    {u.models?.length === 1
                      ? <Link to={modelPagePath(u.models[0])}>{u.headline}</Link>
                      : <span>{u.headline}</span>}
                    <span className="nx-dim"> · {short(u.date)}</span>
                  </li>
                ))}
              </ul>
              <Link className="mh-more" to="/ai-news-headlines?tab=models">All updates →</Link>
            </div>
          )}

          {/* THE TOOLS, IN PLACE (step 3, 2026-11-30): working panels, high on the
              page the way Artificial Analysis puts its recommender, each a link on
              to the full tool. */}
          <section id="tools" className="shell mh-band mh-anchor" aria-labelledby="mh-tools-h">
            <h2 id="mh-tools-h" className="nx-rule"><span>Tools</span><em>the full tools are one link away in each</em></h2>
            <HubTools catalog={catalog} jobs={jobs} />
          </section>

          <section className="shell mh-band" aria-labelledby="mh-scatter-h">
            <h2 id="mh-scatter-h" className="nx-rule"><span>Price against a benchmark</span><em>cheaper-and-better to the top left</em></h2>
            {errors.axes ? <p className="nx-quiet">The benchmark values couldn&apos;t be loaded.</p>
              : !axes || !rules ? <div className="nx-loading">Loading benchmark values…</div>
                : <Scatter axes={axes} catalog={catalog} minValues={rules.scatter_min_values} />}
          </section>

          {/* THE EVIDENCE FEED LIVES ON EACH MODEL'S PAGE (anooj, 2026-11-30, after
              step 2): one place per piece of data, so not here too. */}

          <div className="shell mh-two">
            <section aria-labelledby="mh-jobs-h">
              <h2 id="mh-jobs-h" className="nx-rule"><span>Best for a job</span><em>in the board&apos;s order; counts shown</em></h2>
              {!jobs ? <div className="nx-loading">Loading jobs…</div> : (
                <>
                  <div className="mh-jobtabs" role="tablist" aria-label="Jobs">
                    {jobList.map((j) => (
                      <button key={j.slug} type="button" role="tab" aria-selected={j.slug === job?.slug} onClick={() => setJobKey(j.slug)}>
                        {j.name} <span className="nx-dim">{j.voices}</span>
                      </button>
                    ))}
                  </div>
                  {job && (
                    <>
                      <ol className="mh-joblist">
                        {job.models.map((m) => (
                          <li key={m.id}>
                            <Link to={modelPagePath(m.id)} className="mh-panel-name">{nameOf(m)}</Link>
                            <Sides positive={m.split.positive} negative={m.split.negative} neutral={m.split.neutral} />
                            <span className="nx-dim">{m.voices} people</span>
                          </li>
                        ))}
                      </ol>
                      <p className="nx-dim nx-small">
                        {job.voices} people reported on {job.name.toLowerCase()} across {job.models_total} models. Models with at least one report of it
                        working come first, ordered by how consistently reports say it works; then the rest.{' '}
                        <Link to={`/best-ai-model/${encodeURIComponent(job.slug)}`}>Pick a model for this job →</Link>
                      </p>
                      {/* When the counts above last changed (2026-12-07): the board's
                          own dates, as on the Best AI model pages. */}
                      <Freshness />
                    </>
                  )}
                </>
              )}
            </section>

            <section aria-labelledby="mh-asst-h">
              <h2 id="mh-asst-h" className="nx-rule"><span>Assistants and coding agents</span><em>most reported first</em></h2>
              {!assistants ? <div className="nx-loading">Loading assistants…</div> : (
                <div className="mh-asst">
                  {assistants.groups.map((g) => (
                    <div key={g.key}>
                      <h3 className="nx-day-h">{g.title}</h3>
                      <ul>
                        {[...g.assistants].sort((a, b) => (b.people || 0) - (a.people || 0)).slice(0, 4).map((a) => (
                          <li key={a.id}>
                            <Link to={`/ai-assistants/${modelPath(a.canonical_id)}`}>{a.name}</Link>
                            <span className="nx-dim">{a.people ? `${a.people} people` : 'no reports yet'}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                  <Link className="mh-more" to="/ai-assistants">All assistants →</Link>
                </div>
              )}
            </section>
          </div>

          <section className="shell mh-band" aria-labelledby="mh-all-h">
            <h2 id="mh-all-h" className="nx-rule"><span>All {TYPE_LABEL[type] || type} models</span><em>{table.length} listed</em></h2>
            <div className="mh-tablebar">
              <input type="search" placeholder="Find a model or provider" value={q} onChange={(e) => { setQ(e.target.value); setShown(PAGE) }} />
              <span className="nx-dim">Sort</span>
              {[['reports', 'Most reported'], ['cheap', 'Cheapest'], ['context', 'Largest context'], ['newest', 'Newest']].map(([k, l]) => (
                <button key={k} type="button" className={`chip${sort === k ? ' chip-on' : ''}`} onClick={() => setSort(k)}>{l}</button>
              ))}
            </div>
            <div className="mh-tablewrap">
              <table className="mh-table">
                <thead>
                  <tr className="mh-groups"><th /><th>Model</th><th colSpan={2}>Engineer reports</th><th colSpan={2}>Price / 1M tokens</th><th colSpan={2}>Context</th><th>Features</th></tr>
                  <tr><th aria-label="Compare" /><th /><th>People</th><th>Reports</th><th>In</th><th>Out</th><th>Window</th><th>Max out</th><th /></tr>
                </thead>
                <tbody>
                  {table.slice(0, shown).map((m, i) => (
                    <tr key={m.id} className={sort === 'reports' && !m.voices && (i === 0 || table[i - 1].voices) ? 'mh-first-quiet' : ''}>
                      <td><input type="checkbox" aria-label={`Compare ${nameOf(m)}`} checked={picked.includes(m.id)} onChange={() => togglePick(m.id)} /></td>
                      <td><Link to={modelPagePath(m.id)} className="mh-panel-name">{nameOf(m)}</Link><span className="mh-prov">{m.provider}</span></td>
                      <td className="tnum">{m.voices || <span className="nx-dim">—</span>}</td>
                      <td className="tnum">{m.reports || <span className="nx-dim">—</span>}</td>
                      <td className="tnum">{fmtPrice(m.price_in)}</td>
                      <td className="tnum">{fmtPrice(m.price_out)}</td>
                      <td className="tnum">{fmtTokens(m.context)}</td>
                      <td className="tnum">{fmtTokens(m.max_output_tokens)}</td>
                      <td className="mh-feat">
                        {m.features?.tools && <span title="Tool calling">tools</span>}
                        {m.features?.reasoning && <span title="Reasoning">reasoning</span>}
                        {m.features?.vision_input && <span title="Image input">vision</span>}
                        {m.features?.structured_output && <span title="Structured output">json</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {sort === 'reports' && <p className="nx-dim nx-small">Models no engineer has reported on yet are listed last, by name: no reports is not a low score.</p>}
            {shown < table.length && <button type="button" className="btn btn-ghost mh-showmore" onClick={() => setShown((s) => s + PAGE * 2)}>Show more ({table.length - shown} left)</button>}
          </section>

        </>
      )}

      {picked.length > 0 && (
        <div className="mh-tray" role="region" aria-label="Compare">
          <span>{picked.map((id) => nameOf(catalog.models.find((m) => m.id === id) || { id })).join(' · ')}</span>
          <button type="button" className="btn btn-primary" disabled={picked.length < 2} onClick={() => navigate(comparePath(picked))}>
            Compare {picked.length}
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => setPicked([])}>Clear</button>
        </div>
      )}
    </div>
  )
}

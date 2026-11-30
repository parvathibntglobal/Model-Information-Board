import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { approvedUpdates, assistantsPage, benchmarkAxes, fmtPrice, fmtTokens, modelCatalog, modelPath, modelsHubJobs } from '../api'
import { modelPagePath } from '../catalog/format'
import { comparePath } from '../compare/path'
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

const time = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '')
const short = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '')
const nameOf = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]

/** How many of the highest scorers the ranked list shows and the chart numbers. */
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

/** Names for frontier points that do not collide with each other or with a
 *  rank badge: a name too close to one already placed is left to the point's
 *  hover text. A name sits above its point, or below it when above would leave
 *  the plot or collide, and reads leftwards near the right edge. */
function labelled(points, sx, sy, { right, top, badges }) {
  const placed = badges.map(({ x, y }) => ({ ly: y, box: [x - 9, x + 9] }))
  const out = []
  for (const p of points) {
    const x = sx(p.x), y = sy(p.y)
    const width = nameOf(p.m).length * 6.2
    const anchor = x + 8 + width > right ? 'end' : 'start'
    const lx = anchor === 'end' ? x - 8 : x + 8
    const box = anchor === 'end' ? [lx - width, lx] : [lx, lx + width]
    const clash = (ly) => placed.some((q) => Math.abs(q.ly - ly) < 14 && box[0] < q.box[1] && q.box[0] < box[1])
    const above = y - 9, below = y + 17
    const ly = above > top + 10 && !clash(above) ? above : !clash(below) ? below : null
    if (ly == null) continue
    const label = { p, x: lx, y: ly, ly, anchor, box }
    placed.push(label)
    out.push(label)
  }
  return out
}

/** The highest on one benchmark, in the benchmark's own order (higher or
 *  lower is better, as its source says). */
function ranked(axis, n) {
  return [...axis.values]
    .sort((a, b) => (axis.better === 'lower' ? a.percent - b.percent : b.percent - a.percent))
    .slice(0, n)
}

/** The ranked list beside the chart, each value as the source prints it. Its
 *  numbers are the badges on the chart. A model with no listed price is listed
 *  and marked: it cannot be placed on the price axis, but it still scored. */
function TopList({ axis, rows, byId, plotted, hover, setHover }) {
  return (
    <div className="mh-top">
      <h3 className="mh-top-h">Highest on {axis.label}</h3>
      <p className="mh-top-note">{axis.better === 'lower' ? 'lower is better' : 'higher is better'} · top {rows.length} of {axis.values.length} · the numbers match the chart</p>
      <ol>
        {rows.map((v, i) => {
          const m = byId.get(v.id)
          const pt = plotted.get(v.id)
          return (
            <li key={v.id} className={hover?.v.id === v.id ? 'is-hover' : ''}
                onMouseEnter={() => pt && setHover(pt)} onMouseLeave={() => setHover(null)}>
              <span className={`mh-rank-badge${pt ? '' : ' is-off'}`}>{i + 1}</span>
              <Link to={modelPagePath(v.id)} className="mh-top-name" title={nameOf(m || v)}>{nameOf(m || v)}</Link>
              <span className="mh-top-val">
                <a href={v.url} target="_blank" rel="noopener noreferrer" title={v.source_label}>{v.display}</a>
              </span>
              <span className="mh-top-price">
                {m && m.price_out > 0 ? `${fmtPrice(m.price_out)} per 1M out` : m && m.price_out === 0 ? 'free · not plotted' : 'no listed price · not plotted'}
              </span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function Scatter({ axes, catalog, minValues }) {
  const usable = useMemo(() => (axes?.axes || []).filter((a) => a.values.length >= minValues), [axes, minValues])
  const [key, setKey] = useState(null)
  const [hover, setHover] = useState(null)
  const navigate = useNavigate()
  const axis = usable.find((a) => a.key === key) || usable[0]
  const byId = useMemo(() => new Map((catalog?.models || []).map((m) => [m.id, m])), [catalog])
  if (!axis) return <p className="nx-dim">Not enough benchmark values to plot yet.</p>
  // A MODEL WITH NO LISTED PRICE IS NOT PLOTTED, AND COUNTED (rule 6): no
  // price is not free, and not the cheapest point.
  const all = axis.values.map((v) => ({ v, m: byId.get(v.id) }))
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
  // 2026-11-30 (anooj): the chart named frontier points only, so the highest
  // scorers went unnamed and the names read as a random choice. The top
  // TOP_LIST now carry their rank as a badge, the same number as the list
  // beside the chart (names would collide: the leaders sit within a few
  // points of each other); the frontier's other models are named.
  const top = ranked(axis, TOP_LIST)
  const rankOf = new Map(top.map((v, i) => [v.id, i + 1]))
  const badges = top.map((v) => plotted.get(v.id)).filter(Boolean)
    .map((p) => ({ p, rank: rankOf.get(p.v.id), x: sx(p.x), y: sy(p.y) }))
    .reverse() // drawn last-ranked first, so number 1 sits on top of any overlap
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
          <select value={axis.key} onChange={(e) => setKey(e.target.value)}>
            {usable.map((a) => <option key={a.key} value={a.key}>{a.label} · {a.section} ({a.values.length})</option>)}
          </select>
        </label>
        <span className="nx-dim mh-count">
          {pts.length} of {axis.values.length} models with a value have a price
          {free > 0 && ` · ${free} free, not plotted`}{noPrice > 0 && ` · ${noPrice} with no listed price, not plotted`}
        </span>
      </div>
      <div className="mh-scatter-grid">
        <div className="mh-scatter-plot">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${axis.label} against output price per million tokens`}>
            {ticksY.map((y) => <g key={`y${y}`}><line x1={L} x2={W - R} y1={sy(y)} y2={sy(y)} className="mh-grid" /><text x={L - 8} y={sy(y) + 4} className="mh-tick" textAnchor="end">{y}</text></g>)}
            {ticksX.map((x) => <g key={`x${x}`}><line x1={sx(x)} x2={sx(x)} y1={T} y2={H - B} className="mh-grid" /><text x={sx(x)} y={H - B + 16} className="mh-tick" textAnchor="middle">{fmtPrice(x)}</text></g>)}
            <text x={(L + W - R) / 2} y={H - 6} className="mh-axis" textAnchor="middle">Output price, USD per 1M tokens (log scale) · cheaper to the left</text>
            <text x={14} y={(T + H - B) / 2} className="mh-axis" textAnchor="middle" transform={`rotate(-90 14 ${(T + H - B) / 2})`}>{axis.label} ({axis.better === 'lower' ? 'lower' : 'higher'} is better)</text>
            <polyline className="mh-front" points={front.map((p) => `${sx(p.x)},${sy(p.y)}`).join(' ')} />
            {pts.filter((p) => !rankOf.has(p.v.id)).map((p) => (
              <circle key={p.v.id} cx={sx(p.x)} cy={sy(p.y)} r={onFront.has(p.v.id) ? 5.5 : 4}
                      className={`mh-dot${onFront.has(p.v.id) ? ' is-front' : ''}${hover?.v.id === p.v.id ? ' is-hover' : ''}`}
                      onMouseEnter={enter(p)} onMouseLeave={leave} onClick={() => navigate(modelPagePath(p.v.id))}>
                <title>{`${nameOf(p.m)}: ${p.v.display} on ${axis.label}, ${fmtPrice(p.x)} per 1M output tokens`}</title>
              </circle>
            ))}
            {labelled(front.filter((p) => !rankOf.has(p.v.id)), sx, sy, { right: W - R, top: T, badges }).map(({ p, x, y, anchor }) => (
              <text key={`l${p.v.id}`} x={x} y={y} className="mh-label" textAnchor={anchor}>{nameOf(p.m)}</text>
            ))}
            {badges.map(({ p, rank, x, y }) => (
              <g key={`b${p.v.id}`} className={`mh-badge${hover?.v.id === p.v.id ? ' is-hover' : ''}`}
                 onMouseEnter={enter(p)} onMouseLeave={leave} onClick={() => navigate(modelPagePath(p.v.id))}>
                <circle cx={x} cy={y} r={8.5} />
                <text x={x} y={y + 3.5} textAnchor="middle">{rank}</text>
                <title>{`${rank}. ${nameOf(p.m)}: ${p.v.display} on ${axis.label}, ${fmtPrice(p.x)} per 1M output tokens`}</title>
              </g>
            ))}
          </svg>
          <p className="mh-scatter-foot">
            {hover
              ? <><b>{rankOf.has(hover.v.id) ? `${rankOf.get(hover.v.id)}. ` : ''}{nameOf(hover.m)}</b> · {hover.v.display} on {axis.label} · {fmtPrice(hover.x)} per 1M output tokens · <a href={hover.v.url} target="_blank" rel="noopener noreferrer">{hover.v.source_label} ↗</a></>
              : <>Numbered: the {top.length} highest on {axis.label}, as listed beside the chart. The line joins the models no other plotted model beats on both price and score. Hover a point for its source.</>}
          </p>
        </div>
        <TopList axis={axis} rows={top} byId={byId} plotted={plotted} hover={hover} setHover={setHover} />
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

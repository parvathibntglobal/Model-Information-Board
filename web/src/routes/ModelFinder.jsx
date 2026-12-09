import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { nearestPoint } from '../models/nearest'
import { modelCatalog, fmtPrice, fmtTokens } from '../api'
import { Notice } from '../components/ui'
import { IconAlert, IconSearch } from '../components/Icons'
import { CONTEXT_STEPS, FLAGS, INPUTS, OUTPUTS, findModels, fromCatalog } from '../finder/finder'
import { fmtDate, modelPagePath } from '../catalog/format'
import { typeLabel } from '../catalog/types'
import { useHead } from '../seo/head'
import { modelFinder } from '../seo/pages'
import '../styles/models-pages.css'

/**
 * AI MODEL PRICING & SPECS (/ai-model-pricing). Redrawn 2026-11-30 (anooj,
 * feat/models-pages, step 1) the way Artificial Analysis lays out model data:
 * a short masthead, filters across the top, two charts over whatever the
 * filters leave, and one dense table sorted by any column. It replaced the
 * site's template (pill, display heading, keyword intro, side rail).
 *
 * THE ENGINE IS UNCHANGED (finder/finder.js): every filter reads what a model
 * is LISTED as doing, and a value the listing does not publish is never a "no"
 * - those models sit in their own group with what is missing named (rule 6).
 * In the charts and the table an unpublished value is never plotted as zero
 * and always sorts last, whichever way a column is sorted.
 *
 * Every figure is measured (OpenRouter's listing: prices, context, maximum
 * output) or counted (engineer voices on this board). Nothing is scored.
 */

const ctxLabel = (n) => (n === 0 ? 'Any' : `${fmtTokens(n)}+`)
const outLabel = (k) => (k === 'embeddings' ? 'Embeddings' : k === 'rerank' ? 'Rerank' : typeLabel(k))
const nameOf = (m) => String(m.display_name || m.canonical_id).split(': ').slice(-1)[0]
const FIRST_ROWS = 50
const BARS = 12

/** Columns: key, label, value (null = not published), first direction. */
const COLUMNS = [
  { key: 'name', label: 'Model', value: (m) => nameOf(m).toLowerCase(), dir: 1 },
  { key: 'context', label: 'Context', value: (m) => m.advertised_context, dir: -1, num: true },
  { key: 'maxout', label: 'Max output', value: (m) => m.max_output_tokens, dir: -1, num: true },
  { key: 'in', label: 'Input / 1M', value: (m) => m.price_in, dir: 1, num: true },
  { key: 'out', label: 'Output / 1M', value: (m) => m.price_out, dir: 1, num: true },
  { key: 'voices', label: 'Engineer voices', value: (m) => m.voices, dir: -1, num: true },
  { key: 'newest', label: 'Listed', value: (m) => m.listed_at || null, dir: -1 },
]

/** Sort with every unpublished value last, in either direction (rule 6). */
function sortRows(rows, col, dir) {
  const c = COLUMNS.find((x) => x.key === col) || COLUMNS[0]
  const known = rows.filter(({ m }) => c.value(m) != null)
  const unpublished = rows.filter(({ m }) => c.value(m) == null)
  known.sort((a, b) => {
    const x = c.value(a.m), y = c.value(b.m)
    return (x < y ? -1 : x > y ? 1 : 0) * dir || nameOf(a.m).localeCompare(nameOf(b.m))
  })
  return [...known, ...unpublished]
}

function Chips({ label, all, on, setOn, show = (x) => x }) {
  const flip = (k) => setOn(on.includes(k) ? on.filter((x) => x !== k) : [...on, k])
  return (
    <div className="mx-filter">
      <span className="mx-filter-label">{label}</span>
      {all.map((k) => (
        <button key={k} type="button" aria-pressed={on.includes(k)} onClick={() => flip(k)}
                className={`mx-chip${on.includes(k) ? ' is-on' : ''}`}>{show(k)}</button>
      ))}
    </div>
  )
}

/** Output price against context window, both on log scales, over the models
 *  the filters leave. A model with no per-token price or no published context
 *  is not plotted, and counted (rule 6); a free model has no place on a log
 *  price axis and is counted too. */
function PriceContext({ rows }) {
  const navigate = useNavigate()
  const [hover, setHover] = useState(null)
  const svgRef = useRef(null)
  const pts = rows.filter(({ m }) => m.price_out > 0 && m.advertised_context > 0)
    .map(({ m }) => ({ m, x: m.price_out, y: m.advertised_context }))
  const free = rows.filter(({ m }) => m.price_out === 0).length
  const unknown = rows.length - pts.length - free
  if (pts.length < 2) return <p className="mx-empty">Too few priced models with a published context to plot.</p>
  // R leaves room for the last price tick ("$1000"), which a 12-unit margin cut off.
  const W = 560, H = 300, L = 54, R = 28, T = 12, B = 40
  const lx = pts.map((p) => Math.log10(p.x)), ly = pts.map((p) => Math.log10(p.y))
  const x0 = Math.floor(Math.min(...lx)), x1 = Math.ceil(Math.max(...lx))
  const y0 = Math.floor(Math.min(...ly)), y1 = Math.ceil(Math.max(...ly))
  const sx = (x) => L + ((Math.log10(x) - x0) / Math.max(1e-9, x1 - x0)) * (W - L - R)
  const sy = (y) => T + (1 - (Math.log10(y) - y0) / Math.max(1e-9, y1 - y0)) * (H - T - B)
  const tx = [], ty = []
  for (let e = x0; e <= x1; e += 1) tx.push(10 ** e)
  for (let e = y0; e <= y1; e += 1) ty.push(10 ** e)
  return (
    <section className="mx-chart">
      <h2 className="mx-chart-h">
        Output price against context window
        <span className="mx-chart-note">
          {pts.length} plotted{free ? ` · ${free} free, not on a log scale` : ''}{unknown ? ` · ${unknown} with no per-token price or no published context, not plotted` : ''}
        </span>
      </h2>
      <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Output price per million tokens against context window, log scales"
           onMouseLeave={() => setHover(null)}>
        {ty.map((y) => <g key={`y${y}`}><line x1={L} x2={W - R} y1={sy(y)} y2={sy(y)} className="mx-grid" /><text x={L - 6} y={sy(y) + 4} textAnchor="end" className="mx-tick">{fmtTokens(y)}</text></g>)}
        {tx.map((x) => <g key={`x${x}`}><line x1={sx(x)} x2={sx(x)} y1={T} y2={H - B} className="mx-grid" /><text x={sx(x)} y={H - B + 15} textAnchor="middle" className="mx-tick">{fmtPrice(x)}</text></g>)}
        <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle" className="mx-axis">Output price per 1M tokens (log) · cheaper to the left</text>
        <text x={12} y={(T + H - B) / 2} textAnchor="middle" className="mx-axis" transform={`rotate(-90 12 ${(T + H - B) / 2})`}>Context window (log)</text>
        <rect className="mx-hit" x={L} y={T} width={W - L - R} height={H - T - B}
              onMouseMove={(e) => setHover(nearestPoint(e, svgRef.current, W, H, pts, sx, sy))}
              onClick={() => hover && navigate(modelPagePath(hover.m.canonical_id))} />
        {pts.map((p) => (
          <circle key={p.m.model_version_id} cx={sx(p.x)} cy={sy(p.y)} r={hover === p ? 6 : 4}
                  className={`mx-dot${hover === p ? ' is-hover' : ''}`}
                  onMouseEnter={() => setHover(p)}
                  onClick={() => navigate(modelPagePath(p.m.canonical_id))}>
            <title>{`${nameOf(p.m)}: ${fmtPrice(p.x)} per 1M output tokens, ${fmtTokens(p.y)} context`}</title>
          </circle>
        ))}
      </svg>
      <p className="mx-chart-foot">
        {hover
          ? <><b>{nameOf(hover.m)}</b> · {hover.m.provider} · {fmtPrice(hover.x)} out / 1M · {fmtTokens(hover.y)} context</>
          : 'Up and to the left: more context for less. Point near a dot for the model; click to open it. Every model is also in the table below.'}
      </p>
    </section>
  )
}

/** The cheapest models by output price among those the filters leave, input
 *  price beside it. Free models are named above the bars rather than drawn as
 *  zero-length bars; unpriced ones are not "cheapest" (rule 6). */
function Cheapest({ rows }) {
  const priced = rows.filter(({ m }) => m.price_out > 0)
    .sort((a, b) => a.m.price_out - b.m.price_out || (a.m.price_in ?? Infinity) - (b.m.price_in ?? Infinity))
    .slice(0, BARS)
  const free = rows.filter(({ m }) => m.price_out === 0).length
  if (!priced.length) return <p className="mx-empty">No model here has a per-token price.</p>
  const max = Math.max(...priced.map(({ m }) => Math.max(m.price_out, m.price_in || 0)))
  return (
    <section className="mx-chart">
      <h2 className="mx-chart-h">
        Cheapest by output price
        <span className="mx-chart-note">
          {priced.length} lowest of {rows.filter(({ m }) => m.price_out > 0).length} with a per-token price{free ? ` · ${free} free models not drawn` : ''}
        </span>
      </h2>
      <ol className="mx-bars">
        {priced.map(({ m }) => (
          <li key={m.model_version_id}>
            <Link to={modelPagePath(m.canonical_id)} className="mx-bar-name">{nameOf(m)}</Link>
            <span className="mx-bar-track">
              <i className="mx-bar is-out" style={{ width: `${(m.price_out / max) * 100}%` }} />
              {m.price_in != null && <i className="mx-bar is-in" style={{ width: `${(m.price_in / max) * 100}%` }} />}
            </span>
            <span className="mx-bar-val tnum">{fmtPrice(m.price_out)}<span className="mx-dim"> / {m.price_in != null ? fmtPrice(m.price_in) : '—'}</span></span>
          </li>
        ))}
      </ol>
      <p className="mx-chart-foot"><i className="mx-key is-out" /> output · <i className="mx-key is-in" /> input, USD per 1M tokens</p>
    </section>
  )
}

function Flags({ m, need }) {
  return (
    <span className="mx-flags">
      {FLAGS.map((f) => {
        const v = m[f.key]
        const word = v == null ? 'not published' : v ? 'yes' : 'no'
        return (
          <abbr key={f.key} title={`${f.label}: ${word}`}
                className={`mx-flag ${v == null ? 'is-unknown' : v ? 'is-yes' : 'is-no'}${need.includes(f.key) ? ' is-asked' : ''}`}>
            {f.label.split(' ')[0]}{v == null ? '?' : v ? '' : '×'}
          </abbr>
        )
      })}
    </span>
  )
}

function Table({ rows, need, sort, setSort, unpublishedGroup }) {
  const head = (c) => {
    const on = sort.col === c.key
    const flip = () => setSort(on ? { col: c.key, dir: -sort.dir } : { col: c.key, dir: c.dir })
    return (
      <th key={c.key} className={c.num ? 'is-num' : ''} aria-sort={on ? (sort.dir > 0 ? 'ascending' : 'descending') : 'none'}>
        <button type="button" onClick={flip} className={on ? 'is-on' : ''}>{c.label}{on ? (sort.dir > 0 ? ' ↑' : ' ↓') : ''}</button>
      </th>
    )
  }
  return (
    <div className="mx-table-wrap">
      <table className="mx-table">
        <thead>
          <tr>
            {COLUMNS.map(head)}
            <th>Reads → writes</th>
            <th>Features</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ m, unknown }) => (
            <tr key={m.model_version_id}>
              <td className="mx-model">
                <Link to={modelPagePath(m.canonical_id)}>{nameOf(m)}</Link>
                <span className="mx-dim">{m.provider || 'provider not recorded'}</span>
                {unpublishedGroup && unknown?.length > 0 && <span className="mx-missing">Not published: {unknown.join(', ')}</span>}
              </td>
              <td className="is-num tnum">{m.advertised_context ? fmtTokens(m.advertised_context) : <span className="mx-dim">not published</span>}</td>
              <td className="is-num tnum">{m.max_output_tokens ? fmtTokens(m.max_output_tokens) : <span className="mx-dim">not published</span>}</td>
              <td className="is-num tnum">{fmtPrice(m.price_in)}</td>
              <td className="is-num tnum">{fmtPrice(m.price_out)}</td>
              <td className="is-num tnum">
                {m.voices > 0
                  ? <Link to={modelPagePath(m.canonical_id)}>{m.voices}</Link>
                  : <span className="mx-dim">none yet</span>}
              </td>
              <td className="tnum mx-dim">{m.listed_at ? fmtDate(m.listed_at.slice(0, 10)) : 'not recorded'}</td>
              <td className="mx-io">{(m.inputs || []).join(', ') || 'not stated'} → {(m.outputs || []).map(outLabel).join(', ') || 'not stated'}</td>
              <td><Flags m={m} need={need} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function ModelFinder() {
  useHead(modelFinder())
  const [view, setView] = useState(null)
  const [err, setErr] = useState(null)
  const [ins, setIns] = useState([])
  const [outs, setOuts] = useState([])
  const [need, setNeed] = useState([])
  const [minContext, setMinContext] = useState(0)
  const [maxIn, setMaxIn] = useState('')
  const [maxOut, setMaxOut] = useState('')
  const [reportedOnly, setReportedOnly] = useState(false)
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState({ col: 'voices', dir: -1 })
  const [showAll, setShowAll] = useState(false)

  useEffect(() => {
    let alive = true
    modelCatalog().then((v) => alive && setView(v)).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [])

  const models = useMemo(() => {
    if (!view || view.reason) return null
    const names = Object.fromEntries((view.providers || []).flatMap((p) => p.ids.map((i) => [i, p.name])))
    return view.models.map((m) => fromCatalog(m, names[m.provider]))
  }, [view])

  // An empty box is "no ceiling", never 0 - a 0 ceiling would rule out every
  // paid model for a field the reader did not fill in.
  const ceiling = (v) => (v === '' || Number.isNaN(Number(v)) ? null : Math.max(0, Number(v)))
  const result = useMemo(
    () => findModels(models, { need, ins, outs, minContext, maxIn: ceiling(maxIn), maxOut: ceiling(maxOut), query, sort: 'name', reportedOnly }),
    [models, need, ins, outs, minContext, maxIn, maxOut, query, reportedOnly],
  )
  const sorted = useMemo(() => sortRows(result.match, sort.col, sort.dir), [result, sort])
  const shown = showAll ? sorted : sorted.slice(0, FIRST_ROWS)
  const anyFilter = ins.length || outs.length || need.length || minContext || maxIn !== '' || maxOut !== '' || reportedOnly
  const reset = () => { setIns([]); setOuts([]); setNeed([]); setMinContext(0); setMaxIn(''); setMaxOut(''); setReportedOnly(false) }
  const flip = (k) => setNeed((cur) => (cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k]))

  return (
    <div className="mx">
      <header className="mx-mast">
        <div className="shell mx-mast-row">
          <nav className="mx-trail" aria-label="Breadcrumb"><Link to="/ai-models">Models</Link> /</nav>
          <h1 className="mx-name">AI model pricing &amp; specs</h1>
          {models && (
            <span className="mx-mast-meta">
              {models.length} models listed · prices per million tokens{view?.polled_at ? <>, read <time dateTime={view.polled_at}>{fmtDate(view.polled_at.slice(0, 10))}</time></> : null} · as providers list them, not as engineers found them
            </span>
          )}
        </div>
      </header>

      <div className="shell mx-body">
        {err && <Notice icon={<IconAlert />}>{err}</Notice>}
        {view && view.reason && <Notice icon={<IconAlert />}>{view.reason}</Notice>}
        {!view && !err && <div className="skel" style={{ height: 260 }} />}

        {models && (
          <>
            <section className="mx-filters" aria-label="Filters">
              <Chips label="Reads" all={INPUTS} on={ins} setOn={setIns} />
              <Chips label="Writes" all={OUTPUTS} on={outs} setOn={setOuts} show={outLabel} />
              <div className="mx-filter">
                <span className="mx-filter-label">Supports</span>
                {FLAGS.map((f) => (
                  <button key={f.key} type="button" aria-pressed={need.includes(f.key)} onClick={() => flip(f.key)}
                          className={`mx-chip${need.includes(f.key) ? ' is-on' : ''}`}>{f.label}</button>
                ))}
              </div>
              <div className="mx-filter">
                <span className="mx-filter-label">Context</span>
                {CONTEXT_STEPS.map((n) => (
                  <button key={n} type="button" aria-pressed={minContext === n} onClick={() => setMinContext(n)}
                          className={`mx-chip${minContext === n ? ' is-on' : ''}`}>{ctxLabel(n)}</button>
                ))}
              </div>
              <div className="mx-filter">
                <span className="mx-filter-label">Price at most</span>
                <label className="mx-num">in <input type="number" min="0" step="0.01" placeholder="any" value={maxIn} onChange={(e) => setMaxIn(e.target.value)} /></label>
                <label className="mx-num">out <input type="number" min="0" step="0.01" placeholder="any" value={maxOut} onChange={(e) => setMaxOut(e.target.value)} /></label>
                <span className="mx-dim">USD / 1M</span>
                <label className="mx-check">
                  <input type="checkbox" checked={reportedOnly} onChange={() => setReportedOnly((v) => !v)} /> engineers have reported on it
                </label>
                {anyFilter ? <button type="button" className="mx-clear" onClick={reset}>Clear filters</button> : null}
              </div>
            </section>

            <div className="mx-charts">
              <PriceContext rows={result.match} />
              <Cheapest rows={result.match} />
            </div>

            <section aria-labelledby="mx-results">
              <div className="mx-tablebar">
                <h2 id="mx-results" className="mx-count">
                  {result.match.length} {result.match.length === 1 ? 'model' : 'models'}
                  <span className="mx-dim"> of {models.length}</span>
                </h2>
                {result.out > 0 && (
                  <span className="mx-dim">
                    {result.out} ruled out by a published value: {Object.entries(result.outBy)
                      .sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k.toLowerCase()} (${n})`).join(', ')}
                  </span>
                )}
                <label className="mx-search">
                  <IconSearch width={14} height={14} />
                  <input type="search" value={query} onChange={(e) => setQuery(e.target.value)}
                         placeholder="Name or provider" aria-label="Narrow by name or provider" autoComplete="off" spellCheck="false" />
                </label>
              </div>
              {result.match.length === 0
                ? <p className="mx-empty">No model matches every filter on a published value.</p>
                : <Table rows={shown} need={need} sort={sort} setSort={setSort} />}
              {sorted.length > FIRST_ROWS && (
                <button type="button" className="mx-more" onClick={() => setShowAll((v) => !v)}>
                  {showAll ? `Show the first ${FIRST_ROWS}` : `Show all ${sorted.length}`}
                </button>
              )}
              {result.unknown.length > 0 && (
                <details className="mx-unknown">
                  <summary>{result.unknown.length} might match: something you filtered on is not published for them</summary>
                  <p className="mx-dim">Not ruled out and not confirmed. An unpublished feature, or a price that is not per token, is not a "no".</p>
                  <Table rows={result.unknown} need={need} sort={sort} setSort={setSort} unpublishedGroup />
                </details>
              )}
              <p className="mx-foot">
                Features read: Tool calling, Vision input, Structured output, Reasoning mode, Prompt caching.
                A plain label is listed as supported, ×&nbsp;listed as not, ?&nbsp;not published. Engineer voices are the
                distinct people who reported on the model on this board; the model page has their reports.
              </p>
            </section>
          </>
        )}
      </div>
    </div>
  )
}

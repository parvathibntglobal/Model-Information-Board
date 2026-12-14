import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { nearestPoint } from '../models/nearest'
import { modelCatalog, fmtPrice, fmtTokens } from '../api'
import { Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { CONTEXT_STEPS, FLAGS, INPUTS, OUTPUTS, findModels, fromCatalog } from '../finder/finder'
import { fmtDate, modelPagePath } from '../catalog/format'
import { typeLabel } from '../catalog/types'
import { comparePath } from '../compare/path'
import { useHead } from '../seo/head'
import { modelFinder } from '../seo/pages'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import workshopArt from '../design/art/tools-workshop.svg.html?raw'
import '../design/tools.css'

/**
 * AI MODEL PRICING & SPECS (/ai-model-pricing), on the team's library (T02,
 * handover batch 05; anooj, 2026-12-14, local draft): the tool masthead,
 * two figures over the models the filters leave, then every model as the
 * library's ledger with its index of filters and a compare tray.
 *
 * THE ENGINE IS UNCHANGED (finder/finder.js): every filter reads what a model
 * is LISTED as doing, and a value the listing does not publish is never a "no"
 * - those models sit in their own group with what is missing named (rule 6).
 * In the figures and the table an unpublished value is never plotted as zero
 * and always sorts last, whichever way a column is sorted.
 *
 * Every figure is measured (OpenRouter's listing: prices, context, maximum
 * output) or counted (engineer voices on this board). Nothing is scored.
 */

const ctxLabel = (n) => (n === 0 ? 'Any' : `${fmtTokens(n)}+`)
const outLabel = (k) => (k === 'embeddings' ? 'Embeddings' : k === 'rerank' ? 'Rerank' : typeLabel(k))
const nameOf = (m) => String(m.display_name || m.canonical_id).split(': ').slice(-1)[0]
const BARS = 8
const SIZES = [25, 50, 100]
const MAX_PICK = 3
const SLOTS = [['A', 'mib-marker--a', 'var(--compare-a)'], ['B', 'mib-marker--b', 'var(--compare-b)'], ['C', 'mib-marker--c', 'var(--compare-c)']]
const plural = (n, one, many = `${one}s`) => `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`

/** Columns: key, label, unit, value (null = not published), first direction. */
const COLUMNS = [
  { key: 'name', label: 'Model', unit: 'and provider', value: (m) => nameOf(m).toLowerCase(), dir: 1 },
  { key: 'context', label: 'Context', unit: 'tokens', value: (m) => m.advertised_context, dir: -1, num: true },
  { key: 'maxout', label: 'Max output', unit: 'tokens', value: (m) => m.max_output_tokens, dir: -1, num: true },
  { key: 'in', label: 'Input', unit: 'USD · 1M tok.', value: (m) => m.price_in, dir: 1, num: true },
  { key: 'out', label: 'Output', unit: 'USD · 1M tok.', value: (m) => m.price_out, dir: 1, num: true },
  { key: 'voices', label: 'Engineers', unit: 'people', value: (m) => m.voices, dir: -1, num: true },
  { key: 'newest', label: 'Listed', unit: 'date', value: (m) => m.listed_at || null, dir: -1 },
]
const ORDERS = [['voices:-1', 'Most engineers'], ['out:1', 'Cheapest output'], ['newest:-1', 'Newest'], ['context:-1', 'Largest context']]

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

/** Log ticks in 1-2-5 steps across [lo, hi]. */
function logTicks(lo, hi) {
  const out = []
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e += 1) {
    for (const k of [1, 2, 5]) { const v = k * 10 ** e; if (v >= lo / 1.001 && v <= hi * 1.001) out.push(v) }
  }
  return out
}

/** FIG. 1: output price against context window, both on log scales, over the
 *  models the filters leave. A model with no per-token price or no published
 *  context is not plotted, and counted (rule 6); a free model has no place on
 *  a log price axis and is counted too. Two points are marked, each by one
 *  stated rule, and the caption names them. */
function PriceContext({ rows }) {
  const navigate = useNavigate()
  const [hover, setHover] = useState(null)
  const svgRef = useRef(null)
  const pts = rows.filter(({ m }) => m.price_out > 0 && m.advertised_context > 0)
    .map(({ m }) => ({ m, x: m.advertised_context, y: m.price_out }))
  const free = rows.filter(({ m }) => m.price_out === 0).length
  const unknown = rows.length - pts.length - free
  const figLabel = <p className="tpl-figlabel"><b>Fig. 1</b>Output price against context window, {plural(pts.length, 'priced model')}</p>
  if (pts.length < 2) {
    return <figure className="tpl-fig tpl-scfig">{figLabel}<p className="mb-tool__empty">Too few priced models with a published context to plot.</p></figure>
  }
  const W = 640, H = 300, L = 54, R = 14, T = 18, B = 40
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y)
  const x0 = Math.log10(Math.min(...xs)) - 0.05, x1 = Math.log10(Math.max(...xs)) + 0.05
  const y0 = Math.log10(Math.min(...ys)) - 0.08, y1 = Math.log10(Math.max(...ys)) + 0.08
  const sx = (x) => L + ((Math.log10(x) - x0) / Math.max(1e-9, x1 - x0)) * (W - L - R)
  const sy = (y) => T + (1 - (Math.log10(y) - y0) / Math.max(1e-9, y1 - y0)) * (H - T - B)
  const tx = logTicks(10 ** x0, 10 ** x1), ty = logTicks(10 ** y0, 10 ** y1)
  const cheapest = [...pts].sort((a, b) => a.y - b.y || b.x - a.x)[0]
  const maxCtx = Math.max(...xs)
  const atMax = [...pts].filter((p) => p.x === maxCtx).sort((a, b) => a.y - b.y)[0]
  const marks = [cheapest, atMax].filter((p, i, a) => p && a.indexOf(p) === i)
  return (
    <figure className="tpl-fig tpl-scfig">
      {figLabel}
      <div className="mb-tool__plot">
        <svg ref={svgRef} className="tpl-sc" viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby="sc-p-t" onMouseLeave={() => setHover(null)}>
          <title id="sc-p-t">{`Output price against context window for ${plural(pts.length, 'priced model')}, both on log scales. Full figures in the table below the figure.`}</title>
          {tx.map((x) => <g key={`x${x}`}><line x1={sx(x)} x2={sx(x)} y1={T} y2={H - B} className="tpl-sc__grid" /><text x={sx(x)} y={H - B + 16} textAnchor="middle" className="tpl-sc__tick">{fmtTokens(x)}</text></g>)}
          {ty.map((y) => <g key={`y${y}`}><line x1={L} x2={W - R} y1={sy(y)} y2={sy(y)} className="tpl-sc__grid" /><text x={L - 8} y={sy(y) + 4} textAnchor="end" className="tpl-sc__tick">{fmtPrice(y)}</text></g>)}
          <text x={(L + W - R) / 2} y={H - 4} textAnchor="middle" className="tpl-sc__axis">Context window, tokens (log)</text>
          <text x={12} y={(T + H - B) / 2} textAnchor="middle" className="tpl-sc__axis" transform={`rotate(-90 12 ${(T + H - B) / 2})`}>Output price per 1M (log)</text>
          <rect className="mb-tool__hit" x={L} y={T} width={W - L - R} height={H - T - B}
                onMouseMove={(e) => setHover(nearestPoint(e, svgRef.current, W, H, pts, sx, sy))}
                onClick={() => hover && navigate(modelPagePath(hover.m.canonical_id))} />
          {pts.map((p) => (
            <g key={p.m.model_version_id} className={`tpl-sc__pt${marks.includes(p) ? ' is-mark' : ''}${hover === p ? ' is-hover' : ''}`}
               onMouseEnter={() => setHover(p)} onClick={() => navigate(modelPagePath(p.m.canonical_id))}>
              <circle cx={sx(p.x)} cy={sy(p.y)} r={hover === p ? 5.5 : 3.6} />
              <title>{`${nameOf(p.m)}: ${fmtPrice(p.y)} output, ${fmtTokens(p.x)} context`}</title>
            </g>
          ))}
          {marks.map((p) => {
            const right = sx(p.x) > W - 150
            return <text key={`l${p.m.model_version_id}`} x={sx(p.x) + (right ? -8 : 8)} y={sy(p.y) + 4} textAnchor={right ? 'end' : 'start'} className="tpl-sc__lab">{nameOf(p.m)}</text>
          })}
        </svg>
      </div>
      <p className="mb-tool__readout" aria-live="polite">
        {hover
          ? <><b>{nameOf(hover.m)}</b> · {hover.m.provider} · {fmtPrice(hover.y)} output / 1M · {fmtTokens(hover.x)} context</>
          : 'Point near a dot for the model; click to open it.'}
      </p>
      <details className="mib-details tpl-scfig__table">
        <summary><span className="mib-details__num">≡</span><span>Show as a table</span></summary>
        <div className="mib-details__body">
          <div className="tpl-tablewrap">
            <table className="mib-table">
              <thead><tr><th scope="col">Model</th><th scope="col" className="is-num">Context</th><th scope="col" className="is-num">Output · 1M</th></tr></thead>
              <tbody>
                {[...pts].sort((a, b) => a.y - b.y).map((p) => (
                  <tr key={p.m.model_version_id}><th scope="row">{nameOf(p.m)}</th><td className="is-num">{fmtTokens(p.x)}</td><td className="is-num">{fmtPrice(p.y)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>
      <figcaption className="tpl-caption">
        OpenRouter&apos;s listings. Both axes are logarithmic. Marked: the cheapest output ({nameOf(cheapest.m)}){atMax && atMax !== cheapest ? <>, and the cheapest output at the largest window plotted, {fmtTokens(maxCtx)} ({nameOf(atMax.m)})</> : null}.
        {free ? ` ${plural(free, 'free model')} not plotted: free has no place on a log scale.` : ''}
        {unknown ? ` ${plural(unknown, 'model')} with no per-token price or no published context, not plotted.` : ''}
      </figcaption>
    </figure>
  )
}

/** FIG. 2: the cheapest models by output price among those the filters
 *  leave, input price beside it, on a scale from zero. Free models are named
 *  in the caption rather than drawn as empty bars; unpriced ones are not
 *  "cheapest" (rule 6). */
function Cheapest({ rows }) {
  const withPrice = rows.filter(({ m }) => m.price_out > 0)
  const priced = [...withPrice]
    .sort((a, b) => a.m.price_out - b.m.price_out || (a.m.price_in ?? Infinity) - (b.m.price_in ?? Infinity))
    .slice(0, BARS)
  const free = rows.filter(({ m }) => m.price_out === 0).length
  const label = <p className="tpl-figlabel"><b>Fig. 2</b>Cheapest output. USD per 1M tokens</p>
  if (!priced.length) return <figure className="tpl-fig">{label}<p className="mb-tool__empty">No model here has a per-token price.</p></figure>
  const max = Math.max(...priced.map(({ m }) => Math.max(m.price_out, m.price_in || 0)))
  const step = max / 4
  return (
    <figure className="tpl-fig">
      {label}
      <div className="tpl-std">
        <div className="mib-standings">
          <div className="mib-standings__axis" aria-hidden="true">
            <span>USD per 1M tokens</span>
            <span className="mib-standings__ticks">
              {[0, 1, 2, 3, 4].map((i) => <span key={i} style={{ '--_at': `${i * 25}%` }}>{i ? fmtPrice(step * i) : '$0'}</span>)}
            </span>
          </div>
          <ol className="mib-standings__list" aria-label="Cheapest output price">
            {priced.map(({ m }, i) => (
              <li className="mib-standings__row" key={m.model_version_id}>
                <span className="mib-standings__rank">{String(i + 1).padStart(2, '0')}</span>
                <span className="mib-standings__name"><Link to={modelPagePath(m.canonical_id)}>{nameOf(m)}</Link><small>{m.provider}</small></span>
                <span className="mib-standings__track" aria-hidden="true">
                  <span className="mib-standings__bar" style={{ '--_v': m.price_out / max }} />
                  {m.price_in != null && <span className="mib-standings__bar mib-standings__bar--alt" style={{ '--_v': m.price_in / max }} />}
                </span>
                <span className="mib-standings__value">{fmtPrice(m.price_out)}<small>input {fmtPrice(m.price_in)}</small></span>
              </li>
            ))}
          </ol>
          <p className="mib-standings__key"><span><i />output</span><span><i className="alt" />input</span></p>
        </div>
      </div>
      <figcaption className="tpl-caption">
        The {priced.length} lowest of {plural(withPrice.length, 'model')} with a per-token output price, input beside it. The scale starts at zero.
        {free ? ` ${plural(free, 'free model')} not drawn.` : ''}
      </figcaption>
    </figure>
  )
}

/** The listed features as words: plain is listed as supported, × listed as
 *  not, ? not published. */
function Flags({ m, need }) {
  return (
    <span className="mb-tool__flags">
      {FLAGS.map((f) => {
        const v = m[f.key]
        const word = v == null ? 'not published' : v ? 'yes' : 'no'
        return (
          <abbr key={f.key} title={`${f.label}: ${word}`}
                className={`mb-tool__flag${v == null ? ' is-unknown' : v ? '' : ' is-no'}${need.includes(f.key) ? ' is-asked' : ''}`}>
            {f.label.split(' ')[0]}{v == null ? '?' : v ? '' : '×'}
          </abbr>
        )
      })}
    </span>
  )
}

function Check({ checked, onChange, label, count, type = 'checkbox', name }) {
  return (
    <label className={type === 'radio' ? 'mib-check mib-check--radio' : 'mib-check'}>
      <input className="mib-check__input" type={type} name={name} checked={checked} onChange={onChange} />
      <span className="mib-check__box" aria-hidden="true" />
      <span className="mib-check__text">
        <span className="mib-leader mib-leader--tight">
          <span className="mib-leader__label">{label}</span>
          {count != null && <span className="mib-leader__value"><span className="mib-check__count">{count}</span></span>}
        </span>
      </span>
    </label>
  )
}

function Facet({ num, name, hint, children }) {
  return (
    <fieldset className="mib-facet">
      <legend className="mib-facet__legend">
        <span className="mib-facet__num">{String(num).padStart(2, '0')}</span>
        <span className="mib-facet__name">{name}</span>
        {hint && <span className="mib-facet__hint">{hint}</span>}
      </legend>
      {children}
    </fieldset>
  )
}

function Table({ id, caption, rows, need, sort, setSort, picked, pick, unpublishedGroup }) {
  const head = (c) => {
    const on = sort.col === c.key
    const flip = () => setSort(on ? { col: c.key, dir: -sort.dir } : { col: c.key, dir: c.dir })
    return (
      <th key={c.key} scope="col" className={c.num ? 'is-num' : undefined} aria-sort={on ? (sort.dir > 0 ? 'ascending' : 'descending') : undefined}>
        <button type="button" className="mib-sort" onClick={flip}>
          <span className="mib-sort__label">{c.label}</span><span className="mib-sort__icon" aria-hidden="true" />
        </button>
        <small className="mib-th__unit">{c.unit}</small>
      </th>
    )
  }
  return (
    <div className="mib-table-scroll" role="region" aria-label={caption} tabIndex={0}>
      <table className="mib-table mib-table--sticky" id={id}>
        <thead>
          <tr>
            {COLUMNS.map(head)}
            <th scope="col">Reads → writes<small className="mib-th__unit">types</small></th>
            <th scope="col">Features<small className="mib-th__unit">as listed</small></th>
            <th scope="col" className="is-num">Compare<small className="mib-th__unit">up to {MAX_PICK}</small></th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ m, unknown }) => {
            const on = picked.includes(m.canonical_id)
            return (
              <tr key={m.model_version_id}>
                <th scope="row">
                  <div className="mib-cell-model">
                    <Link to={modelPagePath(m.canonical_id)}>{nameOf(m)}</Link>
                    <small>{m.provider || 'provider not recorded'}</small>
                    {unpublishedGroup && unknown?.length > 0 && <small className="mb-tool__missing">Not published: {unknown.join(', ')}</small>}
                  </div>
                </th>
                <td className="is-num">{m.advertised_context ? fmtTokens(m.advertised_context) : <span className="mb-tool__ns">not published</span>}</td>
                <td className="is-num">{m.max_output_tokens ? fmtTokens(m.max_output_tokens) : <span className="mb-tool__ns">not published</span>}</td>
                <td className="is-num">{m.price_in == null ? <span className="mb-tool__ns">no rate</span> : fmtPrice(m.price_in)}</td>
                <td className="is-num">{m.price_out == null ? <span className="mb-tool__ns">no rate</span> : fmtPrice(m.price_out)}</td>
                <td className="is-num">{m.voices > 0 ? <Link to={modelPagePath(m.canonical_id)}>{m.voices}</Link> : <span className="mb-tool__ns">none yet</span>}</td>
                <td className="is-date">{m.listed_at ? fmtDate(m.listed_at.slice(0, 10)) : <span className="mb-tool__ns">not recorded</span>}</td>
                <td>{(m.inputs || []).join(', ') || 'not stated'} → {(m.outputs || []).map(outLabel).join(', ') || 'not stated'}</td>
                <td><Flags m={m} need={need} /></td>
                <td className="is-num">
                  <label className="mib-compare-add" title={!on && picked.length >= MAX_PICK ? `Compare holds up to ${MAX_PICK} models` : undefined}>
                    <input type="checkbox" aria-label={`Compare ${nameOf(m)}`} checked={on}
                           disabled={!on && picked.length >= MAX_PICK} onChange={() => pick(m.canonical_id)} />
                    <span className="mib-check__box" aria-hidden="true" />
                  </label>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function ModelFinder() {
  useHead(modelFinder())
  const navigate = useNavigate()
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
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(25)
  const [drawer, setDrawer] = useState(false)
  const [picked, setPicked] = useState([])
  const [trayOpen, setTrayOpen] = useState(false)
  const trayRef = useRef(null)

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
  const pages = Math.max(1, Math.ceil(sorted.length / size))
  const at = Math.min(page, pages)
  const shown = sorted.slice((at - 1) * size, at * size)
  useEffect(() => { setPage(1) }, [need, ins, outs, minContext, maxIn, maxOut, query, reportedOnly, size, sort])

  // The tray's height, for the space the page keeps clear under it.
  useEffect(() => {
    const set = () => document.documentElement.style.setProperty('--mib-tray-h', picked.length && trayRef.current ? `${trayRef.current.offsetHeight + 24}px` : '0px')
    set()
    return () => document.documentElement.style.removeProperty('--mib-tray-h')
  }, [picked, trayOpen])

  const toggle = (set, v) => set((xs) => (xs.includes(v) ? xs.filter((x) => x !== v) : [...xs, v]))
  const pick = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length >= MAX_PICK ? p : [...p, id]))
  const reset = () => { setIns([]); setOuts([]); setNeed([]); setMinContext(0); setMaxIn(''); setMaxOut(''); setReportedOnly(false); setQuery('') }
  const active = [
    ...(query.trim() ? [{ label: `“${query.trim()}”`, clear: () => setQuery('') }] : []),
    ...ins.map((k) => ({ label: `Reads ${k}`, clear: () => toggle(setIns, k) })),
    ...outs.map((k) => ({ label: `Writes ${outLabel(k).toLowerCase()}`, clear: () => toggle(setOuts, k) })),
    ...need.map((k) => ({ label: FLAGS.find((f) => f.key === k)?.label || k, clear: () => toggle(setNeed, k) })),
    ...(minContext ? [{ label: `Context ≥ ${fmtTokens(minContext)}`, clear: () => setMinContext(0) }] : []),
    ...(ceiling(maxIn) != null ? [{ label: `Input ≤ ${fmtPrice(ceiling(maxIn))}`, clear: () => setMaxIn('') }] : []),
    ...(ceiling(maxOut) != null ? [{ label: `Output ≤ ${fmtPrice(ceiling(maxOut))}`, clear: () => setMaxOut('') }] : []),
    ...(reportedOnly ? [{ label: 'Engineers reported on it', clear: () => setReportedOnly(false) }] : []),
  ]
  const nums = []
  for (let p = 1; p <= pages; p += 1) if (p === 1 || p === pages || Math.abs(p - at) <= 1) nums.push(p)
  const byId = (id) => models?.find((m) => m.canonical_id === id) || { canonical_id: id }
  const countIn = (k) => (models || []).filter((m) => (m.inputs || []).includes(k)).length
  const countOut = (k) => (models || []).filter((m) => (m.outputs || []).includes(k)).length
  const countFlag = (k) => (models || []).filter((m) => m[k] === true).length
  const countVoiced = (models || []).filter((m) => m.board?.entries > 0).length
  const sortCol = COLUMNS.find((c) => c.key === sort.col) || COLUMNS[0]

  // THE LEAD, from what the listing holds: how many publish an output price,
  // the cheapest of them, and how many publish none (not the same as free).
  const priced = (models || []).filter((m) => m.price_out > 0)
  const cheapest = [...priced].sort((a, b) => a.price_out - b.price_out)[0]
  const noRate = (models || []).filter((m) => m.price_out == null).length
  const freeN = (models || []).filter((m) => m.price_out === 0).length
  const read = view?.polled_at ? fmtDate(view.polled_at.slice(0, 10)) : null

  return (
    <div className="mb-tool">
      <ToolMast
        id="h1-p"
        current="/ai-model-pricing"
        title={['AI model pricing', ' & specs']}
        meta={models ? `${plural(models.length, 'model')} listed · ${plural(priced.length, 'with a per-token output price', 'with a per-token output price')} · prices per 1M tokens${read ? ` · read ${read}` : ''}` : 'Prices per 1M tokens, as providers list them'}
        lead={models && cheapest ? (
          <>
            Of {plural(models.length, 'listed model')}, {priced.length.toLocaleString('en-GB')} publish a per-token output price. The cheapest is {nameOf(cheapest)} at <span className="mib-circle">{fmtPrice(cheapest.price_out)}</span> per 1M tokens.{' '}
            {noRate ? <span className="mib-highlight">{plural(noRate, 'model publishes', 'models publish')} no rate, which is not the same as free</span> : null}
            {noRate ? '.' : ''}{freeN ? ` ${plural(freeN, 'model is', 'models are')} listed as free.` : ''}
          </>
        ) : 'Prices, context windows and features, as each provider lists them, beside how many engineers reported on each model.'}
        updated={read ? <>Prices and listings read from OpenRouter on {read}. As providers list them, not as engineers found them.</> : null}
        plate={{ svg: workshopArt, caption: models ? `The workshop. ${plural(priced.length, 'price tag')} weighed against what each model lists.` : 'The workshop.' }}
        notes={[
          ['Read the axes', 'Fig. 1 uses logarithmic scales: each step is a multiple, so a model ten times the price sits one step higher, not ten.'],
          ['No price listed', 'Printed as “no rate” in the table and said in words. Never $0.'],
        ]}
      />

      <div className="tpl-wrap tpl-tools5">
        {err && <Notice icon={<IconAlert />}>{err}</Notice>}
        {view && view.reason && <Notice icon={<IconAlert />}>{view.reason}</Notice>}
        {!view && !err && <p className="mb-tool__wait" role="status">Reading the model list…</p>}

        {models && (
          <>
            <nav className="mib-rail mib-rail--strip tpl-strip" aria-label="Sections">
              <p className="mib-rail__title">On this page</p>
              <ol>
                <li><a href="#h-p-1"><span className="mib-rail__num">§1</span>Price against size</a></li>
                <li><a href="#h-p-2"><span className="mib-rail__num">§2</span>The catalogue</a></li>
              </ol>
            </nav>

            <section className="tpl-sec" aria-labelledby="h-p-1">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={1} label="Price against size" />
                  <h2 className="tpl-h2 mb-tool__anchor" id="h-p-1">What a long context costs</h2>
                  <p className="tpl-dek">Two figures over the models the filters below leave: where each sits, and which are cheapest.{active.length ? ` Filtered: ${plural(result.match.length, 'model')} of ${models.length.toLocaleString('en-GB')}.` : ''}</p>
                </header>
                <p className="mib-note mib-note--left"><span className="mib-note__label">Two prices</span>Input and output are priced apart; the table shows both.</p>
              </div>
              <div className="tpl-figpair">
                <PriceContext rows={result.match} />
                <Cheapest rows={result.match} />
              </div>
            </section>

            <div className="mib-tear mib-tearband tpl-tear" aria-hidden="true" />

            <section className="tpl-sec" aria-labelledby="h-p-2">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={2} label="The catalogue" count={models.length.toLocaleString('en-GB')} />
                  <h2 className="tpl-h2 mb-tool__anchor" id="h-p-2">Every model, sortable and filterable</h2>
                  <p className="tpl-dek">Table 1 below. Filter in the index; the table, the figures above and the count follow.</p>
                </header>
              </div>
              <div className="mib-results">
                <aside className={`mib-filters${drawer ? ' is-open' : ''}`} id="fp-p" aria-label="Filters">
                  <div className="mib-filters__head">
                    <p className="mib-eyebrow"><span className="mib-eyebrow__num">§</span>Index</p>
                    <h2 className="mib-filters__title">Refine the catalogue</h2>
                    <span className="mib-filters__count" role="status">{result.match.length.toLocaleString('en-GB')} of {models.length.toLocaleString('en-GB')} models</span>
                  </div>
                  <div className="mib-filters__facets">
                    <Facet num={1} name="Reads" hint="as listed">
                      <ul className="mib-facet__list">
                        {INPUTS.map((k) => <li key={k}><Check checked={ins.includes(k)} onChange={() => toggle(setIns, k)} label={k} count={countIn(k)} /></li>)}
                      </ul>
                    </Facet>
                    <Facet num={2} name="Writes" hint="as listed">
                      <ul className="mib-facet__list">
                        {OUTPUTS.filter((k) => countOut(k) > 0).map((k) => <li key={k}><Check checked={outs.includes(k)} onChange={() => toggle(setOuts, k)} label={outLabel(k)} count={countOut(k)} /></li>)}
                      </ul>
                    </Facet>
                    <Facet num={3} name="Supports" hint="listed as yes">
                      <ul className="mib-facet__list">
                        {FLAGS.map((f) => <li key={f.key}><Check checked={need.includes(f.key)} onChange={() => toggle(setNeed, f.key)} label={f.label} count={countFlag(f.key)} /></li>)}
                      </ul>
                    </Facet>
                    <Facet num={4} name="Context window" hint="at least">
                      <ul className="mib-facet__list">
                        {CONTEXT_STEPS.map((n) => <li key={n}><Check type="radio" name="ctx-p" checked={minContext === n} onChange={() => setMinContext(n)} label={ctxLabel(n)} /></li>)}
                      </ul>
                    </Facet>
                    <Facet num={5} name="Price at most" hint="USD per 1M">
                      {/* An empty box is no ceiling, never $0 (see `ceiling`). */}
                      <div className="mib-range__pair">
                        <label htmlFor="max-in-p">Input</label>
                        <input className="mib-num" id="max-in-p" type="number" min="0" step="0.01" placeholder="any" value={maxIn} onChange={(e) => setMaxIn(e.target.value)} />
                      </div>
                      <div className="mib-range__pair">
                        <label htmlFor="max-out-p">Output</label>
                        <input className="mib-num" id="max-out-p" type="number" min="0" step="0.01" placeholder="any" value={maxOut} onChange={(e) => setMaxOut(e.target.value)} />
                      </div>
                    </Facet>
                    <Facet num={6} name="Evidence">
                      <ul className="mib-facet__list">
                        <li><Check checked={reportedOnly} onChange={() => setReportedOnly((v) => !v)} label="Engineers reported on it" count={countVoiced} /></li>
                      </ul>
                    </Facet>
                  </div>
                </aside>

                <div className="mib-results__main">
                  <div className="mib-toolbar">
                    <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm mib-filters-toggle" aria-controls="fp-p"
                            aria-expanded={drawer} onClick={() => setDrawer((v) => !v)}>
                      Index <span className="mib-badge-count" data-zero={active.length ? undefined : ''}>{active.length || ''}</span>
                    </button>
                    <div className="mib-field">
                      <label className="mib-field__label" htmlFor="q-p">Find a model</label>
                      <div className="mib-search mib-search--sm" data-filled={query ? '' : undefined}>
                        <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
                          <circle cx="7.5" cy="7.5" r="5" /><path d="M11.5 11.5 16 16" />
                        </svg>
                        <input className="mib-search__input" id="q-p" type="search" placeholder="Name or provider" autoComplete="off" spellCheck="false"
                               value={query} onChange={(e) => setQuery(e.target.value)} />
                        <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQuery('')}>×</button>
                      </div>
                    </div>
                    <fieldset className="mib-orderby">
                      <legend className="mib-orderby__label">Ordered by</legend>
                      <div className="mib-segmented mib-segmented--sm">
                        {ORDERS.map(([v, label]) => (
                          <label className="mib-segmented__opt" key={v}>
                            <input type="radio" name="order-p" value={v} checked={`${sort.col}:${sort.dir}` === v}
                                   onChange={() => { const [col, dir] = v.split(':'); setSort({ col, dir: Number(dir) }) }} />
                            <span>{label}</span>
                          </label>
                        ))}
                      </div>
                    </fieldset>
                  </div>

                  <div className="mib-active" data-empty={active.length ? undefined : ''}>
                    <span className="mib-active__label">Filed under</span>
                    <div className="mib-chip-group" role="list" aria-label="Active filters">
                      {active.map((f) => (
                        <span className="mib-chip mib-chip--removable mib-chip--sm" role="listitem" key={String(f.label)}>
                          {f.label}
                          <button type="button" className="mib-chip__remove" aria-label={`Remove ${f.label}`} onClick={f.clear}>×</button>
                        </span>
                      ))}
                    </div>
                    <span className="mib-active__none">nothing yet: every model is shown</span>
                    <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-active__clear" onClick={reset}>Clear all</button>
                  </div>
                  {result.out > 0 && (
                    <p className="tpl-panelnote">
                      {plural(result.out, 'model')} ruled out by a published value: {Object.entries(result.outBy)
                        .sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k.toLowerCase()} (${n})`).join(', ')}.
                    </p>
                  )}

                  {result.match.length === 0 ? (
                    <div className="mib-empty mib-empty--inline">
                      <p className="mib-empty__kicker">Empty drawer</p>
                      <p className="mib-empty__title">No model matches every filter on a published value.</p>
                      <p className="mib-empty__text">{result.unknown.length ? 'Some might: see the group below, where something you filtered on is not published.' : 'Nothing is wrong with the data: the combination is simply empty. Remove one filter, or clear them all.'}</p>
                      <div className="mib-empty__actions">
                        <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={reset}>Clear all filters</button>
                      </div>
                    </div>
                  ) : (
                    <figure className="mib-ledger">
                      <div className="mib-ledger__head">
                        <div className="mib-ledger__titles">
                          <span className="mib-ledger__num">Table 1</span>
                          <p className="mib-ledger__title" id="lt-p-t">AI model pricing &amp; specs</p>
                          <p className="mib-ledger__dek">As each provider lists them on OpenRouter. Engineer counts are people, not posts.</p>
                        </div>
                      </div>
                      <p className="mib-table-scroll__hint">The table scrolls sideways; the model column stays in place.</p>
                      <Table id="lt-p" caption="AI model pricing and specs" rows={shown} need={need} sort={sort} setSort={setSort} picked={picked} pick={pick} />
                      <div className="mib-ledger__foot">
                        <p className="mib-sort-status" aria-live="polite">
                          Sorted by {sortCol.label}, {sort.dir > 0 ? (sortCol.key === 'name' ? 'A to Z' : 'lowest first') : (sortCol.key === 'name' ? 'Z to A' : 'highest first')}; a value a listing does not publish is always last.
                        </p>
                        <p className="mib-provenance">
                          <span><b>Source</b></span>
                          {view.source ? <span><a href={view.source} target="_blank" rel="noopener noreferrer">OpenRouter&apos;s model list</a></span> : <span>OpenRouter&apos;s model list</span>}
                          <span>Engineers: distinct people on this board</span>
                          <span>Features: plain = listed, × = listed as not, ? = not published</span>
                          <span><Link to="/methodology">How we count</Link></span>
                        </p>
                      </div>
                      <nav className="mib-pagination" aria-label="Pages">
                        <span className="mib-pagination__range" aria-live="polite">
                          {((at - 1) * size + 1).toLocaleString('en-GB')}–{Math.min(at * size, sorted.length).toLocaleString('en-GB')} of {sorted.length.toLocaleString('en-GB')} models
                        </span>
                        <div className="mib-pagination__nav">
                          <button type="button" className="mib-pagination__step" disabled={at <= 1} onClick={() => setPage(at - 1)}>
                            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="M10 3 5 8l5 5" /></svg>
                            <span>Previous</span>
                          </button>
                          <ul className="mib-pagination__list">
                            {nums.map((p, i) => (
                              <li key={p} style={{ display: 'contents' }}>
                                {i > 0 && p - nums[i - 1] > 1 && <span className="mib-pagination__gap" aria-hidden="true">…</span>}
                                <button type="button" className="mib-page" aria-label={`Page ${p}`} aria-current={p === at ? 'page' : undefined}
                                        onClick={() => setPage(p)}>{p}</button>
                              </li>
                            ))}
                          </ul>
                          <span className="mib-pagination__compact" aria-hidden="true">Page {at} of {pages}</span>
                          <button type="button" className="mib-pagination__step" disabled={at >= pages} onClick={() => setPage(at + 1)}>
                            <span>Next</span>
                            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="m6 3 5 5-5 5" /></svg>
                          </button>
                        </div>
                        <label className="mib-pagination__size">Per page{' '}
                          <span className="mib-select mib-select--sm">
                            <select value={size} onChange={(e) => setSize(Number(e.target.value))}>
                              {SIZES.map((s) => <option key={s} value={s}>{s}</option>)}
                            </select>
                          </span>
                        </label>
                      </nav>
                    </figure>
                  )}

                  {result.unknown.length > 0 && (
                    <details className="mib-details mb-tool__unknown">
                      <summary><span className="mib-details__num">?</span><span>{plural(result.unknown.length, 'model')} might match: something you filtered on is not published for {result.unknown.length === 1 ? 'it' : 'them'}</span></summary>
                      <div className="mib-details__body">
                        <p className="tpl-panelnote">Not ruled out and not confirmed. An unpublished feature, or a price that is not per token, is not a “no”.</p>
                        <Table id="lt-p-u" caption="Models that might match" rows={result.unknown} need={need} sort={sort} setSort={setSort} picked={picked} pick={pick} unpublishedGroup />
                      </div>
                    </details>
                  )}
                </div>

                {picked.length > 0 && (
                  <div className={`mib-tray${trayOpen ? ' is-expanded' : ''}`} role="region" aria-label="Compare" ref={trayRef}>
                    <span className="mib-tray__count">Compare <b>{picked.length}</b>/{MAX_PICK}</span>
                    <div className="mib-tray__items" role="list" aria-label="Chosen models">
                      {picked.map((id, i) => {
                        const name = nameOf(byId(id))
                        return (
                          <span className="mib-chip mib-chip--removable mib-chip--sm" role="listitem" key={id} style={{ '--_c': SLOTS[i][2] }}>
                            <span className={`mib-chip__dot mib-marker mib-marker--sm ${SLOTS[i][1]}`} aria-hidden="true">{SLOTS[i][0]}</span>
                            {name}
                            <button type="button" className="mib-chip__remove" aria-label={`Remove ${name} from compare`} onClick={() => pick(id)}>×</button>
                          </span>
                        )
                      })}
                    </div>
                    <div className="mib-tray__actions">
                      <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-tray__expand" aria-expanded={trayOpen}
                              onClick={() => setTrayOpen((v) => !v)}>{trayOpen ? 'Hide' : 'Show'}</button>
                      <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={() => setPicked([])}>Clear</button>
                      <button type="button" className="mib-btn mib-btn--primary mib-btn--sm" disabled={picked.length < 2}
                              onClick={() => navigate(comparePath(picked))}>Compare</button>
                    </div>
                    <p className="mib-tray__msg" aria-live="polite">
                      {picked.length >= MAX_PICK ? `Compare holds up to ${MAX_PICK} models. Remove one to add another.` : picked.length === 1 ? 'Add one more model to compare.' : ''}
                    </p>
                  </div>
                )}
              </div>
              <div className="mib-tray-space" aria-hidden="true" />
            </section>
          </>
        )}
      </div>
    </div>
  )
}

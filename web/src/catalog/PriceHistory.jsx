import { useEffect, useId, useRef, useState } from 'react'
import { modelPriceHistory } from '../api'
import { fmtUnitUsd, fmtUsd } from './format'

/**
 * A MODEL'S LIST PRICE OVER TIME (site review phase 5, part B; decided on #798).
 * Input and output as two step lines, every price OpenRouter listed, dated when
 * our registry poll first saw it (judge/price_history.py). No smoothing and no
 * forecast: a step is drawn where the price moved, and a move back is drawn too,
 * because a list price can move and move back within days, and the page says so
 * without naming a cause: the poll records the price, not why it moved (rule 7,
 * #806 review).
 *
 * Rule 6: a price nobody stated is a break in its line, never 0; 0 is a listed
 * free price. Before the first observation there is no record, so the line
 * starts there and the caption says when. The last step runs to today only when
 * it is the price the card above shows; otherwise it ends where it was last seen.
 *
 * One axis, US dollars per 1M tokens, for both lines (dataviz: never two
 * scales). Two series: a legend AND end labels, identity never colour alone
 * (--series-1 input, --series-2 output, validated in both themes).
 */

const DAY = 86400000
const fmtDay = (ms) => new Date(ms).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const fmtShort = (ms) => new Date(ms).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const price = (v) => (v == null ? 'not stated' : fmtUnitUsd(v))
/** An axis tick: a round value without trailing zeros ($40, $0.6). */
const tickUsd = (v) => `$${Number(v.toPrecision(3))}`

/** Round ticks from 0 up to at least `max`: 1, 2 or 5 times a power of ten. */
function ticks(max) {
  if (!(max > 0)) return [0]
  const raw = max / 3
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw)
  const out = []
  for (let v = 0; v < max + step && out.length < 5; v += step) out.push(Number(v.toPrecision(6)))
  return out
}

/** One field's step path: a horizontal run per step, a vertical rise between
 *  them, broken where the price is not stated (rule 6). */
function stepPath(spans, field, x, y) {
  let d = ''
  let prev = null
  for (const s of spans) {
    const v = s[field]
    if (v == null) { prev = null; continue }
    d += prev == null ? `M${x(s.t0).toFixed(1)},${y(v).toFixed(1)}` : `V${y(v).toFixed(1)}`
    d += `H${x(s.t1).toFixed(1)}`
    prev = v
  }
  return d
}

export default function PriceHistory({ m }) {
  const [h, setH] = useState(null)
  const [failed, setFailed] = useState(false)
  const [hover, setHover] = useState(null)
  // The drawing is laid out at the panel's own pixel width (#806 review): a
  // fixed 960-wide viewBox shrank 11px text to about 4px on a phone.
  const [plotPx, setPlotPx] = useState(960)
  const plotRef = useRef(null)
  const tableId = useId()
  useEffect(() => {
    const el = plotRef.current
    if (!el || typeof ResizeObserver === 'undefined') return undefined
    const ro = new ResizeObserver(([e]) => setPlotPx(Math.round(e.contentRect.width) || 960))
    ro.observe(el)
    return () => ro.disconnect()
  }, [h])
  useEffect(() => {
    let alive = true
    setH(null)
    setFailed(false)
    modelPriceHistory(m.id).then((d) => alive && setH(d)).catch(() => alive && setFailed(true))
    return () => { alive = false }
  }, [m.id])

  if (failed) return <p className="ph-note">The price history could not be read.</p>
  if (!h) return <div className="skel" style={{ height: 160 }} />
  const steps = h.steps || []
  if (!h.model || steps.length === 0) return null
  const first = Date.parse(steps[0].from)
  if (steps.length === 1) {
    return (
      <p className="ph-note">
        OpenRouter&apos;s list price has not moved since our registry poll first recorded it, on {fmtDay(first)}.
      </p>
    )
  }

  const last = steps[steps.length - 1]
  const now = Date.now()
  const lastSeen = Date.parse(last.from)
  // Run the last step to today only when the card above shows that same price.
  const current = last.input === m.price_in && last.output === m.price_out
  const end = current ? Math.max(now, lastSeen + DAY) : lastSeen + DAY
  const spans = steps.map((s, i) => ({
    ...s, t0: Date.parse(s.from), t1: i + 1 < steps.length ? Date.parse(steps[i + 1].from) : end,
  }))

  // The panel's own width in pixels, so 11px axis text stays 11px on screen.
  const width = Math.max(320, Math.min(960, plotPx)), height = 240
  const left = 48, right = 120, top = 12, axis = 24
  const plotW = width - left - right, plotH = height - top - axis
  const max = Math.max(...steps.flatMap((s) => [s.input, s.output]).filter((v) => v != null), 0)
  const tk = ticks(max)
  const yTop = Math.max(max, tk[tk.length - 1]) || 1
  const x = (t) => left + ((t - first) / (end - first)) * plotW
  const y = (v) => top + plotH - (v / yTop) * plotH

  // Date ticks: the first day, the end, and three between (one on a narrow panel).
  const between = width < 600 ? [2] : [1, 2, 3]
  const xt = [first, ...between.map((k) => first + ((end - first) * k) / 4), end]

  // End labels, pushed apart when the two prices end close together.
  const ends = [['input', 'Input'], ['output', 'Output']]
    .map(([f, name]) => ({ f, name, v: last[f], yy: last[f] == null ? null : y(last[f]) }))
    .filter((e) => e.yy != null)
  if (ends.length === 2 && Math.abs(ends[0].yy - ends[1].yy) < 14) {
    const mid = (ends[0].yy + ends[1].yy) / 2
    const upper = ends[0].v >= ends[1].v ? 0 : 1
    ends[upper].yy = mid - 7
    ends[1 - upper].yy = mid + 7
  }

  const on = hover != null ? spans[hover] : null
  const moves = steps.length - 1
  return (
    <figure className="ph">
      <figcaption className="ph-head">
        <h4 className="ph-title">List price over time<small>US dollars per 1M tokens</small></h4>
        <p className="ph-key">
          <span className="ph-sw ph-in" aria-hidden="true" />Input
          <span className="ph-sw ph-out" aria-hidden="true" />Output
        </p>
      </figcaption>
      <div className="ph-plot" ref={plotRef}>
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-describedby={tableId}
             aria-label={`OpenRouter list prices from ${fmtDay(first)}: ${moves} ${moves === 1 ? 'move' : 'moves'}; the table below lists each one`}>
          {tk.map((v) => (
            <g key={v}>
              <line x1={left} x2={left + plotW} y1={y(v)} y2={y(v)} className="ph-grid" />
              <text x={left - 6} y={y(v) + 4} textAnchor="end" className="ph-tick">{tickUsd(v)}</text>
            </g>
          ))}
          {xt.map((t, i) => (
            <text key={i} x={x(t)} y={height - 6} textAnchor={i === 0 ? 'start' : i === xt.length - 1 ? 'end' : 'middle'}
                  className="ph-tick">{i === xt.length - 1 && current ? 'today' : fmtShort(t)}</text>
          ))}
          {on && <line x1={x(on.t0)} x2={x(on.t0)} y1={top} y2={top + plotH} className="ph-cross" />}
          <path d={stepPath(spans, 'output', x, y)} className="ph-line ph-out" />
          <path d={stepPath(spans, 'input', x, y)} className="ph-line ph-in" />
          {ends.map((e) => (
            <text key={e.f} x={left + plotW + 8} y={e.yy + 4} className="ph-end">{e.name} {fmtUsd(e.v)}</text>
          ))}
          {spans.map((s, i) => (
            // The hit target is the step's whole span and the plot's height, never the 2px line.
            <rect key={s.from} x={x(s.t0)} y={top} width={Math.max(2, x(s.t1) - x(s.t0))} height={plotH}
                  className="ph-hit" tabIndex={0}
                  aria-label={`From ${fmtDay(s.t0)}: input ${price(s.input)}, output ${price(s.output)}`}
                  onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}
                  onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
          ))}
        </svg>
        {on && (
          // Centred on the step, but anchored to an edge near either end so it is never clipped.
          <div className="ph-tip" role="status" style={{
            left: `${(x(on.t0) / width) * 100}%`,
            transform: x(on.t0) < width * 0.25 ? 'none' : x(on.t0) > width * 0.75 ? 'translateX(-100%)' : 'translateX(-50%)',
          }}>
            <span>From {fmtDay(on.t0)}</span>
            <strong>Input {price(on.input)}</strong>
            <strong>Output {price(on.output)}</strong>
          </div>
        )}
      </div>
      <p className="ph-note">
        {moves} {moves === 1 ? 'move' : 'moves'} of OpenRouter&apos;s list price since our registry poll first
        recorded it, on {fmtDay(first)}; there is no record before that. Each step is drawn where the poll saw
        the price change. A list price can move and move back within days; the record shows when it moved, not
        why.{current ? '' : ' The line ends where the price was last seen.'} The last listed price, from{' '}
        {fmtDay(lastSeen)}: input {price(last.input)}, output {price(last.output)}.
      </p>
      <details className="ph-table">
        <summary>Show as a table</summary>
        <table id={tableId}>
          <thead><tr><th scope="col">From</th><th scope="col">Input</th><th scope="col">Output</th></tr></thead>
          <tbody>
            {steps.map((s) => (
              <tr key={s.from}><td>{fmtDay(Date.parse(s.from))}</td><td>{price(s.input)}</td><td>{price(s.output)}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}

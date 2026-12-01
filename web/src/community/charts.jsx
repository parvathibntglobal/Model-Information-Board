import { useId, useState } from 'react'

/**
 * THE TRENDS PAGE'S TWO CHARTS (2026-12-01, feat/community-trends). One series each, so
 * no legend box: the heading says what is plotted (dataviz, "Labels & legend").
 * Marks wear the site's text inks, never a status colour: older days in
 * --text-3, the recent window in --text (the accent).
 *
 * A DAY BEFORE COLLECTION BEGAN IS NOT ZERO (rule 6). The payload sends `posts:
 * null` for it; both charts start at the first collected day (`collectedPart`)
 * and the page says when collection began - a 0 would read as "nobody named
 * it", which nobody measured. The table view lists a later gap as "not collected".
 */

export const fmtDay = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const fmtN = (n) => n.toLocaleString('en-GB')

/** Clean ticks for a count axis: 0 and one or two round steps up to the max. */
function ticks(max) {
  if (max <= 0) return [0]
  const raw = max / 2
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw
  const out = []
  for (let v = 0; v <= max + step / 2 && out.length < 4; v += step) out.push(v)
  return out
}

/** The first day with data (the index), or -1 when none was collected. */
const firstCollected = (series) => series.findIndex((d) => d.posts != null)

/**
 * The days from the first collected one on. A chart of 30 days that begins with
 * 25 not collected is a band with a squiggle in its corner (seen 2026-12-01, five
 * days in), so the charts start where collection did and the page SAYS when that
 * was - the uncollected days are never drawn, as a mark or as a zero (rule 6).
 * Only LEADING days are cut: a gap after collection began stays visible.
 */
export const collectedPart = (series) => {
  const i = firstCollected(series)
  return i < 0 ? [] : series.slice(i)
}

/** A post's date, in UTC like every day on the trends page (a local date moves a late post a day on). */
export const postDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')

/**
 * A row's sparkline: daily posts over the series, the recent window darker.
 * Static (no hover): the row's own numbers and its page carry every value.
 */
export function Spark({ series: all, recentFrom, width = 132, height = 30 }) {
  const series = collectedPart(all)
  const n = series.length
  if (n === 0) return <span className="ct-dim">Not collected</span>
  if (n === 1) return <span className="ct-dim">One day so far</span>
  const pad = 5
  const max = Math.max(1, ...series.map((d) => d.posts || 0))
  const x = (i) => pad + (i * (width - 2 * pad)) / (n - 1)
  const y = (v) => height - pad - (v * (height - 2 * pad)) / max
  const recentIdx = Math.max(0, series.findIndex((d) => d.day >= recentFrom))
  // A GAP BREAKS THE LINE (#703 review, point 2): a day a missed run left partly read
  // is null, and the line stops on each side of it rather than drawing through it.
  const runs = []
  let run = []
  series.forEach((d, i) => {
    if (d.posts == null) { if (run.length) runs.push(run); run = [] } else run.push(i)
  })
  if (run.length) runs.push(run)
  const line = (idx, old) => {
    const part = idx.filter((i) => (old ? i <= recentIdx : i >= recentIdx))
    if (part.length < 2) return null
    return <polyline key={`${old}-${part[0]}`} points={part.map((i) => `${x(i).toFixed(1)},${y(series[i].posts).toFixed(1)}`).join(' ')}
                     className={`ct-line${old ? ' is-old' : ''}`} />
  }
  const last = series[n - 1]
  const label = `Posts per day, ${fmtDay(series[0].day)} to ${fmtDay(last.day)}: ${series.map((d) => (d.posts == null ? 'not fully collected' : d.posts)).join(', ')}`
  return (
    <svg className="ct-spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
      {series.map((d, i) => d.posts == null && (
        <rect key={d.day} x={x(i) - (width - 2 * pad) / (2 * (n - 1))} y={0} width={(width - 2 * pad) / (n - 1)} height={height} className="ct-gap" />
      ))}
      {runs.map((idx) => line(idx, true))}
      {runs.map((idx) => line(idx, false))}
      {last.posts != null && <circle cx={x(n - 1)} cy={y(last.posts)} r={4} className="ct-dot" />}
    </svg>
  )
}

/**
 * A term's daily columns, with a tooltip on each column (hover and keyboard
 * focus alike) and the same numbers as a table under it, so no value is reached
 * only by hovering (dataviz, "Tooltips & hover").
 */
export function DailyColumns({ series: all, recentFrom, height = 150 }) {
  const [hover, setHover] = useState(null)
  const tableId = useId()
  const series = collectedPart(all)
  const n = series.length
  if (!n) return <p className="ct-dim">No day has been collected yet.</p>
  // About the panel's own width, so 11px axis text stays about 11px on screen.
  const width = 400
  const left = 34, right = 6, top = 10, axis = 22
  const plotH = height - top - axis
  const slot = (width - left - right) / n
  const bar = Math.min(24, Math.max(2, slot - 2))  // a 2px surface gap between neighbours
  const max = Math.max(1, ...series.map((d) => d.posts || 0))
  const tk = ticks(max)
  const top_ = Math.max(max, tk[tk.length - 1])
  const y = (v) => top + plotH - (v * plotH) / top_
  const cx = (i) => left + slot * i + slot / 2
  const labelEvery = n > 14 ? 7 : 1
  const r = 4
  const column = (i, v) => {
    // A 4px rounded data end, square at the baseline (dataviz, "Mark specs").
    const x0 = cx(i) - bar / 2, x1 = x0 + bar, yb = y(0), yt = y(v)
    const rr = Math.min(r, bar / 2, yb - yt)
    return `M${x0},${yb} V${yt + rr} Q${x0},${yt} ${x0 + rr},${yt} H${x1 - rr} Q${x1},${yt} ${x1},${yt + rr} V${yb} Z`
  }
  const h = hover != null ? series[hover] : null
  return (
    <figure className="ct-cols">
      <div className="ct-cols-plot">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-describedby={tableId}
             aria-label={`Posts per day, ${fmtDay(series[0].day)} to ${fmtDay(series[n - 1].day)}`}>
          {tk.map((v) => (
            <g key={v}>
              <line x1={left} x2={width - right} y1={y(v)} y2={y(v)} className="ct-grid" />
              <text x={left - 6} y={y(v) + 4} textAnchor="end" className="ct-tick">{fmtN(v)}</text>
            </g>
          ))}
          {series.map((d, i) => (
            <g key={d.day}>
              {/* A day a missed run left partly read: a band, never a 0 (#703 review, point 2). */}
              {d.posts == null && (
                <rect x={left + slot * i} y={top} width={slot} height={plotH} className="ct-gap" tabIndex={0}
                      aria-label={`${fmtDay(d.day)}: not fully collected`}>
                  <title>{`${fmtDay(d.day)}: not fully collected`}</title>
                </rect>
              )}
              {d.posts > 0 && <path d={column(i, d.posts)} className={`ct-col${d.day >= recentFrom ? '' : ' is-old'}${hover === i ? ' is-on' : ''}`} />}
              {d.posts != null && (
                // The hit target is the whole slot, not the painted bar.
                <rect x={left + slot * i} y={top} width={slot} height={plotH} className="ct-hit" tabIndex={0}
                      aria-label={`${fmtDay(d.day)}: ${fmtN(d.posts)} posts`}
                      onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}
                      onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
              )}
              {(i % labelEvery === 0 || i === n - 1) && (
                <text x={cx(i)} y={height - 6} textAnchor="middle" className="ct-tick">{fmtDay(d.day)}</text>
              )}
            </g>
          ))}
        </svg>
        {h && (
          <div className="ct-tip" role="status" style={{ left: `${(cx(hover) / width) * 100}%` }}>
            <strong>{fmtN(h.posts)} posts</strong><span>{fmtDay(h.day)}</span>
          </div>
        )}
      </div>
      <details className="ct-table">
        <summary>Show as a table</summary>
        <table id={tableId}>
          <thead><tr><th scope="col">Day</th><th scope="col">Posts</th></tr></thead>
          <tbody>
            {series.map((d) => (
              <tr key={d.day}><td>{fmtDay(d.day)}</td><td>{d.posts == null ? 'not collected' : fmtN(d.posts)}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}

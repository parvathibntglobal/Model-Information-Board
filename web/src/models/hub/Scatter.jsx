import { useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { fmtPrice } from '../../api'
import { modelPagePath } from '../../catalog/format'
import { Eyebrow } from '../../design/kit/Eyebrow'
import { boardOrder } from '../BenchmarkBoards'
import { nearestPoint } from '../nearest'
import { nameOf } from './Leaders'

/**
 * PRICE AGAINST ONE BENCHMARK (T03 chapter 04): output price against ONE
 * benchmark on ONE leaderboard, as its source prints it, with the frontier
 * line (the models no other plotted model beats on both price and score).
 * Nothing is scored: the frontier is read off the plotted points.
 *
 * ONE BOARD AT A TIME (2026-11-30): a benchmark run by two boards is two
 * harnesses, and one chart over both would put them on one axis.
 * A MODEL WITH NO LISTED PRICE IS NOT PLOTTED, AND COUNTED (rule 6).
 */

const TOP_LIST = 8

function frontier(points, better) {
  const sorted = [...points].sort((a, b) => a.x - b.x || (better === 'lower' ? a.y - b.y : b.y - a.y))
  const out = []
  let best = better === 'lower' ? Infinity : -Infinity
  for (const p of sorted) {
    if (better === 'lower' ? p.y < best : p.y > best) { out.push(p); best = p.y }
  }
  return out
}

/** Names that do not collide, placed in priority order (frontier first, then
 *  the board's leaders); a name with no room is left to the list and the
 *  hover line. */
function labelled(points, sx, sy, { right, top }) {
  const placed = []
  const seen = new Set()
  for (const p of points) {
    if (seen.has(p.v.id)) continue
    seen.add(p.v.id)
    const x = sx(p.x), y = sy(p.y)
    const width = nameOf(p.m).length * 6.6
    const anchor = x + 9 + width > right ? 'end' : 'start'
    const lx = anchor === 'end' ? x - 9 : x + 9
    const box = anchor === 'end' ? [lx - width, lx] : [lx, lx + width]
    const clash = (ly) => placed.some((q) => Math.abs(q.ly - ly) < 15 && box[0] < q.box[1] && q.box[0] < box[1])
    const above = y - 9, below = y + 17
    const ly = above > top + 10 && !clash(above) ? above : !clash(below) ? below : null
    if (ly == null) continue
    placed.push({ p, x: lx, y: ly, ly, anchor, box })
  }
  return placed
}

function boardsOf(axis) {
  const n = {}
  for (const v of axis.values) n[v.source_label] = (n[v.source_label] || 0) + 1
  return Object.entries(n).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([label, count]) => ({ label, count }))
}

export default function Scatter({ axes, catalog, minValues }) {
  const usable = useMemo(() => (axes?.axes || []).filter((a) => a.values.length >= minValues), [axes, minValues])
  const byId = useMemo(() => new Map((catalog?.models || []).map((m) => [m.id, m])), [catalog])
  const [key, setKey] = useState(null)
  const [boardPick, setBoardPick] = useState(null)
  const [hover, setHover] = useState(null)
  const [asTable, setAsTable] = useState(false)
  const navigate = useNavigate()
  const svgRef = useRef(null)
  const axis = usable.find((a) => a.key === key) || usable[0]

  const head = (note) => (
    <div className="tpl-sec__head">
      <header className="tpl-chapter__head">
        <Eyebrow num={4} label="Price against a benchmark" />
        <h2 className="tpl-h2" id="s4-h">What a score costs</h2>
        <p className="tpl-dek">Pick a benchmark. The dashed line joins the models no cheaper model beats.</p>
      </header>
      {note}
    </div>
  )
  if (!axis) {
    return <section className="tpl-sec" aria-labelledby="s4-h">{head(null)}<p className="tpl-panelnote">Not enough benchmark values to plot yet.</p></section>
  }

  const boards = boardsOf(axis)
  const board = boards.find((b) => b.label === boardPick) || boards[0]
  const values = axis.values.filter((v) => v.source_label === board.label)
  const all = values.map((v) => ({ v, m: byId.get(v.id) }))
  const pts = all.filter(({ m }) => m && m.price_out > 0).map(({ v, m }) => ({ x: m.price_out, y: v.percent, v, m }))
  const plotted = new Map(pts.map((p) => [p.v.id, p]))
  const free = all.filter(({ m }) => m && m.price_out === 0).length
  const noPrice = all.length - pts.length - free
  const better = axis.better === 'lower' ? 'lower' : 'higher'

  const W = 820, H = 400, L = 48, R = 18, T = 34, B = 50
  const xs = pts.map((p) => Math.log10(p.x))
  const x0 = Math.floor(Math.min(...xs)), x1 = Math.ceil(Math.max(...xs))
  const ys = pts.map((p) => p.y)
  const y0 = Math.max(0, Math.floor(Math.min(...ys) / 10) * 10), y1 = Math.min(100, Math.ceil(Math.max(...ys) / 10) * 10)
  const sx = (x) => L + ((Math.log10(x) - x0) / Math.max(1e-9, x1 - x0)) * (W - L - R)
  const sy = (y) => T + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - T - B)
  const front = frontier(pts, axis.better)
  const onFront = new Set(front.map((p) => p.v.id))
  const top = [...values].sort(boardOrder(axis.better)).slice(0, TOP_LIST)
  const leaders = top.map((v) => plotted.get(v.id)).filter(Boolean)
  const ticksX = []
  for (let e = x0; e <= x1; e += 1) ticksX.push(10 ** e)
  const ticksY = []
  for (let y = y0; y <= y1; y += 10) ticksY.push(y)
  const cheapestFront = front[0]

  return (
    <section className="tpl-sec" aria-labelledby="s4-h">
      {head(cheapestFront && (
        <p className="mib-note mib-note--left">
          <span className="mib-note__label">Cheapest on the frontier</span>
          On {axis.label}: {nameOf(cheapestFront.m)} at <span className="mib-circle">{fmtPrice(cheapestFront.x)}</span> per 1M output,
          scoring {cheapestFront.v.display}.
        </p>
      ))}
      <div className="tpl-boardsel">
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="bs-axis">Benchmark</label>
          <div className="mib-select">
            <select id="bs-axis" value={axis.key} onChange={(e) => { setKey(e.target.value); setBoardPick(null); setHover(null) }}>
              {usable.map((a) => <option key={a.key} value={a.key}>{a.label} · {a.section} ({a.values.length})</option>)}
            </select>
          </div>
        </div>
        {boards.length > 1 && (
          <div className="mib-chip-group" role="group" aria-label="Leaderboard">
            {boards.map((b) => (
              <button key={b.label} type="button" className="mib-chip mib-chip--sm" aria-pressed={b.label === board.label}
                      onClick={() => { setBoardPick(b.label); setHover(null) }}>
                {b.label} · {b.count}
              </button>
            ))}
          </div>
        )}
        <p className="tpl-boardsel__hint">Cheaper-and-better sits to the {better === 'lower' ? 'bottom' : 'top'} left.</p>
      </div>

      <figure className="mib-chart tpl-scatter">
        <div className="mib-chart__head">
          <div>
            <span className="mib-chart__num">Fig. 1</span>
            <p className="mib-chart__title" id="sc-t">Price against {axis.label}</p>
            <p className="mib-chart__dek">
              {pts.length} of {values.length} models on {board.label} have a price
              {free > 0 && ` · ${free} free, not plotted`}{noPrice > 0 && ` · ${noPrice} with no listed price, not plotted`}
              {boards.length > 1 && ` · ${axis.label} is on ${boards.length} boards; one is shown at a time`}
            </p>
          </div>
          <div className="mib-chart__tools">
            <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-controls="sc-table"
                    aria-expanded={asTable} aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>
              <span className="mib-btn__off">Show as a table</span><span className="mib-btn__on">Hide the table</span>
            </button>
          </div>
        </div>
        <ul className="tpl-key" aria-label="Key">
          <li><span className="tpl-key__dot is-frontier" aria-hidden="true" />On the frontier, labelled</li>
          <li><span className="tpl-key__dot" aria-hidden="true" />Other models on this board</li>
          <li><span className="tpl-key__line" aria-hidden="true" />Frontier line</li>
        </ul>
        <div className="tpl-scatter__body">
          <div className="mib-chart__plot tpl-scatter__plot">
            <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby="sc-t" onMouseLeave={() => setHover(null)}>
              {ticksY.map((y) => (
                <g key={`y${y}`}>
                  <line className="grid" x1={L} x2={W - R} y1={sy(y)} y2={sy(y)} />
                  <text className="tick" x={L - 8} y={sy(y) + 3.5} textAnchor="end">{y}</text>
                </g>
              ))}
              {ticksX.map((x) => (
                <g key={`x${x}`}>
                  <line className="grid" x1={sx(x)} x2={sx(x)} y1={T} y2={H - B} />
                  <text className="tick" x={sx(x)} y={H - B + 16} textAnchor="middle">{fmtPrice(x)}</text>
                </g>
              ))}
              <line className="ax" x1={L} x2={W - R} y1={H - B} y2={H - B} />
              <line className="ax" x1={L} x2={L} y1={T} y2={H - B} />
              <text className="axlab" x={L} y={T - 12}>{axis.label} · {better} is better</text>
              <text className="axlab" x={W - R} y={H - 6} textAnchor="end">Output price per 1M tokens · log scale · cheaper to the left</text>
              {/* Nearest point within reach, under the dots: no pinpoint targets. */}
              <rect className="mb-hit" x={L} y={T} width={W - L - R} height={H - T - B}
                    onMouseMove={(e) => setHover(nearestPoint(e, svgRef.current, W, H, pts, sx, sy))}
                    onClick={() => hover && navigate(modelPagePath(hover.v.id))} />
              <path className="tpl-frontier" d={front.map((p, i) => `${i ? 'L' : 'M'}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(' ')} />
              {pts.map((p) => (
                <circle key={p.v.id} cx={sx(p.x)} cy={sy(p.y)} r={onFront.has(p.v.id) ? 5.5 : 4}
                        className={`dot${onFront.has(p.v.id) ? ' is-frontier' : ''}${hover?.v.id === p.v.id ? ' is-hover' : ''}`}
                        onMouseEnter={() => setHover(p)} onClick={() => navigate(modelPagePath(p.v.id))}>
                  <title>{`${nameOf(p.m)}: ${p.v.display} on ${axis.label} (${p.v.source_label}), ${fmtPrice(p.x)} per 1M output tokens`}</title>
                </circle>
              ))}
              {labelled([...front, ...leaders], sx, sy, { right: W - R, top: T }).map(({ p, x, y, anchor }) => (
                <text key={`l${p.v.id}`} className="lab" x={x} y={y} textAnchor={anchor}>{nameOf(p.m)}</text>
              ))}
            </svg>
            <p className="mb-readout" aria-live="polite">
              {hover
                ? <><b>{nameOf(hover.m)}</b> · {hover.v.display} on {axis.label}{hover.v.board_rank ? `, #${hover.v.board_rank} on the board` : ''} · {fmtPrice(hover.x)} per 1M output · <a href={hover.v.url} target="_blank" rel="noopener noreferrer">{hover.v.source_label} ↗</a></>
                : 'Point at a dot to read its model, score and price; click it to open the model.'}
            </p>
          </div>
          <aside className="tpl-top" aria-labelledby="sc-top">
            <h3 className="tpl-top__title" id="sc-top">Highest on {axis.label}</h3>
            <p className="tpl-top__dek">
              In {board.label}&apos;s own order, {better} is better: the {top.length} highest of the {values.length} models it lists that we track.
            </p>
            <ol className="tpl-top__list">
              {top.map((v, i) => {
                const m = byId.get(v.id)
                return (
                  <li key={v.id}>
                    <span className="tpl-top__rank">{String(i + 1).padStart(2, '0')}</span>
                    <span className="tpl-top__name">
                      <Link to={modelPagePath(v.id)}>{nameOf(m || v)}</Link>
                      <small>
                        {v.board_rank ? `#${v.board_rank}${v.board_out_of ? ` of ${v.board_out_of}` : ''} on the board · ` : ''}
                        {m && m.price_out > 0 ? `${fmtPrice(m.price_out)} per 1M out` : m && m.price_out === 0 ? 'free · not plotted' : 'no listed price · not plotted'}
                        {onFront.has(v.id) ? ' · on the frontier' : ''}
                      </small>
                    </span>
                    <b className="tpl-top__val"><a href={v.url} target="_blank" rel="noopener noreferrer" title={v.source_label}>{v.display}</a></b>
                  </li>
                )
              })}
            </ol>
            <p className="tpl-changed__all">
              <Link className="mib-link mib-link--mono" to={`/ai-benchmarks?${new URLSearchParams({ b: axis.key, board: board.label })}`}>
                <span className="mib-link__text">All {values.length} on this board</span><span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            </p>
          </aside>
        </div>
        <div className="tpl-scatter__alt">
          <h4 className="tpl-top__title">The cheaper-and-better frontier</h4>
          <p className="tpl-top__dek">At this width the chart is replaced by its frontier: each model here is beaten on price and score by none.</p>
          <ol className="tpl-front">
            {front.map((p) => <li key={p.v.id}><b>{nameOf(p.m)}</b><span>{fmtPrice(p.x)} · {p.v.display}</span></li>)}
          </ol>
        </div>
        <div className="mib-chart__table" id="sc-table" hidden={!asTable}>
          <div className="mib-table-scroll">
            <table className="mib-table" aria-label={`${axis.label} score and output price`}>
              <thead><tr><th>Model</th><th className="is-num">Output · 1M</th><th className="is-num">{axis.label}</th></tr></thead>
              <tbody>
                {[...pts].sort((a, b) => a.x - b.x).map((p) => (
                  <tr key={p.v.id}>
                    <th>{nameOf(p.m)}{onFront.has(p.v.id) && <small> frontier</small>}</th>
                    <td className="is-num">{fmtPrice(p.x)}</td>
                    <td className="is-num">{p.v.display}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <figcaption>
          <b>Fig. 1</b> Scores as {board.label} publishes them, not re-run here. Price is OpenRouter&apos;s output list price. The price axis is
          logarithmic{y0 > 0 ? `; the score axis starts at ${y0}, not zero, so the spread is visible` : ''}.
        </figcaption>
      </figure>
    </section>
  )
}

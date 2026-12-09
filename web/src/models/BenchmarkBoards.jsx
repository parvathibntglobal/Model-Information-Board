import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { benchmarkAxes, modelPath } from '../api'
import { modelPagePath } from '../catalog/format'
import '../styles/models-pages.css'

/**
 * EVERY BENCHMARK, ONE LEADERBOARD AT A TIME (/ai-benchmarks, feat/models-pages
 * step 4, 2026-11-30, anooj: "repurpose" the page as the one full benchmark
 * page, linked from the Models hub). The per-model view stays at
 * /ai-benchmarks/<model>.
 *
 * THE SAME VALUES AS THE HUB'S CHART AND THE MODEL VIEW (judge/benchmarks.py
 * `chart_axes`, rearranged from `charts`): per benchmark, each tracked model's
 * figure as the board prints it, with the board's name, link and date
 * (CLAUDE.md, the Benchmarks exception, condition 4).
 *
 * ONE BOARD AT A TIME, IN THAT BOARD'S ORDER. A benchmark can be on two boards
 * (6 of 21 on 2026-11-30 - SWE-bench Verified on the SWE-bench board and on
 * Vals AI), which are two harnesses; nothing here ranks one board's figure
 * against another's. Within a board the rows follow the board's own score, in
 * the direction it says is better, and the position shown is the board's own
 * printed place and "out of" - never a number of ours (rule 3).
 *
 * The choice is the address: ?b=<benchmark>&board=<board name>.
 */

const fmtDay = (iso) => {
  if (!iso) return null
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}
const nameOf = (v) => String(v.label || v.id).split(': ').slice(-1)[0]

/** THE BOARD'S ORDER: its printed position where it prints one, so a tie
 *  keeps the board's own order; its score, in its better direction, for a
 *  row it does not place. Exported for the hub's chart, which lists the same. */
export function boardOrder(better) {
  const pos = (v) => (v.board_rank != null && /^\d+$/.test(String(v.board_rank)) ? Number(v.board_rank) : null)
  return (a, b) => {
    const x = pos(a), y = pos(b)
    if (x != null && y != null && x !== y) return x - y
    return better === 'lower' ? a.percent - b.percent : b.percent - a.percent
  }
}

function boardsOf(axis) {
  const by = new Map()
  for (const v of axis.values) {
    if (!by.has(v.source_label)) by.set(v.source_label, [])
    by.get(v.source_label).push(v)
  }
  return [...by.entries()]
    .map(([label, values]) => ({ label, values: [...values].sort(boardOrder(axis.better)) }))
    .sort((a, b) => b.values.length - a.values.length || a.label.localeCompare(b.label))
}

function Leaderboard({ axis, board }) {
  const top = board.values.length ? Math.max(...board.values.map((v) => v.percent)) : 100
  const dated = board.values.map((v) => v.source_date).filter(Boolean).sort().pop()
  return (
    <section className="mx-chart" aria-labelledby="bb-board-h">
      <h2 id="bb-board-h" className="mx-chart-h">
        {axis.label}
        <span className="mx-chart-note">
          {board.label} · {board.values.length} tracked {board.values.length === 1 ? 'model' : 'models'} on this board, in the board&apos;s
          own order ({axis.better === 'lower' ? 'lower' : 'higher'} is better) · each figure as the board prints it
          {dated ? ` · board dated ${fmtDay(dated)}` : ''}
        </span>
      </h2>
      <ol className="mx-bars bb-board">
        {board.values.map((v) => (
          <li key={v.id}>
            <span className="bb-place tnum" title={v.board_rank ? 'The board’s own printed position' : 'The board prints no position for this row'}>
              {v.board_rank ? `#${v.board_rank}` : '–'}
            </span>
            <Link className="mx-bar-name" to={`/ai-benchmarks/${modelPath(v.id)}`} title={`Every benchmark for ${nameOf(v)}`}>{nameOf(v)}</Link>
            <span className="mx-bar-track"><i className="mx-bar is-out" style={{ width: `${(v.percent / Math.max(1, top)) * 100}%` }} /></span>
            <a className="mx-bar-val tnum" href={v.url} target="_blank" rel="noopener noreferrer"
               title={`${v.source_label}${v.source_date ? `, ${fmtDay(v.source_date)}` : v.collected_at ? `, read ${fmtDay(v.collected_at)}` : ''}`}>{v.display}</a>
          </li>
        ))}
      </ol>
      <p className="mx-chart-foot">
        # is the board&apos;s own position{board.values[0]?.board_out_of ? `, out of ${board.values[0].board_out_of} it lists` : ''};
        only the models this site tracks are shown, so the board&apos;s places have gaps. A figure opens the board.
      </p>
    </section>
  )
}

export default function BenchmarkBoards() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [sp, setSp] = useSearchParams()
  useEffect(() => {
    let live = true
    benchmarkAxes().then((d) => live && setData(d)).catch((e) => live && setErr(e.message || 'The benchmarks could not be read.'))
    return () => { live = false }
  }, [])
  const axes = useMemo(() => (data?.axes || []), [data])
  const sections = useMemo(() => {
    const by = new Map()
    for (const a of axes) { if (!by.has(a.section)) by.set(a.section, []); by.get(a.section).push(a) }
    return [...by.entries()]
  }, [axes])
  if (err) return <p className="mx-empty">{err}</p>
  if (!data) return <div className="skel" style={{ height: 420 }} />
  if (!axes.length) return <p className="mx-empty">No benchmark figures are published yet.</p>

  const axis = axes.find((a) => a.key === sp.get('b')) || axes[0]
  const boards = boardsOf(axis)
  const board = boards.find((b) => b.label === sp.get('board')) || boards[0]
  const choose = (patch) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) { if (v == null) next.delete(k); else next.set(k, v) }
    setSp(next, { replace: true })
  }

  return (
    <>
      <div className="mx-filters">
        {sections.map(([section, list]) => (
          <div key={section} className="mx-filter">
            <span className="mx-filter-label">{section}</span>
            {list.map((a) => (
              <button key={a.key} type="button" className={`mx-chip${a.key === axis.key ? ' is-on' : ''}`}
                      aria-pressed={a.key === axis.key} onClick={() => choose({ b: a.key, board: null })}>{a.label}</button>
            ))}
          </div>
        ))}
        {boards.length > 1 && (
          <div className="mx-filter">
            <span className="mx-filter-label">Board</span>
            {boards.map((b) => (
              <button key={b.label} type="button" className={`mx-chip${b.label === board.label ? ' is-on' : ''}`}
                      aria-pressed={b.label === board.label} onClick={() => choose({ board: b.label })}>
                {b.label} <span className="mx-dim">{b.values.length}</span>
              </button>
            ))}
            <span className="mx-dim bb-two">{axis.label} is run by {boards.length} boards; their figures are not compared with each other.</span>
          </div>
        )}
      </div>

      <Leaderboard axis={axis} board={board} />

      <section aria-labelledby="bb-all-h">
        <div className="mx-tablebar">
          <h2 id="bb-all-h" className="mx-count">Every benchmark <span className="mx-dim">{axes.length}</span></h2>
          <span className="mx-dim">each board&apos;s first-placed tracked model, by the board&apos;s own position</span>
        </div>
        <div className="mx-table-wrap">
          <table className="mx-table">
            <thead>
              <tr><th>Benchmark</th><th>Area</th><th>Board</th><th className="is-num">Tracked models</th><th>First on the board</th><th className="is-num">Its figure</th></tr>
            </thead>
            {axes.map((a) => (
              <tbody key={a.key}>
                {boardsOf(a).map((b, i) => {
                  const lead = b.values[0]
                  return (
                    <tr key={b.label}>
                      <td className="mx-model">{i === 0 && <button type="button" className="bb-link" onClick={() => { choose({ b: a.key, board: b.label }); window.scrollTo({ top: 0 }) }}>{a.label}</button>}</td>
                      <td className="mx-io">{i === 0 ? a.section : ''}</td>
                      <td className="mx-io">
                        <button type="button" className="bb-link bb-link-dim" onClick={() => { choose({ b: a.key, board: b.label }); window.scrollTo({ top: 0 }) }}>{b.label}</button>
                      </td>
                      <td className="is-num tnum">{b.values.length}</td>
                      <td>
                        <Link to={modelPagePath(lead.id)}>{nameOf(lead)}</Link>
                        {lead.board_rank && <span className="mx-dim"> · #{lead.board_rank}{lead.board_out_of ? ` of ${lead.board_out_of}` : ''}</span>}
                      </td>
                      <td className="is-num tnum"><a href={lead.url} target="_blank" rel="noopener noreferrer">{lead.display}</a></td>
                    </tr>
                  )
                })}
              </tbody>
            ))}
          </table>
        </div>
        <p className="mx-foot">
          Only figures out of 100 are listed here; ratings, error rates and other units are on each model&apos;s own view.
          {data.withheld_for_review > 0 ? ` ${data.withheld_for_review} ${data.withheld_for_review === 1 ? 'figure is' : 'figures are'} not shown yet, across all models, while a person checks ${data.withheld_for_review === 1 ? 'it' : 'them'}.` : ''}
          {data.updated_at ? ` Read ${fmtDay(data.updated_at)}.` : ''}
        </p>
      </section>
    </>
  )
}

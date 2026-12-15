import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { benchmarkAxes, modelPath } from '../api'
import { modelPagePath } from '../catalog/format'

/**
 * EVERY BENCHMARK, ONE LEADERBOARD AT A TIME (/ai-benchmarks, feat/models-pages
 * step 4, 2026-11-30, anooj: "repurpose" the page as the one full benchmark
 * page, linked from the Models hub). The per-model view stays at
 * /ai-benchmarks/<model>. On the team's library since 2026-12-14 (T02
 * benchmarks.html, tab 01 "By benchmark"); its rules are in
 * design/benchmarks.css under .mb-bench.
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
 * printed place and "out of" - never a number of ours (rule 3). T02 numbers
 * its rows 01, 02, ...; here the first column is the board's printed place, or
 * a dash where it prints none, for that reason.
 *
 * THE BAR IS ON A FIXED 0-100 AXIS: the stored percent the figure is shown
 * from, as on the model view. (It was scaled to the board's top row before
 * 2026-12-14, which made the first bar full whatever its score.)
 *
 * The choice is the address: ?b=<benchmark>&board=<board name>.
 */

const fmtDay = (iso) => {
  if (!iso) return null
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}
const nameOf = (v) => String(v.label || v.id).split(': ').slice(-1)[0]
const NEW_TAB = <span className="mib-sr-only"> (opens in a new tab)</span>
const TICKS = [0, 25, 50, 75, 100]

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

//: Rows before "Show all": a reading cap, not a filter - the button always
//: says how many there are. A board can list over a hundred tracked models.
const FIRST_ROWS = 25

function Leaderboard({ axis, board }) {
  const [all, setAll] = useState(false)
  const dated = board.values.map((v) => v.source_date).filter(Boolean).sort().pop()
  const rows = all ? board.values : board.values.slice(0, FIRST_ROWS)
  return (
    <figure className="tpl-fig mb-bench__board">
      <p className="tpl-figlabel">
        {/* The board's label usually names the benchmark already ("Vals AI ·
            Vibe Code Bench"), and the picker above names it too. */}
        <b>Fig. 1</b>{board.label}: {board.values.length} tracked {board.values.length === 1 ? 'model' : 'models'}, in the board&apos;s own order
      </p>
      <div className="tpl-std">
        <div className="mib-standings">
          <div className="mib-standings__axis" aria-hidden="true">
            <span>Published score · {axis.better === 'lower' ? 'lower' : 'higher'} is better</span>
            <span className="mib-standings__ticks">
              {TICKS.map((t) => <span key={t} style={{ '--_at': `${t}%` }}>{t}</span>)}
            </span>
          </div>
          <ol className="mib-standings__list" aria-label={`${axis.label}, ${board.label}`}>
            {rows.map((v) => (
              <li key={v.id} className="mib-standings__row">
                <span className="mib-standings__rank" title={v.board_rank ? 'The board’s own printed position' : 'The board prints no position for this row'}>
                  {v.board_rank ? `#${v.board_rank}` : '–'}
                </span>
                <span className="mib-standings__name">
                  <Link to={`/ai-benchmarks/${modelPath(v.id)}`} title={`Every benchmark for ${nameOf(v)}`}>{nameOf(v)}</Link>
                </span>
                <span className="mib-standings__track" aria-hidden="true">
                  <span className="mib-standings__bar" style={{ '--_v': Math.max(0, Math.min(100, v.percent)) / 100 }} />
                </span>
                <span className="mib-standings__value">
                  <a href={v.url} target="_blank" rel="noopener noreferrer"
                     title={`${v.source_label}${v.source_date ? `, ${fmtDay(v.source_date)}` : v.collected_at ? `, read ${fmtDay(v.collected_at)}` : ''}`}>
                    {v.display}{NEW_TAB}
                  </a>
                </span>
              </li>
            ))}
          </ol>
        </div>
      </div>
      {board.values.length > FIRST_ROWS && (
        <div className="mib-showmore">
          <span className="mib-showmore__status" aria-live="polite">Showing {rows.length} of {board.values.length} models</span>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setAll((v) => !v)}>
            {all ? `Show the first ${FIRST_ROWS}` : `Show all ${board.values.length}`}
          </button>
        </div>
      )}
      <figcaption className="tpl-caption">
        # is the board&apos;s own position{board.values[0]?.board_out_of ? `, out of ${board.values[0].board_out_of} it lists` : ''};
        only the models this site tracks are shown, so the board&apos;s places have gaps. Each figure as the board
        prints it{dated ? `, board dated ${fmtDay(dated)}` : ''}; a figure opens the board.
      </figcaption>
    </figure>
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
  if (err) return <p className="mb-tool__empty">{err}</p>
  if (!data) return <p className="mb-tool__wait" role="status">Reading the benchmarks…</p>
  if (!axes.length) return <p className="mb-tool__empty">No benchmark figures are published yet.</p>

  const axis = axes.find((a) => a.key === sp.get('b')) || axes[0]
  const boards = boardsOf(axis)
  const board = boards.find((b) => b.label === sp.get('board')) || boards[0]
  const choose = (patch) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) { if (v == null) next.delete(k); else next.set(k, v) }
    setSp(next, { replace: true })
  }
  const open = (a, b) => {
    choose({ b: a.key, board: b.label })
    document.getElementById('h-b-1')?.scrollIntoView({ block: 'start' })
  }

  return (
    <section className="tpl-bsel" aria-label="By benchmark">
      <div className="mb-bench__pick">
        <div className="mib-field tpl-bsel__f">
          <label className="mib-field__label" htmlFor="bs-b">Benchmark, by area</label>
          <div className="mib-select">
            <select id="bs-b" value={axis.key} onChange={(e) => choose({ b: e.target.value, board: null })}>
              {sections.map(([section, list]) => (
                <optgroup key={section} label={section}>
                  {list.map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
                </optgroup>
              ))}
            </select>
          </div>
        </div>
        {boards.length > 1 && (
          <fieldset className="tpl-memf">
            <legend className="mib-field__label">Board</legend>
            <div className="mib-segmented mib-segmented--sm">
              {boards.map((b) => (
                <label key={b.label} className="mib-segmented__opt">
                  <input type="radio" name="bb-board" value={b.label} checked={b.label === board.label}
                         onChange={() => choose({ board: b.label })} />
                  <span>{b.label} · {b.values.length}</span>
                </label>
              ))}
            </div>
          </fieldset>
        )}
      </div>
      {boards.length > 1 && (
        <p className="tpl-panelnote">{axis.label} is run by {boards.length} boards; their figures are not compared with each other.</p>
      )}

      {/* Keyed by board, so "show all" closes again when the board changes. */}
      <Leaderboard key={`${axis.key}|${board.label}`} axis={axis} board={board} />

      <figure className="tpl-fig mb-bench__all">
        <p className="tpl-figlabel"><b>Table 1</b>Every benchmark ({axes.length}): each board&apos;s first-placed tracked model, by the board&apos;s own position</p>
        <div className="tpl-tablewrap">
          <table className="mib-table">
            <thead>
              <tr>
                <th scope="col">Benchmark</th><th scope="col">Area</th><th scope="col">Board</th>
                <th scope="col" className="is-num">Tracked models</th><th scope="col">First on the board</th><th scope="col" className="is-num">Its figure</th>
              </tr>
            </thead>
            {axes.map((a) => (
              <tbody key={a.key}>
                {boardsOf(a).map((b, i) => {
                  const lead = b.values[0]
                  return (
                    <tr key={b.label}>
                      <th scope="row">{i === 0 && <button type="button" className="mb-bench__link" onClick={() => open(a, b)}>{a.label}</button>}</th>
                      <td className="mb-bench__dim">{i === 0 ? a.section : ''}</td>
                      <td><button type="button" className="mb-bench__link is-dim" onClick={() => open(a, b)}>{b.label}</button></td>
                      <td className="is-num">{b.values.length}</td>
                      <td>
                        <Link to={modelPagePath(lead.id)}>{nameOf(lead)}</Link>
                        {lead.board_rank && <span className="mb-bench__dim"> · #{lead.board_rank}{lead.board_out_of ? ` of ${lead.board_out_of}` : ''}</span>}
                      </td>
                      <td className="is-num"><a href={lead.url} target="_blank" rel="noopener noreferrer">{lead.display}{NEW_TAB}</a></td>
                    </tr>
                  )
                })}
              </tbody>
            ))}
          </table>
        </div>
        <figcaption className="tpl-caption">
          Only figures out of 100 are listed here; ratings, error rates and other units are on each model&apos;s own view.
          {data.withheld_for_review > 0 ? ` ${data.withheld_for_review} ${data.withheld_for_review === 1 ? 'figure is' : 'figures are'} not shown yet, across all models, while a person checks ${data.withheld_for_review === 1 ? 'it' : 'them'}.` : ''}
          {data.updated_at ? ` Read ${fmtDay(data.updated_at)}.` : ''}
        </figcaption>
      </figure>
    </section>
  )
}

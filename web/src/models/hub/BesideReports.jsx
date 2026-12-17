import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelPagePath } from '../../catalog/format'
import { Eyebrow } from '../../design/kit/Eyebrow'
import { boardOrder } from '../BenchmarkBoards'
import { Cell } from './CategoryGrid'
import { nameOf } from './Leaders'

/**
 * A BENCHMARK BESIDE REPORTS (2026-12-17; decided on #787, option A): one
 * benchmark on one leaderboard, its models in the leaderboard's order with
 * the score as printed, and beside each the report counts of the category
 * that benchmark's section is matched to (contract/models_hub.yaml
 * `benchmark_sections`; GET /models-hub/benchmark-reports).
 *
 * NOTHING IS COMPUTED FROM THE TWO (rule 3): no share, no second axis, no
 * agreement figure, no trend line, and no sentence saying whether they agree.
 * The reports cell is the hub grid's own cell, so it never carries the score.
 *
 * FOUR STATES OF THE REPORTS CELL, each in its own words (rules 4 and 6):
 *   the bar and its count / too few to say / no reports / not tracked here
 * "Not tracked here" is a model the leaderboard lists and our registry does
 * not hold: we cannot have reports on it, which is not the same as nobody
 * having reported.
 *
 * ONE BOARD AT A TIME, as in the price chart: a benchmark run by two boards
 * is two harnesses.
 */

const FIRST = 12

function boardsOf(axis) {
  const n = {}
  for (const v of axis.values) n[v.source_label] = (n[v.source_label] || 0) + 1
  return Object.entries(n).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([label, count]) => ({ label, count }))
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

function Body({ axes, beside, catalog }) {
  const offered = useMemo(() => axes.axes.filter((a) => beside.by_axis[a.key]), [axes, beside])
  const left = useMemo(() => {
    const out = axes.axes.filter((a) => !beside.by_axis[a.key])
    return { n: out.length, sections: [...new Set(out.map((a) => a.section))].sort() }
  }, [axes, beside])
  const byId = useMemo(() => new Map((catalog?.models || []).map((m) => [m.id, m])), [catalog])
  const [key, setKey] = useState(null)
  const [boardPick, setBoardPick] = useState(null)
  const [all, setAll] = useState(false)

  if (!offered.length) {
    return <p className="tpl-panelnote">No benchmark with public scores is matched to a category of reports yet.</p>
  }
  const axis = offered.find((a) => a.key === key) || offered[0]
  const catKey = beside.by_axis[axis.key]
  const cat = { key: catKey, name: beside.categories[catKey] }
  const cells = beside.cells[catKey] || {}
  const boards = boardsOf(axis)
  const board = boards.find((b) => b.label === boardPick) || boards[0]
  const rows = axis.values.filter((v) => v.source_label === board.label).sort(boardOrder(axis.better))
  const shown = all ? rows : rows.slice(0, FIRST)
  const n = { bar: 0, too_few: 0, none: 0, out: 0 }
  for (const v of rows) {
    const c = cells[v.id]
    if (!c) n.out += 1
    else if (c.state === 'none') n.none += 1
    else if (c.state === 'too_few') n.too_few += 1
    else n.bar += 1
  }
  const pick = () => { setBoardPick(null); setAll(false) }

  return (
    <>
      <div className="tpl-boardsel">
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="bes-axis">Benchmark</label>
          <div className="mib-select">
            <select id="bes-axis" value={axis.key} onChange={(e) => { setKey(e.target.value); pick() }}>
              {offered.map((a) => (
                <option key={a.key} value={a.key}>{a.label} · {beside.categories[beside.by_axis[a.key]]} ({a.values.length})</option>
              ))}
            </select>
          </div>
        </div>
        {boards.length > 1 && (
          <div className="mib-chip-group" role="group" aria-label="Leaderboard">
            {boards.map((b) => (
              <button key={b.label} type="button" className="mib-chip mib-chip--sm" aria-pressed={b.label === board.label}
                      onClick={() => { setBoardPick(b.label); setAll(false) }}>
                {b.label} ({b.count})
              </button>
            ))}
          </div>
        )}
      </div>
      <ul className="mb-grid__key mb-bes__key" aria-label="How to read the reports column">
        <li><span aria-hidden="true">▲</span> more working than problems</li>
        <li><span aria-hidden="true">▼</span> more problems than working</li>
        <li><span aria-hidden="true">◆</span> as many of each</li>
        <li>the bar, left to right: working, said both (striped), problems, neutral</li>
      </ul>
      <div className="mib-table-scroll mb-bes" role="region" aria-label={`${axis.label} scores beside ${cat.name} reports`} tabIndex={0}>
        <table className="mib-table mb-bes__table">
          <thead>
            <tr>
              <th scope="col">Model<small className="mib-th__unit">in the leaderboard&apos;s order</small></th>
              <th scope="col">{axis.label}<small className="mib-th__unit">score as printed, on a line from 0 to 100</small></th>
              <th scope="col">Reports in {cat.name}<small className="mib-th__unit">working against problems</small></th>
            </tr>
          </thead>
          <tbody>
            {shown.map((v) => {
              const m = byId.get(v.id) || { id: v.id, label: v.label }
              const c = cells[v.id]
              return (
                <tr key={v.id}>
                  <th scope="row">
                    {c ? <Link to={modelPagePath(v.id)}>{nameOf(m)}</Link> : nameOf(m)}
                    {v.board_rank != null && (
                      <small className="mb-grid__all">{v.board_rank}{v.board_out_of ? ` of ${v.board_out_of}` : ''} on the board</small>
                    )}
                  </th>
                  <td className="mb-bes__score">
                    <a className="mb-bes__fig" href={v.url} target="_blank" rel="noopener noreferrer"
                       title={`${v.source_label}${v.source_date ? `, ${v.source_date}` : ''} (opens in a new tab)`}>{v.display}</a>
                    <span className="mb-bes__line" aria-hidden="true">
                      <span className="mb-bes__dot" style={{ left: `${v.percent}%` }} />
                    </span>
                  </td>
                  {c ? <Cell m={m} cat={cat} c={{ ...c, key: catKey }} />
                    : <td className="mb-grid__cell mb-grid__cell--none"><span className="mb-grid__words">not tracked here</span></td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {rows.length > FIRST && (
        <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? `Show the first ${FIRST}` : `Show all ${rows.length} models`}
        </button>
      )}
      <p className="tpl-panelnote">
        {plural(rows.length, 'model', 'models')} on this leaderboard ({board.label}): {n.bar} with a bar,{' '}
        {n.too_few} with too few reports to say (fewer than {beside.min_sided_reports} took a side), {n.none} with no reports
        in {cat.name}, and {n.out} not tracked here. The score is the leaderboard&apos;s, as it prints it. The bar is what
        engineers wrote publicly about that model in {cat.name}, read by the extractor: counts, not a measurement, and about
        any work in that category, not this test. The two are put side by side and nothing is worked out from them.
        {left.n > 0 && ` Not offered: ${plural(left.n, 'benchmark', 'benchmarks')} under ${left.sections.join(' and ')}, which match no one category of reports.`}
      </p>
    </>
  )
}

export default function BesideReports({ axes, beside, catalog, error }) {
  return (
    <section className="tpl-sec" aria-labelledby="sb-h">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={7} label="A benchmark beside reports" />
          <h2 className="tpl-h2" id="sb-h">The top of a leaderboard, and what engineers reported</h2>
          <p className="tpl-dek">Pick a benchmark. Each model&apos;s score sits beside its reports in the matching category.</p>
        </header>
      </div>
      {error ? <p className="mb-hub__wait">This section couldn&apos;t be loaded.</p>
        : !axes || !beside ? <p className="mb-hub__wait" role="status">Loading scores and reports…</p>
          : <Body axes={axes} beside={beside} catalog={catalog} />}
    </section>
  )
}

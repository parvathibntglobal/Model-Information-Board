import { Link } from 'react-router-dom'
import { evidencePath, modelPagePath } from '../../catalog/format'
import FeedLink from '../../components/FeedLink'
import SplitBar, { splitLabel } from '../../components/SplitBar'
import { Eyebrow } from '../../design/kit/Eyebrow'
import { nameOf } from './Leaders'

/**
 * THE HUB'S CATEGORY GRID (2026-12-17; decided on #787): the most reported
 * models down the side, the eight categories of contract/category_scores.yaml
 * across, and in each cell the working-against-problems bar with the cell's
 * report count (GET /models-hub/grid, judge/models_hub.py).
 *
 * COUNTS, NEVER THE SCORE (rule 3). The category score is Compare's only, and
 * is not in this payload. A cell has five states and each is drawn its own
 * way, never by colour alone:
 *   leans working / leans problems / mixed   the bar, a glyph and the count
 *   too few to say   the count and those words, no bar (rule 6): below the
 *                    floor Compare uses, a cell leans neither way
 *   no reports       a dash and those words (rule 4): not a bar of zero
 *
 * Bars in a column are the same width, so a bar shows how a cell's reports divide and
 * the number beside it shows how many there are. Nothing is ranked across the
 * columns: a row is not a profile of the model.
 */

const LEAN = {
  leans_working: ['▲', 'more working than problems'],
  leans_problems: ['▼', 'more problems than working'],
  mixed: ['◆', 'about as many working as problems'],
}

/**
 * The key's three lean lines, with the margin (contract/models_hub.yaml
 * `grid_lean_margin`, sent as `lean_margin`) said in words: a cell leans only
 * when its two counts differ by more than it. Shared with BesideReports.
 */
export function LeanKey({ margin }) {
  const by = margin > 0 ? `, by more than ${margin} ${margin === 1 ? 'report' : 'reports'}` : ''
  return (
    <>
      <li><span aria-hidden="true">▲</span> more working than problems{by}</li>
      <li><span aria-hidden="true">▼</span> more problems than working{by}</li>
      <li><span aria-hidden="true">◆</span> {margin > 0 ? `within ${margin} ${margin === 1 ? 'report' : 'reports'} of each other` : 'as many of each'}</li>
    </>
  )
}

export function Cell({ m, cat, c }) {
  if (c.state === 'none') {
    return <td className="mb-grid__cell mb-grid__cell--none"><span aria-hidden="true">–</span> <span className="mb-grid__words">no reports</span></td>
  }
  const reports = `${c.reports} ${c.reports === 1 ? 'report' : 'reports'}`
  const open = evidencePath(m.id, { category: c.key })
  const count = (
    <FeedLink to={open} className="mb-grid__n" fallback={<span className="mb-grid__n">{c.reports}</span>}
              title={`Open the ${reports} on ${nameOf(m)} in ${cat.name}`}>
      {c.reports}
    </FeedLink>
  )
  if (c.state === 'too_few') {
    return (
      <td className="mb-grid__cell mb-grid__cell--few" title={`${cat.name}: ${splitLabel(c.split)}`}>
        {count} <span className="mb-grid__words">too few to say</span>
      </td>
    )
  }
  const [glyph, words] = LEAN[c.state]
  return (
    <td className="mb-grid__cell" title={`${cat.name}: ${splitLabel(c.split)}`}>
      <span className="mb-grid__top">
        <span className="mb-grid__glyph" aria-hidden="true">{glyph}</span>
        {count}
        <span className="mib-sr-only">, {words}</span>
      </span>
      <SplitBar split={c.split} legend={false} />
    </td>
  )
}

export default function CategoryGrid({ grid, error }) {
  return (
    <section className="tpl-sec" aria-labelledby="sg-h">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={6} label="Reports by category" />
          <h2 className="tpl-h2" id="sg-h">Where each model&apos;s reports are, and which way they lean</h2>
          <p className="tpl-dek">The most reported models, with their report counts in eight categories. Counts only: no score.</p>
        </header>
      </div>
      {error ? <p className="mb-hub__wait">The grid couldn&apos;t be loaded.</p>
        : !grid ? <p className="mb-hub__wait" role="status">Loading the grid…</p>
          : !grid.models.length ? <p className="mb-hub__wait">No model has a report filed under a category yet.</p> : (
            <>
              <ul className="mb-grid__key" aria-label="How to read a cell">
                <LeanKey margin={grid.lean_margin} />
                <li>too few to say: fewer than {grid.min_sided_reports} reports took a side</li>
                <li><span aria-hidden="true">–</span> no reports</li>
              </ul>
              <div className="mib-table-scroll mb-grid" role="region" aria-label="Reports by category, per model" tabIndex={0}>
                <table className="mib-table mb-grid__table">
                  <thead>
                    <tr>
                      <th scope="col">Model<small className="mib-th__unit">reports in all</small></th>
                      {grid.categories.map((cat) => <th scope="col" key={cat.key}>{cat.name}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {grid.models.map((m) => (
                      <tr key={m.id}>
                        <th scope="row">
                          <Link to={modelPagePath(m.id)}>{nameOf(m)}</Link>
                          <small className="mb-grid__all">{m.reports}</small>
                        </th>
                        {grid.categories.map((cat, i) => <Cell key={cat.key} m={m} cat={cat} c={m.cells[i]} />)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="tpl-panelnote">
                The {grid.models.length} models with the most reports filed under these categories, of {grid.models_with_reports} that
                have any, most reports first. A report filed under two categories is in both cells and once in the model&apos;s total.
                Bars in a column are the same width: a bar shows how a cell&apos;s reports divide, and the number is how many there are.
                Categories differ in how their reports were filed, so read down a column, not along a row.
                These are what engineers wrote publicly, read by the extractor: not a benchmark, and not a measurement of the model.
              </p>
            </>
          )}
    </section>
  )
}

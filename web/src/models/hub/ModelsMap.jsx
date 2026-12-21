import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelPath } from '../../api'
import { modelPagePath } from '../../catalog/format'
import SplitBar, { splitLabel } from '../../components/SplitBar'
import { Eyebrow } from '../../design/kit/Eyebrow'

/**
 * THE MAP (site review phase 6, part E; Option A, decided on #798): models,
 * assistants and coding tools in ONE counts table, a row group each
 * (GET /models-hub/map, judge/models_hub.py `map_view`).
 *
 * COUNTS ONLY (rule 3): reports (posts), people, the newest report's date and
 * the shared working-against-problems bar, in the catalogue's own unit. No
 * score, and no position on a plane: a 2-D map would need computed axes, which
 * rule 3 allows only on Compare (Option B, refused on #798).
 *
 * EACH ABSENCE IS DRAWN AS ITSELF (rules 4 and 6): "too few to say" shows its
 * counts and those words but no bar; an assistant with no registry entry is
 * "not searched", and one searched with nothing found is "searched, nothing
 * found": the two open on different words so they are not read as one state
 * (#809 review). Silent rows are named
 * under their group, not drawn as empty rows, and models with no reports are
 * counted, since the catalogue lists each of them.
 */

const MODELS_OPEN = 15
const fmt = (n) => n.toLocaleString('en-GB')
const day = (iso) => (iso ? new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '')

const SILENT = {
  no_reports: 'searched, nothing found: we search for these and nobody has reported on them yet',
  search_starting: 'search starting: the first search has not finished, so nothing is counted yet',
  not_tracked: 'not searched: no entry in our registry, so nothing collects reports on these',
}

function Row({ r, to, floor }) {
  return (
    <tr>
      <th scope="row">{to ? <Link to={to}>{r.name}</Link> : r.name}</th>
      <td className="mb-map__n">{fmt(r.reports)}</td>
      <td className="mb-map__n">{fmt(r.people)}</td>
      <td className="mb-map__day">{r.newest ? <time dateTime={r.newest}>{day(r.newest)}</time> : 'date not recorded'}</td>
      <td className="mb-map__bar">
        {r.state === 'reports'
          ? <SplitBar split={r.split} legend={false} />
          : <span className="mb-grid__words" title={splitLabel(r.split)}>too few to say: fewer than {floor} reports took a side</span>}
      </td>
    </tr>
  )
}

function Group({ g, linkOf, floor }) {
  const [all, setAll] = useState(false)
  const counted = g.rows.filter((r) => r.reports > 0)
  const silent = g.rows.filter((r) => r.reports === 0)
  const cap = g.key === 'models' && !all ? MODELS_OPEN : counted.length
  const bySilent = Object.keys(SILENT).map((s) => [s, silent.filter((r) => r.state === s)]).filter(([, rs]) => rs.length)
  return (
    <tbody>
      <tr className="mb-map__group">
        <th scope="colgroup" colSpan={5}>
          {g.title}<small>{fmt(counted.length)} with reports{silent.length ? `, ${fmt(silent.length)} without` : ''}</small>
        </th>
      </tr>
      {counted.slice(0, cap).map((r) => <Row key={r.id} r={r} to={linkOf(g.key, r)} floor={floor} />)}
      {counted.length > MODELS_OPEN && g.key === 'models' && (
        <tr className="mb-map__more"><td colSpan={5}>
          <button type="button" className="mib-link mib-link--mono" aria-expanded={all} onClick={() => setAll(!all)}>
            <span className="mib-link__text">{all ? `Show the ${MODELS_OPEN} most reported only` : `Show all ${fmt(counted.length)} models with reports`}</span>
          </button>
        </td></tr>
      )}
      {g.no_reports > 0 && (
        <tr className="mb-map__silent"><td colSpan={5}>
          {fmt(g.no_reports)} more {g.no_reports === 1 ? 'model' : 'models'} in our registry {g.no_reports === 1 ? 'has' : 'have'} no reports yet; the catalogue below lists each.
        </td></tr>
      )}
      {bySilent.map(([s, rs]) => (
        <tr key={s} className="mb-map__silent"><td colSpan={5}>
          <details>
            <summary>{fmt(rs.length)} {SILENT[s]}</summary>
            <p className="mb-map__names">{rs.map((r) => r.name).join(' · ')}</p>
          </details>
        </td></tr>
      ))}
    </tbody>
  )
}

export default function ModelsMap({ map, catalog, error }) {
  const listed = useMemo(() => new Set((catalog?.models || []).map((m) => m.id)), [catalog])
  // A model opens its page when OpenRouter still lists it; an assistant or
  // coding tool opens its assistants page.
  const linkOf = (key, r) => (key === 'models' ? (listed.has(r.id) ? modelPagePath(r.id) : null)
    : `/ai-assistants/${modelPath(r.id)}`)
  return (
    <section className="tpl-sec" aria-labelledby="sm-h">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={8} label="The map" />
          <h2 className="tpl-h2" id="sm-h">Models, assistants and coding tools, in one table</h2>
          <p className="tpl-dek">Everything the board counts reports for, most reported first in each group. Counts only: no score.</p>
        </header>
      </div>
      {error ? <p className="mb-hub__wait">The map couldn&apos;t be loaded.</p>
        : !map ? <p className="mb-hub__wait" role="status">Loading the map…</p> : (
          <>
            <div className="mb-map__key">
              <ul className="mib-tribar__legend" aria-label="How to read a bar">
                <li className="mib-tribar__key mib-tribar__key--working"><span className="mib-tribar__glyph" aria-hidden="true">▲</span>working</li>
                <li className="mib-tribar__key mib-tribar__key--mixed"><span className="mib-tribar__glyph" aria-hidden="true">◆</span>said both</li>
                <li className="mib-tribar__key mib-tribar__key--problems"><span className="mib-tribar__glyph" aria-hidden="true">▼</span>problems</li>
                <li className="mib-tribar__key mib-tribar__key--neutral"><span className="mib-tribar__glyph" aria-hidden="true">–</span>neutral</li>
              </ul>
              <p>Each report is drawn once. Too few to say: fewer than {map.min_sided_reports} reports took a side.</p>
            </div>
            <div className="mib-table-scroll" role="region" aria-label="Models, assistants and coding tools" tabIndex={0}>
              <table className="mib-table mb-map__table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col" className="mb-map__n">Reports<small className="mib-th__unit">posts</small></th>
                    <th scope="col" className="mb-map__n">People</th>
                    <th scope="col">Newest report</th>
                    <th scope="col">Working against problems</th>
                  </tr>
                </thead>
                {map.groups.map((g) => <Group key={g.key} g={g} linkOf={linkOf} floor={map.min_sided_reports} />)}
              </table>
            </div>
            <p className="tpl-panelnote">
              A report is one post or article, counted once per row however many things it said; a person is counted once
              however often they posted. Every source is counted. Every bar is the same width: it shows how a row&apos;s
              reports divide, and the number beside it is how many there are; hover over a bar for its counts. Within a group, rows are in order of how many reports
              they have and nothing else; a count of reports is not a measure of how good a model is or how much it is
              used. The groups are not ranked against each other. These are what engineers wrote publicly, read by the
              extractor: not a benchmark, and not a measurement.
            </p>
          </>
        )}
    </section>
  )
}

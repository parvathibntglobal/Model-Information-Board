import { useState } from 'react'
import { Link } from 'react-router-dom'
import { KIND, KINDS, READS, firstInOrder, modelId, plural, providerOf, readCounts, shortName } from './reviewCounts'
import '../styles/models-pages.css'

/**
 * AI MODEL REVIEWS as tables (feat/models-pages, step 1, 2026-11-30, anooj):
 * the reviews list and the jobs, capabilities and metrics lists, laid out the
 * way Artificial Analysis lays out model data - two charts over one dense,
 * sortable table - in place of the card grids.
 *
 * EVERY FIGURE IS A COUNT: people (voices), source documents (reports), and
 * how many jobs, capabilities or metrics a model qualifies on. "Reads as" is
 * the fixed phrase rule over each one's counts (reviewCounts.phrase), counted.
 * No score is computed, shown or sorted by. "First in the board's order" names
 * the model an axis page ranks first; the order is the board's own
 * (CLAUDE.md rule 3, first exception) and the page says what it rewards.
 */

const TOP = 12
const PAGE = 50
const COMPARE_MAX = 3

/** A stacked bar of the four phrase classes, on a shared scale. */
function ReadsBar({ counts, max }) {
  const total = READS.reduce((n, r) => n + counts[r.c], 0)
  return (
    <span className="mx-bar-track" title={READS.filter((r) => counts[r.c]).map((r) => `${counts[r.c]} ${r.label}`).join(' · ')}>
      <span className="mx-stack" style={{ width: `${(total / Math.max(1, max)) * 100}%` }}>
        {READS.map((r) => (counts[r.c] ? <i key={r.c} className={`mx-read r-${r.c}`} style={{ flexGrow: counts[r.c] }} /> : null))}
      </span>
    </span>
  )
}

function ReadsKey() {
  return (
    <p className="mx-chart-foot mx-legend">
      {READS.map((r) => <span key={r.c}><i className={`mx-key mx-read r-${r.c}`} /> {r.label}</span>)}
    </p>
  )
}

/** A sortable header cell. `dir` 1 = highest first. */
function Th({ k, sort, setSort, num, children, title }) {
  const on = sort.key === k
  return (
    <th className={num ? 'is-num' : undefined} aria-sort={on ? (sort.dir > 0 ? 'descending' : 'ascending') : undefined}>
      <button type="button" className={on ? 'is-on' : undefined} title={title}
              onClick={() => setSort(on ? { key: k, dir: -sort.dir } : { key: k, dir: num ? 1 : -1 })}>
        {children}{on ? (sort.dir > 0 ? ' ↓' : ' ↑') : ''}
      </button>
    </th>
  )
}

const by = (get, dir) => (a, b) => {
  const x = get(a), y = get(b)
  if (typeof x === 'string' || typeof y === 'string') return dir * String(y ?? '').localeCompare(String(x ?? ''))
  return dir * ((y ?? -Infinity) - (x ?? -Infinity))
}

// ── the models list ─────────────────────────────────────────────────────────

function modelRow(r) {
  const all = KINDS.flatMap((k) => r.axes[k.id])
  const reads = readCounts(all.map((x) => x.m))
  const topJob = r.axes.job[0] || null
  const newest = all.reduce((d, x) => (x.m.newest && x.m.newest > d ? x.m.newest : d), '')
  return { r, id: modelId(r), name: shortName(r), provider: providerOf(r), reads, topJob, newest: newest || null }
}

export function ReviewModels({ v, min, multi, href, onCompare }) {
  const [q, setQ] = useState('')
  const [sort, setSort] = useState({ key: 'total', dir: 1 })
  const [all, setAll] = useState(false)
  const [picked, setPicked] = useState([])
  const rows = v.models.map(modelRow)
  const ql = q.trim().toLowerCase()
  const matches = rows.filter((x) => !ql || `${x.r.label} ${x.r.canonical || ''}`.toLowerCase().includes(ql))
  const get = {
    name: (x) => x.name, total: (x) => x.r.total,
    job: (x) => x.r.axes.job.length, capability: (x) => x.r.axes.capability.length, metric: (x) => x.r.axes.metric.length,
    working: (x) => x.reads.working, mixed: (x) => x.reads.mixed, problems: (x) => x.reads.problems, neutral: (x) => x.reads.neutral,
    newest: (x) => x.newest,
  }[sort.key]
  const sorted = [...matches].sort((a, b) => by(get, sort.dir)(a, b) || b.r.total - a.r.total || a.name.localeCompare(b.name))
  const list = all || ql ? sorted : sorted.slice(0, PAGE)
  const toggle = (id) => setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : cur.length >= COMPARE_MAX ? cur : [...cur, id]))

  const top = [...rows].sort((a, b) => b.r.total - a.r.total || a.name.localeCompare(b.name)).slice(0, TOP)
  const max = Math.max(1, ...top.map((x) => x.r.total))
  // One provider is one bar however its name is cased ("Anthropic" from a
  // label, "anthropic" from an id); the bar shows the capitalised spelling.
  const providers = new Map()
  for (const x of rows) {
    const p = x.provider || 'provider not recorded'
    const hit = providers.get(p.toLowerCase())
    if (hit) { hit[1] += 1; if (hit[0] === hit[0].toLowerCase()) hit[0] = p } else providers.set(p.toLowerCase(), [p, 1])
  }
  const provRows = [...providers.values()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  const provTop = provRows.slice(0, 10)
  const provMax = Math.max(1, ...provTop.map(([, n]) => n))
  const below = [...v.all.values()].filter((r) => !rows.some((x) => x.r.key === r.key)).length

  return (
    <>
      <div className="mx-charts">
        <section className="mx-chart">
          <h2 className="mx-chart-h">
            Most reviewed models
            <span className="mx-chart-note">jobs, capabilities and metrics each model has at least {min} people{multi ? ' on 2+ platforms' : ''} reporting on, and how each reads · top {top.length} of {rows.length}</span>
          </h2>
          <ol className="mx-bars">
            {top.map((x) => (
              <li key={x.r.key}>
                <Link className="mx-bar-name" to={href('models', x.id)}>{x.name}</Link>
                <ReadsBar counts={x.reads} max={max} />
                <span className="mx-bar-val tnum">{x.r.total}</span>
              </li>
            ))}
          </ol>
          <ReadsKey />
        </section>
        <section className="mx-chart">
          <h2 className="mx-chart-h">
            Reviewed models by provider
            <span className="mx-chart-note">models listed on this page, by provider{provRows.length > provTop.length ? ` · ${provRows.length - provTop.length} more providers with fewer` : ''}</span>
          </h2>
          <ol className="mx-bars">
            {provTop.map(([p, n]) => (
              <li key={p}>
                <span className="mx-bar-name">{p}</span>
                <span className="mx-bar-track"><i className="mx-bar is-out" style={{ width: `${(n / provMax) * 100}%` }} /></span>
                <span className="mx-bar-val tnum">{n}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>

      <section aria-labelledby="rv-table">
        <div className="mx-tablebar">
          <h2 id="rv-table" className="mx-count">{matches.length === rows.length ? `${rows.length} models` : `${matches.length} of ${rows.length} models`}</h2>
          <span className="mx-dim">
            {picked.length === 0 ? `tick 2–${COMPARE_MAX} to compare` : picked.length === 1 ? 'tick one more to compare' : `${picked.length} of ${COMPARE_MAX} picked`}
          </span>
          {picked.length > 0 && <button type="button" className="mx-chip" onClick={() => setPicked([])}>Clear</button>}
          <button type="button" className="mx-chip is-on" disabled={picked.length < 2} onClick={() => onCompare(picked)}>
            Compare{picked.length ? ` (${picked.length})` : ''} →
          </button>
          <label className="mx-search">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or provider" aria-label="Search models" />
          </label>
        </div>
        <div className="mx-table-wrap">
          <table className="mx-table">
            <thead>
              <tr>
                <th><span className="mx-sr">Compare</span></th>
                <Th k="name" sort={sort} setSort={setSort}>Model</Th>
                <Th k="total" sort={sort} setSort={setSort} num title="Jobs, capabilities and metrics together">Reviewed on</Th>
                <Th k="job" sort={sort} setSort={setSort} num>Jobs</Th>
                <Th k="capability" sort={sort} setSort={setSort} num>Capabilities</Th>
                <Th k="metric" sort={sort} setSort={setSort} num>Metrics</Th>
                <Th k="working" sort={sort} setSort={setSort} num title="How many of them read as working (reported working, or mostly working)">Working</Th>
                <Th k="mixed" sort={sort} setSort={setSort} num>Mixed</Th>
                <Th k="problems" sort={sort} setSort={setSort} num title="Problems reported, none working, or mostly problems">Problems</Th>
                <Th k="neutral" sort={sort} setSort={setSort} num title="Only neutral reports">No side</Th>
                <th>Most-reported job</th>
                <Th k="newest" sort={sort} setSort={setSort} num>Newest report</Th>
              </tr>
            </thead>
            <tbody>
              {list.map((x) => {
                const on = picked.includes(x.id)
                return (
                  <tr key={x.r.key} className={on ? 'is-picked' : undefined}>
                    <td>
                      <input type="checkbox" checked={on} disabled={!on && picked.length >= COMPARE_MAX}
                             onChange={() => toggle(x.id)} aria-label={`Compare ${x.name}`} />
                    </td>
                    <td className="mx-model">
                      <Link to={href('models', x.id)}>{x.name}</Link>
                      <span className="mx-dim">{x.provider}</span>
                    </td>
                    <td className="is-num tnum"><b>{x.r.total}</b></td>
                    <td className="is-num tnum">{x.r.axes.job.length || <span className="mx-dim">0</span>}</td>
                    <td className="is-num tnum">{x.r.axes.capability.length || <span className="mx-dim">0</span>}</td>
                    <td className="is-num tnum">{x.r.axes.metric.length || <span className="mx-dim">0</span>}</td>
                    <td className="is-num tnum mx-r-working">{x.reads.working || <span className="mx-dim">0</span>}</td>
                    <td className="is-num tnum mx-r-mixed">{x.reads.mixed || <span className="mx-dim">0</span>}</td>
                    <td className="is-num tnum mx-r-problems">{x.reads.problems || <span className="mx-dim">0</span>}</td>
                    <td className="is-num tnum">{x.reads.neutral || <span className="mx-dim">0</span>}</td>
                    <td className="mx-io">
                      {x.topJob
                        ? <Link to={href('jobs', x.topJob.axis.slug)}>{x.topJob.axis.name}</Link>
                        : <span className="mx-dim">no job with {min}+ voices</span>}
                      {x.topJob && <span className="mx-dim"> · {plural(x.topJob.m.voices, 'voice')}</span>}
                    </td>
                    <td className="is-num tnum mx-dim">{x.newest || 'not recorded'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {!ql && sorted.length > PAGE && (
          <button type="button" className="mx-more" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${sorted.length} models`}</button>
        )}
        {list.length === 0 && <p className="mx-empty">No model matches &quot;{q}&quot;.</p>}
        <p className="mx-foot">
          A model is listed once at least {min} different people{multi ? ', on at least two platforms,' : ''} reported on it for one job,
          capability or metric. {below > 0 ? `${plural(below, 'more model')} ${below === 1 ? 'was' : 'were'} reported on with fewer voices than that; not listed, and not a judgement. ` : ''}
          Each job, capability or metric reads as working, mixed, problems or no side by a fixed rule over its counts: working
          when no report took the other side or positives are at least three times the negatives, problems the reverse, mixed
          otherwise. Nothing here is a score.
        </p>
      </section>
    </>
  )
}

// ── the jobs, capabilities and metrics lists ───────────────────────────────

function axisRow(kind, x, parents) {
  const lead = firstInOrder(kind, x.models)
  return {
    x, slug: x.axis.slug, name: x.axis.name, models: x.models.length,
    voices: x.axis.voices, reports: x.axis.reports,
    reads: readCounts(x.models), lead,
    // A top-level job is itself an area's name (its slug is a parent key).
    area: parents[x.axis.parent] || parents[x.axis.slug] || x.axis.parent || NO_AREA,
  }
}
const NO_AREA = 'Not in an area'

export function ReviewAxes({ v, kind, min, multi, href, parents }) {
  const k = KIND[kind]
  const [q, setQ] = useState('')
  const [sort, setSort] = useState(null) // null: grouped by area
  const rows = v.byKind[k.id].map((x) => axisRow(k.id, x, parents || {}))
  const ql = q.trim().toLowerCase()
  const matches = rows.filter((x) => !ql || `${x.name} ${x.slug} ${x.area}`.toLowerCase().includes(ql))

  const top = [...rows].sort((a, b) => b.voices - a.voices || a.name.localeCompare(b.name)).slice(0, TOP)
  const vmax = Math.max(1, ...top.map((x) => x.voices))
  const mmax = Math.max(1, ...top.map((x) => x.models))

  let body
  const row = (x) => (
    <tr key={x.slug}>
      <td className="mx-model">
        <Link to={href(k.tab, x.slug)}>{x.name}</Link>
        {sort && <span className="mx-dim">{x.area}</span>}
      </td>
      <td className="is-num tnum"><b>{x.models}</b></td>
      <td className="is-num tnum">{x.voices.toLocaleString()}</td>
      <td className="is-num tnum">{x.reports.toLocaleString()}</td>
      <td className="mx-reads-cell">
        <ReadsBar counts={x.reads} max={x.models} />
        <span className="mx-dim mx-reads-txt">{READS.filter((r) => x.reads[r.c]).map((r) => `${x.reads[r.c]} ${r.label}`).join(' · ')}</span>
      </td>
      <td className="mx-io">
        {x.lead ? (
          <>
            <Link to={href('models', modelId(x.lead))}>{shortName(x.lead)}</Link>
            <span className="mx-dim"> · {x.lead.split.positive} working, {plural(x.lead.split.negative, 'problem')}{k.id === 'metric' ? `, ${plural(x.lead.reports, 'report')}` : ''}</span>
          </>
        ) : <span className="mx-dim">none</span>}
      </td>
    </tr>
  )
  if (sort) {
    const get = { name: (x) => x.name, models: (x) => x.models, voices: (x) => x.voices, reports: (x) => x.reports, working: (x) => x.reads.working }[sort.key]
    body = <tbody>{[...matches].sort((a, b) => by(get, sort.dir)(a, b) || b.voices - a.voices).map(row)}</tbody>
  } else {
    const areas = new Map()
    for (const x of matches) { if (!areas.has(x.area)) areas.set(x.area, []); areas.get(x.area).push(x) }
    body = [...areas.entries()]
      .sort((a, b) => (a[0] === NO_AREA) - (b[0] === NO_AREA) || b[1].length - a[1].length || a[0].localeCompare(b[0]))
      .map(([area, xs]) => (
        <tbody key={area}>
          <tr className="mx-group"><th colSpan={6}>{area}<span className="mx-dim"> · {plural(xs.length, k.one, k.label.toLowerCase())}</span></th></tr>
          {xs.map(row)}
        </tbody>
      ))
  }
  const setSortOrGroup = (s) => setSort(s)

  return (
    <>
      <div className="mx-charts">
        <section className="mx-chart">
          <h2 className="mx-chart-h">
            Most discussed {k.label.toLowerCase()}
            <span className="mx-chart-note">people who reported on each, every model counted, including models below {min} voices · top {top.length} of {rows.length}</span>
          </h2>
          <ol className="mx-bars">
            {top.map((x) => (
              <li key={x.slug}>
                <Link className="mx-bar-name" to={href(k.tab, x.slug)}>{x.name}</Link>
                <span className="mx-bar-track"><i className="mx-bar is-out" style={{ width: `${(x.voices / vmax) * 100}%` }} /></span>
                <span className="mx-bar-val tnum">{x.voices.toLocaleString()}</span>
              </li>
            ))}
          </ol>
        </section>
        <section className="mx-chart">
          <h2 className="mx-chart-h">
            How the models read on each
            <span className="mx-chart-note">the same {top.length}: models with {min}+ voices{multi ? ' on 2+ platforms' : ''}, by how each one&apos;s reports read</span>
          </h2>
          <ol className="mx-bars">
            {top.map((x) => (
              <li key={x.slug}>
                <span className="mx-bar-name">{x.name}</span>
                <ReadsBar counts={x.reads} max={mmax} />
                <span className="mx-bar-val tnum">{x.models}</span>
              </li>
            ))}
          </ol>
          <ReadsKey />
        </section>
      </div>

      <section aria-labelledby="rv-axes">
        <div className="mx-tablebar">
          <h2 id="rv-axes" className="mx-count">{matches.length === rows.length ? plural(rows.length, k.one, k.label.toLowerCase()) : `${matches.length} of ${rows.length}`}</h2>
          <span className="mx-dim">{sort ? 'sorted' : 'grouped by area, most first'}</span>
          {sort && <button type="button" className="mx-chip" onClick={() => setSortOrGroup(null)}>Group by area</button>}
          <label className="mx-search">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${k.label.toLowerCase()}`} aria-label={`Search ${k.label.toLowerCase()}`} />
          </label>
        </div>
        <div className="mx-table-wrap">
          <table className="mx-table">
            <thead>
              <tr>
                <Th k="name" sort={sort || {}} setSort={setSortOrGroup}>{k.one[0].toUpperCase() + k.one.slice(1)}</Th>
                <Th k="models" sort={sort || {}} setSort={setSortOrGroup} num title={`Models with ${min}+ voices on it`}>Models</Th>
                <Th k="voices" sort={sort || {}} setSort={setSortOrGroup} num title="Different people, every model counted">Voices</Th>
                <Th k="reports" sort={sort || {}} setSort={setSortOrGroup} num title="Source documents, every model counted">Reports</Th>
                <Th k="working" sort={sort || {}} setSort={setSortOrGroup} title="How the listed models' reports read">Reads as</Th>
                <th>{k.id === 'metric' ? 'Most reported' : "First in the board's order"}</th>
              </tr>
            </thead>
            {body}
          </table>
        </div>
        {matches.length === 0 && <p className="mx-empty">No {k.one} matches &quot;{q}&quot;.</p>}
        <p className="mx-foot">
          Voices and reports count everyone who reported on the {k.one}, for any model; the models column counts only those
          with at least {min} voices{multi ? ' from 2+ platforms' : ''}, which are the ones its page ranks.{' '}
          {k.id === 'metric'
            ? 'Most reported is the model with the most reports on the metric; the figures themselves are on its page.'
            : "First in the board's order is the model its page ranks first: models reported working come first, and among them those whose reports more consistently say it worked, with more reports giving more confidence. Its counts are beside it; no score is shown."}
        </p>
      </section>
    </>
  )
}

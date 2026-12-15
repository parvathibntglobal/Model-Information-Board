import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { aiBenchmarks, modelPath } from '../api'
import BenchmarkBoards from '../models/BenchmarkBoards'
import { useHead } from '../seo/head'
import { aiBenchmarks as aiBenchmarksHead } from '../seo/pages'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import ledgerArt from '../design/art/tools-ledger.svg.html?raw'
import '../design/tools.css'
import '../design/benchmarks.css'

/**
 * AI BENCHMARKS (/ai-benchmarks, 2026-10-30, Parvathi): a public page. Pick a model and see
 * all of its published benchmark scores in ONE column chart - every category
 * together, and each of its setting rows ("GPT 6 Astra (max)") as its own
 * column beside the model's own row. On the team's library since 2026-12-14
 * (T02, handover batch 05 `tools/benchmarks.html`): the two views are its two
 * tabs, "By benchmark" (models/BenchmarkBoards.jsx) and "By model".
 *
 * WHAT IS NOT TAKEN FROM T02, and why. Its "By model" tab lists a model's
 * scores on different boards as one ranked list, numbered 01, 02, ... highest
 * first: a rank of our own across benchmarks, which this page has never drawn
 * (below). Its §2 "Price beside the scores" is not on this page and is not
 * added. The column chart, the positions table and the sources stay.
 *
 * THE SAME VALUES AS THE SIGNED-IN BENCHMARKS TABLE (judge/benchmarks.py
 * charts, built from table()), so a run that changes the table changes these
 * charts. A value still waiting for a person's review is not sent at all.
 *
 * NOTHING IS COMPUTED HERE (rule 3). A column's height is the stored percent the
 * figure is shown from, on a fixed 0-100 axis; no average, no combined score, no
 * rank of our own. Which values are columns is the contract's call
 * (`score_unit: percent`, sent as `chart`): a leaderboard position, or a score in
 * another unit, goes in the table under the chart instead.
 *
 * COLOUR FOLLOWS THE SERIES (the dataviz rules): the library's eight
 * categorical slots, --series-1 to --series-8. A series keeps its slot while it
 * is shown; turning one on takes the lowest free slot, so nothing on screen is
 * repainted. At most eight at once - a model can have twelve rows - and four to
 * start, so the chart opens readable.
 *
 * EVERY VALUE NAMES ITS SOURCE, LINK AND DATE (CLAUDE.md, the Benchmarks
 * exception, condition 4): in each column's tooltip, and as links under the chart.
 *
 * THE CHOICE IS THE ADDRESS: /ai-benchmarks/<model id>, so a shared link opens on
 * the same model and the back button returns to the last one. One page - no
 * page is built per model. An old ?model= link still opens.
 */

const TICKS = [0, 25, 50, 75, 100]
const MAX_SHOWN = 8
const FIRST_SHOWN = 4
// THE EIGHT SERIES COLOURS, written out: a name built at run time is one
// tests/test_a_figure_is_one_measurement.py cannot check.
const SERIES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)',
  'var(--series-5)', 'var(--series-6)', 'var(--series-7)', 'var(--series-8)']
const NEW_TAB = <span className="mib-sr-only"> (opens in a new tab)</span>

const fmtDay = (iso) => {
  if (!iso) return null
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso)
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

/**
 * "SWE-bench leaderboard, 28 Oct 2026" when the board dates its value; otherwise
 * "…, read 28 Oct 2026" - when we read it, which is a different fact (rule 6).
 */
function sourceLine(v) {
  if (v.source_date) return `${v.source_label}, ${fmtDay(v.source_date)}`
  if (v.collected_at) return `${v.source_label}, read ${fmtDay(v.collected_at)}`
  return v.source_label
}

const rankText = (v) => `#${v.display}${v.rank_out_of ? ` of ${v.rank_out_of}` : ''}${v.tied ? ' (tied)' : ''}`

/** Benchmarks with a column in any series, in the table's own order, under their category. */
function layout(series) {
  const sections = []
  const seen = new Map()
  for (const s of series) {
    for (const v of s.values) {
      if (!v.chart) continue
      let sec = sections.find((x) => x.key === v.section)
      if (!sec) { sec = { key: v.section, label: v.section_label, benches: [] }; sections.push(sec) }
      if (!seen.has(v.key)) { seen.set(v.key, v); sec.benches.push(v) }
    }
  }
  // The table's own order, whichever row first had the benchmark.
  for (const sec of sections) sec.benches.sort((a, b) => a.order - b.order)
  return sections.sort((a, b) => a.benches[0].order - b.benches[0].order)
}

function Tooltip({ tip }) {
  if (!tip) return null
  const { v, s, x, y, below } = tip
  return (
    <div className={`mb-bench__tip${below ? ' is-below' : ''}`} style={{ left: x, top: y }} role="status">
      <b>{v.label}</b>
      <span><i className="mb-bench__swatch" style={{ background: SERIES[s.slot] }} />{s.label}</span>
      <span className="mb-bench__tipval">{v.display} <span className="mb-bench__dim">out of 100</span></span>
      <span className="mb-bench__dim">{sourceLine(v)}</span>
      {v.variant && <span className="mb-bench__dim">Setup: {v.variant}</span>}
      {v.setting_not_stated && <span className="mb-bench__dim">The board does not say which setting was used.</span>}
    </div>
  )
}

function ColumnChart({ sections, shown }) {
  const [tip, setTip] = useState(null)
  // The tooltip is placed against the window, so a page scroll would leave it behind.
  useEffect(() => {
    if (!tip) return undefined
    const hide = () => setTip(null)
    window.addEventListener('scroll', hide, { passive: true })
    return () => window.removeEventListener('scroll', hide)
  }, [tip])
  const benches = sections.reduce((n, s) => n + s.benches.length, 0)
  const single = shown.length === 1
  // PLACED AGAINST THE WINDOW (position: fixed), so the chart's sideways scroll
  // never clips it; under the column when there is no room above it.
  const show = (e, v, s) => {
    const box = e.currentTarget.getBoundingClientRect()
    const below = box.top < 170
    setTip({ v, s, below, x: box.left + box.width / 2, y: below ? box.top + 12 : box.top })
  }
  return (
    <div className="mb-bench__scroll" onScroll={() => setTip(null)}>
      <div className="mb-bench__plot" style={{ minWidth: `${Math.max(640, benches * (single ? 48 : 64))}px` }}
        onMouseLeave={() => setTip(null)}>
        <div className="mb-bench__yaxis" aria-hidden="true">
          {TICKS.map((t) => <span key={t} style={{ bottom: `${t}%` }}>{t}</span>)}
        </div>
        <div className="mb-bench__area">
          <div className="mb-bench__grid" aria-hidden="true">
            {TICKS.map((t) => <i key={t} style={{ bottom: `${t}%` }} className={t === 0 ? 'is-base' : undefined} />)}
          </div>
          <div className="mb-bench__sections">
            {sections.map((sec) => (
              <div key={sec.key} className="mb-bench__section" style={{ flexGrow: sec.benches.length }}>
                <div className="mb-bench__clusters">
                  {sec.benches.map((b) => (
                    <div key={b.key} className="mb-bench__cluster">
                      <div className="mb-bench__cols">
                        {shown.map((s) => {
                          const v = s.byKey.get(b.key)
                          if (!v) return <span key={s.id} className="mb-bench__gap" />
                          return (
                            <button key={s.id} type="button" className="mb-bench__col"
                              style={{ height: `${v.percent}%`, background: SERIES[s.slot] }}
                              aria-label={`${b.label}, ${s.label}: ${v.display} out of 100, from ${sourceLine(v)}`}
                              onMouseEnter={(e) => show(e, v, s)} onFocus={(e) => show(e, v, s)}
                              onBlur={() => setTip(null)}>
                              {single && <span className="mb-bench__colval">{v.display}</span>}
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  ))}
                </div>
                <div className="mb-bench__xlabels" aria-hidden="true">
                  {sec.benches.map((b) => <span key={b.key}>{b.label}</span>)}
                </div>
                <div className="mb-bench__seclabel">{sec.label}</div>
              </div>
            ))}
          </div>
          <Tooltip tip={tip} />
        </div>
      </div>
    </div>
  )
}

/** The rows a reader can turn on and off: library checkboxes with each row's colour. */
function Legend({ series, onToggle }) {
  const count = series.filter((s) => s.slot != null).length
  return (
    <ul className="mb-bench__legend" aria-label="Rows shown in the chart">
      {series.map((s) => {
        const on = s.slot != null
        const full = !on && count >= MAX_SHOWN
        return (
          <li key={s.id}>
            <label className="mib-check" title={full ? `At most ${MAX_SHOWN} at once: turn one off to add this.` : s.label}>
              <input className="mib-check__input" type="checkbox" checked={on}
                     disabled={full || (on && count === 1)} onChange={() => onToggle(s.id)} />
              <span className="mib-check__box" aria-hidden="true" />
              <span className="mib-check__text">
                <span className="mib-check__dot" style={{ '--_dot': on ? SERIES[s.slot] : 'transparent' }} aria-hidden="true" /> {s.short}
              </span>
            </label>
          </li>
        )
      })}
    </ul>
  )
}

/**
 * THE LEADERBOARD (2026-10-30, Parvathi): every value the model's rows have, one
 * line per benchmark and variant - the board's position for it and its score -
 * in one table a reader can filter and sort. It replaces the position cards and
 * the chart-as-a-table: both laid the same values out a second time.
 *
 * NOTHING IS RANKED BY US. A position is the board's own ("#3 of 35"); its track
 * draws those two printed numbers. Sorting only orders the lines, and "Best
 * placing per benchmark" only keeps, of a model's variants on one board, the
 * one that board places highest - no value is changed or combined (rule 3).
 */
const FIRST_LINES = 12
const SORTS = [
  ['position', 'Best position'],
  ['score', 'Highest score'],
  ['name', 'Benchmark, A to Z'],
  ['category', 'Category'],
]

function leaderboardRows(series) {
  const rows = new Map()
  for (const s of series) {
    for (const v of s.values) {
      const id = `${s.id}|${v.benchmark}`
      if (!rows.has(id)) {
        rows.set(id, {
          id, s, benchmark: v.benchmark, order: v.order, section: v.section,
          section_label: v.section_label, label: v.label.replace(/ rank$/, ''), score: null, rank: null,
        })
      }
      const row = rows.get(id)
      row.order = Math.min(row.order, v.order)
      if (v.metric === 'rank') row.rank = v
      else { row.score = v; row.label = v.label }
    }
  }
  return [...rows.values()]
}

const rankOf = (r) => (r.rank && Number.isFinite(Number(r.rank.display)) ? Number(r.rank.display) : null)
const COMPARE = {
  // Lines the board does not place go last, whatever the order.
  position: (a, b) => (rankOf(a) ?? Infinity) - (rankOf(b) ?? Infinity) || a.order - b.order,
  score: (a, b) => (b.score?.percent ?? -Infinity) - (a.score?.percent ?? -Infinity) || a.order - b.order,
  name: (a, b) => a.label.localeCompare(b.label) || a.order - b.order,
  category: (a, b) => a.order - b.order,
}

function Position({ v, colour }) {
  if (!v) return <span className="mb-bench__dim" title="This board gives a score but no position.">No position</span>
  const n = Number(v.display)
  const at = v.rank_out_of > 1 && Number.isFinite(n)
    ? Math.min(100, Math.max(0, ((n - 1) / (v.rank_out_of - 1)) * 100)) : null
  return (
    <span className="mb-bench__pos" title={`${rankText(v)} on the board\n${sourceLine(v)}`}>
      <b className="mb-bench__posn">#{v.display}</b>
      <span className="mb-bench__posmeta">
        <span className="mb-bench__dim">
          {v.rank_out_of ? `of ${v.rank_out_of}` : 'board size not given'}{v.tied ? ' · tied' : ''}
          {/* A MOVE: where the board placed it before, as printed - not a
              difference of ours (judge/benchmarks.py _moved). */}
          {v.moved && (
            <span className={`mb-bench__move ${v.moved.direction === 'up' ? 'is-up' : 'is-down'}`}
              title={`Was #${v.moved.was}${v.moved.was_out_of ? ` of ${v.moved.was_out_of}` : ''} before the read on ${fmtDay(v.moved.on)}`}>
              <span aria-hidden="true">{v.moved.direction === 'up' ? ' ▲' : ' ▼'}</span>
              <span className="mib-sr-only">{v.moved.direction === 'up' ? 'Moved up' : 'Moved down'}, </span>
              {' '}was #{v.moved.was}
            </span>
          )}
        </span>
        {at != null && (
          <span className="mb-bench__postrack" aria-hidden="true"><i style={{ left: `${at}%`, background: colour }} /></span>
        )}
      </span>
    </span>
  )
}

function Score({ v, colour }) {
  if (!v) return <span className="mb-bench__dim">—</span>
  return (
    <span className="mb-bench__score" title={sourceLine(v)}>
      <b>{v.display}</b>
      {/* A word error rate (2026-11-03): the one score where less is better. */}
      {v.better === 'lower' && v.metric !== 'rank' && <span className="mb-bench__dim">lower is better</span>}
      {v.chart && <span className="mb-bench__meter" aria-hidden="true"><i style={{ width: `${v.percent}%`, background: colour }} /></span>}
    </span>
  )
}

function Leaderboard({ series }) {
  const [sort, setSort] = useState('position')
  const [category, setCategory] = useState('all')
  const [variant, setVariant] = useState('all')
  const [bestOnly, setBestOnly] = useState(false)
  const [everything, setEverything] = useState(false)

  const all = useMemo(() => leaderboardRows(series), [series])
  // THE PODIUM: on how many boards the model places first, second, third - each
  // board once, at the model's best-placed variant there - out of the boards
  // that place it at all (rule 7). Counts of the boards' own positions.
  const podium = useMemo(() => {
    const best = new Map()
    for (const r of all) {
      const n = rankOf(r)
      if (n != null && (!best.has(r.benchmark) || n < best.get(r.benchmark))) best.set(r.benchmark, n)
    }
    const places = [...best.values()]
    return { boards: places.length, counts: [1, 2, 3].map((p) => places.filter((n) => n === p).length) }
  }, [all])
  const categories = useMemo(() => {
    const seen = new Map()
    for (const r of [...all].sort(COMPARE.category)) if (!seen.has(r.section)) seen.set(r.section, r.section_label)
    return [...seen]
  }, [all])

  let rows = all.filter((r) => (category === 'all' || r.section === category)
    && (variant === 'all' || r.s.id === variant))
  if (bestOnly) {
    const best = new Map()
    for (const r of [...rows].sort(COMPARE.position)) if (!best.has(r.benchmark)) best.set(r.benchmark, r)
    rows = [...best.values()]
  }
  rows = [...rows].sort(COMPARE[sort])
  // The first lines, then the rest on asking: a model with many variants has dozens.
  const visible = everything ? rows : rows.slice(0, FIRST_LINES)

  const colour = (s) => (s.slot != null ? SERIES[s.slot] : 'var(--text-tertiary)')

  return (
    <section className="tpl-sec mb-bench__lb" aria-labelledby="leaderboard-positions">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={2} label="Positions" count={String(all.length)} />
          {/* LEADERBOARD POSITIONS (2026-10-30, Parvathi; was "Leaderboard"): this
              model's place on each benchmark's own board, not a ranking of models. */}
          <h2 className="tpl-h2 mb-tool__anchor" id="leaderboard-positions">Leaderboard positions</h2>
          <p className="tpl-dek">
            Each board&apos;s own position and score for every variant. A position depends on which models a board
            lists, so it is not a score; the line beside it runs from first place to last.
          </p>
        </header>
      </div>

      {podium.boards > 0 && (
        <ul className="mb-bench__podium" aria-label="Podium">
          {['1st', '2nd', '3rd'].map((label, i) => (
            <li key={label}><b>{podium.counts[i]}</b><span>{label} place</span></li>
          ))}
          <li className="mb-bench__podiumof">
            of the {podium.boards} {podium.boards === 1 ? 'board' : 'boards'} that place this model,
            counting each board once at its best-placed variant
          </li>
        </ul>
      )}

      <div className="mb-bench__tools">
        <fieldset className="tpl-memf">
          <legend className="mib-field__label">Category · {rows.length} {rows.length === 1 ? 'line' : 'lines'}</legend>
          <div className="mib-segmented mib-segmented--sm">
            {[['all', 'All'], ...categories].map(([k, l]) => (
              <label key={k} className="mib-segmented__opt">
                <input type="radio" name="bc-cat" value={k} checked={category === k} onChange={() => setCategory(k)} />
                <span>{l}</span>
              </label>
            ))}
          </div>
        </fieldset>
        {series.length > 1 && (
          <div className="mib-field">
            <label className="mib-field__label" htmlFor="bc-var">Variant</label>
            <div className="mib-select mib-select--sm">
              <select id="bc-var" value={variant} onChange={(e) => setVariant(e.target.value)}>
                <option value="all">All variants</option>
                {series.map((s) => <option key={s.id} value={s.id}>{s.short}</option>)}
              </select>
            </div>
          </div>
        )}
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="bc-sort">Sort</label>
          <div className="mib-select mib-select--sm">
            <select id="bc-sort" value={sort} onChange={(e) => setSort(e.target.value)}>
              {SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>
        </div>
        {series.length > 1 && (
          <label className="mib-check mb-bench__best">
            <input className="mib-check__input" type="checkbox" checked={bestOnly} onChange={(e) => setBestOnly(e.target.checked)} />
            <span className="mib-check__box" aria-hidden="true" />
            <span className="mib-check__text">Best placing per benchmark</span>
          </label>
        )}
      </div>

      <figure className="tpl-fig">
        <p className="tpl-figlabel"><b>Table 1</b>Every position and score this model&apos;s rows have, as each board prints them</p>
        <div className="tpl-tablewrap">
          <table className="mib-table mb-bench__table">
            <thead>
              <tr>
                <th scope="col" aria-sort={sort === 'position' ? 'ascending' : undefined}>Position</th>
                <th scope="col" aria-sort={sort === 'name' ? 'ascending' : undefined}>Benchmark</th>
                <th scope="col">Variant</th>
                <th scope="col" aria-sort={sort === 'score' ? 'descending' : undefined}>Score</th>
                <th scope="col">Source</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => {
                const src = r.score || r.rank
                const when = sourceLine(src).slice(src.source_label.length + 2)
                return (
                  <tr key={r.id}>
                    <td><Position v={r.rank} colour={colour(r.s)} /></td>
                    <th scope="row">
                      {r.label}
                      <small>{r.section_label}</small>
                    </th>
                    <td>
                      <span className="mb-bench__variant" title={r.s.label}>
                        <i className="mb-bench__swatch" style={{ background: colour(r.s) }} />{r.s.short}
                      </span>
                    </td>
                    <td><Score v={r.score} colour={colour(r.s)} /></td>
                    <td className="mb-bench__src">
                      <a href={src.url} target="_blank" rel="noopener noreferrer nofollow">{src.source_label}{NEW_TAB}</a>
                      {when && <small>{when}</small>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {rows.length === 0 && <p className="mb-tool__empty">Nothing matches these filters.</p>}
        </div>
      </figure>
      {rows.length > FIRST_LINES && (
        <div className="mib-showmore">
          <span className="mib-showmore__status" aria-live="polite">Showing {visible.length} of {rows.length} lines</span>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setEverything((x) => !x)}>
            {everything ? 'Show fewer' : `Show all ${rows.length} lines`}
          </button>
        </div>
      )}
    </section>
  )
}

/** The distinct sources behind the values shown, each once, with its link. */
function Sources({ values }) {
  const seen = new Map()
  for (const v of values) if (!seen.has(v.url)) seen.set(v.url, v)
  if (!seen.size) return null
  // FOLDED: a model with many rows draws on a dozen boards. Each column's tooltip
  // names its own source and date; this list carries the links.
  return (
    <details className="mib-details mb-bench__sources">
      <summary>
        <span className="mib-details__num">↗</span>
        <span>Sources ({seen.size} {seen.size === 1 ? 'leaderboard' : 'leaderboards'})</span>
      </summary>
      <div className="mib-details__body">
        <ul>
          {[...seen.values()].map((v) => (
            <li key={v.url}>
              <a href={v.url} target="_blank" rel="noopener noreferrer nofollow">{sourceLine(v)}{NEW_TAB}</a>
            </li>
          ))}
        </ul>
      </div>
    </details>
  )
}

export default function BenchmarkCharts() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const wanted = useParams()['*'] || params.get('model') || null
  const goTo = useCallback((id, replace) => navigate(`/ai-benchmarks/${modelPath(id)}`, { replace }), [navigate])
  // seriesId -> colour slot for the series shown, kept per model: a model the
  // reader has not touched opens with its first rows shown.
  const [picked, setPicked] = useState({ model: null, slots: {} })

  // THE LIST, THEN ONE MODEL (judge/benchmarks.py charts): each answer carries
  // the list; with no model in the address, the first one is opened.
  useEffect(() => {
    let live = true
    aiBenchmarks(wanted).then((d) => {
      if (!live) return
      setErr(null)
      setData(d)
      // No model, an unknown one, or an old ?model= link: settle on a model's address.
      // With NO model asked for, the page is every benchmark (BenchmarkBoards,
      // 2026-11-30); only an unknown model's address settles on the first one.
      if (d.model && params.has('model')) goTo(d.model.id, true)
      else if (wanted && !d.model && d.models.length) goTo(d.models[0].id, true)
    }).catch((e) => live && setErr(e))
    return () => { live = false }
    // `params` is read once per answer, to move an old ?model= link; it never re-asks.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, goTo])

  const models = data?.models || []
  const model = data?.model || null
  useHead(aiBenchmarksHead(model))

  const slots = useMemo(() => {
    if (picked.model === model?.id) return picked.slots
    const first = {}
    ;(model?.series || []).slice(0, FIRST_SHOWN).forEach((s, i) => { first[s.id] = i })
    return first
  }, [picked, model])

  const series = useMemo(() => (model?.series || []).map((s) => ({
    ...s, slot: slots[s.id], byKey: new Map(s.values.map((v) => [v.key, v])),
  })), [model, slots])
  const shown = series.filter((s) => s.slot != null)
  const sections = useMemo(() => layout(shown), [shown])

  // FROM THE PREVIOUS STATE, not this render's copy: two clicks in quick
  // succession must both count (the second used to undo the first).
  const toggle = (id) => setPicked((prev) => {
    const cur = prev.model === model.id ? prev.slots : slots
    let next
    if (cur[id] != null) {
      next = { ...cur }
      delete next[id]
    } else {
      const used = new Set(Object.values(cur))
      const free = [...Array(MAX_SHOWN).keys()].find((i) => !used.has(i))
      next = free == null ? cur : { ...cur, [id]: free }
    }
    return { model: model.id, slots: next }
  })

  const pick = (id) => goTo(id, false)

  const charted = useMemo(() => sections.flatMap((s) => s.benches), [sections])
  // Whether ANY of the model's rows has a bar - not only the rows turned on, so
  // turning every charted row off still leaves the toggles to turn them back.
  const anyBar = series.some((s) => s.values.some((v) => v.chart))

  const tracked = models.filter((m) => m.tracked)
  const others = models.filter((m) => !m.tracked)

  const byModel = !!wanted
  const tabs = [
    ['board', 'By benchmark', () => navigate('/ai-benchmarks')],
    ['model', 'By model', () => (models.length ? goTo((model || models[0]).id, false) : null)],
  ]
  const at = byModel ? 'model' : 'board'

  return (
    <div className="mb-tool mb-bench">
      <ToolMast
        id="h1-b"
        current="/ai-benchmarks"
        title={byModel && model ? [model.label, ': AI benchmarks'] : ['AI model benchmarks', '']}
        meta={`Every value as a public leaderboard prints it, with the board’s name, link and date${models.length ? ` · ${models.length.toLocaleString('en-GB')} models on the boards` : ''}`}
        lead={byModel
          ? 'One model’s published benchmark scores and its position on each leaderboard.'
          : 'Every benchmark we follow, with each leaderboard’s tracked models in that board’s own order. Pick a model to see all of its scores together.'}
        updated={data?.updated_at ? <>Updated {fmtDay(data.updated_at)}: the last read that changed a value.</> : null}
        plate={{ svg: ledgerArt, caption: 'The ledger. Each figure copied as its board prints it.' }}
        notes={[
          ['Not re-run', 'This site runs no benchmark. Every figure is the board’s own, with its name, link and date.'],
          ['One board at a time', 'Benchmarks test different things, so compare within a benchmark, not across.'],
        ]}
      />

      <div className="tpl-wrap tpl-tools5">
        <section className="tpl-sec" aria-labelledby="h-b-1">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="Standings" />
              <h2 className="tpl-h2 mb-tool__anchor" id="h-b-1">Read a board, or read a model</h2>
            </header>
          </div>
          <div className="mib-tabs">
            <div className="mib-tabs__list" role="tablist" aria-label="Read the standings">
              {tabs.map(([k, label, go], i) => (
                <button key={k} type="button" role="tab" className="mib-tab" id={`bt-b-${k}`}
                        aria-selected={at === k} aria-controls="bp-b" tabIndex={at === k ? 0 : -1}
                        onClick={go}
                        onKeyDown={(e) => {
                          if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
                          tabs[(i + 1) % tabs.length][2]()
                        }}>
                  <span className="mib-tab__num">{String(i + 1).padStart(2, '0')}</span>
                  <span className="mib-tab__label">{label}</span>
                </button>
              ))}
            </div>
            <div className="mib-tabs__panel tpl-bpanel" role="tabpanel" id="bp-b" aria-labelledby={`bt-b-${at}`} tabIndex={0}>
              {!byModel && <BenchmarkBoards />}

              {byModel && err && <p className="mb-tool__empty" role="alert">The charts can&apos;t be loaded right now. Please try again later.</p>}
              {byModel && !err && !data && <p className="mb-tool__wait" aria-live="polite">Loading the charts…</p>}
              {byModel && data && models.length === 0 && <p className="mb-tool__empty">No published benchmark scores yet.</p>}

              {byModel && model && (
                <section className="tpl-bsel" aria-label="By model">
                  <div className="mb-bench__pick">
                    <div className="mib-field tpl-bsel__f">
                      <label className="mib-field__label" htmlFor="bm-b">Model</label>
                      <div className="mib-select">
                        <select id="bm-b" value={model.id} onChange={(e) => pick(e.target.value)}>
                          {tracked.length > 0 && (
                            <optgroup label="Tracked models">
                              {tracked.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                            </optgroup>
                          )}
                          {others.length > 0 && (
                            <optgroup label="Other models on the leaderboards">
                              {others.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                            </optgroup>
                          )}
                        </select>
                      </div>
                    </div>
                    <dl className="mb-bench__stats">
                      <div><dt>Benchmarks</dt><dd>{model.benchmarks_scored}</dd></div>
                      {model.series.length > 1 && <div><dt>Variants</dt><dd>{model.series.length}</dd></div>}
                      {/* The last run that CHANGED the table (`updated_at`), not the last
                          attempt: a failed run no longer moves the date, and a run in
                          progress no longer hides it (judge/benchmarks.py _last_update). */}
                      {data.updated_at && <div><dt>Updated</dt><dd>{fmtDay(data.updated_at)}</dd></div>}
                    </dl>
                    {/* The way down to the positions table, so it is not missed under the chart. */}
                    <a href="#leaderboard-positions" className="mib-link mb-bench__jump">Leaderboard positions ↓</a>
                  </div>

                  <figure className="tpl-fig mb-bench__chart">
                    <p className="tpl-figlabel"><b>Fig. 1</b>{model.label}: benchmark scores out of 100</p>
                    {anyBar && series.length > 1 && <Legend series={series} onToggle={toggle} />}
                    {anyBar && (charted.length
                      ? <ColumnChart sections={sections} shown={shown} />
                      : <p className="mb-tool__empty">No percentage scores for the rows shown; their other scores and leaderboard positions are below.</p>)}
                    <figcaption className="tpl-caption">
                      {anyBar
                        ? <>Each column is one benchmark&apos;s score out of 100{series.length > 1 ? ', one per setting' : ''}.
                            Benchmarks test different things, so compare within a benchmark, not across.
                            {series.length > 1 ? ` Turn rows on or off above${series.length > MAX_SHOWN ? ` (up to ${MAX_SHOWN} at once)` : ''}.` : ''}
                            {' '}Hover or focus a column for its value and source.</>
                        // Image, video and speech models (2026-11-03): arena ratings and
                        // error rates, none of them a score out of 100 to draw.
                        : <>This model has no score out of 100 to chart: its ratings, error rates and leaderboard
                            positions are listed below.</>}
                    </figcaption>
                  </figure>
                </section>
              )}
            </div>
          </div>
        </section>

        {byModel && model && (
          <>
            <Leaderboard series={series} />
            <Sources values={series.flatMap((s) => s.values)} />
            {data.withheld_for_review > 0 && (
              <p className="tpl-panelnote">
                {data.withheld_for_review} value{data.withheld_for_review === 1 ? ' is' : 's are'} not shown here
                yet, across all models, while a person checks {data.withheld_for_review === 1 ? 'it' : 'them'}.
              </p>
            )}
          </>
        )}
      </div>
    </div>
  )
}

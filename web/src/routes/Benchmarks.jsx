import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  BoardUnreadable,
  benchmarksChanges,
  benchmarksReview,
  benchmarksRunLog,
  benchmarksRuns,
  benchmarksTable,
  benchmarksUnmatched,
  decideBenchmarkName,
  startBenchmarksRun,
  undoBenchmarkName,
} from '../api'
import { ADMIN } from '../components/PageLinks'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import ledgerArt from '../design/art/tools-ledger.svg.html?raw'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import '../design/bench-admin.css'

/** The public page, its Admin section and its schedule (2026-11-25; a margin note since 2026-12-15). */
const BENCH_LINKS = [
  { to: '/ai-benchmarks', label: 'Public page', title: 'AI benchmarks, the public page' },
  { to: ADMIN.section('ai-benchmarks'), label: 'Admin', title: 'Admin → Board & content → AI benchmarks' },
  { to: ADMIN.scheduler('benchmarks'), label: 'Schedule', title: 'Admin → Scheduler → Benchmarks' },
]

/**
 * BENCHMARKS (2026-10-22, Parvathi): signed in. Published benchmark results for
 * the tracked text models, as each source publishes them - public leaderboard
 * pages, scraped by collect/benchmarks/ into the bench_ tables
 * (BENCHMARK_PIPELINE_WORKFLOW.md). No data-file downloads, no key, no paid
 * service, no language model anywhere in it.
 *
 * THE SOURCES' OWN VALUES (2026-10-22). Every cell is a source's published
 * value, with the source, link and date behind it. A score shows in one style -
 * a percentage to two decimals, no "%" (2026-10-27) - and the hover keeps the
 * source's own text; ranks show as printed. The page computes nothing - no local
 * rank, no percentile, no score.
 *
 * ROWS ARE MODELS AND THEIR SETTINGS. A source that publishes "GPT 6 Astra (max)"
 * fills the (max) row under GPT 6 Astra, never the model's own row: results at
 * different reasoning efforts are different results.
 *
 * THE RUN BUTTON starts a background run (judge/benchmarks.py start_run) and the
 * terminal below shows its log live. Admin edits of single cells come in phase 2.
 *
 * ON THE TEAM'S LIBRARY (2026-12-15): the library's masthead, sections, tabs,
 * chips, tables, stamps and shell block, with this page's own content and every
 * control it had. The handover's batch-07 template for this address (P27) is the
 * public page with a provisional note, so it is not followed here.
 */

const TABS = [
  ['table', 'Table'],
  ['changes', 'Changelog'],
  ['runs', 'Runs'],
  ['unmatched', 'Unmatched names'],
  ['review', 'Review'],
  ['sources', 'Sources'],
]

const fmtWhen = (iso) => (iso
  ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
  : '')
const fmtN = (n) => (n == null ? '—' : Number(n).toLocaleString('en-GB'))

/** A library stamp. The tone is the colour; the words always say what it means. */
function Stamp({ tone = 'neutral', title, children }) {
  return <span className={`mib-stamp mib-stamp--${tone} mib-stamp--sm mib-stamp--flat`} title={title}>{children}</span>
}

// Keys quoted: they are change-type names, not reads of API fields (scripts/audit_api_fields.py).
const TYPE_TONE = { 'added': 'launch', 'removed': 'retiring', 'updated': 'upcoming', 'source_changed': 'upcoming' }
const NEWS_TONE = { 'debut': 'benchmark', 'fresh': 'working', 'mover': 'mixed', 'dropped': 'problems' }
const STATUS_TONE = { 'ok': 'launch', 'partial': 'upcoming', 'error': 'retiring', 'running': 'benchmark' }
const TIER_TONE = { 1: 'launch', 2: 'benchmark', 3: 'neutral' }

function cellTitle(cell, column) {
  if (!cell) return 'No source publishes this yet.'
  const lines = [
    cell.rounded_from
      ? `${column.label}: ${cell.display}  (the source printed ${cell.rounded_from})`
      : `${column.label}: ${cell.display}  (as the source printed it)`,
    `Source: ${cell.source_label}${cell.tier ? ` · tier ${cell.tier}, ${cell.tier_label}` : ''}`,
    `Name on the source: "${cell.raw_name}"`,
  ]
  if (cell.variant) lines.push(`Test setup: ${cell.variant}`)
  if (cell.benchmark_version) lines.push(`Benchmark version: ${cell.benchmark_version}`)
  if (cell.rank_board) lines.push(`Board: ${cell.rank_board}${cell.rank_out_of ? `, ${cell.rank_out_of} entries when read` : ''}`)
  if (cell.tied) lines.push(cell.tied_with?.length ? `Tied with ${cell.tied_with.join(', ')}` : 'Tied with another entry')
  if (cell.source_date) lines.push(`Source's date: ${cell.source_date}`)
  if (cell.collected_at) lines.push(`Collected: ${fmtWhen(cell.collected_at)}`)
  if (cell.setting_not_stated) lines.push('The source does not state the setting.')
  if (cell.needs_review) lines.push('Flagged for review: sources disagree.')
  if (cell.badges?.includes('source')) lines.push('Recently taken over by this source (a higher tier, or the only one left) - the model did not move.')
  if (cell.others?.length) {
    lines.push('', 'Other sources for this cell (not shown: a higher tier, or the same tier ranked first):')
    for (const o of cell.others) {
      lines.push(`  ${o.source_label}${o.tier ? ` (tier ${o.tier})` : ''}: ${o.display}${o.variant ? ` [${o.variant}]` : ''}`)
    }
  }
  return lines.join('\n')
}

// A rank whose board is not the source of the score beside it (GPQA: the score
// from Artificial Analysis, the rank from Vals' board) - dimmed and tagged, so
// "#4" is not read as that score's place (PR #581 review).
const boardName = (rankBoard) => (rankBoard || '').split('/')[0]

function Cell({ cell, column, dropped, scoreCell }) {
  if (!cell && dropped) {
    // The benchmark's own board no longer lists the model: blank, but not
    // "never measured" (PR #581 review).
    return (
      <td className="mb-bm__c is-dropped"
          title={`Dropped from ${dropped.source_label} on ${fmtWhen(dropped.on)} - the board no longer lists this model. Last value: ${dropped.last}`}>
        dropped
      </td>
    )
  }
  if (!cell) return <td className="mb-bm__c is-empty" title={cellTitle(null, column)}>—</td>
  const recent = ['new', 'source', 'changed'].find((b) => cell.badges?.includes(b)) || null
  const otherBoard = column.metric === 'rank' && scoreCell && scoreCell.source !== cell.source
  const title = otherBoard
    ? `${cellTitle(cell, column)}\n\nThis rank is on ${cell.rank_board}; the score in this row is from ${scoreCell.source_label}, so it is not that score's place.`
    : cellTitle(cell, column)
  return (
    <td className={`mb-bm__c${cell.needs_review ? ' is-flag' : ''}${otherBoard ? ' is-otherboard' : ''}`} title={title}>
      <a href={cell.url} target="_blank" rel="noreferrer noopener nofollow" className="mb-bm__v">{cell.display}</a>
      {otherBoard && <span className="mb-bm__boardtag">{boardName(cell.rank_board)}</span>}
      {recent && (
        <span className={`mb-bm__badge mb-bm__badge--${recent}${cell.direction === 'better' ? ' is-better' : cell.direction === 'worse' ? ' is-worse' : ''}`}>
          {recent === 'new' ? 'new' : recent === 'source' ? 'source' : cell.direction === 'better' ? '▲' : cell.direction === 'worse' ? '▼' : '•'}
        </span>
      )}
    </td>
  )
}

function useBenchData(tab, refreshKey) {
  const [table, setTable] = useState(null)
  const [error, setError] = useState(null)
  const [extra, setExtra] = useState({})
  useEffect(() => {
    let alive = true
    benchmarksTable()
      .then((d) => { if (alive) { setTable(d); setError(null) } })
      .catch((e) => { if (alive) setError(e) })
    return () => { alive = false }
  }, [refreshKey])
  useEffect(() => {
    let alive = true
    const load = { changes: benchmarksChanges, runs: benchmarksRuns, unmatched: benchmarksUnmatched, review: benchmarksReview }[tab]
    if (!load) return undefined
    load()
      .then((d) => { if (alive) setExtra((x) => ({ ...x, [tab]: d })) })
      .catch((e) => { if (alive) setExtra((x) => ({ ...x, [tab]: { error: e.message } })) })
    return () => { alive = false }
  }, [tab, refreshKey])
  return { table, error, extra }
}

/* ── the run panel and its terminal ──────────────────────────────────────── */

// A run the page started that has not shown up after this long never will
// (its process failed to start); the page stops waiting (PR #573 review).
const NEVER_STARTED_MS = 60_000

function Terminal({ log, running, run, title, onClose }) {
  const ref = useRef(null)
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [log])
  return (
    <figure className="mib-code mib-code--shell mb-bm__term" aria-label="The run's log">
      <div className="mib-code__bar">
        <p className="mib-code__label">
          <span className={`mb-bm__dot${running ? ' is-live' : ''}`} aria-hidden="true" />
          <b>{run ? `Run #${run.id}` : 'Terminal'}</b>
          <span className="mib-code__file">{title}</span>
        </p>
        {onClose && (
          <div className="mib-code__tools">
            <button type="button" className="mib-code__btn" onClick={onClose} aria-label="Close the log">Close ✕</button>
          </div>
        )}
      </div>
      <pre className="mib-code__pre mb-bm__log" ref={ref} aria-live="polite" tabIndex={0}>
        <code>{log || (running ? 'Starting…' : '')}</code>
      </pre>
    </figure>
  )
}

function RunPanel({ onFinished, viewRun, clearView, savedPages }) {
  const [watch, setWatch] = useState(null)        // { requestId } | { runId }
  const [log, setLog] = useState('')
  const [run, setRun] = useState(null)
  const [done, setDone] = useState(true)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const finished = useRef(onFinished)
  finished.current = onFinished

  useEffect(() => {
    if (viewRun) { setWatch({ runId: viewRun }); setDone(false); setLog(''); setError(null) }
  }, [viewRun])

  useEffect(() => {
    if (!watch) return undefined
    let alive = true
    let timer
    const startedAt = Date.now()
    const poll = async () => {
      try {
        const d = await benchmarksRunLog(watch)
        if (!alive) return
        if (!d.found && Date.now() - startedAt > NEVER_STARTED_MS) {
          setError('The run did not start within a minute - see the backend log. Nothing was published.')
          setDone(true)
          return
        }
        if (d.found) {
          setLog(d.log)
          setRun(d.run)
          if (d.done) {
            setDone(true)
            if (watch.requestId) finished.current?.()
            return
          }
        }
        timer = setTimeout(poll, 1500)
      } catch (e) {
        if (alive) { setError(e.message); setDone(true) }
      }
    }
    poll()
    return () => { alive = false; clearTimeout(timer) }
  }, [watch])

  const start = async (opts) => {
    setBusy(true); setError(null); clearView?.()
    try {
      const r = await startBenchmarksRun(opts)
      setLog(''); setRun(null); setDone(false)
      setWatch({ requestId: r.request_id })
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const running = watch && !done
  // A finished run's log (one opened from the Runs tab, or a run that has just
  // ended) can be closed; a run still going stays on screen until it ends.
  const close = () => {
    clearView?.()
    setWatch(null); setLog(''); setRun(null); setError(null); setDone(true)
  }
  const title = run
    ? `${run.dry_run ? 'dry run · ' : ''}${run.status}${run.finished_at ? ` · finished ${fmtWhen(run.finished_at)}` : ''}`
    : running ? 'waiting for the run to start…' : ''
  return (
    <>
      <p className="mb-bm__prose">
        Fetches every enabled source once, politely (robots.txt, an identifying User-Agent), and publishes what
        changed. The terminal shows the run&apos;s log as it happens.
      </p>
      <div className="mb-bm__actions">
        <button type="button" className="mib-btn mib-btn--primary" disabled={busy || running} onClick={() => start({})}>
          {running ? 'Running…' : 'Run now'}
        </button>
        <button type="button" className="mib-btn mib-btn--secondary" disabled={busy || running} onClick={() => start({ dryRun: true })}
                title="Everything except publish: shows what would change">
          Preview (dry run)
        </button>
        <button type="button" className="mib-btn mib-btn--secondary" disabled={busy || running || !savedPages}
                onClick={() => start({ useSnapshot: true })}
                title={savedPages
                  ? "Re-parse each source's last saved copy; no site is asked"
                  : 'No page has been saved yet - make a real run first'}>
          Re-parse saved pages
        </button>
      </div>
      {error && <p className="mb-bm__error" role="alert">{error}</p>}
      {(watch || log) && <Terminal log={log} running={running} run={run} title={title} onClose={running ? null : close} />}
    </>
  )
}

/* ── the table ───────────────────────────────────────────────────────────── */

// A model's place in a sorted column: the best value on its own row or any of
// its setting rows (the column's own direction decides which is best).
function bestValue(row, column) {
  const values = [row.cells[column.key], ...row.children.map((c) => c.cells[column.key])]
    .filter((cell) => cell && cell.sort != null)
    .map((cell) => cell.sort)
  if (!values.length) return null
  return column.better === 'lower' ? Math.min(...values) : Math.max(...values)
}

function sortRows(rows, columns, sort) {
  if (!sort) return rows
  const column = columns.find((c) => c.key === sort.key)
  const name = sort.key === 'model'
  if (!name && !column) return rows
  const sign = sort.dir === 'best' ? 1 : -1
  // A sort orders EVERY model together (Parvathi, 2026-11-03): tracked models no
  // longer stay above the others, they carry a "tracked" tag instead. Only the
  // usual, unsorted order keeps them first, under their own heading.
  return [...rows].sort((a, b) => {
    if (name) return sign * a.label.localeCompare(b.label)
    const va = bestValue(a, column)
    const vb = bestValue(b, column)
    if (va == null || vb == null) return va == null ? (vb == null ? 0 : 1) : -1 // no value: last
    const better = column.better === 'lower' ? va - vb : vb - va
    return sign * better || a.label.localeCompare(b.label)
  })
}

// Every heading is the library's sort button: both arrows when not sorted, one
// when it is. Best first (A-Z for the model name), then worst first (Z-A), then
// a third click resets.
function SortHeader({ id, label, sort, setSort, className, title, rowSpan }) {
  const on = sort?.key === id
  const next = () => setSort(!on ? { key: id, dir: 'best' } : sort.dir === 'best' ? { key: id, dir: 'worst' } : null)
  return (
    <th className={className} title={title} rowSpan={rowSpan} scope="col"
        aria-sort={on ? (sort.dir === 'best' ? 'descending' : 'ascending') : 'none'}>
      <button type="button" className="mib-sort" onClick={next}>
        <span className="mib-sort__label">{label}</span>
        <span className="mib-sort__icon" aria-hidden="true" />
      </button>
    </th>
  )
}

const MODEL_WIDTH = 260
const CHAR_PX = 7.4      // the 12px monospace digits the cells use
const BADGE_PX = 40      // a "new" / ▲ badge after the value
const PAD_PX = 26

// Each column as wide as its longest value (as printed), so nothing is cut off;
// the heading wraps to fit. Both halves of the table use these widths.
function columnWidths(rows, columns) {
  const widths = {}
  for (const c of columns) {
    // At least the longest word of the heading (it wraps between words) plus its arrow.
    const word = Math.max(...c.label.split(/\s+/).map((w) => w.length))
    let px = Math.max(96, PAD_PX + 20 + word * 8)
    for (const row of rows) {
      for (const cells of [row.cells, ...row.children.map((ch) => ch.cells)]) {
        const cell = cells[c.key]
        if (!cell) continue
        const need = PAD_PX + String(cell.display).length * CHAR_PX + (cell.badges?.length ? BADGE_PX : 0)
        if (need > px) px = need
      }
    }
    widths[c.key] = Math.min(Math.ceil(px), 280)
  }
  return widths
}

function Cols({ columns, widths }) {
  return (
    <colgroup>
      <col style={{ width: MODEL_WIDTH }} />
      {columns.map((c) => <col key={c.key} style={{ width: widths[c.key] }} />)}
    </colgroup>
  )
}

// Which columns the table shows (2026-10-28): with a rank beside most scores
// the table doubled in width, so scores, ranks or both. Remembered per browser.
const VIEWS = [
  { key: 'score', label: 'Scores' },
  { key: 'rank', label: 'Ranks' },
  { key: 'both', label: 'Both' },
]
const VIEW_KEY = 'bm-view'
const readView = () => {
  try {
    const v = localStorage.getItem(VIEW_KEY)
    return VIEWS.some((x) => x.key === v) ? v : 'score'
  } catch {
    return 'score'
  }
}
const inView = (column, view) => view === 'both' || (view === 'rank') === (column.metric === 'rank')

function Check({ checked, onChange, children }) {
  return (
    <label className="mib-check">
      <input type="checkbox" className="mib-check__input" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="mib-check__box" aria-hidden="true" />
      <span className="mib-check__text">{children}</span>
    </label>
  )
}

function BenchTable({ data }) {
  const [section, setSection] = useState('all')
  const [view, setViewState] = useState(readView)
  const setView = (v) => {
    setViewState(v)
    try { localStorage.setItem(VIEW_KEY, v) } catch { /* storage blocked: this visit only */ }
  }
  const [sort, setSort] = useState(null) // { key, dir: 'best' | 'worst' } - best first, then worst first, then off
  const [showSettings, setShowSettings] = useState(true)
  const [hideEmpty, setHideEmpty] = useState(true)
  const [collapsed, setCollapsed] = useState({})

  const filled = useMemo(() => {
    const has = new Set()
    for (const row of data.rows) {
      for (const k of Object.keys(row.cells)) has.add(k)
      for (const child of row.children) for (const k of Object.keys(child.cells)) has.add(k)
    }
    return has
  }, [data])

  const sections = data.sections
    .filter((s) => section === 'all' || s.key === section)
    .map((s) => ({
      ...s,
      columns: s.columns.filter((c) => inView(c, view) && (!hideEmpty || filled.has(c.key))),
    }))
    .filter((s) => s.columns.length)
  const emptyColumns = data.sections
    .flatMap((s) => s.columns)
    .filter((c) => inView(c, view) && !filled.has(c.key))
  const columns = sections.flatMap((s) => s.columns)
  const rows = sortRows(data.rows, columns, sort)
  const widths = useMemo(() => columnWidths(data.rows, data.sections.flatMap((s) => s.columns)), [data])
  const width = MODEL_WIDTH + columns.reduce((sum, c) => sum + widths[c.key], 0)

  // The heading sits in its own strip that stays under the header while the
  // page scrolls, and carries the sideways scrollbar; the rows scroll sideways
  // with it. Fixed column widths keep the two lined up exactly.
  const headRef = useRef(null)
  const bodyRef = useRef(null)
  const follow = (from, to) => () => {
    if (from.current && to.current && to.current.scrollLeft !== from.current.scrollLeft) {
      to.current.scrollLeft = from.current.scrollLeft
    }
  }

  const n = data.counts
  return (
    <div className="mb-bm__panel">
      <dl className="tpl-ustats mb-bm__stats">
        {[
          ['Models', n.models + n.registry_models],
          ['Benchmark columns', n.columns],
          ['Values', n.filled_cells],
        ].map(([l, v]) => (
          <div key={l} className={`tpl-ustat${v ? '' : ' is-zero'}`}><dt>{l}</dt><dd>{fmtN(v)}</dd></div>
        ))}
      </dl>
      {/* Rule 7: what each count is counted over. */}
      <p className="tpl-caption">
        Models: {fmtN(n.models)} tracked and {fmtN(n.registry_models)} registry models a source published. Columns: a
        score or a rank on one of {fmtN(n.benchmarks)} benchmarks. Values: cells with a source&apos;s value, setting
        rows included.
      </p>

      <div className="mb-bm__bar">
        <div className="mib-chip-group" role="group" aria-labelledby="bm-sec-label">
          <span className="mib-chip mib-chip--tag" id="bm-sec-label">Section</span>
          {[{ key: 'all', label: 'All sections' }, ...data.sections].map((s) => (
            <button key={s.key} type="button" className="mib-chip mib-chip--sm"
                    aria-pressed={section === s.key} onClick={() => setSection(s.key)}>
              {s.label}
            </button>
          ))}
        </div>
        <div className="mb-bm__sels">
          <fieldset className="mib-segmented mib-segmented--sm">
            <legend className="mib-sr-only">Show scores, ranks or both</legend>
            {VIEWS.map((v) => (
              <label key={v.key} className="mib-segmented__opt"
                     title={v.key === 'rank' ? 'Each board’s own printed rank, where the board gives one' : undefined}>
                <input type="radio" name="bm-view" value={v.key} checked={view === v.key} onChange={() => setView(v.key)} />
                <span>{v.label}</span>
              </label>
            ))}
          </fieldset>
          <Check checked={showSettings} onChange={setShowSettings}>Setting rows</Check>
          <Check checked={hideEmpty} onChange={setHideEmpty}>Hide empty columns</Check>
        </div>
      </div>

      {columns.length === 0 ? (
        <p className="mb-bm__wait">No source has published a value for these columns yet.</p>
      ) : (
        <div className="mb-bm__grid">
          <div className="mb-bm__head" ref={headRef} onScroll={follow(headRef, bodyRef)}>
            <table className="mib-table mb-bm__table" style={{ width }}>
              <Cols columns={columns} widths={widths} />
              <thead>
                <tr>
                  <SortHeader id="model" label="Model" sort={sort} setSort={setSort} className="mb-bm__modelh" rowSpan={2}
                              title="Sort by name: A-Z, then Z-A, then the usual order (tracked models first)" />
                  {sections.map((s) => <th key={s.key} colSpan={s.columns.length} className="mb-bm__sec" scope="colgroup">{s.label}</th>)}
                </tr>
                <tr>
                  {columns.map((c) => (
                    <SortHeader key={c.key} id={c.key} label={c.label} sort={sort} setSort={setSort} className="mb-bm__col is-num"
                                title={`${c.label}${c.benchmark_version ? ` (${c.benchmark_version})` : ''} · ${c.better} is better · updates: ${c.volatility}. `
                                  + (c.setup_note ? `${c.setup_note} ` : '')
                                  + 'Click to sort by value: best first, then worst first, then the usual order. A model sorts '
                                  + 'by its best value on any of its rows; tracked and other models are sorted together.'} />
                  ))}
                </tr>
              </thead>
            </table>
          </div>
          <div className="mb-bm__body" ref={bodyRef} onScroll={follow(bodyRef, headRef)}>
            <table className="mib-table mb-bm__table" style={{ width }}>
              <Cols columns={columns} widths={widths} />
              <tbody>
                {rows.map((row, i) => {
                  const open = showSettings && !collapsed[row.row_id]
                  const firstRegistry = !sort && row.group === 'registry' && rows[i - 1]?.group !== 'registry'
                  return (
                    <Fragment key={row.row_id}>
                      {firstRegistry && (
                        <tr className="mib-table__grouprow">
                          <th scope="rowgroup" colSpan={columns.length + 1}>
                            <span className="mb-bm__grouplabel">
                              Other models (not tracked)
                              <small>registry models, listed here because a source published them</small>
                            </span>
                          </th>
                        </tr>
                      )}
                      <tr className="mb-bm__row">
                        <th scope="row" className="mb-bm__model">
                          {showSettings && row.children.length > 0 && (
                            <button type="button" className="mb-bm__twisty" aria-expanded={open}
                                    aria-label={`${open ? 'Hide' : 'Show'} ${row.label} settings`}
                                    onClick={() => setCollapsed((c) => ({ ...c, [row.row_id]: open }))}>
                              {open ? '▾' : '▸'}
                            </button>
                          )}
                          <span>{row.label}</span>
                          {row.children.length > 0 && <span className="mb-bm__n">{row.children.length}</span>}
                          {sort && row.group === 'tracked' && <Stamp>tracked</Stamp>}
                        </th>
                        {columns.map((c) => <Cell key={c.key} cell={row.cells[c.key]} column={c}
                          dropped={row.dropped?.[c.key]} scoreCell={row.cells[`${c.benchmark}_score`]} />)}
                      </tr>
                      {open && row.children.map((child) => (
                        <tr key={child.row_id} className="mb-bm__row mb-bm__child">
                          <th scope="row" className="mb-bm__model mb-bm__setting">{child.dated ? child.label : `(${child.setting})`}</th>
                          {columns.map((c) => <Cell key={c.key} cell={child.cells[c.key]} column={c}
                            dropped={child.dropped?.[c.key]} scoreCell={child.cells[`${c.benchmark}_score`]} />)}
                        </tr>
                      ))}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {hideEmpty && emptyColumns.length > 0 && (
        <p className="tpl-caption">
          {emptyColumns.length} column{emptyColumns.length === 1 ? ' has' : 's have'} no value from any source yet,
          for any model in this table: {emptyColumns.map((c) => c.label).join(', ')}. An empty column means no source
          we read lists these models there - not a low result.
        </p>
      )}
    </div>
  )
}

/* ── changelog, runs, unmatched, review ──────────────────────────────────── */

// The changelog's filter chips. The server filters the WHOLE changelog (judge
// CHANGE_KINDS) and counts each kind. "Score/Rank changes" are a value that
// moved on the same source; "Moved up/down" is any change with a direction,
// including another source taking the cell over.
const CHANGE_FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'score', label: 'Score changes' },
  { key: 'rank', label: 'Rank changes' },
  { key: 'up', label: 'Moved up ▲' },
  { key: 'down', label: 'Moved down ▼' },
  { key: 'added', label: 'New values' },
  { key: 'removed', label: 'Removed' },
  { key: 'source_changed', label: 'Source switched' },
  { key: 'variant_added', label: 'New rows' },
]

// NEWS-WORTHY (judge NEWS_KINDS): what happened, not just what the board read.
// The numbers in the hints are the server's (contract news rules), never a copy here.
// A chip group of its own since 2026-12-15 (it was a drop-down menu), as on Price changes.
const NEWS_FILTERS = [
  { key: 'news', label: 'All news-worthy', hint: () => 'Debuts, fresh results, movers and drops together' },
  { key: 'debut', label: 'Debuts', hint: (r) => `A model released in the last ${r.debut_days} days showing up on a benchmark` },
  { key: 'fresh', label: 'Fresh results', hint: (r) => `A new value the source itself dates within the last ${r.fresh_days} days` },
  { key: 'mover', label: 'Movers', hint: (r) => `A rank move, or a score moving ${r.mover_points} point or more, on the same release` },
  { key: 'dropped', label: 'Dropped', hint: () => 'A model the benchmark’s own board no longer lists - often retired or withdrawn' },
]
const NEWS_LABEL = { debut: 'debut', fresh: 'fresh', mover: 'mover', dropped: 'dropped' }

function Chips({ id, label, items, filter, counts, rules, onPick }) {
  return (
    <div className="mib-chip-group" role="group" aria-labelledby={id}>
      <span className="mib-chip mib-chip--tag" id={id}>{label}</span>
      {items.map((f) => (
        <button key={f.key} type="button" className="mib-chip mib-chip--sm" aria-pressed={filter === f.key}
                disabled={!counts[f.key]} title={f.hint && rules ? f.hint(rules) : undefined} onClick={() => onPick(f.key)}>
          {f.label}<span className="mib-chip__count">{fmtN(counts[f.key] ?? 0)}</span>
        </button>
      ))}
    </div>
  )
}

// "16 of 30" for a rank, as the board stood when it was read.
const withOutOf = (value, outOf) => (value == null ? '—' : outOf ? `${value} of ${outOf}` : value)

// The Old / New hover in the Changelog: the same facts a table cell's hover
// gives - the value, the source's own text, the source and its tier (2026-10-27).
function sideTitle(e, side) {
  if (!e.old_detail && !e.new_detail) return undefined // e.g. a setting row added: no values
  const value = side === 'old' ? e.old : e.new
  const detail = side === 'old' ? e.old_detail : e.new_detail
  if (value == null || !detail) return side === 'old' ? 'No value before this run.' : 'No value after this run.'
  const lines = [
    detail.printed
      ? `${e.column || ''}: ${value}  (the source printed ${detail.printed})`
      : `${e.column || ''}: ${value}  (as the source printed it)`,
    `Source: ${detail.source_label}${detail.tier ? ` · tier ${detail.tier}, ${detail.tier_label}` : ''}`,
  ]
  if (side === 'new' && e.source_date) lines.push(`Source's date: ${e.source_date}`)
  if (side === 'new') lines.push(`Read: ${fmtWhen(e.changed_at)} (run #${e.run_id})`)
  if (e.type === 'source_changed' && side === 'new') lines.push('Another source took this cell over - the model did not move.')
  return lines.join('\n')
}

function Changelog({ data: all }) {
  const [openRuns, setOpenRuns] = useState({})
  const [filter, setFilter] = useState('all')
  const [filtered, setFiltered] = useState(null)
  // Older runs' changes, loaded a batch at a time ("Load older runs").
  const [older, setOlder] = useState([])
  const [loadingOlder, setLoadingOlder] = useState(false)
  useEffect(() => { setOlder([]) }, [filter, all])
  useEffect(() => {
    if (filter === 'all') return undefined
    let alive = true
    setFiltered(null)
    benchmarksChanges(null, filter)
      .then((d) => { if (alive) setFiltered(d) })
      .catch((e) => { if (alive) setFiltered({ error: e.message }) })
    return () => { alive = false }
  }, [filter, all])
  const data = filter === 'all' ? all : filtered
  if (!all) return <p className="mb-bm__wait">Loading…</p>
  if (all.error) return <p className="mb-bm__error" role="alert">{all.error}</p>
  if (!all.entries.length) return <p className="mb-bm__wait">No changes yet. The first run will add every value it finds.</p>
  const counts = { ...all.counts, all: all.total }
  const pills = (
    <div className="mb-bm__bar">
      <Chips id="bm-ch-every" label="Every change" items={CHANGE_FILTERS} filter={filter} counts={counts} onPick={setFilter} />
      <Chips id="bm-ch-news" label="News-worthy" items={NEWS_FILTERS} filter={filter} counts={counts}
             rules={all.news_rules} onPick={setFilter} />
    </div>
  )
  if (!data) return <div className="mb-bm__panel">{pills}<p className="mb-bm__wait">Loading…</p></div>
  if (data.error) return <div className="mb-bm__panel">{pills}<p className="mb-bm__error" role="alert">{data.error}</p></div>
  const last = older.length ? older[older.length - 1] : data
  const loadOlder = () => {
    setLoadingOlder(true)
    benchmarksChanges(null, filter, last.older_than)
      .then((d) => setOlder((o) => [...o, d]))
      .catch((e) => setOlder((o) => [...o, { entries: [], more: false, error: e.message }]))
      .finally(() => setLoadingOlder(false))
  }
  const byRun = []
  for (const e of [...data.entries, ...older.flatMap((d) => d.entries)]) {
    if (!byRun.length || byRun[byRun.length - 1].run !== e.run_id) byRun.push({ run: e.run_id, items: [] })
    byRun[byRun.length - 1].items.push(e)
  }
  return (
    <div className="mb-bm__panel">
      {pills}
      {byRun.length === 0 && <p className="mb-bm__wait">No changes of this kind yet.</p>}
      <div className="mb-bm__runs">
        {byRun.map(({ run, items }) => {
          const initial = (all.baseline_runs || []).includes(run)
          const open = openRuns[run] ?? (filter !== 'all' || !initial)
          return (
            <details key={run} className="mib-details mb-bm__run" open={open}
                     onToggle={(ev) => { const now = ev.currentTarget.open; if (now !== open) setOpenRuns((o) => ({ ...o, [run]: now })) }}>
              <summary>
                <span className="mib-details__num" aria-hidden="true">#{run}</span>
                <span>
                  Run #{run} · {fmtWhen(items[0].changed_at)} · {items.length} entr{items.length === 1 ? 'y' : 'ies'}
                  {initial ? ' · first import' : ''}
                  <span className="mb-bm__runmeta">{items[0].reason?.replace('_', ' ')}{items[0].actor ? ` · by ${items[0].actor}` : ''}</span>
                </span>
              </summary>
              {open && (
                <div className="mib-details__body">
                  <div className="mib-table-scroll">
                    <table className="mib-table mb-bm__list">
                      <thead><tr><th scope="col">Change</th><th scope="col">Row</th><th scope="col">Column</th><th scope="col" className="is-num">Old</th><th scope="col" className="is-num">New</th><th scope="col">Source</th></tr></thead>
                      <tbody>
                        {items.map((e) => (
                          <tr key={e.id} className={e.needs_review ? 'is-flag' : undefined}>
                            <td>
                              <span className="mb-bm__stamps">
                                <Stamp tone={TYPE_TONE[e.type]}>{e.type.replace('_', ' ')}</Stamp>
                                {e.direction === 'better' && <span className="mb-bm__dir is-better">▲<span className="mib-sr-only"> better</span></span>}
                                {e.direction === 'worse' && <span className="mb-bm__dir is-worse">▼<span className="mib-sr-only"> worse</span></span>}
                                {e.news && <Stamp tone={NEWS_TONE[e.news]}>{NEWS_LABEL[e.news]}</Stamp>}
                              </span>
                            </td>
                            <td>{e.row}</td>
                            <td>{e.column || <span className="mb-bm__dim">{e.note}</span>}
                              {e.column && e.note && <div className="mb-bm__sub">{e.note}</div>}</td>
                            <td className="is-num mb-bm__mono" title={sideTitle(e, 'old')}>{withOutOf(e.old, e.old_out_of)}</td>
                            <td className="is-num mb-bm__mono" title={sideTitle(e, 'new')}>{withOutOf(e.new, e.new_out_of)}</td>
                            <td className="mb-bm__dim">{e.new_detail?.source_label || e.old_detail?.source_label || ''}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </details>
          )
        })}
      </div>
      {last.error && <p className="mb-bm__error" role="alert">{last.error}</p>}
      {last.more && (
        <div className="mib-showmore">
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={loadOlder} disabled={loadingOlder}>
            {loadingOlder ? 'Loading…' : 'Load older runs'}
          </button>
        </div>
      )}
    </div>
  )
}

function Runs({ data, onView }) {
  // Older runs, loaded a batch at a time ("Show older runs").
  const [older, setOlder] = useState([])
  const [loadingOlder, setLoadingOlder] = useState(false)
  const [olderError, setOlderError] = useState(null)
  useEffect(() => { setOlder([]); setOlderError(null) }, [data])
  if (!data) return <p className="mb-bm__wait">Loading…</p>
  if (data.error) return <p className="mb-bm__error" role="alert">{data.error}</p>
  if (!data.runs.length) return <p className="mb-bm__wait">No runs yet.</p>
  const all = [...data.runs, ...older.flatMap((d) => d.runs)]
  const more = older.length ? older[older.length - 1].more : data.more
  const loadOlder = () => {
    setLoadingOlder(true); setOlderError(null)
    benchmarksRuns(all[all.length - 1].id)
      .then((d) => setOlder((o) => [...o, d]))
      .catch((e) => setOlderError(e.message))
      .finally(() => setLoadingOlder(false))
  }
  return (
    <div className="mb-bm__panel">
      <div className="mib-table-scroll">
        <table className="mib-table mb-bm__list">
          <thead>
            <tr>
              <th scope="col">Run</th><th scope="col">Started</th><th scope="col">Trigger</th><th scope="col">Status</th>
              <th scope="col">Sources</th><th scope="col" className="is-num">Cells</th><th scope="col" className="is-num">Changes</th>
              <th scope="col"><span className="mib-sr-only">Log</span></th>
            </tr>
          </thead>
          <tbody>
            {all.map((r) => {
              const sources = Object.entries(r.sources || {})
              const ok = sources.filter(([, s]) => s.status === 'OK').length
              return (
                <tr key={r.id}>
                  <td className="mb-bm__mono"><span className="mb-bm__stamps">#{r.id}{r.dry_run && <Stamp>dry run</Stamp>}</span></td>
                  <td className="mb-bm__nowrap">{fmtWhen(r.started_at)}</td>
                  <td className="mb-bm__dim">{r.trigger.replace('_', ' ')}{r.scope !== 'all' && ` · ${r.scope}`}</td>
                  <td><Stamp tone={STATUS_TONE[r.status]}>{r.status.replace('_', ' ')}</Stamp></td>
                  <td title={sources.map(([k, s]) => `${k}: ${s.status}${s.errors?.length ? ` - ${s.errors[0]}` : ''}`).join('\n')}>
                    {sources.length ? `${ok} of ${sources.length} read` : '—'}
                  </td>
                  <td className="is-num mb-bm__mono">{fmtN(r.totals?.cells)}</td>
                  <td className="is-num mb-bm__mono">{fmtN(r.totals?.changes)}</td>
                  <td><button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={() => onView(r.id)}
                              aria-label={`Show the log of run #${r.id}`}>Log</button></td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {olderError && <p className="mb-bm__error" role="alert">{olderError}</p>}
      {more && (
        <div className="mib-showmore">
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={loadOlder} disabled={loadingOlder}>
            {loadingOlder ? 'Loading…' : 'Show older runs'}
          </button>
        </div>
      )}
    </div>
  )
}

const ACTION_LABEL = { alias: 'Same model as', new_row: 'Added as new row', ignore: 'Ignored' }

function UnmatchedRow({ group, onDone }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const act = async (action, target = null) => {
    setBusy(true); setError(null)
    try {
      await decideBenchmarkName({ key: group.key, name: group.name, action, target })
      onDone()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <tr>
      <td>
        <strong>{group.name}</strong>
        {group.similar_to.length > 0 && (
          <div className="mb-bm__sub">looks like: {group.similar_to.map((t) => t.name).join(' · ')}</div>
        )}
        {group.raw_names.some((n) => n !== group.name) && (
          <div className="mb-bm__sub">as written: {group.raw_names.join(' · ')}</div>
        )}
      </td>
      <td>{group.sources.length} · <span className="mb-bm__dim">{group.sources.join(', ')}</span></td>
      <td className="mb-bm__dim">{group.reasons.map((r) => r.replaceAll('_', ' ')).join(', ')}</td>
      <td>
        {group.decidable ? (
          <div className="mb-bm__decide">
            {group.similar_to.map((t) => (
              <button key={t.id} type="button" className="mib-btn mib-btn--secondary mib-btn--sm" disabled={busy}
                      title={t.id} onClick={() => act('alias', t.id)}>
                Same model as {t.name}
              </button>
            ))}
            <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" disabled={busy} onClick={() => act('ignore')}>Ignore</button>
          </div>
        ) : <span className="mb-bm__dim">a setting word for a known model - see Review</span>}
        {error && <div className="mb-bm__error" role="alert">{error}</div>}
      </td>
    </tr>
  )
}

function Unmatched({ data, onChanged }) {
  if (!data) return <p className="mb-bm__wait">Loading…</p>
  if (data.error) return <p className="mb-bm__error" role="alert">{data.error}</p>
  const names = Object.fromEntries((data.targets || []).map((t) => [t.id, t.name]))
  const undo = async (key) => { await undoBenchmarkName(key); onChanged() }
  return (
    <div className="mb-bm__panel">
      <p className="mb-bm__prose">
        Only models in the registry are considered. Registry and tracked models are matched exactly; listed here
        are names that look almost the same as a registry name (same numbers, only words like &quot;Claude&quot; or
        &quot;Instruct&quot; differ) - confirm with <b>Same model as</b> or Ignore - and known models whose setting or
        date the run could not read (add the word to <code>contract/benchmarks/settings_vocabulary.yaml</code>).
        Names of models that are not in the registry are not listed (each run&apos;s log counts them). Earlier
        decisions stay below and can be undone.
      </p>
      {data.groups.length === 0 ? <p className="mb-bm__wait">Nothing unmatched.</p> : (
        <div className="mib-table-scroll">
          <table className="mib-table mb-bm__list">
            <thead><tr><th scope="col">Name</th><th scope="col">Sources</th><th scope="col">Why</th><th scope="col">Decide</th></tr></thead>
            <tbody>
              {data.groups.map((g) => <UnmatchedRow key={g.key} group={g} onDone={onChanged} />)}
            </tbody>
          </table>
        </div>
      )}
      {data.decisions.length > 0 && (
        <div className="mb-bm__decisions">
          <h3 className="mb-bm__h3">Decisions <span className="mb-bm__dim">{data.decisions.length}</span></h3>
          <div className="mib-table-scroll">
            <table className="mib-table mb-bm__list">
              <thead><tr><th scope="col">Name</th><th scope="col">Decision</th><th scope="col">When</th><th scope="col"><span className="mib-sr-only">Undo</span></th></tr></thead>
              <tbody>
                {data.decisions.map((d) => (
                  <tr key={d.key}>
                    <td>{d.name}</td>
                    <td>{ACTION_LABEL[d.action]}{d.action === 'alias' && <> <b>{names[d.target] || d.target}</b></>}</td>
                    <td className="mb-bm__dim mb-bm__nowrap">{fmtWhen(d.at)}</td>
                    <td><button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={() => undo(d.key)}
                                aria-label={`Undo the decision on ${d.name}`}>Undo</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function Review({ data }) {
  if (!data) return <p className="mb-bm__wait">Loading…</p>
  if (data.error) return <p className="mb-bm__error" role="alert">{data.error}</p>
  if (!data.items.length) return <p className="mb-bm__wait">No open review items.</p>
  return (
    <div className="mb-bm__panel">
      <p className="mb-bm__prose">Flags from the checks. Each value stays published; resolving them (accept, override,
        suppress) comes with the admin edits in phase 2.</p>
      <div className="mib-table-scroll">
        <table className="mib-table mb-bm__list">
          <thead><tr><th scope="col">Check</th><th scope="col">Source</th><th scope="col">Row</th><th scope="col">Message</th><th scope="col">Run</th></tr></thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={i.id}>
                <td><Stamp>{i.check.replaceAll('_', ' ')}</Stamp></td>
                <td className="mb-bm__dim">{i.source || '—'}</td>
                <td>{i.row || '—'}{i.column ? <span className="mb-bm__dim"> · {i.column}</span> : null}</td>
                <td>{i.message}</td>
                <td className="mb-bm__dim mb-bm__mono">#{i.run_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// sources.yaml records "Not stated on the page." when a page gives no licence:
// a note for us, not for the reader, so only a real licence is shown (2026-10-27).
const hasLicense = (license) => Boolean(license) && !/^not stated/i.test(license)

// The tiers, in the words sources.yaml and the server use (2026-10-27).
function TierBadge({ tier }) {
  return tier ? <Stamp tone={TIER_TONE[tier]}>Tier {tier}</Stamp> : null
}

function Sources({ sources }) {
  const order = { enabled: 0, disabled: 1 }
  const list = [...sources].sort(
    (a, b) => order[a.state] - order[b.state] || (a.tier ?? 9) - (b.tier ?? 9)
      || b.priority - a.priority || a.label.localeCompare(b.label),
  )
  const tiers = [...new Map(list.filter((s) => s.tier).map((s) => [s.tier, s.tier_label])).entries()].sort()
  const count = (tier) => list.filter((s) => s.tier === tier).length
  return (
    <div className="mb-bm__panel">
      <p className="mb-bm__prose">
        Every page a run reads, hardcoded in <code>contract/benchmarks/sources.yaml</code>. A run asks only these
        pages (and each site&apos;s robots.txt); no other site is searched or visited. Each source is fetched once per run.
      </p>
      <ul className="mb-bm__tiers">
        {tiers.map(([tier, label]) => (
          <li key={tier}><TierBadge tier={tier} /> {label} · {count(tier)} source{count(tier) === 1 ? '' : 's'}</li>
        ))}
        {!tiers.some(([t]) => t === 3) && (
          <li><TierBadge tier={3} /> another third party · none used now</li>
        )}
      </ul>
      <p className="tpl-caption">
        A cell shows the highest tier that has a value for it. A lower tier fills a cell only when no higher tier
        has one, and its value is still listed in the cell&apos;s hover when a higher tier is shown.
      </p>
      <div className="mib-table-scroll">
        <table className="mib-table mb-bm__list mb-bm__sources">
          <thead><tr><th scope="col">Source</th><th scope="col">Tier</th><th scope="col">Fills</th><th scope="col">Fetched by</th><th scope="col">Read as</th><th scope="col">Last run</th></tr></thead>
          <tbody>
            {list.map((s) => (
              <tr key={s.key}>
                <td>
                  <a className="mb-bm__srclink" href={s.url} target="_blank" rel="noreferrer noopener nofollow">{s.label}</a>
                  <div className="mb-bm__sub mb-bm__url">{s.url}</div>
                  <span className="mb-bm__stamps">
                    <Stamp tone={s.state === 'enabled' ? 'launch' : 'retiring'}>{s.state}</Stamp>
                    {s.in_table && <Stamp tone="launch">in the table</Stamp>}
                  </span>
                  {s.why && <div className="mb-bm__sub">{s.why}</div>}
                  {s.attribution && (
                    <div className="mb-bm__sub">{s.attribution}{hasLicense(s.license) ? ` · ${s.license}` : ''}</div>
                  )}
                </td>
                <td>
                  <TierBadge tier={s.tier} />
                  <div>{s.tier_label}</div>
                  {s.tier_note && <div className="mb-bm__sub">{s.tier_note}</div>}
                  <div className="mb-bm__sub">priority {s.priority} within the tier</div>
                </td>
                <td>{s.fills.length ? s.fills.join(', ') : <span className="mb-bm__dim">—</span>}</td>
                <td>{s.fetcher}
                  <div className="mb-bm__sub">{s.kind}</div></td>
                <td>{s.readers.join(', ') || '—'}</td>
                <td>
                  {s.last ? (
                    <>
                      <div>run #{s.last.run_id} · {s.last.status}{s.last.http_status ? ` · HTTP ${s.last.http_status}` : ''}</div>
                      <div className="mb-bm__sub">{s.last.rows ?? 0} rows read · {s.last.matched ?? 0} models matched · {s.last.values ?? 0} values</div>
                      {s.last.error && <div className="mb-bm__error">{s.last.error}</div>}
                    </>
                  ) : <span className="mb-bm__dim">not read yet</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/* ── the page ────────────────────────────────────────────────────────────── */

function Masthead({ table }) {
  const n = table?.counts
  const last = table?.last_run
  return (
    <section className="tpl-mx tpl-mx--bench" aria-labelledby="h1-bm">
      <div className="tpl-mx__inner">
        <div className="tpl-mx__main">
          <nav className="mib-breadcrumb" aria-label="Breadcrumb">
            <ol>
              <li>Signed in</li>
              <li aria-current="page">Benchmarks</li>
            </ol>
          </nav>
          <h1 className="tpl-mx__title" id="h1-bm">Benchmark <span className="mib-underline mib-underline--ink">results</span></h1>
          <p className="tpl-mx__meta">
            {n && <>{fmtN(n.models + n.registry_models)} models · {fmtN(n.columns)} columns · {fmtN(n.filled_cells)} values · </>}
            public leaderboards, as printed · signed-in page
          </p>
          <p className="tpl-mx__lead">
            Published results for the {n ? fmtN(n.models) : 'tracked'} tracked text models
            {n ? ` and ${fmtN(n.registry_models)} other models (text, image, video and speech)` : ''}, from public
            leaderboards. Each cell shows the most trusted source&apos;s value: <span className="mib-highlight">the
            benchmark&apos;s own leaderboard first</span>. Scores are percentages to two decimals; ratings and ranks are as
            the board prints them. Hover a value for its source, the source&apos;s own text and the date.
          </p>
        </div>
        <aside className="tpl-mx__margin" aria-label="Notes">
          <Plate svg={ledgerArt} tone="t2" small num="Plate 1" caption="The ledger. Each source's value, as it printed it." />
          <p className="mib-note mib-note--left">
            <span className="mib-note__label">Last published run</span>
            {last
              ? <>Run #{last.id}, {last.status}, {fmtWhen(last.finished_at || last.started_at)}{n ? ` · ${fmtN(n.setting_rows)} setting rows` : ''}. Sources and their attribution are on the Sources tab.</>
              : table ? 'No run has been published yet.' : 'Reading…'}
          </p>
          <p className="mib-note">
            <span className="mib-note__label">Elsewhere</span>
            {BENCH_LINKS.map((l, i) => (
              <Fragment key={l.to}>{i > 0 && ' · '}<Link to={l.to} title={l.title}>{l.label}</Link></Fragment>
            ))}
          </p>
        </aside>
      </div>
    </section>
  )
}

export default function Benchmarks() {
  useHead(PRIVATE.benchmarks)
  const [tab, setTab] = useState('table')
  const [refreshKey, setRefreshKey] = useState(0)
  const [viewRun, setViewRun] = useState(null)
  const { table, error, extra } = useBenchData(tab, refreshKey)
  const refresh = useCallback(() => setRefreshKey((k) => k + 1), [])
  const move = (e, i) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const [id] = TABS[(i + step + TABS.length) % TABS.length]
    setTab(id)
    document.getElementById(`bm-t-${id}`)?.focus()
  }

  if (error) {
    return (
      <div className="mb-bm">
        <Masthead table={null} />
        <div className="tpl-wrap">
          <p className="mb-bm__error mb-bm__fail" role="alert">
            {error instanceof BoardUnreadable ? <><b>The board cannot be read.</b> {error.message}</> : error.message}
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="mb-bm">
      <Masthead table={table} />
      <div className="tpl-wrap">
        <section className="tpl-sec" aria-labelledby="h-bm-1" id="bm-run">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="Run" />
              <h2 className="tpl-h2" id="h-bm-1">Fetch every source once</h2>
            </header>
          </div>
          <RunPanel onFinished={refresh} viewRun={viewRun} clearView={() => setViewRun(null)}
                    savedPages={table?.counts.saved_pages ?? 0} />
        </section>

        <section className="tpl-sec" aria-labelledby="h-bm-2">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={2} label="The board" />
              <h2 className="tpl-h2" id="h-bm-2">Every value, and how each got there</h2>
            </header>
          </div>
          <div className="mib-tabs">
            <div className="mib-tabs__list" role="tablist" aria-label="Benchmarks views">
              {TABS.map(([id, label], i) => (
                <button key={id} type="button" role="tab" className="mib-tab" id={`bm-t-${id}`}
                        aria-selected={tab === id} aria-controls="bm-panel" tabIndex={tab === id ? 0 : -1}
                        onClick={() => setTab(id)} onKeyDown={(e) => move(e, i)}>
                  <span className="mib-tab__label">{label}</span>
                </button>
              ))}
            </div>
            <div className="mib-tabs__panel mb-bm__tabpanel" role="tabpanel" id="bm-panel" aria-labelledby={`bm-t-${tab}`}>
              {tab === 'table' && (table ? <BenchTable data={table} /> : <p className="mb-bm__wait">Loading…</p>)}
              {tab === 'changes' && <Changelog data={extra.changes} />}
              {tab === 'runs' && <Runs data={extra.runs} onView={(id) => {
                setViewRun(id)
                document.getElementById('bm-run')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }} />}
              {tab === 'unmatched' && <Unmatched data={extra.unmatched} onChanged={refresh} />}
              {tab === 'review' && <Review data={extra.review} />}
              {tab === 'sources' && (table ? <Sources sources={table.sources} /> : <p className="mb-bm__wait">Loading…</p>)}
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}

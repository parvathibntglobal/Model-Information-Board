import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { evidenceFeed, evidenceOverview, evidenceRecent, evidenceSummary, feedModels, modelCatalog } from '../api'
import { evidencePath, modelPagePath } from '../catalog/format'
import { IconSearch } from '../components/Icons'
import { Plate } from '../design/kit/Art'
import shelfArt from '../design/art/models-shelf.svg.html?raw'
import { Posted, SourceLine } from '../evidence/parts'
import { useFollowed } from '../follow/follow'
import { useHead } from '../seo/head'
import { evidenceHead } from '../seo/pages'
// The shared source line's own rules (evidence/parts.jsx SourceLine: the embed
// button, the embed and the dim lines), as on an assistant's page.
import '../styles/evidence.css'
import '../design/evidence.css'

/**
 * THE EVIDENCE FEED (2026-10-21, PROPOSED): every report behind a model's
 * counts, in our own words, newest first, each with its source below it.
 * On the team's library since 2026-12-15 (T07, "the research ledger").
 *
 *   /evidence                  the newest reports across every model, beside
 *                              the list of models (the board's own; T07 has
 *                              no index)
 *   /evidence/<vendor>/<model> its feed; ?section=&slug= narrows it to one job,
 *                              capability or metric, ?category= to one area,
 *                              ?polarity= to one side, ?tab=summary opens the
 *                              approved summary
 *
 * THE LIST IS THE COUNT'S OWN POPULATION (judge/feed/items.py). Every count on
 * the Models pages links here narrowed the way it was counted, so "3 negative"
 * opens three reports - and the intro repeats the numbers in both units the
 * site uses (reports, and Compare's entries) so a reader finds the one they
 * clicked.
 *
 * T07'S DRAWERS ARE THE TWO LISTS, NOT THE AREAS. T07 files every report in
 * one drawer per area; here a report about two areas sits in both and the API
 * lists one population at a time, so eight drawers would print most reports
 * twice. The area cards narrow the ledger instead (T07's "Read these
 * reports"), and the two drawers are T07's print and pencil: written up, then
 * not written up yet. A pencil entry carries NO WORDS - T07 shows the
 * engineer's own there, and this feed renders no quote (evidence/parts.jsx) -
 * only its side, its date and its source.
 *
 * LIVE: page 1 is asked for again every five minutes and when the tab regains
 * focus. New reports are announced above the list, never inserted under the
 * reader's eyes.
 */

const POLARITIES = ['positive', 'negative', 'neutral']
const REFRESH_MS = 5 * 60 * 1000
// How much the glance draws (GET /feed/overview asks for both; no default there).
const OVERVIEW_WEEKS = 26
const OVERVIEW_TOPICS = 12
// A topic says whether it is a job or a capability: "Coding" can be both (2026-12-01).
const KIND = { best_for: 'job', capability: 'capability', metric: 'metric' }
const PLATFORM_NAME = { reddit: 'Reddit', x: 'X' }
const MONTH_LETTER = 'JFMAMJJASOND'

const plural = (n, one, many = `${one}s`) => `${Number(n).toLocaleString('en-GB')} ${n === 1 ? one : many}`
const num = (n) => Number(n).toLocaleString('en-GB')
const cap = (s) => s[0].toUpperCase() + s.slice(1)
const pad2 = (i) => String(i + 1).padStart(2, '0')
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : null)

// A report's side as T07's stamp: the extractor's label, never ours. `both`
// said it worked and that it failed: "mixed". An unknown label says so rather
// than borrowing a side (rule 12).
const STAMP = {
  positive: ['mib-stamp mib-stamp--working mib-stamp--sm', '▲', 'Positive'],
  negative: ['mib-stamp mib-stamp--problems mib-stamp--sm', '▼', 'Negative'],
  both: ['mib-stamp mib-stamp--mixed mib-stamp--sm', '◆', 'Mixed'],
  neutral: ['mib-stamp mib-stamp--neutral mib-stamp--sm', '–', 'Neutral'],
}
const UNLABELLED = ['mib-stamp mib-stamp--neutral mib-stamp--sm', '○', 'Unlabelled']
const CHIP_GLYPH = { positive: '▲', negative: '▼', neutral: '–' }

/**
 * Negative | said both | neutral | positive, each segment its share of the
 * reports (T07's tribar). A report that said both is in the positive AND the
 * negative count, so it is drawn once, as its own segment, and the legend
 * gives the three counts as the API counts them. No reports draws no bar: the
 * empty rule and its words, never a bar of zero (rule 4).
 */
function TriBar({ split, total }) {
  if (!total) {
    return (
      <div className="mib-tribar mib-tribar--sm mib-tribar--empty">
        <div className="mib-tribar__bar" aria-hidden="true" />
        <p className="mib-tribar__empty">No reports filed here</p>
      </div>
    )
  }
  return (
    <div className="mib-tribar mib-tribar--sm">
      <div className="mib-tribar__bar" role="img"
           aria-label={`${split.positive} positive, ${split.negative} negative, ${split.neutral} neutral${split.both ? `, ${split.both} of them said both` : ''}`}>
        <span className="mib-tribar__seg mib-tribar__seg--working" style={{ '--_v': split.positive - split.both }} />
        <span className="mib-tribar__seg mib-tribar__seg--mixed" style={{ '--_v': split.both }} />
        <span className="mib-tribar__seg mib-tribar__seg--problems" style={{ '--_v': split.negative - split.both }} />
        <span className="mib-tribar__seg mib-tribar__seg--neutral" style={{ '--_v': split.neutral }} />
      </div>
      <ul className="mib-tribar__legend" aria-hidden="true">
        <li className="mib-tribar__key mib-tribar__key--working"><span className="mib-tribar__glyph">▲</span><b>{split.positive}</b> positive</li>
        <li className="mib-tribar__key mib-tribar__key--problems"><span className="mib-tribar__glyph">▼</span><b>{split.negative}</b> negative</li>
        <li className="mib-tribar__key mib-tribar__key--neutral"><span className="mib-tribar__glyph">–</span><b>{split.neutral}</b> neutral</li>
        {split.both > 0 && <li className="mib-tribar__key mib-tribar__key--mixed"><span className="mib-tribar__glyph">◆</span><b>{split.both}</b> said both</li>}
      </ul>
    </div>
  )
}

/**
 * Reports per week, as T07's histogram (T07 draws months; the API counts
 * weeks, and a week does not split into months, so the columns stay weeks,
 * lettered at the first week of each month). Weeks before the first report
 * are left off. The busiest week is the dark column; a table says every week.
 */
function WeekHist({ weeks }) {
  const first = weeks.findIndex((w) => w.reports > 0)
  const shown = first < 0 ? [] : weeks.slice(first)
  if (!shown.length) return <p className="mib-kpi__sub">no dated reports</p>
  const top = Math.max(...shown.map((w) => w.reports))
  const peak = shown.findIndex((w) => w.reports === top)
  const month = (w) => new Date(w.week).getUTCMonth()
  const bw = 220 / shown.length
  const cw = Math.max(1, Math.min(20.4, bw - 2))
  return (
    <>
      <svg className="tpl-hist" viewBox="0 0 220 70" role="img"
           aria-label={`Reports by week, ${shown.length} weeks from ${fmtDay(shown[0].week)}; busiest the week of ${fmtDay(shown[peak].week)}, ${plural(top, 'report')}.`}>
        {shown.map((w, i) => {
          const h = w.reports ? Math.max(1.5, (w.reports / top) * 48) : 0
          const letter = i === 0 || month(shown[i - 1]) !== month(w)
          return (
            <g key={w.week}>
              {h > 0 && (
                <rect x={(i * bw + (bw - cw) / 2).toFixed(1)} y={(56 - h).toFixed(1)} width={cw.toFixed(1)} height={h.toFixed(1)} rx="1"
                      className={i === peak ? 'is-peak' : undefined}>
                  <title>{`Week of ${fmtDay(w.week)}: ${plural(w.reports, 'report')}`}</title>
                </rect>
              )}
              {letter && <text x={(i * bw + bw / 2).toFixed(1)} y="68" textAnchor="middle">{MONTH_LETTER[month(w)]}</text>}
            </g>
          )
        })}
      </svg>
      <table className="mib-sr-only">
        <caption>Reports by week</caption>
        <tbody>
          {shown.map((w) => <tr key={w.week}><th scope="row">Week of {fmtDay(w.week)}</th><td>{w.reports}</td></tr>)}
        </tbody>
      </table>
      <p className="mib-kpi__sub">busiest week: <b>{fmtDay(shown[peak].week)}, {plural(top, 'report')}</b></p>
    </>
  )
}

/**
 * Reports per platform, as T07's source bars, in one ink (#704 review, point
 * 4: a hue per platform read as a side beside the polarity bar). Past the
 * sixth, platforms fold into "Other".
 */
function SrcBars({ platforms, total }) {
  const MAX = 6
  const main = platforms.slice(0, platforms.length > MAX ? MAX - 1 : MAX)
  const rest = platforms.slice(main.length)
  const rows = rest.length
    ? [...main, { source: 'other', name: `Other (${rest.length})`, reports: rest.reduce((n, p) => n + p.reports, 0),
      listed_without_text: rest.reduce((n, p) => n + p.listed_without_text, 0) }]
    : main
  const top = Math.max(1, ...rows.map((p) => p.reports))
  const textless = rows.reduce((n, p) => n + p.listed_without_text, 0)
  return (
    <>
      <ol className="tpl-srcbars" aria-label="Reports by where they were written">
        {rows.map((p) => (
          <li key={p.source} title={`${p.name}: ${plural(p.reports, 'report')}`}>
            <span className="tpl-srcbars__name">{p.name}</span>
            <span className="tpl-srcbars__bar" style={{ '--_v': (p.reports / top).toFixed(3) }} aria-hidden="true" />
            <span className="tpl-srcbars__v">{num(p.reports)}</span>
          </li>
        ))}
      </ol>
      <p className="mib-kpi__sub">{plural(total, 'report')} in all</p>
      {textless > 0 && (
        <p className="mib-kpi__sub">{num(textless)} listed without their text: those sources&rsquo; terms do not let the feed show it</p>
      )}
    </>
  )
}

/** T07's four figures: who wrote, when, where, and how many are written up. */
function Kpis({ o }) {
  const share = o.reports ? Math.round((100 * o.paraphrased) / o.reports) : 0
  const pencil = o.reports - o.paraphrased
  return (
    <div className="mib-kpis tpl-evkpis" role="group" aria-label="Evidence overview">
      <div className="mib-kpi tpl-evkpi">
        <p className="mib-kpi__label">Engineers reporting</p>
        <p className="mib-kpi__value">{num(o.voices)}<span className="mib-kpi__unit">{o.voices === 1 ? 'person' : 'people'}</span></p>
        <p className="mib-kpi__sub">in {plural(o.reports, 'report')}</p>
        <TriBar split={o.split} total={o.reports} />
      </div>
      <div className="mib-kpi tpl-evkpi">
        <p className="mib-kpi__label">When</p>
        <p className="mib-kpi__value tpl-evkpi__range">{fmtDay(o.first_posted) || '—'} – {fmtDay(o.last_posted) || '—'}</p>
        <WeekHist weeks={o.weeks} />
        {/* BEFORE THE WEEKS SHOWN, SAID (#704 review, point 2): the columns
            cover the last weeks only, so the reports before them are counted here. */}
        {o.earlier > 0 && <p className="mib-kpi__sub">{plural(o.earlier, 'earlier report')}, before the weeks shown</p>}
        {o.undated > 0 && <p className="mib-kpi__sub">{plural(o.undated, 'report')} with no recorded date</p>}
      </div>
      <div className="mib-kpi tpl-evkpi">
        <p className="mib-kpi__label">Where it was written</p>
        <SrcBars platforms={o.platforms} total={o.reports} />
      </div>
      {/* "WRITTEN UP", NOT "CHECKED IN CODE" (#704 review, point 1): every
          report's excerpts are checked, written up or not; this counts the
          written ones. The list says what code checks - CLAUDE.md rule 2's
          evidence-feed entry - and what it does not. */}
      <div className="mib-kpi tpl-evkpi">
        <p className="mib-kpi__label">Written up</p>
        <p className="mib-kpi__value">{num(o.paraphrased)}<span className="mib-kpi__unit">of {num(o.reports)}</span></p>
        <p className="mib-kpi__sub">in our own words so far ({share}%)</p>
        {pencil > 0 && (
          <p className="tpl-evkpi__note">
            <span className="mib-evidence mib-evidence--claim">
              <span className="mib-evidence__glyph" aria-hidden="true">✎</span>
              <span className="mib-evidence__text">The other {num(pencil)} are listed in pencil, with their source, until they are written up</span>
            </span>
          </p>
        )}
        <details className="mb-ev__how">
          <summary>What code checks, and what it does not</summary>
          <ul>
            <li>Each excerpt is copied from the post and must match it character for character, or it is not stored.</li>
            {/* The limit comes from the feed's config with the counts (judge/app.py
                adds `checks`); without it the sentence names no number (rule 12). */}
            <li>{o.checks?.max_copied_words != null
              ? `A paraphrase may share no run of more than ${o.checks.max_copied_words} words with those excerpts.`
              : 'A paraphrase may not copy a long run of words from those excerpts.'}</li>
            <li>Every number written in digits must appear in the excerpts; no link and no @, u/ or r/ handle.</li>
            <li>Not checked: number words such as &ldquo;one&rdquo; or &ldquo;half&rdquo;, a community named without r/, and whether the
              paraphrase is faithful - which is why every report links its source.</li>
            <li>Positive, negative and neutral are how the report was phrased, read by the extractor - not whether it was right.</li>
          </ul>
        </details>
      </div>
    </div>
  )
}

/**
 * THE AREAS: Compare's eight categories as T07's index cards. "Read these
 * reports" narrows the ledger to the area; a sub-topic chip narrows it to one
 * job or capability. An area nobody reported on keeps its card and says so.
 */
function Areas({ o, area, onArea, onTopic }) {
  return (
    <section className="tpl-areas" aria-labelledby="ev-areas-h">
      <div className="tpl-areas__head">
        <h2 className="tpl-h2" id="ev-areas-h">What engineers reported about</h2>
        <p className="tpl-areas__how">A report about several areas is counted in each. Pick an area to read its reports.</p>
      </div>
      <ol className="tpl-areacards">
        {o.categories.map((c, i) => (
          <li key={c.key} className="tpl-areacard">
            <p className="tpl-areacard__no">{pad2(i)}</p>
            <h3 className="tpl-areacard__title" id={`ev-ar-${c.key}`}>{c.name}</h3>
            <p className="tpl-areacard__count">
              {c.reports ? <><b>{num(c.reports)}</b> {c.reports === 1 ? 'report' : 'reports'}</> : 'no reports'}
            </p>
            <TriBar split={c.split} total={c.reports} />
            {c.topics.length > 0 && (
              <ul className="tpl-areacard__subs" aria-label="Topics">
                {c.topics.slice(0, 3).map((t) => (
                  <li key={`${t.section}:${t.slug}`}>
                    <button type="button" className="mib-chip mib-chip--sm mib-chip--tag" onClick={() => onTopic(c.key, t)}
                            title={`${plural(t.reports, 'report')} on ${t.name} (${KIND[t.section] || t.section})`}>
                      {t.name}<span className="mib-chip__count">{t.reports}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {c.reports > 0 && (
              <button type="button" className="tpl-areacard__pick" aria-pressed={area === c.key} aria-describedby={`ev-ar-${c.key}`}
                      onClick={() => onArea(area === c.key ? null : c.key)}>
                <span className="tpl-areacard__off">Read these reports</span>
                <span className="tpl-areacard__on">✓ Reading these</span>
              </button>
            )}
          </li>
        ))}
      </ol>
      {o.unfiled > 0 && (
        <p className="tpl-caption">{plural(o.unfiled, 'report')} filed under none of these areas; every report lists them.</p>
      )}
    </section>
  )
}

/**
 * One report as T07's ledger entry: its side as a stamp, our paraphrase in
 * print (or, not written up yet, the pencil stamp and no words), the topics it
 * was filed under, and where and when it was posted with its source. `onTag`
 * makes each topic open its own reports; `model` names the model in the
 * stream; `no` is a footnote number in the summary's list.
 */
function Entry({ item, id, onTag, model, no }) {
  const [cls, mark, word] = STAMP[item.polarity] || UNLABELLED
  const where = item.source?.kind === 'withheld' ? null : PLATFORM_NAME[item.source?.platform] || item.source?.platform
  const tags = item.tags || []
  // "Read it at its source" only when there is one to read: a withheld or
  // unresolved source says why on its own line beside it.
  const readable = item.source?.kind === 'link' || item.source?.kind === 'embed'
  return (
    <li className="tpl-entry" id={id}>
      <div className="tpl-entry__id">
        {no != null && <span className="tpl-entry__no">{no}</span>}
        <span className={item.paraphrase ? cls : `${cls} mib-stamp--flat`}>
          <span className="mib-stamp__glyph" aria-hidden="true">{mark}</span>{word}
        </span>
      </div>
      <div className="tpl-entry__main">
        {model && <Link className="mb-ev__model" to={evidencePath(model.canonical || model.key)}>{model.label}</Link>}
        {item.paraphrase
          ? <p className="tpl-entry__text">{item.paraphrase}</p>
          : <p className="tpl-entry__raw"><span className="tpl-entry__rawlabel">{readable ? 'Not written up yet · read it at its source' : 'Not written up yet'}</span></p>}
        {tags.length > 0 && (
          <ul className="tpl-entry__topics" aria-label="Topics">
            {tags.map((t) => (
              <li key={`${t.section}:${t.slug}`}>
                {onTag ? (
                  <button type="button" className="mib-chip mib-chip--sm mib-chip--tag" onClick={() => onTag(t)}
                          title={`Every report on ${t.name || t.slug}`}>{t.name || t.slug}</button>
                ) : <span className="mib-chip mib-chip--sm mib-chip--tag">{t.name || t.slug}</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="tpl-entry__src">
        {where && <span className="tpl-srcchip">{where}</span>}
        <span className="tpl-entry__age"><Posted at={item.posted_at} /></span>
        <SourceLine source={item.source} />
      </div>
    </li>
  )
}

/**
 * THE STREAM (feat/models-pages, 2026-11-30, anooj: "repurpose" /evidence as
 * one stream of the newest reports across every model, beside the list of
 * models). The same items as each model's own feed (judge/feed/items.py
 * `recent`), each under the model it is about. A report with no recorded date
 * has no place in a newest-first stream: the page counts those and says each
 * model's own feed lists them (rule 6).
 */
function Stream() {
  const [state, setState] = useState({ d: null, items: [], page: 1, err: null, loading: true })
  // WRITTEN UP FIRST: the newest reports are the ones not written up yet, and an
  // entry with no words told a reader nothing. The others are one chip away,
  // with their count (rule 4).
  const [written, setWritten] = useState('only')
  const [polarity, setPolarity] = useState(null)
  const seen = useRef(new Set())
  const keyOf = (it) => `${it.model.key}:${it.id}`
  useEffect(() => {
    let alive = true
    setState((s) => ({ ...s, loading: true, fresh: true }))
    evidenceRecent(1, { written, polarity })
      .then((d) => {
        if (!alive) return
        seen.current = new Set(d.items.map(keyOf))
        setState({ d, items: d.items, page: 1, err: null, loading: false })
      })
      .catch((e) => alive && setState({ d: null, items: [], page: 1, err: e.message || 'The newest reports could not be read.', loading: false }))
    return () => { alive = false }
  }, [written, polarity])
  const more = () => {
    const next = state.page + 1
    setState((s) => ({ ...s, loading: true }))
    evidenceRecent(next, { written, polarity })
      .then((d) => setState((s) => {
        const add = d.items.filter((x) => !seen.current.has(keyOf(x)))
        add.forEach((x) => seen.current.add(keyOf(x)))
        return { ...s, items: [...s.items, ...add], page: next, loading: false }
      }))
      .catch((e) => setState((s) => ({ ...s, loading: false, err: e.message || 'The next page could not be read.' })))
  }
  return (
    <section className="mb-ev__stream" aria-labelledby="ev-stream-h">
      <h2 className="tpl-h2" id="ev-stream-h">Newest reports</h2>
      {state.err && !state.d && <p className="mb-ev__wait">{state.err}</p>}
      {!state.d && !state.err && <p className="mb-ev__wait">Reading the newest reports…</p>}
      {state.d && (
        <>
          <p className="tpl-archive__intro">
            {/* ONCE PER MODEL, SAID (2026-12-01, Parvathi's #702 review): one post
                about seven models was seven of the first 50 items. The count is
                of report-and-model items, which is what the list shows. */}
            <b>{plural(state.d.dated, 'dated item')}</b> about {plural(state.d.models, 'tracked model')}, newest posted first · a report about
            several models appears once under each
            {state.d.undated > 0 ? ` · ${num(state.d.undated)} with no recorded date are listed last on each model's own feed` : ''}
          </p>
          <div className="tpl-index" role="group" aria-label="Filter the newest reports">
            <div className="tpl-index__row">
              <span className="tpl-index__k">By state</span>
              <div className="mib-chip-group" role="group" aria-label="By whether the report is written up">
                <button type="button" className="mib-chip mib-chip--sm" aria-pressed={written === 'only'}
                        onClick={() => setWritten(written === 'only' ? null : 'only')}>
                  Written up <span className="mib-chip__count">{num(state.d.written.only)}</span>
                </button>
                <button type="button" className="mib-chip mib-chip--sm tpl-chip-pencil" aria-pressed={written === 'rest'}
                        onClick={() => setWritten(written === 'rest' ? null : 'rest')}>
                  ✎ Not written up yet <span className="mib-chip__count">{num(state.d.written.rest)}</span>
                </button>
              </div>
            </div>
            <div className="tpl-index__row">
              <span className="tpl-index__k">By how it reads</span>
              <div className="mib-chip-group" role="group" aria-label="By how the report reads">
                {POLARITIES.map((p) => (
                  <button key={p} type="button" className="mib-chip mib-chip--sm" aria-pressed={polarity === p}
                          onClick={() => setPolarity(polarity === p ? null : p)}>
                    {CHIP_GLYPH[p]} {cap(p)} <span className="mib-chip__count">{num(state.d.by_polarity[p])}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
          {state.items.length ? (
            <ol className="tpl-entries" aria-busy={state.fresh} style={state.fresh ? { opacity: 0.5 } : undefined}>
              {state.items.map((it) => <Entry key={keyOf(it)} item={it} model={it.model} id={`r-${it.model.key}-${it.id}`} />)}
            </ol>
          ) : <p className="mb-ev__wait">{state.d.dated ? 'No report matches these filters.' : 'No dated report yet.'}</p>}
          {state.err && <p className="mb-ev__wait">{state.err}</p>}
          <div className="mib-showmore">
            <span className="mib-showmore__status" aria-live="polite">{state.fresh ? 'Reading… ' : ''}Showing {num(state.items.length)} of {num(state.d.matching)}{state.d.matching < state.d.dated ? ` that match, of ${plural(state.d.dated, 'dated item')}` : ` ${state.d.dated === 1 ? 'dated item' : 'dated items'}`}</span>
            {state.page < state.d.page.pages && (
              <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" disabled={state.loading} onClick={more}>
                {state.loading ? 'Loading…' : 'Load more'}
              </button>
            )}
          </div>
        </>
      )}
    </section>
  )
}

// THE SEATED MODELS ONLY (2026-10-23): every model with reports has its
// paraphrases stored, and the feed shows the ones the models page lists
// (judge/feed/items.py `seated_keys`). Not-yet-loaded or unreadable seated list
// shows the error, never every model (rule 6).
function Picker() {
  const [state, setState] = useState({ models: null, err: null })
  const [q, setQ] = useState('')
  useEffect(() => {
    let alive = true
    Promise.all([modelCatalog(), feedModels()])
      .then(([v, s]) => {
        const seated = new Set(s.ids || [])
        if (alive) setState({ models: (v.models || []).filter((m) => m.voices > 0 && seated.has(m.id)), err: null })
      })
      .catch((e) => alive && setState({ models: null, err: e.message || 'The models could not be read.' }))
    return () => { alive = false }
  }, [])
  // The models this visitor follows come first, marked (follow/follow.js).
  const [mine] = useFollowed()
  const ql = q.trim().toLowerCase()
  const shown = useMemo(() => (state.models || [])
    .filter((m) => !ql || `${m.name} ${m.id}`.toLowerCase().includes(ql))
    .sort((a, b) => (mine.includes(b.id) - mine.includes(a.id)) || b.voices - a.voices
      || b.reports - a.reports || a.name.localeCompare(b.name)), [state.models, ql, mine])
  return (
    <>
      <div className="mib-search mib-search--sm">
        <IconSearch className="mib-search__icon" width={18} height={18} aria-hidden="true" />
        <input className="mib-search__input" type="search" value={q} onChange={(e) => setQ(e.target.value)}
               placeholder="Search models" aria-label="Search models" />
      </div>
      {!state.models && !state.err && <p className="mb-ev__wait">Reading the models…</p>}
      {state.err && <p className="mb-ev__wait">{state.err}</p>}
      {state.models && (
        shown.length ? (
          <ul className="mb-ev__pick">
            {shown.map((m) => (
              <li key={m.id}>
                <Link to={evidencePath(m.id)}>
                  <span className="mb-ev__pickname">{m.name}{mine.includes(m.id) && <span className="mb-ev__follow">Following</span>}</span>
                  <span className="mb-ev__pickn">{plural(m.voices, 'voice')} · {plural(m.reports, 'report')}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : <p className="mb-ev__wait">No model with engineer reports matches &quot;{q}&quot;.</p>
      )}
    </>
  )
}

/**
 * THE LIST, WRITTEN UP FIRST (2026-12-01, anooj: "most of them not paraphrased
 * and it is scattered"). The reports with a current paraphrase come first,
 * newest first (`written=only`); when they run out, ONE line says how many are
 * not written up yet and opens them below (`written=rest`). Nothing is hidden:
 * both counts are on the page, and a count followed from Compare still finds
 * every report it counted, here or one click further.
 */
function useList(id, filter, written) {
  const [state, setState] = useState({ head: null, items: [], page: 1, err: null, loading: true })
  const known = useRef(new Set())
  useEffect(() => {
    let alive = true
    if (written == null) { setState({ head: null, items: [], page: 1, err: null, loading: false }); return undefined }
    setState({ head: null, items: [], page: 1, err: null, loading: true })
    evidenceFeed(id, { ...filter, written })
      .then((d) => {
        if (!alive) return
        known.current = new Set(d.items.map((x) => x.id))
        setState({ head: d, items: d.items, page: 1, err: null, loading: false })
      })
      .catch((e) => alive && setState({ head: null, items: [], page: 1, err: e.message || 'The feed could not be read.', loading: false }))
    return () => { alive = false }
  }, [id, filter, written])
  // New reports go on top; every page already loaded stays (#704 review, point 5).
  const prepend = (items) => setState((s) => {
    const add = items.filter((x) => !known.current.has(x.id))
    add.forEach((x) => known.current.add(x.id))
    return { ...s, items: [...add, ...s.items] }
  })
  const more = () => {
    const next = state.page + 1
    setState((s) => ({ ...s, loading: true }))
    evidenceFeed(id, { ...filter, written, page: next })
      .then((d) => setState((s) => {
        const add = d.items.filter((x) => !known.current.has(x.id))
        add.forEach((x) => known.current.add(x.id))
        return { ...s, items: [...s.items, ...add], page: next, loading: false }
      }))
      .catch((e) => setState((s) => ({ ...s, loading: false, err: e.message || 'The next page could not be read.' })))
  }
  return [state, more, prepend]
}

/** "Showing 20 of 63" and the button for the next page, under a drawer. */
function More({ list, total, onMore }) {
  if (!list.head || list.page >= list.head.page.pages) return null
  return (
    <div className="mib-showmore">
      <span className="mib-showmore__status" aria-live="polite">Showing {num(list.items.length)} of {num(total)}</span>
      <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" disabled={list.loading} onClick={onMore}>
        {list.loading ? 'Loading…' : `Show more · ${num(total - list.items.length)} left`}
      </button>
    </div>
  )
}

/**
 * EVERY REPORT: T07's index bar (by side, by state, and the topics of the
 * area picked), the active filters, and the two drawers - written up, then
 * in pencil.
 */
function Ledger({ id, section, slug, category, polarity, setParam, scope, areaRow, onTopic }) {
  const filter = useMemo(() => ({ section, slug, category, polarity }), [section, slug, category, polarity])
  // T07's "By state": written up only, not written up only, or both in turn.
  const [stateF, setStateF] = useState(null)
  // The written-up list is always read: its head carries the counts.
  const [written, more, prepend] = useList(id, filter, 'only')
  const [showRest, setShowRest] = useState(false)
  useEffect(() => { setShowRest(false) }, [filter])
  const restOpen = stateF === 'rest' || (stateF == null && showRest)
  const [rest, moreRest] = useList(id, filter, restOpen ? 'rest' : null)
  const [fresh, setFresh] = useState([])

  // LIVE, WITHOUT MOVING THE LIST: ask page 1 of EVERY report again - written
  // up or not, since a new report is usually not written up yet (#704 review,
  // point 5) - and announce what is new. "Show" puts the new ones on top and
  // keeps every page already loaded.
  const seenAll = useRef(null)
  useEffect(() => {
    let alive = true
    seenAll.current = null
    setFresh([])
    evidenceFeed(id, filter)
      .then((d) => { if (alive) seenAll.current = new Set(d.items.map((x) => x.id)) })
      .catch(() => { /* no baseline: the next check sets one */ })
    const check = () => {
      evidenceFeed(id, filter)
        .then((d) => {
          if (!alive) return
          if (!seenAll.current) { seenAll.current = new Set(d.items.map((x) => x.id)); return }
          setFresh(d.items.filter((x) => !seenAll.current.has(x.id)))
        })
        .catch(() => { /* a failed refresh leaves the list as it is; the next one tries again */ })
    }
    const timer = setInterval(check, REFRESH_MS)
    window.addEventListener('focus', check)
    return () => { alive = false; clearInterval(timer); window.removeEventListener('focus', check) }
  }, [id, filter])

  const head = written.head
  if (written.err && !head) return <p className="mb-ev__wait">{written.err}</p>
  if (!head) return <p className="mb-ev__wait">Reading the reports…</p>
  const c = head.counts
  const w = head.written
  const openTag = (t) => setParam({ section: t.section, slug: t.slug, category: null, polarity: null })
  const clearScope = () => setParam({ section: null, slug: null, category: null, area: null })
  const showWritten = stateF !== 'rest'
  const shownN = (showWritten ? written.items.length : 0) + (restOpen ? rest.items.length : 0)
  const totalN = stateF === 'only' ? w.only : stateF === 'rest' ? w.rest : w.only + w.rest
  const active = [
    scope && { label: scope, clear: clearScope },
    polarity && { label: `${cap(polarity)} only`, clear: () => setParam({ polarity: null }) },
    stateF && { label: stateF === 'only' ? 'Written up' : 'Not written up yet', clear: () => setStateF(null) },
  ].filter(Boolean)
  const clearAll = () => { setStateF(null); setParam({ section: null, slug: null, category: null, area: null, polarity: null }) }

  return (
    <section className="tpl-everyreport" aria-labelledby="ev-list-h">
      <h2 className="tpl-h2" id="ev-list-h">{scope ? <>Reports on {scope}</> : 'Every report'}</h2>
      <div className="tpl-index" role="group" aria-label="Filter the reports">
        <div className="tpl-index__row">
          <span className="tpl-index__k">By how it reads</span>
          <div className="mib-chip-group" role="group" aria-label="By how the report reads">
            {POLARITIES.map((p) => (
              <button key={p} type="button" className="mib-chip mib-chip--sm" aria-pressed={polarity === p}
                      onClick={() => setParam({ polarity: polarity === p ? null : p })}>
                {CHIP_GLYPH[p]} {cap(p)} <span className="mib-chip__count">{c.reports_by_polarity[p]}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="tpl-index__row">
          <span className="tpl-index__k">By state</span>
          <div className="mib-chip-group" role="group" aria-label="By whether the report is written up">
            <button type="button" className="mib-chip mib-chip--sm" aria-pressed={stateF === 'only'}
                    onClick={() => setStateF(stateF === 'only' ? null : 'only')}>
              Printed: written up <span className="mib-chip__count">{w.only}</span>
            </button>
            <button type="button" className="mib-chip mib-chip--sm tpl-chip-pencil" aria-pressed={stateF === 'rest'}
                    onClick={() => setStateF(stateF === 'rest' ? null : 'rest')}>
              ✎ Pencil: not yet <span className="mib-chip__count">{w.rest}</span>
            </button>
          </div>
        </div>
        {areaRow && areaRow.topics.length > 0 && (
          <div className="tpl-index__row">
            <span className="tpl-index__k">Topics in {areaRow.name}</span>
            <div className="mib-chip-group" role="group" aria-label={`Topics in ${areaRow.name}`}>
              {areaRow.topics.map((t) => {
                const on = section === t.section && slug === t.slug
                return (
                  <button key={`${t.section}:${t.slug}`} type="button" className="mib-chip mib-chip--sm" aria-pressed={on}
                          onClick={() => onTopic(areaRow.key, on ? null : t)} title={`${plural(t.reports, 'report')} on ${t.name}`}>
                    <span className="mb-ev__kind">{KIND[t.section] || t.section}</span>{t.name} <span className="mib-chip__count">{t.reports}</span>
                  </button>
                )
              })}
            </div>
          </div>
        )}
        <p className="tpl-index__count" role="status">{num(shownN)} of {plural(totalN, 'report')} shown</p>
      </div>

      <div className="mib-active" data-empty={active.length ? undefined : ''}>
        <span className="mib-active__label">Filtered by</span>
        <div className="mib-chip-group" role="list" aria-label="Active filters">
          {active.map((f) => (
            <span className="mib-chip mib-chip--removable mib-chip--sm" role="listitem" key={f.label}>
              {f.label}
              <button type="button" className="mib-chip__remove" aria-label={`Remove ${f.label}`} onClick={f.clear}>×</button>
            </span>
          ))}
        </div>
        <span className="mib-active__none">nothing yet: every report is shown</span>
        <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-active__clear" onClick={clearAll}>Clear all</button>
      </div>

      <p className="tpl-archive__intro">
        <b>{plural(w.only, 'report')}</b> written up in our words{polarity ? ` that took the ${polarity} side` : ''}, newest first
        {w.rest > 0 && <> · <b>{num(w.rest)}</b> not written up yet, in pencil after them</>}
        {' · '}from {plural(c.voices, 'engineer')}
        {/* ENTRIES, the unit Compare's head-to-head counts in, so a reader
            who followed one of those numbers finds it here (#704 review,
            point 3: the header that showed them was removed). */}
        {' · '}<span title="An entry is one statement filed from a report; one report can hold several. Compare's head-to-head counts entries.">
          {plural(c.entries, 'entry', 'entries')}: {c.entries_by_polarity.positive} positive, {c.entries_by_polarity.negative} negative, {c.entries_by_polarity.neutral} neutral
        </span>
      </p>

      {fresh.length > 0 && (
        <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => {
          fresh.forEach((x) => seenAll.current?.add(x.id))
          prepend(fresh)
          setFresh([])
        }}>
          {plural(fresh.length, 'new report')} - show
        </button>
      )}

      {w.only + w.rest === 0 ? (
        <div className="mib-empty mib-empty--inline">
          <p className="mib-empty__kicker">Empty drawer</p>
          <p className="mib-empty__title">{active.length ? 'No report is filed under all of these filters.' : 'No reports yet.'}</p>
          {active.length > 0 && (
            <>
              <p className="mib-empty__text">Nothing is wrong with the data: no report matches this combination.</p>
              <div className="mib-empty__actions">
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={clearAll}>Clear all filters</button>
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="tpl-archive">
          {showWritten && (
            <section className="tpl-drawer" aria-labelledby="ev-dr-1">
              <header className="tpl-drawer__head">
                <p className="tpl-drawer__no">Drawer 01</p>
                <h3 className="tpl-drawer__title" id="ev-dr-1">Written up in our words</h3>
                <p className="tpl-drawer__count"><span>{num(written.items.length)}</span> of {plural(w.only, 'report')} shown</p>
              </header>
              {written.items.length ? (
                <ol className="tpl-entries">
                  {written.items.map((it) => <Entry key={it.id} item={it} id={`r-${it.id}`} onTag={openTag} />)}
                </ol>
              ) : <p className="mb-ev__wait">None of these is written up yet{w.rest && stateF !== 'only' ? '; they are in the next drawer, with their source.' : '.'}</p>}
              {written.err && <p className="mb-ev__wait">{written.err}</p>}
              <More list={written} total={head.matching} onMore={more} />
            </section>
          )}

          {w.rest > 0 && stateF !== 'only' && (restOpen ? (
            <section className="tpl-drawer" aria-labelledby="ev-dr-2">
              <header className="tpl-drawer__head">
                <p className="tpl-drawer__no">Drawer 02</p>
                <h3 className="tpl-drawer__title" id="ev-dr-2">In pencil: not written up yet</h3>
                <p className="tpl-drawer__count"><span>{num(rest.items.length)}</span> of {plural(w.rest, 'report')} shown</p>
              </header>
              {rest.head ? (
                <>
                  <ol className="tpl-entries">
                    {rest.items.map((it) => <Entry key={it.id} item={it} id={`r-${it.id}`} onTag={openTag} />)}
                  </ol>
                  <More list={rest} total={rest.head.matching} onMore={moreRest} />
                </>
              ) : <p className="mb-ev__wait">{rest.err || 'Reading the reports…'}</p>}
            </section>
          ) : (written.page >= head.page.pages || !written.items.length) && (
            <div className="mib-showmore">
              <span className="mib-showmore__status">
                <b>{plural(w.rest, 'more report')}</b> not written up yet, listed with their source, so every report this count includes is here
              </span>
              <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setShowRest(true)}>Open the pencil drawer</button>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

/** The approved summary on T07's lifted sheet, with the reports it cites. */
function Summary({ id }) {
  const [state, setState] = useState({ d: null, err: null })
  useEffect(() => {
    let alive = true
    setState({ d: null, err: null })
    evidenceSummary(id)
      .then((d) => alive && setState({ d, err: null }))
      .catch((e) => alive && setState({ d: null, err: e.message || 'The summary could not be read.' }))
    return () => { alive = false }
  }, [id])
  const sheet = (body) => (
    <section className="tpl-summary mib-layered tpl-evsummary" aria-labelledby="ev-sum-h">
      <p className="tpl-summary__kicker" id="ev-sum-h">Summary</p>
      {body}
    </section>
  )
  if (state.err) return sheet(<p className="mb-ev__wait">{state.err}</p>)
  if (!state.d) return sheet(<p className="mb-ev__wait">Reading the summary…</p>)
  const { d } = state
  if (d.state === 'awaiting_review') return sheet(<p className="mb-ev__wait">A summary has been drafted and is waiting for a person to review it.</p>)
  if (d.state !== 'approved' || !d.summary) return sheet(<p className="mb-ev__wait">No summary yet.</p>)

  const s = d.summary
  // Footnote numbers in the order the reports are first cited.
  const order = []
  for (const p of s.paragraphs) for (const c of p.cites) if (!order.includes(c)) order.push(c)
  const no = Object.fromEntries(order.map((c, i) => [c, i + 1]))
  const day = (iso) => fmtDay(iso) || 'an unrecorded date'

  return (
    <section className="tpl-summary mib-layered tpl-evsummary" aria-labelledby="ev-sum-h">
      <p className="tpl-summary__kicker">Summary</p>
      <h2 className="tpl-summary__title" id="ev-sum-h">What the newest {num(s.reports_used)} written-up reports say</h2>
      <div className="mb-ev__sumtext">
        {s.paragraphs.map((p, i) => (
          <p key={i}>
            {p.text}
            {p.cites.map((c) => <sup key={c}><a href={`#cite-${no[c]}`} aria-label={`Report ${no[c]}`}>{no[c]}</a></sup>)}
          </p>
        ))}
      </div>
      <p className="tpl-summary__prov">
        <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat">
          <span className="mib-stamp__glyph" aria-hidden="true">✎</span>Drafted, then approved
        </span>
        <span>
          {/* PARAPHRASED reports, Admin's word (#558 second review): reports_available
              counts only reports with a current paraphrase, so it is not the Reports
              tab's count, and must not read as if it were (rule 7). */}
          Written from the newest {num(s.reports_used)} of {plural(s.reports_available, 'paraphrased report')}, up to {day(s.newest_report_at)}.
          {' '}{num(d.reports_since)} {d.reports_since === 1 ? 'report' : 'reports'} posted since {d.reports_since === 1 ? 'is' : 'are'} not in it.
          {/* A WEEKLY REVISION SAYS SO (2026-10-27): its newest points were added by a
              model from newer reports and approved by a person, like the draft. */}
          {' '}{s.revised
            ? `Drafted by a language model, last revised from newer reports, and approved by a person on ${day(s.reviewed_at)}.`
            : `Drafted by a language model and approved by a person on ${day(s.reviewed_at)}.`}
        </span>
      </p>
      <h3 className="mb-ev__h3">The reports it cites</h3>
      <ol className="tpl-entries">
        {order.map((c) => {
          const r = s.cited[c]
          if (!r || r.gone) {
            return (
              <li key={c} className="tpl-entry" id={`cite-${no[c]}`}>
                <div className="tpl-entry__id"><span className="tpl-entry__no">{no[c]}</span></div>
                <p className="mb-ev__wait">This report has since been removed from the board.</p>
              </li>
            )
          }
          return <Entry key={c} item={r} id={`cite-${no[c]}`} no={no[c]} />
        })}
      </ol>
    </section>
  )
}

/** T07's end notes: how the page counts, and where every report comes from. */
function Endnotes() {
  return (
    <div className="tpl-endnotes">
      <div className="tpl-endnotes__cols">
        <div>
          <h3 className="tpl-sources__title">Notes</h3>
          <ol className="mib-footnotes tpl-endnotes__fn">
            <li>Each report is paraphrased by a language model from the excerpts we verified, and checked in code for
              copied wording and added numbers. Open the source to read it in full.</li>
            <li>Positive, negative and neutral say how each report was phrased, not whether it was right.</li>
            <li>People are counted once; reports are not. An entry is one statement filed from a report, and one report
              can hold several.</li>
          </ol>
        </div>
        <div className="tpl-sources">
          <h3 className="tpl-sources__title">Sources</h3>
          <p className="tpl-sources__note">
            Every report above links to its own original post, or opens it as the platform&rsquo;s own embed. Reports from a
            source whose terms do not let the feed show them are counted and listed without their text.
          </p>
        </div>
      </div>
    </div>
  )
}

/** T07's masthead: breadcrumb, the model's name, the lead, and the archive plate. */
function Mast({ id, model, base, o }) {
  const label = model ? model.label : null
  const cut = label ? label.indexOf(': ') : -1
  const prov = cut > 0 ? label.slice(0, cut) : null
  const name = id ? (label ? (cut > 0 ? label.slice(cut + 2) : label) : base ? id : '…') : 'The reports behind every count'
  const counted = id && o && !o.err
  return (
    <section className="tpl-mx tpl-mx--ledger" aria-labelledby="ev-h1">
      <div className="tpl-mx__inner">
        <div className="tpl-mx__main">
          <nav className="mib-breadcrumb" aria-label="Breadcrumb">
            <ol>
              <li><Link to="/ai-models">Models</Link></li>
              {id ? (
                <>
                  <li><Link to="/evidence">Evidence</Link></li>
                  <li><span aria-current="page">{label || id}</span></li>
                </>
              ) : <li><span aria-current="page">Evidence</span></li>}
            </ol>
          </nav>
          <h1 className="tpl-mx__title" id="ev-h1">
            {prov && <><span className="tpl-mx__prov">{prov}:</span> </>}{name}
          </h1>
          <p className="tpl-mx__meta">
            {id ? 'what engineers reported, by area · in our words, checked in code · every report with its source'
              : 'our own words, checked in code · newest first · every report with its source'}
          </p>
          <p className="tpl-mx__lead">
            {id
              ? 'Every report behind this model’s counts. Pick an area to read what engineers said about it; each report is in our own words, with its source beside it.'
              : 'The newest reports engineers wrote about every model on the board, each in our own words with its source - and every model’s own feed beside them.'}
            {id && model && <>{' '}<Link className="tpl-a" to={modelPagePath(model.canonical || id)}>Price, specs and counts for this model →</Link></>}
          </p>
        </div>
        <aside className="tpl-mx__margin" aria-label="Notes">
          <Plate svg={shelfArt}
                 caption={counted
                   ? `The archive. ${plural(o.reports, 'report')} from ${plural(o.voices, 'engineer')}, filed in ${o.categories.length} areas.`
                   : 'The archive: every report behind a count, with its source.'} />
          <p className="mib-note mib-note--left">
            <span className="mib-note__label">How it is counted</span>
            {counted
              ? `People are counted once; reports are not. ${plural(o.voices, 'engineer')} wrote ${plural(o.reports, 'report')}, and a report about two areas is counted in both.`
              : 'People are counted once; reports are not. A report about several models is listed under each.'}
          </p>
        </aside>
      </div>
    </section>
  )
}

const TABS = [['feed', 'Reports'], ['summary', 'Summary']]

export default function Evidence() {
  const rest = useParams()['*'] || ''
  const id = rest ? rest.split('/').map(decodeURIComponent).join('/') : ''
  const [sp, setSp] = useSearchParams()
  const section = sp.get('section') || null
  const slug = sp.get('slug') || null
  // ONE OF COMPARE'S CATEGORY SCORES (coding, agents...), from a score row. Its
  // own filter: the API refuses it with a section, so a section wins nothing here.
  const category = sp.get('category') || null
  // THE AREA A TOPIC WAS PICKED IN (2026-12-01): a topic narrows by its own
  // section and slug, so the area travels separately, for the page to keep
  // that area open around it.
  const area = category || sp.get('area') || null
  const polarity = POLARITIES.includes(sp.get('polarity')) ? sp.get('polarity') : null
  const tab = sp.get('tab') === 'summary' ? 'summary' : 'feed'

  // THE HEADING AND ITS NAME FOR THE FILTER: the narrowed population WITHOUT
  // the polarity filter. Also how a missing or unseated model is told apart.
  const [base, setBase] = useState(null)
  useEffect(() => {
    if (!id) return undefined
    let alive = true
    setBase(null)
    evidenceFeed(id, { section, slug, category })
      .then((d) => alive && setBase(d))
      .catch((e) => alive && setBase({ notFound: e.status === 404 && !(e.body && e.body.seated === false), err: e.message, model: { label: id, canonical: id } }))
    return () => { alive = false }
  }, [id, section, slug, category])
  // THE GLANCE (judge/feed/items.py `overview`): counts by area, topic, platform and week.
  const [o, setO] = useState(null)
  useEffect(() => {
    if (!id) return undefined
    let alive = true
    setO(null)
    evidenceOverview(id, { weeks: OVERVIEW_WEEKS, topics: OVERVIEW_TOPICS })
      .then((d) => alive && setO(d))
      .catch(() => alive && setO({ err: true }))
    return () => { alive = false }
  }, [id])
  // The model's name from whichever answers first: /feed is the slower of the
  // two on a large model, and the overview carries the same label.
  const model = base && !base.err ? base.model : o && !o.err ? o.model : null
  const filterName = base && !base.err ? base.filter.name : null
  const areaRow = o && !o.err ? o.categories.find((c) => c.key === area) : null

  useHead(evidenceHead(model ? model.label : null, id || null))

  const setParam = (patch) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) {
      if (v == null || v === '') next.delete(k)
      else next.set(k, v)
    }
    setSp(next, { replace: false })
  }
  const pickArea = (key) => setParam({ category: key, area: null, section: null, slug: null, polarity: null, tab: null })
  const pickTopic = (key, t) => (t
    ? setParam({ section: t.section, slug: t.slug, category: null, area: key, polarity: null, tab: null })
    : pickArea(key))
  const scope = section ? [areaRow?.name, filterName || slug].filter(Boolean).join(' › ') : category ? filterName || areaRow?.name : null
  const pickTab = (k) => setParam({ tab: k === 'summary' ? 'summary' : null })
  const moveTab = (e, i) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const [k] = TABS[(i + step + TABS.length) % TABS.length]
    pickTab(k)
    document.getElementById(`evt-${k}`)?.focus()
  }

  return (
    <article className="tpl-evfeed mb-ev" aria-labelledby="ev-h1">
      <Mast id={id} model={model} base={base} o={o} />
      <div className="tpl-evfeed__body">
        {!id ? (
          <div className="mb-ev__split">
            <Stream />
            <aside className="mb-ev__side" aria-labelledby="ev-side-h">
              <h2 className="tpl-h2" id="ev-side-h">By model</h2>
              <Picker />
            </aside>
          </div>
        ) : base && base.err ? (
          <p className="mb-ev__wait">{base.notFound ? 'There is no model at this address.' : base.err}</p>
        ) : (
          <>
            {o && !o.err ? <Kpis o={o} /> : !o && <p className="mb-ev__wait">Reading the counts…</p>}
            <div className="mib-tabs tpl-evtabs">
              <div className="mib-tabs__list" role="tablist" aria-label="Read the evidence as">
                {TABS.map(([k, label], i) => (
                  <button key={k} type="button" role="tab" className="mib-tab" id={`evt-${k}`}
                          aria-selected={tab === k} aria-controls={`evp-${k}`} tabIndex={tab === k ? 0 : -1}
                          onClick={() => pickTab(k)} onKeyDown={(e) => moveTab(e, i)}>
                    <span className="mib-tab__label">{label}</span>
                    {k === 'feed' && o && !o.err && <span className="mib-tab__count">{num(o.reports)}</span>}
                  </button>
                ))}
              </div>
              <div className="mib-tabs__panel tpl-evpanel" role="tabpanel" id={`evp-${tab}`} aria-labelledby={`evt-${tab}`} tabIndex={0}>
                {tab === 'feed' ? (
                  <>
                    {o && !o.err && <Areas o={o} area={area} onArea={pickArea} onTopic={pickTopic} />}
                    <Ledger id={id} section={section} slug={slug} category={category} polarity={polarity}
                            setParam={setParam} scope={scope} areaRow={areaRow} onTopic={pickTopic} />
                  </>
                ) : <Summary id={id} />}
              </div>
            </div>
          </>
        )}
        <Endnotes />
      </div>
    </article>
  )
}

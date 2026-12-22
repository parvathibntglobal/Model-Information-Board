import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { reportsPage, listRegistry, fetchAll, BoardUnreadable } from '../api'
import { Notice, Unreadable } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { useHead } from '../seo/head'
import { modelPicker, pickerAlternatives, pickerCapability, pickerJob, pickerProviderAlternatives } from '../seo/pages'
import { comparePath, isReadable, resolveSlugs, slugOf } from '../compare/path'
import Freshness from '../components/Freshness'
import NotFound from '../components/NotFound'
import { SECTION_OF_KIND, evidencePath } from '../catalog/format'
import FeedLink from '../components/FeedLink'
import SharedSplitBar from '../components/SplitBar'
import useModelHome from '../catalog/useModelHome'
import { Plate } from '../design/kit/Art'
import KitePulseRoute from '../components/KitePulseRoute'
import benchArt from '../design/art/picker-bench.svg.html?raw'
import '../design/picker.css'

/**
 * BEST AI MODEL PICKER (2026-10-14), from model-alternatives-demo.html: the
 * best model for a job and cheaper alternatives to a model, in one tool.
 *
 * ON THE TEAM'S LIBRARY (anooj, 2026-12-14; local draft): T04 (handover batch
 * 03) draws the page - masthead with the bench plate, the search card, then
 * the results as the library's results layout: the filters index, the short
 * answer, a strip of the result groups and one panel per job or capability,
 * each with its models as records. Every rule below is the board's, unchanged;
 * only the markup moved. T04 has no chart view; it is drawn in the library's
 * colours in design/picker.css.
 *
 * TWO SOURCES, KEPT APART. The evidence is `/reports` (judge/reports.py): the
 * board's counts over the PUBLIC view, never a quote, link or author. Prices
 * are the registry's (`/models`): what providers ADVERTISE, never evidence, and
 * a model with no published price shows "—", never $0.
 *
 * NOTHING IS A SCORE. Phrases are a fixed rule over the counts (`phrase`),
 * groups are by what the reports say, "saves $x" is arithmetic on two
 * advertised prices, and the short answer's picks are each one stated rule
 * over the counts ("most positive reports", "cheapest reported working",
 * "most people"), never a blend - and only among models reported working.
 *
 * NO METRICS. A metric is a figure - a price, a speed, a score - and polarity
 * is not enough to read one; its figures need their quotes, which this
 * counts-only tool never shows. Metrics stay on the AI models pages.
 *
 * THE ADDRESS HOLDS THE SEARCH (`?model=&job=&capability=&price=` and the
 * compare picks as `&cmp=`), so a result can be sent to somebody and opens as
 * they saw it.
 *
 * ONE JOB ALONE IS A PAGE OF ITS OWN (2026-10-21): `/best-ai-model/coding-agent`,
 * with its own title, heading and canonical - "best AI model for coding
 * agents" is what people search, and under `?job=` every job shared the
 * picker's one title and canonical, so none could be listed. Any other mix of
 * filters stays in the query. `?job=x` on its own moves to the path.
 *
 * SO IS ONE MODEL'S ALTERNATIVES (2026-10-21): `/alternatives/gpt-6-astra` -
 * "gpt-6 astra alternatives" is the search. The model is named by the part of
 * its id after the provider, as a comparison is (compare/path.js), or by
 * `provider--model` if two providers share that name. The model the picker puts
 * in the compare tray by itself is not repeated in the address (`cmp=`). Its
 * heading stays the picker's (her call, 2026-10-21): the title and the results'
 * own heading ("Alternatives to ...") name the model.
 *
 * SO IS ONE PROVIDER'S (2026-10-22): `/alternatives/openai` - "openai
 * alternatives" is searched. The provider is named by its id in the model ids
 * (`openai`, `x-ai`); a model's name is tried first, and no provider id is also
 * a model name today. It lists the jobs and capabilities that provider's
 * models were reported on, and, for each, the OTHER providers' models.
 *
 * A GROUP READS AS `?job-group=software-development` or
 * `?capability-group=instruction-and-reliability`. Its id is `parent:<group>`,
 * which came out as `?capability=parent%3A...` and, for a job group, as
 * `/best-ai-model/parent%3A...`; both still open. A group is a reading aid over
 * its jobs, never a page of its own, so it is never the job address.
 */
const GROUP = 'parent:'

const COMPARE_MAX = 3
const THIN = 3
const STALE_DAYS = 90
const KINDS = ['job', 'capability']
const KIND_LABEL = { job: 'job', capability: 'capability' }
const KIND_ORDER = { job: 0, capability: 1 }
const BANDS = [
  { id: 'b0', label: 'Under $0.10', lo: 0, hi: 0.1 },
  { id: 'b1', label: '$0.10 – $0.50', lo: 0.1, hi: 0.5 },
  { id: 'b2', label: '$0.50 – $2', lo: 0.5, hi: 2 },
  { id: 'b3', label: '$2 – $5', lo: 2, hi: 5 },
  { id: 'b4', label: '$5 – $10', lo: 5, hi: 10 },
  { id: 'b5', label: '$10 and over', lo: 10, hi: Infinity },
]
const inBand = (b, p) => p != null && p >= b.lo && p < b.hi
// Each "search by" type with its series colour (T04's), written out so every
// custom property is literal.
const TYPES = [
  { id: 'model', label: 'AI model', plural: 'AI models', ph: 'Type a model, such as Claude Opus 5 or DeepSeek V4', dot: 'var(--series-4)' },
  { id: 'job', label: 'Job', plural: 'Jobs', ph: 'Type a job, such as coding agents', dot: 'var(--series-1)' },
  { id: 'capability', label: 'Capability', plural: 'Capabilities', ph: 'Type a capability, such as reasoning or vision', dot: 'var(--series-2)' },
  { id: 'price', label: 'Budget', plural: 'Budgets', ph: 'Choose a price range per 1M input tokens', dot: 'var(--series-3)' },
]
const TYPE = Object.fromEntries(TYPES.map((t) => [t.id, t]))
const ORDER = TYPES.map((t) => t.id)
// What the reports say, as the library's stamps and glyphs.
const GROUPS = [
  { id: 'working', label: 'Reported working', stamp: 'mib-stamp--working', glyph: '▲' },
  { id: 'mixed', label: 'Mixed reports', stamp: 'mib-stamp--mixed', glyph: '◆' },
  { id: 'problems', label: 'Reported not working', stamp: 'mib-stamp--problems', glyph: '▼' },
  { id: 'neutral', label: 'No side taken', stamp: 'mib-stamp--neutral', glyph: '–' },
]
const GROUP_OF = Object.fromEntries(GROUPS.map((g) => [g.id, g]))
const SRC_ST = { working: ' tpl-jg__srcst--working', mixed: ' tpl-jg__srcst--mixed', problems: ' tpl-jg__srcst--problems', neutral: '' }
const DEFAULTS = { sort: 'price', minV: 3, problems: true, kind: 'all', view: 'cards' }
const VIEWS = [['cards', 'Cards'], ['chart', 'Chart']]
const MIN_STEPS = [0, 2, 3, 5, 10]
const SHOWN = 3

// ── icons for the result panels ──────────────────────────────────────────────
const svg = (d) => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>
)
const ICON = {
  job: svg(<><rect x="3" y="7" width="18" height="13" rx="2" /><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18" /></>),
  capability: svg(<><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1" /></>),
}

/** One part of the example query, in the colour of its "search by" button. */
const Token = ({ t, children }) => (
  <span className="tpl-tchip" style={{ '--_dot': TYPE[t].dot }}><span className="tpl-tchip__k">{TYPE[t].label}</span>{children}</span>
)

// ── names, prices, words ─────────────────────────────────────────────────────
const shortName = (m) => {
  const l = m.label || m.key || ''
  return l.includes(':') ? l.split(':').slice(1).join(':').trim() : l
}
const providerOf = (m) => {
  const l = m.label || ''
  if (l.includes(':')) return l.split(':')[0]
  return m.canonical && m.canonical.includes('/') ? m.canonical.split('/')[0] : ''
}
const modelId = (m) => m.canonical || m.key
/** The provider in a readable id (`openai/gpt-6-sol` -> `openai`); none for an internal key. */
const providerIdOf = (m) => (isReadable(modelId(m)) ? modelId(m).split('/')[0] : '')
const rate = (r) => (r == null ? '—' : r === 0 ? '$0' : `$${r < 0.1 ? r.toPrecision(2) : r.toFixed(2)}`)
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

function phrase(s) {
  const p = s.positive, n = s.negative
  if (!p && !n) return { t: 'No side taken', c: 'neutral' }
  if (!n) return { t: 'Reported working', c: 'working' }
  if (!p) return { t: 'Reported not working', c: 'problems' }
  if (p >= 3 * n) return { t: 'Mostly working', c: 'working' }
  if (n >= 3 * p) return { t: 'Mostly not working', c: 'problems' }
  return { t: 'Mixed reports', c: 'mixed' }
}
/** "5 people · 2 platforms": how much evidence, in words a reader weighs. */
const peopleText = (m) => {
  const who = m.voices ? plural(m.voices, 'person', 'people') : `${plural(m.reports, 'report')}, author not identified`
  return m.platforms ? `${who} · ${plural(m.platforms, 'platform')}` : who
}
const splitTitle = (s, newest) => `${s.positive} positive · ${s.negative} negative · ${s.neutral} neutral${s.both ? ` · ${s.both} said both` : ''}${newest ? ` · newest report ${newest}` : ''}`
/** A muted note when the newest report is old, so old evidence never reads as current. */
function staleText(newest) {
  if (!newest) return null
  const days = (Date.now() - Date.parse(`${newest}T00:00:00Z`)) / 864e5
  if (!(days > STALE_DAYS)) return null
  const months = Math.round(days / 30)
  return `newest report ${months < 12 ? plural(months, 'month') : plural(Math.round(months / 12), 'year')} ago`
}

// ── pieces ───────────────────────────────────────────────────────────────────
/** What the reports say, as the library's stamp. */
const Stamp = ({ ph, flat = false }) => {
  const g = GROUP_OF[ph.c]
  return (
    <span className={`mib-stamp ${g.stamp} mib-stamp--sm${flat ? ' mib-stamp--flat' : ''}`}>
      <span className="mib-stamp__glyph" aria-hidden="true">{g.glyph}</span>{ph.t}
    </span>
  )
}

/** The split as the one shared bar (components/SplitBar). One report gets no
 *  bar: a chart would make one person's experience look like a distribution.
 *  The counts are beside it on the card, so the bar carries no legend. */
function SplitBar({ m }) {
  if (m.voices <= 1 && m.reports <= 1) return <span className="mb-picker__single">single report</span>
  return <SharedSplitBar split={m.split} legend={false} />
}
// THE REPORTS BEHIND A NUMBER (2026-10-21): the evidence feed for this model on
// this job or capability (`axis` = { kind, slug }), one side for one count. The
// same population /reports counts - judge/feed/items.py narrows the same way.
// No axis known, no link: a number is never pointed at a guess.
const feedFor = (m, axis, polarity) => evidencePath(modelId(m), { section: SECTION_OF_KIND[axis.kind], slug: axis.slug, polarity })
const Side = ({ m, axis, p, n }) => (axis && n > 0
  ? <FeedLink to={feedFor(m, axis, p)} className="mb-picker__count" fallback={<>{n}</>}
              title={`Open the ${n} ${p} ${n === 1 ? 'report' : 'reports'} behind this count`}>{n}</FeedLink>
  : <>{n}</>)
/** The three counts, each a link to its reports: ▲ positive ▼ negative – neutral. */
const Counts = ({ s, m, axis }) => (
  <span className="mib-tricount" role="group" aria-label="Report counts" title={splitTitle(s, m.newest)}>
    <span className="mib-tricount__item mib-tribar__key--working"><span aria-hidden="true">▲</span><Side m={m} axis={axis} p="positive" n={s.positive} /><span className="mib-sr-only"> positive</span></span>
    <span className="mib-tricount__item mib-tribar__key--problems"><span aria-hidden="true">▼</span><Side m={m} axis={axis} p="negative" n={s.negative} /><span className="mib-sr-only"> negative</span></span>
    <span className="mib-tricount__item mib-tribar__key--neutral"><span aria-hidden="true">–</span><Side m={m} axis={axis} p="neutral" n={s.neutral} /><span className="mib-sr-only"> neutral</span></span>
  </span>
)

/** The library's compare box, with its word beside it. */
const CompareBox = ({ id, cmp, name }) => {
  const on = cmp.has(id)
  return (
    <label className="mib-compare-add tpl-cmp" title={!on && cmp.size >= COMPARE_MAX ? `Compare holds up to ${COMPARE_MAX} models` : undefined}>
      <input type="checkbox" data-mib-compare-add="" checked={on} disabled={!on && cmp.size >= COMPARE_MAX} onChange={() => cmp.toggle(id)} aria-label={`Compare ${name}`} />
      <span className="mib-check__box" aria-hidden="true" />
      <span className="tpl-cmp__t" aria-hidden="true">Compare</span>
    </label>
  )
}

/** "Model page": the model's own page since /reviews left (2026-12-01) - its
 *  /ai-models page, its assistant page, or its evidence feed (catalog/modelHome.js). */
function ModelPageLink({ id }) {
  const home = useModelHome()
  return (
    <Link to={home(id)} className="mib-link mib-link--quiet">
      <span className="mib-link__text">Model page</span><span className="mib-link__arrow" aria-hidden="true">→</span>
    </Link>
  )
}
function ModelName({ id, children, as: H = 'h4', className = 'mib-record__name' }) {
  const home = useModelHome()
  return <H className={className}><Link to={home(id)}>{children}</Link></H>
}

/** A CARD'S ACTIONS (2026-11-03): the model's page and Compare, so a card never
 *  crowds. The evidence feed is already reached from the card's counts. */
function CardActions({ id, cmp, name }) {
  return (
    <div className="tpl-pick__foot">
      <ModelPageLink id={id} />
      <CompareBox id={id} cmp={cmp} name={name} />
    </div>
  )
}

/** ONCE UNDER THE RESULTS (2026-11-03): where to go next for any model shown,
 *  so no card repeats them. */
function ResultLinks() {
  const more = (to, text) => (
    <Link to={to} className="mib-link mib-link--quiet"><span className="mib-link__text">{text}</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
  )
  return (
    <nav className="mb-picker__next" aria-label="More on these models">
      <span>For any model here:</span>
      {more('/ai-benchmarks', 'Benchmark scores')}
      {more('/ai-model-pricing', 'Full specs and prices')}
      {more('/token-counter', 'Monthly cost')}
    </nav>
  )
}

/** One model on one job or capability: the verdict, the price, its reports and
 *  how many people. Exact counts and dates are in the hover; "Also reported
 *  working on" says why it is worth a look beyond this one item. */
function ModelCard({ m, refPrice, price, cmp, why, axis }) {
  const ph = phrase(m.split)
  const id = modelId(m)
  const name = shortName(m)
  const saves = ph.c === 'working' && refPrice != null && price != null && price < refPrice ? refPrice - price : null
  const stale = staleText(m.newest)
  return (
    <article className="mib-record tpl-pick">
      <div className="tpl-pick__top">
        <Stamp ph={ph} />
        <span className="tpl-pick__price" title="Advertised input price per 1M tokens"><b>{rate(price)}</b> /1M in</span>
      </div>
      <p className="mib-record__by tpl-pick__prov">{providerOf(m)}</p>
      <ModelName id={id}>{name}</ModelName>
      <div className="tpl-tally">
        <p className="tpl-tally__n">
          {axis
            ? <FeedLink to={feedFor(m, axis)} className="tpl-tally__num" fallback={<b className="tpl-tally__num">{m.reports}</b>} title={`Open the ${plural(m.reports, 'report')} behind this split`}>{m.reports}</FeedLink>
            : <b className="tpl-tally__num">{m.reports}</b>}
          <span>{m.reports === 1 ? 'report' : 'reports'}</span>
        </p>
        <div className="tpl-tally__body">
          <SplitBar m={m} />
          <p className="tpl-tally__text">
            <b>{peopleText(m)}</b>
            <span className="tpl-tally__split"><Counts s={m.split} m={m} axis={axis} /></span>
            {m.voices < THIN && <> <span className="tpl-thin">thin evidence</span></>}
            {stale && <span className="mb-picker__stale">{stale}</span>}
          </p>
        </div>
      </div>
      {why && why.length > 0 && <p className="tpl-pick__also">Also reported working on {why.join(', ')}</p>}
      {saves != null && <p className="tpl-pick__save is-save">↓ saves {rate(saves)} per 1M input</p>}
      <CardActions id={id} cmp={cmp} name={name} />
    </article>
  )
}

/** THE CHART VIEW of one group: negative reports left of the line, positive
 *  right, every row on ONE scale. Neutral is a count beside it, not a bar.
 *  T04 drew no chart view, so it is drawn here in the library's colours
 *  (design/picker.css, `mb-picker__chart`). */
function GroupChart({ ms, refPrice, priceOf, cmp, axis }) {
  const scale = Math.max(1, ...ms.map((m) => Math.max(m.split.positive, m.split.negative)))
  return (
    <div className="mb-picker__chart" role="table" aria-label="Positive and negative reports per model">
      <div className="mb-picker__chart-h" role="row">
        <span role="columnheader">Model</span><span role="columnheader">Price /1M in</span>
        <span role="columnheader" className="mb-picker__chart-axis"><em className="mib-tribar__key--problems">← negative</em><em className="mib-tribar__key--working">positive →</em></span>
        <span role="columnheader">Neutral · people</span><span role="columnheader"><span className="mib-sr-only">Compare</span></span>
      </div>
      {ms.map((m) => {
        const s = m.split, id = modelId(m), price = priceOf(m)
        // 40% each side leaves room for the count beside the longest bar
        const wn = (40 * s.negative) / scale, wp = (40 * s.positive) / scale
        const ph = phrase(s)
        const saves = ph.c === 'working' && refPrice != null && price != null && price < refPrice
        return (
          <div className="mb-picker__chart-row" role="row" key={m.key} title={`${ph.t} · ${splitTitle(s, m.newest)}`}>
            <span role="cell" className="mb-picker__chart-name"><small>{providerOf(m)}</small>{shortName(m)}{m.voices < THIN && <span className="tpl-thin">thin</span>}</span>
            <span role="cell" className={`mb-picker__chart-price${saves ? ' is-save' : ''}`}>{rate(price)}</span>
            <span role="cell" className="mb-picker__div">
              <i className="mb-picker__div-mid" />
              {s.negative > 0 && <i className="mb-picker__div-neg" style={{ width: `${wn}%` }} />}
              {s.positive > 0 && <i className="mb-picker__div-pos" style={{ width: `${wp}%` }} />}
              <b style={{ right: `calc(50% + ${wn}% + 5px)` }}><Side m={m} axis={axis} p="negative" n={s.negative} /></b>
              <b style={{ left: `calc(50% + ${wp}% + 5px)` }}><Side m={m} axis={axis} p="positive" n={s.positive} /></b>
            </span>
            <span role="cell" className="mb-picker__chart-side"><Side m={m} axis={axis} p="neutral" n={s.neutral} /> · {m.voices || '—'}</span>
            <span role="cell"><CompareBox id={id} cmp={cmp} name={shortName(m)} /></span>
          </div>
        )
      })}
    </div>
  )
}

/** Cards grouped by what the reports say, each group under its stamp, three
 *  cards per group until asked (T04's sub-groups; all of them open). */
function Grouped({ list, refPrice, priceOf, cmp, settings, labelFor, openKey, open, toggleOpen, whyFor, empty, axis }) {
  const visible = list.filter((m) => m.voices >= settings.minV && (settings.problems || phrase(m.split).c !== 'problems'))
  const present = GROUPS.filter((g) => g.id !== 'problems' || settings.problems)
    .map((g) => ({ g, ms: visible.filter((m) => phrase(m.split).c === g.id) }))
    .filter((x) => x.ms.length)
  if (!present.length) return empty || null
  const label = (g) => (labelFor ? labelFor(g) : g.label)
  return present.map(({ g, ms }) => {
    const key = openKey + g.id
    const all = open.has(key)
    const shown = all ? ms : ms.slice(0, SHOWN)
    return (
      <div className="tpl-jg__sub" key={g.id}>
        <p className="tpl-jg__subhead">
          <span className={`mib-stamp ${g.stamp} mib-stamp--sm mib-stamp--flat`}><span className="mib-stamp__glyph" aria-hidden="true">{g.glyph}</span>{label(g)}</span>
          <span className="tpl-jg__subcount">{ms.length}</span>
        </p>
        {settings.view === 'chart'
          ? <GroupChart ms={shown} refPrice={refPrice} priceOf={priceOf} cmp={cmp} axis={axis} />
          : (
            <ul className="tpl-picks">
              {shown.map((m) => (
                <li key={m.key}><ModelCard m={m} refPrice={refPrice} price={priceOf(m)} cmp={cmp} why={whyFor ? whyFor(m) : null} axis={axis} /></li>
              ))}
            </ul>
          )}
        {ms.length > SHOWN && (
          <div className="mib-showmore">
            <span className="mib-showmore__status" aria-live="polite">Showing {shown.length} of {ms.length} models</span>
            <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => toggleOpen(key)}>
              {all ? 'Show fewer' : `Show all ${ms.length}`}
            </button>
          </div>
        )}
      </div>
    )
  })
}

/** THE SHORT ANSWER: up to three picks among models reported working, each
 *  from ONE rule over the counts. A model that wins twice shows once. */
function TopPicks({ cands, priceOf, cmp, minV }) {
  const working = cands.filter((c) => c.m.voices >= minV && phrase(c.m.split).c === 'working')
  const picks = []
  const add = (c, label, why) => {
    if (!c) return
    const hit = picks.find((x) => x.c.m.key === c.m.key)
    if (hit) hit.labels.push(label)
    else picks.push({ c, labels: [label], why })
  }
  // The positive count links to those reports when the pick knows its job or
  // capability (`c.axis`); the price line is not a count and links nowhere.
  add([...working].sort((a, b) => b.m.split.positive - a.m.split.positive || b.m.voices - a.m.voices)[0], 'Most reported working',
    (c) => {
      // The job or capability name stays a name ("· Coding agent"): "on Coding
      // agent" bent a label into a phrase it does not fit (handover, 2026-12-22).
      const text = `${plural(c.m.split.positive, 'positive report')}${c.on ? ` · ${c.on}` : ''}`
      return c.axis
        ? <FeedLink to={feedFor(c.m, c.axis, 'positive')} className="mb-picker__count" title={`Open the ${text}`}>{text}</FeedLink>
        : text
    })
  add([...working].filter((c) => priceOf(c.m) != null).sort((a, b) => priceOf(a.m) - priceOf(b.m) || b.m.voices - a.m.voices)[0], 'Cheapest reported working',
    () => null) // its price is on the card's price line already
  add([...working].sort((a, b) => b.m.voices - a.m.voices || b.m.reports - a.m.reports)[0], 'Most people reporting', () => null)
  if (!picks.length) return null
  return (
    <section className="tpl-sa" aria-labelledby="sa-k">
      <div className="tpl-sa__head">
        <h3 className="tpl-sa__title" id="sa-k">The short answer</h3>
        <p className="tpl-sa__dek">Each pick is one rule over the counts, not a score.</p>
      </div>
      <ol className="tpl-sa__list">
        {picks.map(({ c, labels, why }) => {
          const id = modelId(c.m)
          const name = shortName(c.m)
          return (
            <li key={c.m.key} className="tpl-sa__pick">
              {/* One stamp even when a model wins two rules: the card's ruled
                  head line has room for one. */}
              <p className="tpl-sa__rule">
                <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat"><span className="mib-stamp__glyph" aria-hidden="true">§</span>{labels.join(' · ')}</span>
              </p>
              <p className="mib-record__by tpl-pick__prov">{providerOf(c.m)}</p>
              <ModelName id={id} as="h3" className="tpl-sa__name">{name}</ModelName>
              <p className="tpl-sa__line"><Stamp ph={phrase(c.m.split)} /><span className="tpl-pick__price"><b>{rate(priceOf(c.m))}</b> /1M in</span></p>
              <p className="tpl-sa__ev">
                {why(c) && <>{why(c)} · </>}
                {c.axis
                  ? <FeedLink to={feedFor(c.m, c.axis)} className="mb-picker__count" title={`Open the ${plural(c.m.reports, 'report')} on ${c.on}`}>{peopleText(c.m)}</FeedLink>
                  : peopleText(c.m)}
              </p>
              <CardActions id={id} cmp={cmp} name={name} />
            </li>
          )
        })}
      </ol>
    </section>
  )
}

/** The strip of result groups, one link per panel shown (T04's rail). */
function GroupRail({ items }) {
  if (items.length < 2) return null
  return (
    <nav className="mib-rail mib-rail--strip tpl-strip" aria-label="Result groups">
      <p className="mib-rail__title">Groups</p>
      <ol>
        {items.map(({ a }, i) => (
          <li key={a.kind + a.slug}><a href={`#${panelId(a)}`}><span className="mib-rail__num">§{i + 1}</span>{a.name}</a></li>
        ))}
      </ol>
    </nav>
  )
}
const panelId = (a) => `g-${a.kind}-${a.slug}-h`.replace(/[^a-zA-Z0-9_-]/g, '-')

// ── the page ─────────────────────────────────────────────────────────────────
export default function ModelPicker() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { job: jobPath, model: altPath, capability: capPath } = useParams()
  const [sp] = useSearchParams()
  const [data, setData] = useState(null)
  const [registry, setRegistry] = useState(null)
  const [err, setErr] = useState(null)
  const [unreadable, setUnreadable] = useState(null)

  const [type, setType] = useState('job')
  const [filters, setFilters] = useState({})
  const [ran, setRan] = useState(null)
  const [settings, setSettings] = useState({ ...DEFAULTS, cheaper: true })
  const [axesShown, setAxesShown] = useState(6)
  const [open, setOpen] = useState(new Set())
  const [cmpIds, setCmpIds] = useState([])
  const [q, setQ] = useState('')
  const [listOpen, setListOpen] = useState(false)
  const [act, setAct] = useState(0)
  const [sideOpen, setSideOpen] = useState(false)
  const [trayOpen, setTrayOpen] = useState(false)
  const comboRef = useRef(null)
  const resultsRef = useRef(null)
  const trayRef = useRef(null)
  const restored = useRef(false)
  // A job or model address that names nothing: 'job' or 'model' (shown as not found, noindex).
  const [missing, setMissing] = useState(null)

  useEffect(() => {
    let alive = true
    reportsPage()
      .then((d) => { if (alive) setData(d) })
      .catch((e) => {
        if (!alive) return
        if (e instanceof BoardUnreadable) setUnreadable(e.message)
        else setErr(e.message || 'The board could not be read.')
      })
    // Prices are optional: without them every price reads "—", never a failure.
    fetchAll((l, o) => listRegistry(l, o)).then((r) => { if (alive) setRegistry(r.models || []) }).catch(() => { if (alive) setRegistry([]) })
    return () => { alive = false }
  }, [])

  // ── index: jobs and capabilities only ──────────────────────────────────────
  const idx = useMemo(() => {
    if (!data) return null
    const axes = data.axes.filter((a) => KINDS.includes(a.kind))
    const models = new Map()
    for (const a of axes) {
      for (const m of a.models) {
        let r = models.get(m.key)
        if (!r) { r = { key: m.key, label: m.label, canonical: m.canonical, axes: [], voices: 0 }; models.set(m.key, r) }
        r.axes.push({ a, m })
        r.voices += m.voices
      }
    }
    const list = [...models.values()].sort((x, y) => y.axes.length - x.axes.length || shortName(x).localeCompare(shortName(y)))
    const byId = new Map(list.map((r) => [modelId(r), r]))
    const members = (kind, pid) => axes.filter((a) => a.kind === kind && a.parent === pid).sort((x, y) => y.models.length - x.models.length)
    const jobs = axes.filter((a) => a.kind === 'job').sort((x, y) => y.voices - x.voices || x.name.localeCompare(y.name))
    return { axes, models, list, byId, members, jobs, parents: data.parents || {} }
  }, [data])

  const prices = useMemo(() => {
    const byCanon = new Map(), byMv = new Map()
    for (const r of registry || []) {
      if (r.canonical_id) byCanon.set(r.canonical_id, r.price_in)
      if (r.model_version_id) byMv.set(r.model_version_id, r.price_in)
    }
    return { byCanon, byMv }
  }, [registry])
  const priceOf = (m) => {
    const p = (m.canonical && prices.byCanon.get(m.canonical)) ?? prices.byMv.get(m.key)
    return p == null ? null : p
  }

  // ── options for each "start from" type ─────────────────────────────────────
  const optionsFor = (t) => {
    if (!idx) return []
    if (t === 'model') {
      return idx.list.map((r) => ({ id: modelId(r), label: shortName(r), pre: providerOf(r), sub: `${plural(r.axes.length, 'job or capability', 'jobs and capabilities')} · ${rate(priceOf(r))} per 1M in` }))
    }
    if (t === 'price') {
      return BANDS.map((b) => ({ id: b.id, label: `${b.label} per 1M input`, pre: 'budget', sub: plural(idx.list.filter((r) => inBand(b, priceOf(r))).length, 'model') }))
    }
    const axes = idx.axes.filter((a) => a.kind === t)
      .sort((x, y) => y.models.length - x.models.length || x.name.localeCompare(y.name))
      .map((a) => ({ id: a.slug, label: a.name, pre: t, sub: `${plural(a.models.length, 'model')} · ${a.voices} voices${a.parent ? ` · ${idx.parents[a.parent] || a.parent}` : ''}` }))
    // GROUPS FIRST, for capabilities: a reading aid, never a merge.
    const groups = Object.entries(idx.parents)
      .map(([pid, name]) => ({ pid, name, n: idx.members(t, pid).length }))
      .filter((g) => g.n > 1)
      .map((g) => ({ id: `parent:${g.pid}`, label: g.name, pre: 'group', sub: `${g.n} ${t === 'job' ? 'jobs' : 'capabilities'}, shown separately` }))
    return groups.concat(axes)
  }
  const shownOpts = useMemo(() => {
    const ql = q.trim().toLowerCase()
    return optionsFor(type).filter((o) => !ql || `${o.label} ${o.pre}`.toLowerCase().includes(ql)).slice(0, 60)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [type, q, idx, prices])

  // ── the search (and the compare picks) in the address ──────────────────────
  const labelFor = (t, id) => (optionsFor(t).find((o) => o.id === id) || {}).label
  useEffect(() => {
    if (!idx || restored.current) return
    restored.current = true
    const f = {}
    const altId = altPath ? resolveSlugs([altPath], idx.list.map((r) => ({ id: modelId(r) }))).ids[0] : null
    const groupOf = (t) => (sp.get(`${t}-group`) ? `${GROUP}${sp.get(`${t}-group`)}` : null)
    for (const t of ORDER) {
      const id = sp.get(t) || { job: jobPath || groupOf('job'), model: altId, capability: capPath || groupOf('capability') }[t] || null
      if (id) { const label = labelFor(t, id); if (label) f[t] = { id, label } }
    }
    if (jobPath && !f.job) { setMissing('job'); return }
    if (capPath && !f.capability) { setMissing('capability'); return }
    if (altPath && !f.model) {
      const pid = decodeURIComponent(altPath)
      const own = idx.list.filter((r) => providerIdOf(r) === pid)
      if (!own.length) { setMissing('model'); return }
      setSettings((s) => ({ ...s, cheaper: false }))
      setRan({ provider: { id: pid, label: providerOf(own[0]) || pid } })
      return
    }
    const picks = (sp.get('cmp') || '').split(',').filter((id) => idx.byId.has(id)).slice(0, COMPARE_MAX)
    if (picks.length) setCmpIds(picks)
    if (Object.keys(f).length) { setFilters(f); run(f, false, picks) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idx, registry])
  // ONE WRITER FOR THE ADDRESS: the search and the tray are rebuilt into it
  //   together whenever either changes. Two writes in one moment do not build
  //   on each other in this router, and that dropped `?model=` (2026-10-14).
  //   The tray is in it so opening a model page and coming back keeps it.
  useEffect(() => {
    if (!restored.current) return
    const next = new URLSearchParams()
    const own = jobOnly ? `/best-ai-model/${encodeURIComponent(ran.job.id)}`
      : capOnly ? `/best-ai-model/capability/${encodeURIComponent(ran.capability.id)}`
      : altOnly ? `/alternatives/${encodeURIComponent(altSlug(ran.model.id))}`
      : ran?.provider ? `/alternatives/${encodeURIComponent(ran.provider.id)}` : null
    if (own) {
      if (pathname !== own || sp.toString()) navigate(own, { replace: true })
      return
    }
    for (const t of ORDER) {
      if (!ran || !ran[t]) continue
      const id = String(ran[t].id)
      if ((t === 'job' || t === 'capability') && id.startsWith(GROUP)) next.set(`${t}-group`, id.slice(GROUP.length))
      else next.set(t, id)
    }
    // The searched model sits in the tray by itself; the address does not repeat it.
    const onlyTheModel = ran?.model && cmpIds.length === 1 && cmpIds[0] === ran.model.id
    if (cmpIds.length && !onlyTheModel) next.set('cmp', cmpIds.join(','))
    if (pathname !== '/best-ai-model' || next.toString() !== sp.toString()) {
      navigate(`/best-ai-model${next.toString() ? `?${next}` : ''}`, { replace: true })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ran, cmpIds])

  // The tray's height, for the space the page keeps clear under it.
  useEffect(() => {
    const setH = () => document.documentElement.style.setProperty('--mib-tray-h', cmpIds.length && trayRef.current ? `${trayRef.current.offsetHeight + 24}px` : '0px')
    setH()
    return () => document.documentElement.style.removeProperty('--mib-tray-h')
  }, [cmpIds, trayOpen])

  const has = (f) => ORDER.some((k) => f && f[k])
  // One job and nothing else: the page /best-ai-model/<job> (see the note at the top).
  const jobOnly = !!(ran && ran.job && !String(ran.job.id).startsWith(GROUP)
    && !ORDER.some((k) => k !== 'job' && ran[k]) && !cmpIds.length)
  // The job a job page is about, for its short answer.
  const jobAxis = jobOnly ? idx?.axes.find((a) => a.kind === 'job' && a.slug === ran.job.id) : null
  // ONE CAPABILITY AND NOTHING ELSE: /best-ai-model/capability/<slug> (2026-12-01,
  // anooj, on Parvathi's #702 review): the capability pages /reviews had were
  // indexed, and a query address cannot be; this keeps each one a page.
  const capOnly = !!(ran && ran.capability && !String(ran.capability.id).startsWith(GROUP)
    && !ORDER.some((k) => k !== 'capability' && ran[k]) && !cmpIds.length)
  const capAxis = capOnly ? idx?.axes.find((a) => a.kind === 'capability' && a.slug === ran.capability.id) : null
  // One model and nothing else (the tray holding only it): /alternatives/<model>.
  const altOnly = !!(ran && ran.model && isReadable(ran.model.id) && !ORDER.some((k) => k !== 'model' && ran[k])
    && cmpIds.every((c) => c === ran.model.id))
  // The model's name in its address; `provider--model` if another provider uses the same name.
  const altSlug = (id) => {
    const name = slugOf(id)
    const twins = (idx?.list || []).filter((r) => isReadable(modelId(r)) && slugOf(modelId(r)) === name).length
    return twins > 1 ? id.replace('/', '--') : name
  }
  // A job or model address waits for its item to be known before it names itself.
  useHead(jobOnly ? pickerJob(ran.job)
    : capOnly ? pickerCapability(ran.capability)
    : altOnly ? pickerAlternatives({ ...ran.model, slug: altSlug(ran.model.id) })
    : ran?.provider ? pickerProviderAlternatives(ran.provider)
    : (jobPath || altPath || capPath) && !ran ? null : modelPicker())
  function run(f = filters, scroll = true, keepCmp = cmpIds) {
    if (!has(f)) { setRan(null); return }
    const firstOfKind = !ran || !!ran.model !== !!f.model
    setRan(JSON.parse(JSON.stringify(f)))
    setAxesShown(6)
    setOpen(new Set())
    if (firstOfKind) setSettings((s) => ({ ...s, kind: 'all', cheaper: !!f.model }))
    if (f.model && !keepCmp.includes(f.model.id)) setCmpIds((c) => [f.model.id, ...c.filter((x) => x !== f.model.id)].slice(0, COMPARE_MAX))
    if (scroll) setTimeout(() => resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50)
  }
  /** A SEARCH RUNS WHEN THE READER ASKS (2026-11-03, Parvathi; was "results
   *  follow the filters"): picking or dropping an option in the search box
   *  only stages it, and Find - or Enter - runs it. What runs at once is a
   *  click that IS a search: an example, a related job in the results, or a
   *  filter dropped from the results' own heading. */
  const applyFilters = (f) => { setFilters(f); run(f, !ran) }
  const setFilter = (t, opt) => {
    const f = { ...filters }
    if (opt) f[t] = { id: opt.id, label: opt.label }
    else delete f[t]
    setFilters(f)
  }
  /** A filter dropped from the results: the search shown, without it, at once. */
  const dropFromResults = (t) => {
    const f = { ...ran }
    delete f[t]
    applyFilters(f)
  }
  // Staged in the search box and not yet run.
  // Compared per filter, so the same filters picked in another order are not "pending".
  const pending = has(filters) && ORDER.some((k) => (filters[k]?.id ?? null) !== (ran?.[k]?.id ?? null))
  const choose = (o) => {
    setQ('')
    setListOpen(false)
    setFilter(type, o)
  }
  const removeFilter = (t) => setFilter(t, null)
  const clearAll = () => { setFilters({}); setRan(null) }
  const tryExample = (f) => { setType(Object.keys(f)[0]); applyFilters(f) }

  useEffect(() => {
    const close = (e) => { if (comboRef.current && !comboRef.current.contains(e.target)) setListOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  const cmp = {
    has: (id) => cmpIds.includes(id),
    size: cmpIds.length,
    toggle: (id) => setCmpIds((c) => (c.includes(id) ? c.filter((x) => x !== id) : c.length >= COMPARE_MAX ? c : [...c, id])),
  }
  const toggleOpen = (k) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n })
  const set = (patch) => setSettings((s) => ({ ...s, ...patch }))
  const settingsChanged = Object.keys(DEFAULTS).some((k) => settings[k] !== DEFAULTS[k]) || (ran && settings.cheaper !== !!ran.model)

  // ── results ────────────────────────────────────────────────────────────────
  const sorter = settings.sort === 'price'
    ? (x, y) => ((priceOf(x) ?? 1e9) - (priceOf(y) ?? 1e9)) || y.voices - x.voices
    : (x, y) => y.voices - x.voices || ((priceOf(x) ?? 1e9) - (priceOf(y) ?? 1e9))
  const bandOf = (F) => (F.price ? BANDS.find((b) => b.id === F.price.id) : null)
  const selectedAxes = (F) => {
    const out = []
    for (const k of KINDS) {
      const f = F[k]
      if (!f) continue
      if (String(f.id).startsWith('parent:')) for (const a of idx.members(k, f.id.slice(7))) out.push({ a, group: f.label })
      else { const a = idx.axes.find((x) => x.kind === k && x.slug === f.id); if (a) out.push({ a, group: null }) }
    }
    return out
  }
  // Clicked in the results, so built from the search shown (`ran`), never from
  // what is staged in the search box - the same rule as dropFromResults.
  const openAxis = (a) => { setType(a.kind); applyFilters({ ...ran, [a.kind]: { id: a.slug, label: a.name } }) }
  const openGroup = (kind, pid) => { setType(kind); applyFilters({ ...ran, [kind]: { id: `parent:${pid}`, label: idx.parents[pid] || pid } }) }
  /** "Also reported working on": the model's other jobs and capabilities with
   *  enough people reporting it working - the reason to look beyond this one. */
  const whyFor = (skipKind, skipSlug) => (m) => {
    const r = idx.models.get(m.key)
    if (!r) return []
    return r.axes
      .filter(({ a, m: x }) => !(a.kind === skipKind && a.slug === skipSlug) && x.voices >= Math.max(1, settings.minV) && phrase(x.split).c === 'working')
      .sort((p, q2) => q2.m.voices - p.m.voices)
      .slice(0, 2)
      .map(({ a }) => a.name)
  }

  /** WHEN NOTHING SHOWS, OFFER THE STEP THAT WOULD SHOW SOMETHING. An empty
   *  result is not a verdict on any model, and the box says so. */
  function Relax({ children }) {
    const steps = []
    if (settings.minV > 0) steps.push(['Show any number of voices', () => set({ minV: 0 })])
    if (ran?.model && settings.cheaper) steps.push(['Include pricier models', () => set({ cheaper: false })])
    if (!settings.problems) steps.push(['Show reported not working', () => set({ problems: true })])
    if (ran?.price) steps.push(['Remove the budget', () => dropFromResults('price')])
    return (
      <div className="tpl-nores" role="status">
        <div>
          <p className="tpl-nores__k">No results</p>
          <p className="tpl-nores__t">{children}</p>
          {steps.length > 0 && (
            <div className="tpl-nores__a">
              {steps.map(([label, go]) => <button type="button" key={label} className="mib-btn mib-btn--secondary mib-btn--sm" onClick={go}>{label}</button>)}
            </div>
          )}
          <p className="tpl-nores__p tpl-nores__small">An empty result is not a verdict on any model: it means no reports match these conditions.</p>
        </div>
      </div>
    )
  }

  /** THE ACTIVE FILTERS, above the results, each removable in one click. */
  function ActiveChips() {
    const chips = []
    for (const t of ORDER) if (ran[t]) chips.push({ key: t, label: `${TYPE[t].label}: ${ran[t].label}`, drop: () => dropFromResults(t) })
    if (settings.minV > 0) chips.push({ key: 'minV', label: `${settings.minV}+ voices`, drop: () => set({ minV: 0 }) })
    if (ran.model && settings.cheaper) chips.push({ key: 'cheaper', label: 'Cheaper only', drop: () => set({ cheaper: false }) })
    if (!settings.problems) chips.push({ key: 'problems', label: 'Hiding not working', drop: () => set({ problems: true }) })
    if (settings.kind !== 'all') chips.push({ key: 'kind', label: `${{ job: 'Jobs', capability: 'Capabilities' }[settings.kind]} only`, drop: () => set({ kind: 'all' }) })
    return (
      <div className="mib-active" data-empty={chips.length ? undefined : ''}>
        <span className="mib-active__label">Showing</span>
        <div className="mib-chip-group" role="list" aria-label="Active filters">
          {chips.map((c) => (
            <span key={c.key} className="mib-chip mib-chip--removable mib-chip--sm" role="listitem">
              {c.label}
              <button type="button" className="mib-chip__remove" aria-label={`Remove ${c.label}`} onClick={c.drop}>×</button>
            </span>
          ))}
        </div>
        <span className="mib-active__none">every model the search found</span>
      </div>
    )
  }

  /** ONE JOB OR CAPABILITY AS A PANEL (T04's group): its icon, number, name
   *  and what counts as a report, with how many models show. */
  const panel = ({ a, n, group, count, children, sub }) => (
    <section key={a.kind + a.slug} className="tpl-jg" aria-labelledby={panelId(a)}>
      <header className="tpl-jg__head">
        <span className="tpl-jg__icon">{ICON[a.kind]}</span>
        <div>
          <h3 className="tpl-jg__title" id={panelId(a)}><span className="tpl-jg__num">§{n}</span>{a.name}</h3>
          <p className="tpl-jg__desc">
            <span className="tpl-jg__kind">{KIND_LABEL[a.kind]}</span>
            {group ? ` · in ${group}` : ''}{sub ? ` · ${sub}` : a.definition ? ` · ${a.definition}` : ''}
          </p>
        </div>
        <p className="tpl-jg__n"><b>{count}</b> {count === 1 ? 'model' : 'models'}</p>
      </header>
      {children}
    </section>
  )
  const visibleCount = (list) => list.filter((m) => m.voices >= settings.minV && (settings.problems || phrase(m.split).c !== 'problems')).length

  function ParentNav({ a }) {
    if (!a.parent) return null
    const members = idx.members(a.kind, a.parent)
    const sibs = members.filter((x) => x.slug !== a.slug)
    const name = idx.parents[a.parent] || a.parent
    return (
      <div className="tpl-jg__rel">
        <span className="tpl-jg__k">Part of</span>
        <button type="button" className="mib-chip mib-chip--sm" onClick={() => openGroup(a.kind, a.parent)}>{name} · {plural(members.length, a.kind)} →</button>
        {sibs.length > 0 && <span className="tpl-jg__k">Related</span>}
        {sibs.length > 0 && (
          <ul className="tpl-jg__chips">
            {sibs.slice(0, 6).map((x) => <li key={x.slug}><button type="button" className="mib-chip mib-chip--sm" onClick={() => openAxis(x)}>{x.name}</button></li>)}
            {sibs.length > 6 && <li><button type="button" className="mib-chip mib-chip--sm" onClick={() => openGroup(a.kind, a.parent)}>+{sibs.length - 6} more</button></li>}
          </ul>
        )}
      </div>
    )
  }

  /** The searched model's own standing on this job or capability (T04's source line). */
  const Source = ({ name, m, a }) => {
    if (!m) return <div className="tpl-jg__src"><span className="tpl-jg__srcname">{name}</span><span className="tpl-jg__srcmeta">no reports on this yet</span></div>
    const ph = phrase(m.split)
    return (
      <div className="tpl-jg__src">
        <span className="tpl-jg__srcname">{name}</span>
        <span className={`tpl-jg__srcst${SRC_ST[ph.c]}`}>{GROUP_OF[ph.c].glyph} {ph.t}</span>
        <SplitBar m={m} />
        <span className="tpl-jg__srcmeta">{peopleText(m)}{m.voices < THIN ? ' · thin evidence' : ''}</span>
        <Counts s={m.split} m={m} axis={a} />
      </div>
    )
  }

  const MoreRows = ({ total }) => (total > axesShown
    ? (
      <div className="mib-showmore">
        <span className="mib-showmore__status">Showing {axesShown} of {total}</span>
        <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setAxesShown((n) => n + 6)}>Show {Math.min(6, total - axesShown)} more</button>
      </div>
    )
    : null)

  function ModelResults({ r, F }) {
    const mine = priceOf(r), priceBand = bandOf(F), sel = selectedAxes(F)
    let rows = sel.length
      ? sel.map(({ a, group }) => ({ a, group, m: a.models.find((x) => x.key === r.key) || null }))
      : r.axes.filter(({ a }) => settings.kind === 'all' || a.kind === settings.kind).map(({ a, m }) => ({ a, m, group: null }))
    rows = rows.filter(({ m }) => sel.length || (m && m.voices >= settings.minV))
      .sort((x, y) => (KIND_ORDER[x.a.kind] - KIND_ORDER[y.a.kind]) || ((y.m ? y.m.voices : 0) - (x.m ? x.m.voices : 0)) || y.a.models.length - x.a.models.length)
    const othersOf = (a) => {
      let others = a.models.filter((x) => x.key !== r.key && (!priceBand || inBand(priceBand, priceOf(x))))
      if (settings.cheaper && mine != null) others = others.filter((x) => priceOf(x) != null && priceOf(x) < mine)
      return [...others].sort(sorter)
    }
    // the short answer looks across EVERY row, not just the ones on screen
    const cands = rows.flatMap(({ a }) => othersOf(a).map((m) => ({ m, on: a.name, axis: a })))
    const total = rows.length
    rows = rows.slice(0, axesShown)
    return (
      <>
        <h2 className="tpl-res__h2">Alternatives to {shortName(r)}</h2>
        <p className="tpl-res__ctx">{providerOf(r)} · {rate(mine)} per 1M input · reported on {plural(r.axes.length, 'job or capability', 'jobs and capabilities')}{priceBand ? ` · showing models priced ${priceBand.label} per 1M input` : ''}</p>
        <ActiveChips />
        <TopPicks cands={cands} priceOf={priceOf} cmp={cmp} minV={settings.minV} />
        {!rows.length && <Relax>Nothing of this kind is reported for this model from {settings.minV}+ people yet.</Relax>}
        <GroupRail items={rows} />
        <div className="tpl-groups">
          {rows.map(({ a, m, group }, i) => {
            const others = othersOf(a)
            const cheap = settings.cheaper ? ', and cheaper' : ''
            const empty = <Relax>No {settings.cheaper ? 'cheaper ' : ''}model{priceBand ? ' in this price range' : ''} has reports on this{settings.minV > 0 ? ` from ${settings.minV}+ people` : ''} yet.</Relax>
            return panel({ a, n: i + 1, group, count: visibleCount(others), children: (
              <>
                {!group && <ParentNav a={a} />}
                <Source name={shortName(r)} m={m} a={a} />
                {others.length ? (
                  <Grouped list={others} refPrice={mine} priceOf={priceOf} cmp={cmp} settings={settings}
                           openKey={a.kind + a.slug} open={open} toggleOpen={toggleOpen} whyFor={whyFor(a.kind, a.slug)} empty={empty} axis={a}
                           labelFor={(g) => (g.id === 'working' ? `Also reported working on this${cheap}`
                             : g.id === 'problems' ? `Reported not working on this${cheap}` : g.label)} />
                ) : empty}
              </>
            ) })
          })}
        </div>
        <MoreRows total={total} />
      </>
    )
  }

  /**
   * One provider's alternatives (`/alternatives/<provider>`): every job and
   * capability its models were reported on, most of its voices first, and on
   * each the other providers' models, grouped by what their reports say.
   * Counts only, as everywhere in the picker; no price comparison, because a
   * provider has no one price.
   */
  function ProviderResults({ p }) {
    const own = idx.list.filter((r) => providerIdOf(r) === p.id)
    const ownKeys = new Set(own.map((r) => r.key))
    const byAxis = new Map()
    for (const r of own) {
      for (const { a, m } of r.axes) {
        if (settings.kind !== 'all' && a.kind !== settings.kind) continue
        const row = byAxis.get(a) || { a, mine: [] }
        row.mine.push({ r, m })
        byAxis.set(a, row)
      }
    }
    // Everything its models were reported on, for the sentence; the panels keep
    // only what clears the reader's "from N+ people" setting.
    const reportedOn = byAxis.size
    let rows = [...byAxis.values()]
      .filter(({ mine }) => mine.some(({ m }) => m.voices >= settings.minV))
      .map((row) => ({ ...row, voices: row.mine.reduce((n, { m }) => n + m.voices, 0) }))
      .sort((x, y) => (KIND_ORDER[x.a.kind] - KIND_ORDER[y.a.kind]) || y.voices - x.voices || x.a.name.localeCompare(y.a.name))
    const othersOf = (a) => a.models.filter((x) => !ownKeys.has(x.key)).sort(sorter)
    const cands = rows.flatMap(({ a }) => othersOf(a).map((m) => ({ m, on: a.name })))
    const total = rows.length
    rows = rows.slice(0, axesShown)
    return (
      <>
        <h2 className="tpl-res__h2">Alternatives to {p.label} models</h2>
        <p className="tpl-res__ctx">{plural(own.length, `${p.label} model`)} reported on {plural(reportedOn, 'job or capability', 'jobs and capabilities')} · the other providers&apos; models reported on the same</p>
        <ActiveChips />
        <TopPicks cands={cands} priceOf={priceOf} cmp={cmp} minV={settings.minV} />
        {!rows.length && <Relax>Nothing of this kind is reported for {p.label} from {settings.minV}+ people yet.</Relax>}
        <GroupRail items={rows} />
        <div className="tpl-groups">
          {rows.map(({ a, mine }, i) => {
            const others = othersOf(a)
            const empty = <Relax>No other provider&apos;s model has reports on this{settings.minV > 0 ? ` from ${settings.minV}+ people` : ''} yet.</Relax>
            return panel({ a, n: i + 1, count: visibleCount(others), children: (
              <>
                <ParentNav a={a} />
                <div className="tpl-jg__src">
                  <span className="tpl-jg__srcname">{p.label}</span>
                  <span className="tpl-jg__srcmeta">{mine.map(({ r, m }) => `${shortName(r)} (${peopleText(m)})`).join(' · ')}</span>
                </div>
                {others.length ? (
                  <Grouped list={others} refPrice={null} priceOf={priceOf} cmp={cmp} settings={settings}
                           openKey={a.kind + a.slug} open={open} toggleOpen={toggleOpen} whyFor={whyFor(a.kind, a.slug)} empty={empty}
                           labelFor={(g) => (g.id === 'working' ? 'Other providers reported working on this'
                             : g.id === 'problems' ? 'Other providers reported not working on this' : g.label)} />
                ) : empty}
              </>
            ) })
          })}
        </div>
        <MoreRows total={total} />
      </>
    )
  }

  function AxisResults({ F }) {
    const priceBand = bandOf(F), sel = selectedAxes(F)
    const inB = (m) => !priceBand || inBand(priceBand, priceOf(m))
    const plain = sel.filter((x) => !x.group)
    const groups = [...new Set(sel.map((x) => x.group).filter(Boolean))]
    // A model qualifies for "all of them" when its reports say it works on EVERY
    // selected item, each from enough people. Counts stay per item.
    const all = plain.length >= 2
      ? idx.list.filter((r) => inB(r) && plain.every(({ a }) => { const m = a.models.find((x) => x.key === r.key); return m && m.voices >= settings.minV && phrase(m.split).c === 'working' }))
        .sort(settings.sort === 'price' ? (x, y) => (priceOf(x) ?? 1e9) - (priceOf(y) ?? 1e9) : (x, y) => y.voices - x.voices)
      : null
    const names = ORDER.filter((k) => F[k] && k !== 'model').map((k) => F[k].label)
    // the short answer: from "all of them" when there is such a list, else the first item
    const lead = sel[0]?.a
    const cands = all && all.length
      ? all.map((r) => ({ m: plain[0].a.models.find((x) => x.key === r.key), on: plain[0].a.name, axis: plain[0].a }))
      : lead ? lead.models.filter(inB).map((m) => ({ m, on: lead.name, axis: lead })) : []
    const shown = sel.slice(0, axesShown)
    return (
      <>
        <h2 className="tpl-res__h2">{names.join(' · ')}: the models</h2>
        <p className="tpl-res__ctx">{sel.length === 1 ? `One ${sel[0].a.kind}` : `${sel.length} jobs or capabilities`} selected{priceBand ? ` · models priced ${priceBand.label} per 1M input` : ''}</p>
        <ActiveChips />
        <TopPicks cands={cands} priceOf={priceOf} cmp={cmp} minV={settings.minV} />
        {groups.length > 0 && (
          <p className="mib-note mib-note--inline">
            <span className="mib-note__label">A group, not a merge</span>
            {groups.join(', ')} {groups.length === 1 ? 'is a group' : 'are groups'}: a heading for reading, not a merge. Each member keeps its own counts, never added together, because one post can be filed under two names.
          </p>
        )}
        {all && (
          <section className="tpl-jg mb-picker__all" aria-labelledby="g-all-h">
            <header className="tpl-jg__head">
              <span className="tpl-jg__icon">{ICON.job}</span>
              <div>
                <h3 className="tpl-jg__title" id="g-all-h">Reported working on all of them</h3>
                <p className="tpl-jg__desc">{plain.map(({ a }) => a.name).join(' + ')} · each model here is reported working on every selected item, each by at least {settings.minV || 1} {settings.minV > 1 ? 'people' : 'person'}. Counts stay per item.</p>
              </div>
              <p className="tpl-jg__n"><b>{all.length}</b> {all.length === 1 ? 'model' : 'models'}</p>
            </header>
            {all.length ? (
              <ul className="tpl-picks">
                {all.map((r) => {
                  const id = modelId(r)
                  return (
                    <li key={r.key}>
                      <article className="mib-record tpl-pick">
                        <div className="tpl-pick__top">
                          <Stamp ph={{ c: 'working', t: 'Working on all of them' }} />
                          <span className="tpl-pick__price"><b>{rate(priceOf(r))}</b> /1M in</span>
                        </div>
                        <p className="mib-record__by tpl-pick__prov">{providerOf(r)}</p>
                        <ModelName id={id}>{shortName(r)}</ModelName>
                        <ul className="mb-picker__per">
                          {plain.map(({ a }) => { const m = a.models.find((x) => x.key === r.key); return <li key={a.slug}><b>{a.name}</b> · {peopleText(m)} · <Counts s={m.split} m={m} axis={a} /></li> })}
                        </ul>
                        <CardActions id={id} cmp={cmp} name={shortName(r)} />
                      </article>
                    </li>
                  )
                })}
              </ul>
            ) : <Relax>No model{priceBand ? ' in this price range' : ''} is reported working on all of them by {settings.minV || 1}+ people yet.</Relax>}
          </section>
        )}
        <GroupRail items={shown} />
        <div className="tpl-groups">
          {shown.map(({ a, group }, i) => {
            const list = a.models.filter(inB).sort(sorter)
            const empty = <Relax>No model{priceBand ? ' in this price range' : ''} has reports from {settings.minV}+ people here yet.</Relax>
            return panel({ a, n: i + 1, group, count: visibleCount(list), children: (
              <>
                {!group && <ParentNav a={a} />}
                <Grouped list={list} priceOf={priceOf} cmp={cmp} settings={settings} openKey={a.kind + a.slug} open={open} toggleOpen={toggleOpen}
                         whyFor={whyFor(a.kind, a.slug)} empty={empty} axis={a} />
              </>
            ) })
          })}
        </div>
        <MoreRows total={sel.length} />
      </>
    )
  }

  function BudgetResults({ b }) {
    const inRange = idx.list.filter((r) => inBand(b, priceOf(r)))
    const ms = inRange.filter((r) => r.axes.some(({ m }) => m.voices >= settings.minV))
      .sort(settings.sort === 'price' ? (x, y) => priceOf(x) - priceOf(y) || y.voices - x.voices : (x, y) => y.voices - x.voices)
    const hidden = inRange.length - ms.length
    // each model's best-supported working item, for the short answer
    const cands = ms.map((r) => {
      const best = [...r.axes].sort((x, y) => y.m.split.positive - x.m.split.positive || y.m.voices - x.m.voices)[0]
      return best ? { m: best.m, on: best.a.name, axis: best.a } : null
    }).filter(Boolean)
    const chip = ({ a, m }) => {
      const ph = phrase(m.split)
      return (
        <li key={a.kind + a.slug}>
          <button type="button" className="mib-chip mib-chip--sm" onClick={() => openAxis(a)}
                  title={`${ph.t} · ${peopleText(m)} · ${splitTitle(m.split)}`}>
            {a.name} <span className="mib-chip__count">{m.voices || `${m.reports} rep.`}</span>
          </button>
        </li>
      )
    }
    const row = (g, label, items) => (
      <>
        <p className="tpl-jg__subhead">
          <span className={`mib-stamp ${g.stamp} mib-stamp--sm mib-stamp--flat`}><span className="mib-stamp__glyph" aria-hidden="true">{g.glyph}</span>{label}</span>
          <span className="tpl-jg__subcount">{items.length}</span>
        </p>
        {items.length ? <ul className="tpl-jg__chips mb-picker__chips">{items.map(chip)}</ul> : <p className="mb-picker__none">Nothing yet</p>}
      </>
    )
    return (
      <>
        <h2 className="tpl-res__h2">Models at {b.label} per 1M input</h2>
        <p className="tpl-res__ctx">{plural(ms.length, 'model')} on the board in this range, with what engineers reported them working and not working on</p>
        <ActiveChips />
        <TopPicks cands={cands} priceOf={priceOf} cmp={cmp} minV={settings.minV} />
        {ms.length ? (
          <ul className="tpl-picks mb-picker__wide">
            {ms.map((r) => {
              const enough = r.axes.filter(({ m }) => m.voices >= settings.minV).sort((x, y) => y.m.voices - x.m.voices)
              const work = enough.filter(({ m }) => phrase(m.split).c === 'working').slice(0, 8)
              const bad = enough.filter(({ m }) => phrase(m.split).c === 'problems').slice(0, 6)
              const other = enough.filter(({ m }) => ['mixed', 'neutral'].includes(phrase(m.split).c)).slice(0, 6)
              const id = modelId(r)
              return (
                <li key={r.key}>
                  <article className="mib-record tpl-pick">
                    <div className="tpl-pick__top">
                      <p className="mib-record__by tpl-pick__prov">{providerOf(r)}</p>
                      <span className="tpl-pick__price"><b>{rate(priceOf(r))}</b> /1M in</span>
                    </div>
                    <ModelName id={id}>{shortName(r)}</ModelName>
                    {row(GROUP_OF.working, 'Reported working on', work)}
                    {settings.problems && bad.length > 0 && row(GROUP_OF.problems, 'Reported not working on', bad)}
                    {other.length > 0 && row(GROUP_OF.mixed, 'Mixed or no side taken', other)}
                    <CardActions id={id} cmp={cmp} name={shortName(r)} />
                  </article>
                </li>
              )
            })}
          </ul>
        ) : <Relax>No model in this range has reports from {settings.minV}+ people yet.</Relax>}
        <p className="tpl-panelnote">
          Numbers on the chips are people reporting; hover one for its positive / negative / neutral counts, click it to see every model for it.
          {hidden > 0 && ` ${plural(hidden, 'more model is', 'more models are')} in this range with fewer than ${settings.minV} voices on everything.`}
        </p>
      </>
    )
  }

  // ── examples, from what the board holds ────────────────────────────────────
  const examples = useMemo(() => {
    if (!idx) return []
    const top = idx.list[0]
    const job = idx.jobs[0]
    const cap = idx.axes.filter((a) => a.kind === 'capability').sort((x, y) => y.voices - x.voices)[0]
    const out = []
    if (top) out.push({ label: `Alternatives to ${shortName(top)}`, f: { model: { id: modelId(top), label: shortName(top) } } })
    if (job) out.push({ label: `Models for ${job.name.toLowerCase()}`, f: { job: { id: job.slug, label: job.name } } })
    out.push({ label: 'Models at $0.10 – $0.50', f: { price: { id: 'b1', label: '$0.10 – $0.50 per 1M input' } } })
    if (job && cap) out.push({ label: `${job.name} + ${cap.name.toLowerCase()}`, f: { job: { id: job.slug, label: job.name }, capability: { id: cap.slug, label: cap.name } } })
    return out
  }, [idx])

  const exampleQuery = useMemo(() => {
    if (!idx || !idx.jobs[0]) return null
    const job = idx.jobs[0]
    const cap = idx.axes.filter((a) => a.kind === 'capability' && a.models.some((m) => job.models.some((x) => x.key === m.key)))
      .sort((x, y) => y.voices - x.voices)[0]
    const top = idx.list.find((r) => (priceOf(r) ?? 0) > 0.5) || idx.list[0]
    const priceBand = BANDS[1]
    const f = { job: { id: job.slug, label: job.name }, price: { id: priceBand.id, label: `${priceBand.label} per 1M input` } }
    if (cap) f.capability = { id: cap.slug, label: cap.name }
    if (top) f.model = { id: modelId(top), label: shortName(top) }
    return { f, job: job.name, cap: cap?.name, priceBand: priceBand.label, model: top ? shortName(top) : null }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idx, prices])
  const cmpModels = cmpIds.map((id) => idx?.byId.get(id)).filter(Boolean)
  const minAt = Math.max(0, MIN_STEPS.indexOf(settings.minV))
  const activeSettings = (settings.minV !== DEFAULTS.minV ? 1 : 0) + (settings.problems !== DEFAULTS.problems ? 1 : 0)
    + (settings.kind !== DEFAULTS.kind ? 1 : 0) + (settings.view !== DEFAULTS.view ? 1 : 0) + (settings.sort !== DEFAULTS.sort ? 1 : 0)
  const findLabel = filters.model ? 'Find alternatives' : 'Find models'

  // NOT A SOFT 404 (2026-10-21): an unknown /best-ai-model/<job> or
  // /alternatives/<model> said nothing and kept the site's default head.
  if (missing) return <NotFound what={missing} back={{ to: '/best-ai-model', label: 'Open the best AI model picker' }} />

  return (
    <div className="mb-picker">
      <section className="tpl-mx tpl-mx--picker" aria-labelledby="h1-k">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/ai-models">Models</Link></li>
                <li><span aria-current="page">Best AI model picker</span></li>
              </ol>
            </nav>
            {/* ONE HEADING FOR EVERY VIEW (her call, 2026-10-21): a job's or a
                model's page names itself in its title and its results' heading. */}
            <h1 className="tpl-mx__title" id="h1-k"><span className="mib-underline mib-underline--ink">Best AI model picker</span></h1>
            <p className="tpl-mx__meta">
              {idx ? `${idx.list.length.toLocaleString('en-GB')} ${idx.list.length === 1 ? 'model or AI assistant' : 'models and AI assistants'} with a report on a job or capability · ` : ''}counted by person, never quoted · prices as providers advertise them
            </p>
            {/* THE SHORT ANSWER (2026-10-22, approved draft): a job's, a model's or a
                provider's page says what it is in one line; the picker's own otherwise.
                The job line names no model (her call: a count, not a verdict). */}
            <p className="tpl-mx__lead">
              {/* NAME FIRST (writing handover, 2026-12-22): a job or capability
                  name is a label, singular or plural as the vocabulary has it,
                  so it leads the sentence as a name instead of being bent into
                  "for coding agent". The list is many models, never "the best". */}
              {jobOnly ? `${ran.job.label}: ${plural(jobAxis?.models.length || 0, 'AI model')}, with how many engineers said each one worked or failed.`
                : capOnly ? `${ran.capability.label}: ${plural(capAxis?.models.length || 0, 'AI model')} engineers reported on, with how many said each one worked or failed.`
                : altOnly ? `${ran.model.label} alternatives engineers reported working on the same jobs and capabilities, with each one's price.`
                : ran?.provider ? `${ran.provider.label} alternatives: models from other providers that engineers reported working where ${ran.provider.label}'s ${plural(idx?.list.filter((r) => providerIdOf(r) === ran.provider.id).length || 0, 'model')} were used.`
                : <>Find <span className="mib-highlight">the best AI model for the job</span>, or a cheaper alternative to the one you use.</>}{' '}
              <Link className="mib-link mib-link--quiet" to="/methodology">
                <span className="mib-link__text">How we count reports</span><span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            </p>
            {!jobOnly && !capOnly && !altOnly && !ran?.provider && <div className="tpl-updated"><Freshness style={{ margin: 0 }} /></div>}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={benchArt} tone="t2" small num="Plate 1"
                   caption={idx ? `The bench. ${idx.list.length.toLocaleString('en-GB')} ${idx.list.length === 1 ? 'model or AI assistant' : 'models and AI assistants'} with reports, across ${idx.axes.length.toLocaleString('en-GB')} ${idx.axes.length === 1 ? 'job or capability' : 'jobs and capabilities'}.` : 'The bench.'} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">How the picks are made</span>
              Each pick is one rule over the counts, never a score. A cheaper model with problems is never offered as an alternative.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">Prices</span>
              Advertised input prices per 1M tokens, as providers publish them. No published price shows &ldquo;—&rdquo;, never $0.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-pickwrap">
        {unreadable && <Unreadable detail={unreadable} />}
        {err && <Notice icon={<IconAlert />}>{err}</Notice>}
        {!data && !err && !unreadable && <p className="mb-picker__wait" role="status">Loading what engineers reported…</p>}

        {idx && (
          <form className="tpl-searchcard" role="search" aria-label="Model picker" onSubmit={(e) => { e.preventDefault(); run() }}>
            <div className="tpl-searchcard__by">
              <span className="tpl-searchcard__k" id="by-k">Search by</span>
              <div className="mib-segmented tpl-byset" role="group" aria-labelledby="by-k">
                {TYPES.map((t) => (
                  <button type="button" key={t.id} className="tpl-by" aria-pressed={type === t.id} style={{ '--_dot': t.dot }}
                          onClick={() => { setType(t.id); setQ(''); setListOpen(true); setAct(0) }}>
                    <span className="mib-chip__dot" aria-hidden="true" />{t.plural}
                    {filters[t.id] && <span className="mb-picker__tick" aria-label=" (chosen)">✓</span>}
                  </button>
                ))}
              </div>
            </div>
            <div className="tpl-searchcard__row">
              <div className="mib-search tpl-searchcard__q mb-picker__combo" ref={comboRef} data-filled={q ? '' : undefined}>
                <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
                  <circle cx="7.5" cy="7.5" r="5" /><path d="M11.5 11.5 16 16" />
                </svg>
                <label className="mib-sr-only" htmlFor="pq-k">What to search for</label>
                <input className="mib-search__input" id="pq-k" type="search" value={q} placeholder={TYPE[type].ph}
                       role="combobox" aria-expanded={listOpen} aria-controls="pq-opts" aria-describedby="pqm-k" autoComplete="off"
                       onChange={(e) => { setQ(e.target.value); setListOpen(true); setAct(0) }}
                       onFocus={() => setListOpen(true)}
                       onKeyDown={(e) => {
                         if (e.key === 'ArrowDown') { e.preventDefault(); setListOpen(true); setAct((a) => Math.min(shownOpts.length - 1, a + 1)) }
                         else if (e.key === 'ArrowUp') { e.preventDefault(); setAct((a) => Math.max(0, a - 1)) }
                         else if (e.key === 'Enter') { e.preventDefault(); if (listOpen && q.trim() && shownOpts[act]) choose(shownOpts[act]); else run() }
                         else if (e.key === 'Escape') setListOpen(false)
                       }} />
                <button type="button" className="mib-search__clear" aria-label="Clear the search" onClick={() => setQ('')}>×</button>
                {listOpen && (
                  <div className="mb-picker__opts" id="pq-opts" role="listbox" aria-label={TYPE[type].plural}>
                    {shownOpts.length ? shownOpts.map((o, i) => (
                      <button type="button" key={o.id} role="option" aria-selected={i === act}
                              className="mb-picker__opt" onMouseEnter={() => setAct(i)} onClick={() => choose(o)}>
                        <span className="mb-picker__opt-pre">{o.pre}</span>
                        <span className="mb-picker__opt-label">{o.label}{filters[type]?.id === o.id && <em> ✓ chosen</em>}</span>
                        <span className="mb-picker__opt-sub">{o.sub}</span>
                      </button>
                    )) : <p className="mb-picker__opt mb-picker__opt--none">Nothing on the board matches &ldquo;{q}&rdquo;</p>}
                  </div>
                )}
              </div>
              <button type="submit" className="mib-btn mib-btn--primary tpl-searchcard__go" disabled={!has(filters)}>
                <span>{findLabel}</span><span aria-hidden="true">→</span>
              </button>
            </div>
            <p className="tpl-searchcard__msg" id="pqm-k" aria-live="polite">
              {pending ? `Press ${findLabel} to see the results.` : ''}
            </p>

            {/* WHAT FIND WILL SEARCH, while it differs from what is shown: once
                it runs, the results' own heading lists the same filters. */}
            {pending && (
              <div className="mib-active">
                <span className="mib-active__label">To search</span>
                <div className="mib-chip-group" role="list" aria-label="Filters to search">
                  {ORDER.filter((k) => filters[k]).map((k) => (
                    <span key={k} className="mib-chip mib-chip--removable mib-chip--sm" role="listitem">
                      {TYPE[k].label}: {filters[k].label}
                      <button type="button" className="mib-chip__remove" aria-label={`Remove ${TYPE[k].label} filter`} onClick={() => removeFilter(k)}>×</button>
                    </span>
                  ))}
                </div>
                <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-active__clear" onClick={clearAll}>Clear all</button>
              </div>
            )}
            {/* A WORKED EXAMPLE, built from what the board holds: one query with
                each part in the colour of the button it comes from, so a reader
                sees how they combine. Clicking it runs it. */}
            {exampleQuery && !ran && (
              <button type="button" className="tpl-example mb-picker__example" onClick={() => tryExample(exampleQuery.f)} title="Run this example">
                <span className="tpl-example__k">Example: how they combine</span>
                <span className="tpl-example__s">
                  I need a model for <Token t="job">{exampleQuery.job}</Token>
                  {exampleQuery.cap && <>{' '}good at <Token t="capability">{exampleQuery.cap}</Token></>}
                  {' '}under <Token t="price">{exampleQuery.priceBand}</Token>
                  {exampleQuery.model && <>,{' '}cheaper than <Token t="model">{exampleQuery.model}</Token></>}
                </span>
              </button>
            )}
            {!ran && (
              <p className="tpl-try">
                <span className="tpl-try__k">Try:</span>
                {examples.map((x) => <button type="button" key={x.label} className="mib-chip mib-chip--sm" onClick={() => tryExample(x.f)}>{x.label}</button>)}
              </p>
            )}
          </form>
        )}

        {idx && ran && (
          <div className="mib-results tpl-picker" ref={resultsRef}>
            <aside className={`mib-filters${sideOpen ? ' is-open' : ''}`} id="fp-k" aria-label="Filters">
              <div className="mib-filters__head">
                <p className="mib-eyebrow"><span className="mib-eyebrow__num">§</span>Index</p>
                <h2 className="mib-filters__title">View and filters</h2>
                <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-filters__clear" hidden={!settingsChanged}
                        onClick={() => { setSettings({ ...DEFAULTS, cheaper: !!ran.model }); setAxesShown(6); setOpen(new Set()) }}>Reset</button>
              </div>
              <div className="mib-filters__facets">
                <fieldset className="mib-facet">
                  <legend className="mib-facet__legend"><span className="mib-facet__num">01</span><span className="mib-facet__name">View</span></legend>
                  <ul className="mib-facet__list">
                    {VIEWS.map(([v, label]) => (
                      <li key={v}>
                        <label className="mib-check mib-check--radio">
                          <input className="mib-check__input" type="radio" name="view-k" checked={settings.view === v} onChange={() => set({ view: v })} />
                          <span className="mib-check__box" aria-hidden="true" />
                          <span className="mib-check__text"><span className="mib-leader__label">{label}</span></span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </fieldset>
                <fieldset className="mib-facet">
                  <legend className="mib-facet__legend"><span className="mib-facet__num">02</span><span className="mib-facet__name">Sort by</span></legend>
                  <div className="mib-select mib-select--sm">
                    <select aria-label="Sort cards by" value={settings.sort} onChange={(e) => set({ sort: e.target.value })}>
                      <option value="price">Cheapest</option>
                      <option value="voices">Most voices</option>
                    </select>
                  </div>
                </fieldset>
                <fieldset className="mib-facet">
                  <legend className="mib-facet__legend"><span className="mib-facet__num">03</span><span className="mib-facet__name">Minimum voices</span></legend>
                  <ul className="mib-facet__list">
                    <li>
                      {/* No `mib-range--min`: its "≥ " before "3+" said "at least" twice,
                          and the label already says it (handover, 2026-12-22). */}
                      <div className="mib-range">
                        <div className="mib-range__top">
                          <label className="mib-field__label" htmlFor="r-voices-k">At least this many people</label>
                          <output className="mib-range__out" htmlFor="r-voices-k">{settings.minV ? `${settings.minV} or more` : 'Any'}</output>
                        </div>
                        <div className="mib-range__track">
                          <input type="range" id="r-voices-k" min={0} max={MIN_STEPS.length - 1} step={1} value={minAt}
                                 aria-valuetext={settings.minV ? `${settings.minV} or more people` : 'Any number of people'}
                                 style={{ '--_pct': `${(minAt / (MIN_STEPS.length - 1)) * 100}%` }}
                                 onChange={(e) => { set({ minV: MIN_STEPS[Number(e.target.value)] }); setAxesShown(6) }} />
                          <div className="mib-range__ruler" aria-hidden="true" />
                        </div>
                        <div className="mib-range__scale" aria-hidden="true"><span>Any</span><span>3</span><span>10</span></div>
                      </div>
                    </li>
                  </ul>
                </fieldset>
                <fieldset className="mib-facet">
                  <legend className="mib-facet__legend"><span className="mib-facet__num">04</span><span className="mib-facet__name">Show</span></legend>
                  <ul className="mib-facet__list">
                    <li>
                      <label className="mib-check">
                        <input className="mib-check__input" type="checkbox" checked={settings.problems} onChange={(e) => set({ problems: e.target.checked })} />
                        <span className="mib-check__box" aria-hidden="true" />
                        <span className="mib-check__text"><span className="mib-leader__label">Show reported not working</span></span>
                      </label>
                    </li>
                    {ran.model && (
                      <li>
                        <label className="mib-check">
                          <input className="mib-check__input" type="checkbox" checked={settings.cheaper} onChange={(e) => set({ cheaper: e.target.checked })} />
                          <span className="mib-check__box" aria-hidden="true" />
                          <span className="mib-check__text"><span className="mib-leader__label">Cheaper only</span></span>
                        </label>
                      </li>
                    )}
                  </ul>
                </fieldset>
                {ran.model && !KINDS.some((k) => ran[k]) && (
                  <fieldset className="mib-facet">
                    <legend className="mib-facet__legend"><span className="mib-facet__num">05</span><span className="mib-facet__name">Report type</span></legend>
                    <ul className="mib-facet__list">
                      {['all', ...KINDS].map((k) => (
                        <li key={k}>
                          <label className="mib-check mib-check--radio">
                            <input className="mib-check__input" type="radio" name="type-k" checked={settings.kind === k} onChange={() => { set({ kind: k }); setAxesShown(6) }} />
                            <span className="mib-check__box" aria-hidden="true" />
                            <span className="mib-check__text"><span className="mib-leader__label">{{ all: 'All', job: 'Jobs', capability: 'Capabilities' }[k]}</span></span>
                          </label>
                        </li>
                      ))}
                    </ul>
                  </fieldset>
                )}
              </div>
              <div className="tpl-evlegend">
                <p className="mib-facet__legend"><span className="mib-facet__num">0{ran.model && !KINDS.some((k) => ran[k]) ? 6 : 5}</span><span className="mib-facet__name">Evidence legend</span></p>
                <ul>
                  <li><span className="mib-tribar__key--working">▲</span>Reported working</li>
                  <li><span className="mib-tribar__key--mixed">◆</span>Mixed reports</li>
                  <li><span className="mib-tribar__key--problems">▼</span>Reported not working</li>
                  <li><span className="mib-tribar__key--neutral">–</span>No side taken</li>
                </ul>
                <p>The big number on each card is its reports; prices are advertised input per 1M tokens. <a href="#mp-points">How we collect evidence</a></p>
              </div>
            </aside>
            <div className="mib-results__main">
              <button type="button" className="mib-btn mib-btn--secondary mib-filters-toggle tpl-vf" aria-controls="fp-k" aria-expanded={sideOpen} onClick={() => setSideOpen((o) => !o)}>
                View and filters <span className="mib-badge-count" data-zero={activeSettings ? undefined : ''}>{activeSettings || ''}</span><span aria-hidden="true">{sideOpen ? '▴' : '▾'}</span>
              </button>
              <div>
                {ran.provider ? <ProviderResults p={ran.provider} />
                  : ran.model
                  ? (idx.byId.get(ran.model.id) ? <ModelResults r={idx.byId.get(ran.model.id)} F={ran} /> : <Relax>That model is not on the board.</Relax>)
                  : (ran.job || ran.capability) ? <AxisResults F={ran} />
                    : <BudgetResults b={bandOf(ran)} />}
              </div>
              {/* THE CODING-AGENT JOB ONLY (writing handover, 2026-12-22,
                  6I): the one job whose readers run the tools Kite Pulse reads.
                  Kite Pulse estimates cost by model (overview §2). */}
              {jobOnly && ran.job.id === 'coding-agent' && (
                <KitePulseRoute pointsLeft>Picked a model? Kite Pulse estimates what it costs your team in practice, by model and tool.</KitePulseRoute>
              )}
              <ResultLinks />
              <details className="mb-picker__why">
                <summary>Why these results?</summary>
                <p>We show models from what engineers publicly reported, narrowed by your job, capability, budget and model. Each model is grouped by what its reports say, counted once per person, and shown only with at least {settings.minV || 1} {settings.minV > 1 ? 'people' : 'person'} reporting. Prices are what providers advertise.</p>
              </details>
            </div>
          </div>
        )}

        {/* BEFORE A SEARCH, ONE LINE (2026-11-03). */}
        {idx && !ran && (
          <p className="tpl-start">Choose a job, model, capability or budget above, then press <b>Find models</b>.</p>
        )}

        {/* HOW THE PICKER COUNTS, as plain notes. */}
        <ol className="tpl-method" id="mp-points" aria-label="How the picker counts">
          <li><b>Counts, not quotes.</b> We count different engineers (voices) and source posts (reports). No quotes, links or authors are shown, and research-only sources aren&apos;t counted.</li>
          <li><b>You choose how much evidence.</b> Starts at 3+ people. Choose &ldquo;Any&rdquo; to see all: 1–2 people are marked <span className="tpl-thin">thin evidence</span>, and a single report gets no chart.</li>
          <li><b>Working and problems, both shown.</b> Grouped as working, mixed, not working or no side taken. A cheaper model with problems is never offered as an alternative.</li>
          <li><b>Prices are advertised.</b> Input prices per 1M tokens, as providers publish them. No published price shows &ldquo;—&rdquo;, never $0.</li>
        </ol>

        {cmpModels.length > 0 && (
          <div className={`mib-tray${trayOpen ? ' is-expanded' : ''}`} role="region" aria-label="Compare" ref={trayRef}>
            <span className="mib-tray__count">Compare <b>{cmpModels.length}</b>/{COMPARE_MAX}</span>
            <div className="mib-tray__items" role="list" aria-label="Chosen models">
              {cmpModels.map((r, i) => (
                <span key={r.key} className="mib-chip mib-chip--removable mib-chip--sm" role="listitem" style={{ '--_c': ['var(--compare-a)', 'var(--compare-b)', 'var(--compare-c)'][i] }}>
                  <span className={`mib-chip__dot mib-marker mib-marker--sm ${['mib-marker--a', 'mib-marker--b', 'mib-marker--c'][i]}`} aria-hidden="true">{'ABC'[i]}</span>
                  {shortName(r)}
                  <button type="button" className="mib-chip__remove" aria-label={`Remove ${shortName(r)} from compare`} onClick={() => cmp.toggle(modelId(r))}>×</button>
                </span>
              ))}
            </div>
            <div className="mib-tray__actions">
              <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-tray__expand" aria-expanded={trayOpen} onClick={() => setTrayOpen((v) => !v)}>{trayOpen ? 'Hide' : 'Show'}</button>
              <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={() => setCmpIds([])}>Clear</button>
              <button type="button" className="mib-btn mib-btn--primary mib-btn--sm" disabled={cmpModels.length < 2}
                      onClick={() => navigate(comparePath(cmpModels.map(modelId), { from: 'reports' }))}>Compare</button>
            </div>
            <p className="mib-tray__msg" aria-live="polite">
              {cmpModels.length < 2 ? 'Tick one more to compare.' : cmpModels.length >= COMPARE_MAX ? `Compare holds up to ${COMPARE_MAX} models.` : ''}
            </p>
          </div>
        )}
        <div className="mib-tray-space" aria-hidden="true" />
      </div>
    </div>
  )
}

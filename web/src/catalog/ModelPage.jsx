import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { assistantsPage, evidenceFeed, localModels, modelCatalog, modelCatalogEntry, modelsHubJobs, reportsPage } from '../api'
import EvidencePreview from '../models/EvidencePreview'
import ModelBenchmarks, { useModelBenchmarks } from '../models/ModelBenchmarks'
import { fmtGiB } from '../vram/estimate'
import '../styles/news-stories.css'
import '../styles/models-hub.css'
import '../styles/model-page.css'
import Freshness from '../components/Freshness'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { catalogModelHead } from '../seo/pages'
import { DAYS_PER_MONTH, fmtUsd as fmtCost, workloadCost } from '../tokens/cost'
import { PERSONAS, personaOf } from '../tokens/personas'
import { SECTION_OF_KIND, evidencePath, fmtCtx, fmtDate, fmtUnitUsd, fmtUsd, modelPagePath } from './format'
import FeedLink from '../components/FeedLink'
import { useFollowed } from '../follow/follow'
import ModelPulse from '../follow/ModelPulse'
import LaunchVerdict from '../follow/LaunchVerdict'
import ModelMentions from '../community/ModelMentions'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import benchArt from '../design/art/model-bench.svg.html?raw'
import { typeLabel } from './types'
import '../design/model.css'

/**
 * ONE MODEL (2026-10-14), for every model the catalogue lists - not only the
 * ones engineers have reported on. ON THE TEAM'S LIBRARY since 2026-12-14
 * (anooj; local draft): the T06 "model file" (handover batch 01, approved
 * v0.7.0) - a catalogue masthead with four figures and their notes, a rail of
 * chapters, the chapters, and the notes and sources at the end.
 *
 *   §1 Reports       counted from the public view: the split, the jobs,
 *                    capabilities and metrics with the most voices, then what
 *                    the communities we watch said, what is new, and the launch
 *   §2 Evidence      the reports behind the counts (models/EvidencePreview)
 *   §3 Benchmarks    as each source publishes them (models/ModelBenchmarks)
 *   §4 Price & specs OpenRouter's list prices and listing; each feature true,
 *                    false or NOT STATED (rule 6)
 *   §5 Lifecycle     the dates, each with where it came from
 *   §6 Your cost     the token counter's arithmetic (tokens/cost.js) on this
 *                    model's prices, started from a persona
 *   §7 Run locally   GGUF file sizes, when we have them
 *   §8 More          the same provider's models, and where to read further
 *
 * What T06 draws and this page leaves out, because the board has no data for
 * it: a catalogue number, a summary drafted per model in §1 (the launch
 * verdict below carries the only approved one), vendor claims checked against
 * reports, a "mixed" polarity, and percentages beside the split (counts only).
 */

const KIND_LABEL = { job: 'Job', capability: 'Capability', metric: 'Metric' }
const FEATURES = [
  ['tools', 'Tool calling'],
  ['structured_output', 'Structured output'],
  ['reasoning', 'Reasoning mode'],
  ['vision_input', 'Image input'],
  ['prompt_caching', 'Prompt caching'],
]
/** A model type's colour on the library's modality mark. Each token is written
 *  out whole, so the token test can check every name (rule 12); a type with no
 *  colour here keeps the mark's own. */
const SERIES = {
  text: 'var(--series-text)', image: 'var(--series-image)', video: 'var(--series-video)',
  speech: 'var(--series-speech)', audio: 'var(--series-audio)',
  transcription: 'var(--series-transcription)', decisions: 'var(--series-decision)',
}

function Modality({ type }) {
  const c = SERIES[type]
  return <span className="mib-modality" style={c ? { '--_c': c } : undefined}>{typeLabel(type)}</span>
}

/** One row of the library's spec list: a label, a dotted leader, the value. */
function Spec({ label, children, small }) {
  return (
    <div className="mib-spec__row">
      <span className="mib-leader">
        <span className="mib-leader__label"><dt>{label}</dt></span>
        <span className="mib-leader__value"><dd>{children}</dd></span>
      </span>
      {small && <small>{small}</small>}
    </div>
  )
}

/** The catalogue's name without its "Provider: " prefix: the by-line names the provider. */
const shortName = (name) => String(name).split(': ').slice(-1)[0]

/** T06's ink underline, on the first word only: the library's underline does
 *  not wrap, and a model name at catalogue size would run off a phone. */
function Title({ name }) {
  const w = name.match(/^(\S+)(\s.*)?$/)
  if (!w) return name
  return <><span className="mib-underline mib-underline--ink">{w[1]}</span>{w[2] || ''}</>
}

const NotStated =({ children = 'not stated' }) => <span className="tpl-ns">{children}</span>

function Feature({ v }) {
  if (v == null) return <NotStated />
  return v ? 'Yes' : 'No'
}

/** A chapter: its eyebrow, its heading and its dek, then its content. */
function Chapter({ id, num, label, count, title, dek, children }) {
  return (
    <section className="tpl-chapter" id={id} aria-labelledby={`${id}-h`}>
      <header className="tpl-chapter__head">
        <Eyebrow num={num} label={label} count={count} />
        <h2 className="tpl-h2" id={`${id}-h`}>{title}</h2>
        {dek && <p className="tpl-dek">{dek}</p>}
      </header>
      {children}
    </section>
  )
}

const Tear = () => <div className="mib-tear mib-tearband tpl-tear" aria-hidden="true" />

function FollowButton({ id, name }) {
  const [, toggle, isFollowed] = useFollowed()
  const on = isFollowed(id)
  return (
    <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-pressed={on} onClick={() => toggle(id)}
            title={on ? `Stop following ${name}` : `Follow ${name}: it comes first on AI updates and the evidence feed, and this page tells you what is new since your last look`}>
      {on ? '✓ Following' : '+ Follow'}
    </button>
  )
}

/** The rail's link for the chapter being read carries aria-current. */
function useChapterSpy(ids) {
  const key = ids.join(' ')
  useEffect(() => {
    let frame = 0
    const update = () => {
      frame = 0
      const links = [...document.querySelectorAll('.mb-model .tpl-dossier__body .mib-rail a[href^="#"]')]
      let current = links[0] || null
      for (const a of links) {
        const t = document.getElementById(a.getAttribute('href').slice(1))
        if (t && t.getBoundingClientRect().top < window.innerHeight * 0.3) current = a
      }
      for (const a of links) {
        if (a === current) a.setAttribute('aria-current', 'location')
        else a.removeAttribute('aria-current')
      }
    }
    const on = () => { if (!frame) frame = requestAnimationFrame(update) }
    update()
    window.addEventListener('scroll', on, { passive: true })
    window.addEventListener('resize', on)
    return () => {
      window.removeEventListener('scroll', on)
      window.removeEventListener('resize', on)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [key])
}

/* ── §1 Reports ──────────────────────────────────────────────────────────── */

/**
 * The split, in reports, as the evidence feed counts it (judge/feed/items.py,
 * `_counts`): a report that found both working and problems counts once on
 * each side, so the three add up to more than the reports by `both`. The
 * total shown is the reports, and the double count is said in words.
 */
function Split({ m, split }) {
  const s = { positive: split.positive || 0, negative: split.negative || 0, neutral: split.neutral || 0 }
  const both = split.both || 0
  const total = s.positive + s.negative + s.neutral - both
  if (total <= 0) return null
  const label = `${total} reports: ${s.positive} working, ${s.negative} problems, ${s.neutral} neutral`
    + (both ? `; ${both} found both and count on each side` : '')
  return (
    <div className="mb-model__split">
      <p className="tpl-figlabel">
        <b>Fig. 1</b>All {total} reports on {m.name}, by what they found
        {both > 0 && `. ${both} found both working and problems, and count on each side`}
      </p>
      <div className="mib-tribar mib-tribar--lg">
        <span className="mib-tribar__total">{total} reports</span>
        <div className="mib-tribar__bar" role="img" aria-label={label}>
          <span className="mib-tribar__seg mib-tribar__seg--working" style={{ '--_v': s.positive }} />
          <span className="mib-tribar__seg mib-tribar__seg--problems" style={{ '--_v': s.negative }} />
          <span className="mib-tribar__seg mib-tribar__seg--neutral" style={{ '--_v': s.neutral }} />
        </div>
        <ul className="mib-tribar__legend" aria-hidden="true">
          <li className="mib-tribar__key mib-tribar__key--working"><span className="mib-tribar__glyph">▲</span>Working <b>{s.positive}</b></li>
          <li className="mib-tribar__key mib-tribar__key--problems"><span className="mib-tribar__glyph">▼</span>Problems <b>{s.negative}</b></li>
          <li className="mib-tribar__key mib-tribar__key--neutral"><span className="mib-tribar__glyph">–</span>Neutral <b>{s.neutral}</b></li>
        </ul>
      </div>
      <p className="tpl-more">
        <FeedLink to={evidencePath(m.id)} className="mib-link mib-link--mono ev-open">
          <span className="mib-link__text">Read the {total} reports</span><span className="mib-link__arrow" aria-hidden="true">→</span>
        </FeedLink>
      </p>
    </div>
  )
}

function Voices({ m }) {
  const [axes, setAxes] = useState(null)
  useEffect(() => {
    if (!m.voices) return undefined
    let alive = true
    reportsPage().then((r) => alive && setAxes(r.axes || [])).catch(() => alive && setAxes([]))
    return () => { alive = false }
  }, [m.voices])
  // EVERYTHING IT WAS REPORTED ON, HERE (2026-12-01): the most-voiced 8 first,
  // the rest one click away on this page.
  const [all, setAll] = useState(false)
  const every = useMemo(() => (axes || [])
    .map((a) => ({ a, row: a.models.find((x) => x.canonical === m.id) }))
    .filter((x) => x.row && x.row.voices > 0)
    .sort((x, y) => y.row.voices - x.row.voices || y.row.reports - x.row.reports), [axes, m.id])
  const top = all ? every : every.slice(0, 8)

  if (!m.voices) {
    return (
      <aside className="mib-callout mib-callout--note" role="note">
        <p className="mib-callout__label">No engineer voices yet</p>
        <p className="mib-callout__body">
          {m.in_registry
            ? 'We track this model and nobody we read has reported on it publicly.'
            : 'This model is not yet one we collect reports for.'} That is an absence of reports, not a verdict.
        </p>
      </aside>
    )
  }
  if (axes == null) return <div className="mb-model__skel" aria-hidden="true" />
  if (!every.length) return null
  return (
    <figure className="mib-ledger tpl-ledger">
      <div className="mib-ledger__head">
        <div className="mib-ledger__titles">
          <span className="mib-ledger__num">Table 1</span>
          <p className="mib-ledger__title" id="mp-topics">What they reported it on</p>
          <p className="mib-ledger__dek">
            {all ? `All ${every.length}` : `The ${top.length} most reported of ${every.length}`} jobs, capabilities and metrics, by
            people. One person can report on several, so the rows do not add up to {m.voices}.
          </p>
        </div>
      </div>
      <div className="mib-table-scroll" role="region" aria-labelledby="mp-topics" tabIndex={0}>
        <table className="mib-table" aria-labelledby="mp-topics">
          <thead>
            <tr>
              <th scope="col">Type</th><th scope="col">Topic</th>
              <th scope="col" className="is-num">▲ Working</th><th scope="col" className="is-num">▼ Problems</th>
              <th scope="col" className="is-num">– Neutral</th><th scope="col" className="is-num">People</th>
            </tr>
          </thead>
          <tbody>
            {top.map(({ a, row }) => {
              const s = row.split || {}
              const at = { section: SECTION_OF_KIND[a.kind], slug: a.slug }
              // EVERY COUNT OPENS ITS REPORTS (2026-10-21); a zero opens nothing.
              const side = (k) => (s[k] ? (
                <FeedLink to={evidencePath(m.id, { ...at, polarity: k })} title={`Read the ${s[k]} ${k} reports on ${a.name}`}>{s[k]}</FeedLink>
              ) : 0)
              return (
                <tr key={`${a.kind}:${a.slug}`}>
                  <td><span className="tpl-type">{KIND_LABEL[a.kind] || a.kind}</span></td>
                  <th scope="row"><FeedLink to={evidencePath(m.id, at)} title={`Read the ${row.reports} reports on ${a.name}`}>{a.name}</FeedLink></th>
                  {/* A METRIC CARRIES NO POLARITY (2026-10-15): a stated figure is
                      not praised or criticised, so its row shows no split. */}
                  {a.kind === 'metric'
                    ? <td className="is-num mb-model__nosplit" colSpan={3}>a stated figure, no side</td>
                    : <><td className="is-num">{side('positive')}</td><td className="is-num">{side('negative')}</td><td className="is-num">{side('neutral')}</td></>}
                  <td className="is-num"><b>{row.voices}</b></td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="mib-ledger__foot">
        <p className="mib-provenance">
          <span><b>Source</b></span><span>engineer reports, counted by person</span><span>each topic filed by the extractor, counted by code</span>
        </p>
        {every.length > 8 && (
          <p className="tpl-more">
            <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-expanded={all} onClick={() => setAll((v) => !v)}>
              {all ? 'Show the top 8' : `Show all ${every.length}`}
            </button>
          </p>
        )}
      </div>
    </figure>
  )
}

/* ── §4 Price & specs ────────────────────────────────────────────────────── */

/**
 * A FALLBACK PRICE IN ITS OWN UNIT (#602): LiteLLM's community list, for a
 * model OpenRouter does not price. Never shown as "per 1M tokens" and never
 * as the maker's price - the source, the host and the date read beside it.
 * No entry says so rather than leaving a blank (rule 6).
 */
function UnitPrice({ up, reason }) {
  if (reason) return <p className="tpl-calc__note">Fallback prices could not be read: {reason}.</p>
  if (!up) return <p className="tpl-calc__note">LiteLLM&apos;s community price list has no entry mapped to this model either.</p>
  return (
    <>
      <dl className="mib-spec">
        {up.figures.map((f) => (
          <Spec key={`${f.unit}-${f.direction}-${f.variant}`}
                label={`${f.label[0].toUpperCase() + f.label.slice(1)}${f.variant === 'default' ? '' : `, ${f.variant}`}`}>
            {fmtUnitUsd(f.usd)}
          </Spec>
        ))}
      </dl>
      <p className="tpl-calc__note">
        From <a href={up.source_url} target="_blank" rel="noreferrer">{up.source_label}</a>, for
        the host <code>{up.source_key}</code>, read {fmtDate(up.retrieved_at)}. Community-maintained,
        not the maker&apos;s price list; the figure without a resolution is LiteLLM&apos;s own base figure.
      </p>
    </>
  )
}

function PriceSpecs({ m }) {
  const free = m.price_state === 'free'
  return (
    <>
      <div className="tpl-twolists">
        <section aria-labelledby="mp-price">
          <h3 className="tpl-h3" id="mp-price">Price<small>US dollars<a className="mib-fn" href="#mp-notes" aria-label="Note 2">2</a></small></h3>
          {m.price_state === 'not_published' ? (
            <>
              <p className="tpl-dek">OpenRouter publishes no per-token price for this model{m.type_price || m.unit_price ? '' : ', and none we can show'}.</p>
              <UnitPrice up={m.unit_price} reason={m.unit_price_reason} />
            </>
          ) : (
            <dl className="mib-spec">
              <Spec label="Input" small="per 1M tokens">{free ? 'Free' : m.price_in == null ? <NotStated /> : fmtUsd(m.price_in)}</Spec>
              <Spec label="Output" small="per 1M tokens">{free ? 'Free' : m.price_out == null ? <NotStated /> : fmtUsd(m.price_out)}</Spec>
              <Spec label="Cached input" small="per 1M tokens">{m.price_cached_read == null ? <NotStated>not published</NotStated> : fmtUsd(m.price_cached_read)}</Spec>
            </dl>
          )}
          {m.type_price && (
            <dl className="mib-spec"><Spec label={m.type_price.label} small="per 1M">{fmtUsd(m.type_price.usd_per_million)}</Spec></dl>
          )}
        </section>
        <section aria-labelledby="mp-specs">
          <h3 className="tpl-h3" id="mp-specs">Specifications<small>as listed<a className="mib-fn" href="#mp-notes" aria-label="Note 2">2</a></small></h3>
          <dl className="mib-spec">
            <Spec label="Context window" small={m.context ? 'tokens' : null}>{m.context ? fmtCtx(m.context) : <NotStated />}</Spec>
            <Spec label="Longest answer" small={m.max_output_tokens ? 'tokens' : null}>{m.max_output_tokens ? fmtCtx(m.max_output_tokens) : <NotStated />}</Spec>
            <Spec label="Reads">{m.inputs.join(', ') || <NotStated />}</Spec>
            <Spec label="Writes">{m.outputs.join(', ') || <NotStated />}</Spec>
            {FEATURES.map(([k, label]) => <Spec key={k} label={label}><Feature v={m.features[k]} /></Spec>)}
            <Spec label="API identifier"><code>{m.id}</code></Spec>
          </dl>
        </section>
      </div>
      <div className="tpl-provline">
        <p className="mib-provenance">
          <span><b>Source</b></span>
          <span><a href={m.source} target="_blank" rel="noreferrer">OpenRouter&apos;s listing</a>, list prices</span>
          <span>a provider&apos;s own price can differ</span>
          <span>&ldquo;not stated&rdquo; means OpenRouter does not say, not that the model lacks it</span>
        </p>
      </div>
    </>
  )
}

/* ── §5 Lifecycle ────────────────────────────────────────────────────────── */

/** Days from today (UTC) to an ISO date: negative once it has passed. */
function daysUntil(iso) {
  const today = new Date(new Date().toISOString().slice(0, 10) + 'T00:00:00Z')
  return Math.round((new Date(`${iso}T00:00:00Z`) - today) / 86400000)
}
const inDays = (d) => (d < 0 ? `${-d} ${d === -1 ? 'day' : 'days'} ago` : d === 0 ? 'today' : `in ${d} ${d === 1 ? 'day' : 'days'}`)

/**
 * LIFECYCLE (2026-10-15): the dates a reader needs before building on a model,
 * each with where it came from, in date order on T06's line. "Not announced"
 * is said in those words: an absent retirement date is not a promise the
 * model stays (rule 6).
 */
function Lifecycle({ m }) {
  const lc = m.lifecycle || {}
  const items = [
    ['Released', lc.released, 'From our registry.'],
    ['Listed on OpenRouter', lc.listed, null],
    ['Knowledge cutoff', lc.knowledge_cutoff, lc.knowledge_cutoff_source ? `From ${lc.knowledge_cutoff_source}.` : null],
    ['Deprecated', lc.deprecated, 'From our registry.'],
    ...(lc.retirements || []).map((r) => ['Retires', r.date, `${r.source}: the date OpenRouter stops serving it.`]),
  ].filter(([, d]) => d).sort((a, b) => a[1].localeCompare(b[1]))
  const retiring = (lc.retirements || []).length > 0
  return (
    <>
      <ol className="tpl-life" aria-label={`${m.name} lifecycle`}>
        {items.map(([what, d, note]) => {
          const n = daysUntil(d)
          const label = what === 'Retires' && n < 0 ? 'Retired' : what
          return (
            <li key={`${what}-${d}`} className={`tpl-life__item ${n > 0 ? 'is-next' : 'is-done'}`}>
              <span className="tpl-life__dot" aria-hidden="true" />
              <p className="tpl-life__date"><time dateTime={d}>{fmtDate(d)}</time></p>
              <p className="tpl-life__what">{label}</p>
              <p className="tpl-life__note">{what === 'Retires' ? `${inDays(n)[0].toUpperCase()}${inDays(n).slice(1)}. ` : ''}{note}</p>
            </li>
          )
        })}
        {!retiring && (
          <li className="tpl-life__item is-none">
            <span className="tpl-life__dot" aria-hidden="true" />
            <p className="tpl-life__date">Not announced</p>
            <p className="tpl-life__what">Retirement</p>
            <p className="tpl-life__note">Neither OpenRouter nor our registry lists a date. That is not a promise it stays.</p>
          </li>
        )}
      </ol>
      {(lc.newer_from_provider || []).length > 0 && (
        <div className="mb-model__newer">
          <h3 className="tpl-h3">Listed more recently by {m.provider_name}</h3>
          <ul className="tpl-iother">
            {lc.newer_from_provider.map((x) => (
              <li key={x.id}><Link to={modelPagePath(x.id)}>{x.name}</Link> <small>{fmtDate(x.listed_at)}</small></li>
            ))}
          </ul>
          <p className="tpl-calc__note">Newer listings of the same kind from the same provider, not a statement that any of them replaces this one.</p>
        </div>
      )}
    </>
  )
}

/* ── §6 Your cost ────────────────────────────────────────────────────────── */

function Workload({ m }) {
  const first = PERSONAS[0]
  const [w, setW] = useState({ inTok: first.inTok, outTok: first.outTok, perDay: first.perDay, cached: first.cached })
  const num = (k, max) => (e) => setW({ ...w, [k]: Math.min(max ?? Infinity, Math.max(0, Math.floor(Number(e.target.value) || 0))) })
  const picked = personaOf(w)
  const tokenPriced = m.price_state === 'priced' && m.price_in != null && m.price_out != null
  const cost = tokenPriced
    ? workloadCost({ price_in: m.price_in, price_out: m.price_out, price_cached_read: m.price_cached_read },
      { inTok: w.inTok, outTok: w.outTok, callsPerDay: w.perDay, cachedShare: w.cached / 100 })
    : null
  const pick = (p) => setW({ inTok: p.inTok, outTok: p.outTok, perDay: p.perDay, cached: p.cached })
  const field = (id, label, k, unit, max) => (
    <div className="mib-field">
      <label className="mib-field__label" htmlFor={id}>{label}{unit && <small> {unit}</small>}</label>
      <input className="mib-num" id={id} type="number" min="0" max={max} step={k === 'cached' ? 5 : 1} value={w[k]} onChange={num(k, max)} />
    </div>
  )
  return (
    <div className="tpl-calc">
      <div className="tpl-calc__in">
        <fieldset className="tpl-calc__presets">
          <legend className="mib-field__label">A workload like</legend>
          <div className="mib-segmented mib-segmented--sm">
            {PERSONAS.map((p) => (
              <label key={p.key} className="mib-segmented__opt">
                <input type="radio" name="mp-workload" value={p.key} checked={picked?.key === p.key} onChange={() => pick(p)} />
                <span>{p.name}</span>
              </label>
            ))}
          </div>
          <p className="tpl-calc__note">{picked ? picked.scene : 'Your own numbers.'} Starting points, not measurements: replace them with yours.</p>
        </fieldset>
        <div className="tpl-calc__nums">
          {field('mp-in', 'Input tokens a call', 'inTok')}
          {field('mp-out', 'Output tokens a call', 'outTok')}
          {field('mp-calls', 'Calls a day', 'perDay')}
          {field('mp-cached', 'Input read from cache', 'cached', 'per cent', 100)}
        </div>
      </div>
      {cost ? (
        <div className="tpl-calc__out" aria-live="polite">
          <div className="mib-kpi tpl-calc__tile"><p className="mib-kpi__label">A call</p><p className="mib-kpi__value">{fmtCost(cost.perCall)}</p></div>
          <div className="mib-kpi tpl-calc__tile"><p className="mib-kpi__label">A day</p><p className="mib-kpi__value">{fmtCost(cost.perDay)}</p></div>
          <div className="mib-kpi tpl-calc__tile mib-kpi--key">
            <p className="mib-kpi__label">A month</p><p className="mib-kpi__value">{fmtCost(cost.perMonth)}</p>
            <p className="mib-kpi__sub">{DAYS_PER_MONTH} days at today&apos;s list price</p>
          </div>
        </div>
      ) : (
        <aside className="mib-callout mib-callout--note" role="note">
          <p className="mib-callout__body">
            {m.price_state === 'free' ? 'This is a free variant: OpenRouter lists no charge for it.'
              : 'This model is not priced per token on OpenRouter, so a token workload cannot be priced on it.'}
          </p>
        </aside>
      )}
      <p className="tpl-calc__note">
        List prices times your token counts{cost && cost.cache === 'none' && w.cached > 0
          ? '. No cached-read price is published for this model, so the cached share is priced at the full input rate'
          : cost && cost.cache === 'applied' ? ', with the cached share at the published cached-read price' : ''}.
        Cache writes and batch discounts are not included. For your own text, use the{' '}
        <Link to="/token-counter">token counter</Link>.
      </p>
    </div>
  )
}

/* ── the masthead's figures ──────────────────────────────────────────────── */

/** 1 + how many of `others` are strictly better: a tie shares the place. Every
 *  position is on a MEASURED value (price, context) or a count (people) among
 *  the catalogue's models of the same type, never on a score (rule 3). */
function place(others, value, better) {
  if (value == null) return null
  const vals = others.filter((v) => v != null)
  return { n: 1 + vals.filter((v) => (better === 'lower' ? v < value : v > value)).length, of: vals.length }
}

/** The lead: one sentence per fact, each from a count or a measured value, and
 *  each only where the catalogue has it (rule 6: nothing guessed). */
function verdict(m, ctx) {
  const out = []
  if (m.voices > 0) {
    const s = ctx.split
    out.push(`${m.voices} ${m.voices === 1 ? 'person has' : 'people have'} reported on ${m.name} in ${m.reports} ${m.reports === 1 ? 'post' : 'posts'}`
      + (s ? `: ${s.positive} reports of it working, ${s.negative} of problems and ${s.neutral} neutral.` : '.'))
  } else {
    out.push(`No engineer has reported on ${m.name} yet; that is an absence of reports, not a verdict.`)
  }
  if (m.price_state === 'free') out.push('OpenRouter lists it free.')
  else if (m.price_out > 0 && ctx.pricedOf) {
    out.push(`Its output price, ${fmtUsd(m.price_out)} per million tokens, is lower than ${ctx.cheaperThan} of the ${ctx.pricedOf} other priced ${ctx.typeName} models.`)
  } else if (m.price_state === 'not_published') out.push('OpenRouter publishes no per-token price for it.')
  if (m.context && ctx.ctxOf) out.push(`It takes ${fmtCtx(m.context)} tokens per request, more than ${ctx.smallerThan} of ${ctx.ctxOf}.`)
  if (ctx.benchCount) out.push(`${ctx.benchCount} benchmark${ctx.benchCount === 1 ? ' lists' : 's list'} a public value for it.`)
  return out.join(' ')
}

/**
 * A MODEL THE CATALOGUE DOES NOT LIST (2026-12-01, Parvathi's #702 review): the
 * server 301s every old /reviews/models/<id> here, so a model whose only page
 * was that one arrives at an /ai-models address with nothing behind it. It
 * moves on to its assistant page, or the picker on it when engineers reported
 * on it (catalog/modelHome.js); anything else is honestly not found.
 * Measured 2026-12-01: 20 of the 144 indexed /reviews/models pages.
 */
function AbsentModel({ id }) {
  const [to, setTo] = useState(undefined)
  useEffect(() => {
    let alive = true
    Promise.all([assistantsPage().catch(() => null), reportsPage().catch(() => null)]).then(([a, r]) => {
      if (!alive) return
      const asst = (a?.groups || []).some((g) => (g.assistants || []).some((x) => x.canonical_id === id))
      const reported = (r?.axes || []).some((ax) => ax.models.some((m) => m.canonical === id))
      setTo(asst ? `/ai-assistants/${id.split('/').map(encodeURIComponent).join('/')}`
        : reported ? `/best-ai-model?model=${encodeURIComponent(id)}` : null)
    })
    return () => { alive = false }
  }, [id])
  if (to === undefined) return <div className="mb-model mb-model__wait" />
  if (to) return <Navigate to={to} replace />
  return <NotFound what="model" back={{ to: '/ai-models', label: 'All AI models' }} />
}

export default function ModelPage({ id }) {
  const [state, setState] = useState({ m: null, err: null, absent: false })
  const [catalog, setCatalog] = useState(null)
  const [split, setSplit] = useState(null)
  const [local, setLocal] = useState(null)
  const [hubRules, setHubRules] = useState(null)
  const bench = useModelBenchmarks(id)
  useEffect(() => {
    let alive = true
    setState({ m: null, err: null })
    modelCatalogEntry(id)
      .then((m) => alive && setState({ m, err: null }))
      .catch((e) => alive && setState({ m: null, err: e.message || 'This model could not be read.', absent: e.status === 404 }))
    modelCatalog().then((c) => alive && setCatalog(c)).catch(() => alive && setCatalog({ models: [] }))
    // The working / problems split, in reports, as the evidence feed counts it.
    evidenceFeed(id).then((d) => alive && setSplit(d?.counts?.reports_by_polarity || null)).catch(() => alive && setSplit(null))
    localModels().then((d) => alive && setLocal((d.models || []).find((x) => x.openrouter === id) || null)).catch(() => alive && setLocal(null))
    modelsHubJobs().then((j) => alive && setHubRules(j.rules)).catch(() => alive && setHubRules(null))
    return () => { alive = false }
  }, [id])
  const m = state.m
  useHead(m ? catalogModelHead(m) : null)

  const type = m?.types?.[0]
  const peers = (catalog?.models || []).filter((x) => m && x.id !== m.id && (x.types || []).includes(type))
  const benchValues = bench.model?.series?.[0]?.values || []
  const benchCount = new Set(benchValues.map((v) => v.benchmark)).size
  const more = m ? (catalog?.models || []).filter((x) => x.provider === m.provider && x.id !== m.id)
    .sort((a, b) => b.voices - a.voices || (b.listed_at || '').localeCompare(a.listed_at || '')) : []
  const hasLocal = !!local

  // The chapters this model has, in order, so the rail and the § numbers agree.
  const chapters = m ? [
    ['reports', 'Reports', m.voices || null],
    ['evidence', 'Evidence', m.reports || null],
    ['benchmarks', 'Benchmarks', benchCount || null],
    ['price', 'Price & specs', null],
    ['lifecycle', 'Lifecycle', null],
    ['cost', 'Your cost', null],
    ...(hasLocal ? [['local', 'Run locally', null]] : []),
    ['more', 'More', null],
  ] : []
  useChapterSpy(chapters.map((c) => c[0]))
  const num = (k) => chapters.findIndex((c) => c[0] === k) + 1
  const cnt = (k) => chapters.find((c) => c[0] === k)?.[2] ?? undefined

  // NOT A SOFT 404 (2026-10-21): a model the catalogue does not list is "not
  // found" and noindex, not a page with an error line and the site's head -
  // unless it has a page elsewhere (AbsentModel, 2026-12-01).
  if (state.absent) return <AbsentModel id={id} />
  if (state.err) {
    return (
      <div className="mb-model tpl-wrap">
        <p className="mb-model__err">{state.err}</p>
        <Link className="mib-link mib-link--mono" to="/ai-models">← All models</Link>
      </div>
    )
  }
  if (!m) return <div className="mb-model tpl-wrap"><div className="mb-model__skel mb-model__skel--tall" aria-hidden="true" /></div>

  const priced = peers.filter((x) => x.price_out > 0)
  const withCtx = peers.filter((x) => x.context && x.price_out != null)
  const voiced = peers.filter((x) => x.voices > 0)
  const posPrice = m.price_out > 0 ? place(priced.map((x) => x.price_out), m.price_out, 'lower') : null
  const posCtx = m.context ? place(withCtx.map((x) => x.context), m.context, 'higher') : null
  const posVoices = m.voices > 0 ? place(voiced.map((x) => x.voices), m.voices, 'higher') : null
  const typeName = (typeLabel(type) || type || '').toLowerCase()
  const ctx = {
    split, typeName, benchCount,
    pricedOf: priced.length, cheaperThan: priced.filter((x) => x.price_out > m.price_out).length,
    ctxOf: withCtx.length, smallerThan: withCtx.filter((x) => x.context < m.context).length,
  }
  const topBench = benchValues.filter((v) => v.chart && v.percent != null).slice(0, 2)
  const ranks = [
    posVoices && <><b>#{posVoices.n} of {posVoices.of}</b> by people reporting</>,
    posCtx && <><b>#{posCtx.n} of {posCtx.of}</b> by context window, largest first</>,
    posPrice && <><b>#{posPrice.n} of {posPrice.of}</b> by output price, cheapest first</>,
  ].filter(Boolean)
  const shown = more.slice(0, 6)

  return (
    <div className="mb-model">
      <article className="tpl-dossier" aria-labelledby="mp-h1">
        <section className="mib-masthead mib-masthead--catalogue tpl-dossier__head" aria-labelledby="mp-h1">
          <div className="mib-masthead__inner">
            <div className="mib-masthead__grid">
              <div className="mib-masthead__main">
                <nav className="mib-breadcrumb" aria-label="Breadcrumb">
                  <ol>
                    <li><Link to="/ai-models">Models</Link></li>
                    {type && <li><Link to={`/ai-models/${encodeURIComponent(type)}`}>{typeLabel(type)}</Link></li>}
                    <li><span aria-current="page">{m.id}</span></li>
                  </ol>
                </nav>
                <p className="tpl-callno"><span>Model file</span><b>{m.id}</b></p>
                <h1 className="mib-masthead__title" id="mp-h1"><Title name={shortName(m.name)} /></h1>
                <p className="mib-masthead__by">
                  by <Link to={`/ai-models?provider=${encodeURIComponent(m.provider)}`}>{m.provider_name}</Link>{' '}
                  {m.types.map((t) => <Modality key={t} type={t} />)}
                  {m.listed_at && <span className="mib-masthead__dateline">listed <time dateTime={m.listed_at}>{fmtDate(m.listed_at)}</time></span>}
                </p>
                <div className="mib-masthead__actions">
                  {m.in_registry ? (
                    <Link className="mib-link mib-link--marked" to={`/compare?ids=${encodeURIComponent(m.id)}`}>
                      <span className="mib-link__text">Compare with another model</span><span className="mib-link__arrow" aria-hidden="true">→</span>
                    </Link>
                  ) : (
                    <span className="mb-model__nocmp" title="Comparisons are of what engineers report, so they cover the models we collect reports for">Not comparable yet</span>
                  )}
                  {m.in_registry && <FollowButton id={m.id} name={m.name} />}
                  <a className="mib-link mib-link--quiet mib-link--external" href={m.source} target="_blank" rel="noreferrer">
                    <span className="mib-link__text">On OpenRouter</span><span className="mib-link__arrow" aria-hidden="true">↗</span>
                  </a>
                </div>
                <p className="mib-masthead__lead">{verdict(m, ctx)}</p>
                {m.about ? (
                  <p className="mb-model__about">{m.about.text} <span>Our wording of the <a href={m.source} target="_blank" rel="noopener noreferrer">OpenRouter listing</a>, checked against it and approved by a person.</span></p>
                ) : m.description && (
                  <p className="mb-model__about">{m.description} <span>The <a href={m.source} target="_blank" rel="noopener noreferrer">OpenRouter listing</a>, as written.</span></p>
                )}
                <dl className="mib-databox">
                  <div className="mib-databox__item">
                    <dt>Engineer reports</dt>
                    <dd className="mib-databox__value">{m.voices ? <>{m.voices}<a className="mib-fn" href="#mp-fn-1" aria-label="Note 1">1</a><small>{m.voices === 1 ? 'person' : 'people'}</small></> : 'None yet'}</dd>
                    <dd className="mib-databox__sub">{m.voices ? `${m.reports} ${m.reports === 1 ? 'post' : 'posts'}` : 'an absence of reports, not a verdict'}</dd>
                  </div>
                  <div className="mib-databox__item">
                    <dt>Output · per 1M</dt>
                    <dd className="mib-databox__value">{m.price_state === 'free' ? 'Free' : m.price_out == null ? 'Not published' : fmtUsd(m.price_out)}<a className="mib-fn" href="#mp-fn-2" aria-label="Note 2">2</a></dd>
                    {m.price_in != null && m.price_state === 'priced' && <dd className="mib-databox__sub">input {fmtUsd(m.price_in)}{m.price_cached_read != null ? ` · cached ${fmtUsd(m.price_cached_read)}` : ''}</dd>}
                  </div>
                  <div className="mib-databox__item">
                    <dt>Context window</dt>
                    <dd className="mib-databox__value">{m.context ? fmtCtx(m.context) : 'Not stated'}<a className="mib-fn" href="#mp-fn-2" aria-label="Note 2">2</a></dd>
                    {m.max_output_tokens ? <dd className="mib-databox__sub">longest answer {fmtCtx(m.max_output_tokens)}</dd> : null}
                  </div>
                  <div className="mib-databox__item">
                    <dt>Benchmarks</dt>
                    <dd className="mib-databox__value">{bench.model === undefined ? '…' : benchCount ? <>{benchCount}<a className="mib-fn" href="#mp-fn-3" aria-label="Note 3">3</a><small>with a value</small></> : 'None listed'}</dd>
                    {topBench.length > 0 && <dd className="mib-databox__sub">{topBench.map((v) => `${v.label} ${v.display}`).join(' · ')}</dd>}
                  </div>
                </dl>
                <ol className="mib-footnotes">
                  <li id="mp-fn-1"><sup>1</sup>Engineer reports, counted by person. See <a href="#reports">§1</a>.</li>
                  <li id="mp-fn-2"><sup>2</sup>OpenRouter&apos;s listing and list prices. See <a href="#price">§{num('price')}</a>.</li>
                  <li id="mp-fn-3"><sup>3</sup>As each source publishes it; not re-run here. See <a href="#benchmarks">§{num('benchmarks')}</a>.</li>
                </ol>
                <Freshness modelIds={[m.id]} />
              </div>
              <aside className="mib-masthead__margin" aria-label="Notes on this file">
                <Plate svg={benchArt} tone="t3" num="Plate 1"
                       caption={m.voices ? `The bench. ${m.voices} ${m.voices === 1 ? 'engineer has' : 'engineers have'} written about ${m.name}, across ${m.reports} ${m.reports === 1 ? 'post' : 'posts'}.` : 'The bench.'} />
                {ranks.length > 0 && (
                  <p className="mib-note mib-note--left">
                    <span className="mib-note__label">Among {ctx.typeName} models</span>
                    {ranks.map((r, i) => <span key={i}>{r}{i < ranks.length - 1 ? '; ' : '.'}</span>)}
                  </p>
                )}
                <p className="mib-note">
                  <span className="mib-note__label">Counted, never scored</span>
                  A voice is one person; a report is one post. No figure on this file is a score.
                </p>
              </aside>
            </div>
          </div>
        </section>

        <div className="tpl-dossier__body">
          <nav className="mib-rail mib-rail--sticky mib-rail--auto" aria-label="Chapters">
            <p className="mib-rail__title">In this file</p>
            <ol>
              {chapters.map(([k, label, count], i) => (
                <li key={k}><a href={`#${k}`}><span className="mib-rail__num">§{i + 1}</span>{label}<span className="mib-rail__count">{count ?? ''}</span></a></li>
              ))}
            </ol>
          </nav>
          <div className="tpl-dossier__chapters">
            <Chapter id="reports" num={num('reports')} label="Reports" count={cnt('reports')} title="What engineers report"
                     dek="Counted by person: one engineer is one voice, however often they post. A count of reports, not a score.">
              {m.voices > 0 && split && <Split m={m} split={split} />}
              <Voices m={m} />
              {/* What the AI communities we watch said, as a count (2026-12-01, PROPOSED);
                  then what is new since your last look, and the launch. Each its own component. */}
              <div className="mb-model__parts">
                <ModelMentions id={m.id} name={m.name} />
                {m.in_registry && <ModelPulse id={m.id} />}
                {m.in_registry && <LaunchVerdict id={m.id} />}
              </div>
            </Chapter>
            <Tear />
            <Chapter id="evidence" num={num('evidence')} label="Evidence" count={cnt('evidence')} title="The reports behind the counts"
                     dek="Newest first. Each is the extractor's reading of one post, with the post one click away.">
              <div className="mb-model__parts"><EvidencePreview fixed={m} limit={hubRules?.feed_items || 6} /></div>
            </Chapter>
            <Chapter id="benchmarks" num={num('benchmarks')} label="Benchmarks" count={cnt('benchmarks')} title="On published benchmarks"
                     dek="Scores are printed as each source publishes them. The board does not re-run any benchmark, and scores from different benchmarks are not comparable.">
              <div className="mb-model__parts"><ModelBenchmarks model={bench.model} error={bench.error} id={m.id} /></div>
            </Chapter>
            <Tear />
            {/* The short answer's "<model> pricing" (2026-10-22) lives on as this heading. */}
            <Chapter id="price" num={num('price')} label="Price & specs" title={`${m.name} pricing and specs`}
                     dek="Printed from OpenRouter's listing. What engineers report it costing per task is in §1.">
              <PriceSpecs m={m} />
            </Chapter>
            <Chapter id="lifecycle" num={num('lifecycle')} label="Lifecycle" title="The dates to know before building on it">
              <Lifecycle m={m} />
            </Chapter>
            <Chapter id="cost" num={num('cost')} label="Your cost" title={<>What your workload would cost on <span className="tpl-nw">{m.name}</span></>}
                     dek="Choose a workload, or type your own token counts. Worked out from the list prices above.">
              <Workload m={m} />
            </Chapter>
            <Tear />
            {hasLocal && (
              <Chapter id="local" num={num('local')} label="Run locally" title="Run it locally"
                       dek={`File sizes measured from ${local.gguf_repo}: the weights alone; the memory a run needs also grows with the context you give it.`}>
                <dl className="mib-spec mb-model__quants">
                  {Object.entries(local.quants || {}).map(([q, v]) => <Spec key={q} label={q}>{fmtGiB(v.bytes)}</Spec>)}
                </dl>
                <p className="tpl-more">
                  <Link className="mib-link mib-link--mono" to={`/local-llm-vram-calculator?find=${encodeURIComponent(local.name)}`}>
                    <span className="mib-link__text">Check it against your hardware</span><span className="mib-link__arrow" aria-hidden="true">→</span>
                  </Link>
                </p>
              </Chapter>
            )}
            <Chapter id="more" num={num('more')} label="More" title="From the same provider, and further reading">
              <div className="tpl-more-grid">
                {shown.length > 0 ? (
                  <section aria-labelledby="mp-more">
                    <h3 className="tpl-h3" id="mp-more">More from {m.provider_name}<small>{shown.length} of {more.length} listed, most reported first</small></h3>
                    <ul className="mib-records mib-records--adapt tpl-records">
                      {shown.map((x) => (
                        <li key={x.id}>
                          <article className="mib-record mib-record--compact">
                            <div>
                              <h3 className="mib-record__name"><Link to={modelPagePath(x.id)}>{shortName(x.name)}</Link></h3>
                              <p className="mib-record__by">{x.voices ? `${x.voices} people reporting` : 'no reports yet'} {(x.types || []).slice(0, 1).map((t) => <Modality key={t} type={t} />)}</p>
                            </div>
                            <p className="mib-record__figs">
                              {x.price_out == null ? 'no rate' : x.price_out === 0 ? 'free' : fmtUsd(x.price_out)}
                              <small>{x.price_out > 0 ? ' / 1M out' : ''}{x.context ? ` · ${fmtCtx(x.context)}` : ''}</small>
                            </p>
                          </article>
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : <section><h3 className="tpl-h3">More from {m.provider_name}</h3><p className="tpl-calc__note">OpenRouter lists no other model from {m.provider_name}.</p></section>}
                <nav className="mib-related" aria-labelledby="mp-read">
                  <h3 className="mib-related__title" id="mp-read">Further reading</h3>
                  <ol className="mib-related__list">
                    {m.voices > 0 && (
                      <li><FeedLink to={evidencePath(m.id)} className="mib-related__item ev-open">
                        <b>Every report on {m.name}</b>
                        <span className="mib-leader"><span className="mib-leader__label">Evidence feed</span><span className="mib-leader__value">{m.reports} reports</span></span>
                      </FeedLink></li>
                    )}
                    {m.in_registry && (
                      <li><Link className="mib-related__item" to={`/compare?ids=${encodeURIComponent(m.id)}`}>
                        <b>{m.name} beside another model</b>
                        <span className="mib-leader"><span className="mib-leader__label">Compare</span><span className="mib-leader__value">pick the second</span></span>
                      </Link></li>
                    )}
                    <li><Link className="mib-related__item" to="/token-counter">
                      <b>Count the tokens in your own text</b>
                      <span className="mib-leader"><span className="mib-leader__label">Tool</span><span className="mib-leader__value">token counter</span></span>
                    </Link></li>
                    <li><Link className="mib-related__item" to="/methodology">
                      <b>How the board counts reports</b>
                      <span className="mib-leader"><span className="mib-leader__label">Method</span><span className="mib-leader__value">read it</span></span>
                    </Link></li>
                  </ol>
                </nav>
              </div>

              <section className="tpl-endnotes" id="mp-notes" aria-labelledby="mp-en">
                <h3 className="mib-sr-only" id="mp-en">Notes and sources</h3>
                <div className="tpl-endnotes__cols">
                  <div>
                    <h3 className="tpl-sources__title">Notes</h3>
                    <p className="tpl-sources__note">The figures marked 1, 2 and 3 at the top of this file.</p>
                    <ol className="mib-footnotes tpl-endnotes__fn">
                      <li><sup>1</sup>Engineer reports from every source this site reads, counted by person. A person who posts again is kept as evidence, not counted again.</li>
                      <li><sup>2</sup>OpenRouter&apos;s listing and list prices; a provider&apos;s own price can differ. &ldquo;Not stated&rdquo; means the listing does not say.</li>
                      <li><sup>3</sup>As each source publishes it. Benchmarks use different set-ups; scores are not comparable across them.</li>
                    </ol>
                  </div>
                  <div className="tpl-sources">
                    <h3 className="tpl-sources__title">Sources</h3>
                    <ol className="mib-sources">
                      <li><span><b>OpenRouter</b> · <a href={m.source} target="_blank" rel="noreferrer">{m.name} listing</a><small className="tpl-src-kind">provider listing</small></span></li>
                      {m.unit_price && <li><span><b>LiteLLM</b> · <a href={m.unit_price.source_url} target="_blank" rel="noreferrer">{m.unit_price.source_label}</a><small className="tpl-src-kind">community price list</small></span></li>}
                      {hasLocal && <li><span><b>Hugging Face</b> · {local.gguf_repo}<small className="tpl-src-kind">GGUF file sizes</small></span></li>}
                      {m.voices > 0 && <li><span><b>This board</b> · <FeedLink to={evidencePath(m.id)}>the evidence feed for {m.name}</FeedLink><small className="tpl-src-kind">engineer reports</small></span></li>}
                    </ol>
                  </div>
                </div>
              </section>
            </Chapter>
          </div>
        </div>
      </article>
    </div>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { assistantsPage, evidenceFeed, localModels, modelCatalog, modelCatalogEntry, modelsHubJobs, reportsPage } from '../api'
import EvidencePreview from '../models/EvidencePreview'
import ModelBenchmarks, { useModelBenchmarks } from '../models/ModelBenchmarks'
import { Sides } from '../news/stories'
import { fmtGiB } from '../vram/estimate'
import '../styles/news-stories.css'
import '../styles/models-hub.css'
import '../styles/model-page.css'
import Freshness from '../components/Freshness'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { catalogModelHead } from '../seo/pages'
import { DAYS_PER_MONTH, fmtUsd as fmtCost, workloadCost } from '../tokens/cost'
import PersonaPicker from '../tokens/PersonaPicker'
import { PERSONAS } from '../tokens/personas'
import { SECTION_OF_KIND, evidencePath, fmtCtx, fmtDate, fmtUnitUsd, fmtUsd, modelPagePath } from './format'
import FeedLink from '../components/FeedLink'
import FollowButton from '../follow/FollowButton'
import ModelPulse from '../follow/ModelPulse'
import LaunchVerdict from '../follow/LaunchVerdict'
import ModelMentions from '../community/ModelMentions'
import { typeLabel } from './types'

/**
 * ONE MODEL (2026-10-14), for every model the catalogue lists - not only the
 * ones engineers have reported on. Four parts, each from where it is recorded:
 *
 *   Price            OpenRouter's list prices (model_catalog)
 *   Your workload    the token counter's arithmetic (tokens/cost.js) on this
 *                    model's prices, started from a persona
 *   Specs            what the spec finder shows: context, output, inputs,
 *                    features - each feature true, false or NOT STATED (rule 6)
 *   Engineer voices  counted from the public view; the jobs and capabilities
 *                    with the most voices, and a link to every report
 */

const KIND_LABEL = { job: 'Job', capability: 'Capability', metric: 'Metric' }
const FEATURES = [
  ['tools', 'Tool calling'],
  ['structured_output', 'Structured output'],
  ['reasoning', 'Reasoning mode'],
  ['vision_input', 'Image input'],
  ['prompt_caching', 'Prompt caching'],
]

function Feature({ v }) {
  if (v == null) return <span className="mp2-na">Not stated</span>
  return v ? <span className="mp2-yes">Yes</span> : <span className="mp2-no">No</span>
}

function Workload({ m }) {
  const first = PERSONAS[0]
  const [w, setW] = useState({ inTok: first.inTok, outTok: first.outTok, perDay: first.perDay, cached: first.cached })
  const num = (k) => (e) => setW({ ...w, [k]: Math.max(0, Math.floor(Number(e.target.value) || 0)) })
  const tokenPriced = m.price_state === 'priced' && m.price_in != null && m.price_out != null
  const cost = tokenPriced
    ? workloadCost({ price_in: m.price_in, price_out: m.price_out, price_cached_read: m.price_cached_read },
      { inTok: w.inTok, outTok: w.outTok, callsPerDay: w.perDay, cachedShare: w.cached / 100 })
    : null
  return (
    <section className="card stack stack-3">
      <h2 className="mp2-h">What your workload would cost on {m.name}</h2>
      <PersonaPicker value={w} onPick={setW} />
      <div className="mp2-form">
        <label><span className="label">Input tokens / call</span><input type="number" min="0" value={w.inTok} onChange={num('inTok')} /></label>
        <label><span className="label">Output tokens / call</span><input type="number" min="0" value={w.outTok} onChange={num('outTok')} /></label>
        <label><span className="label">Calls / day</span><input type="number" min="0" value={w.perDay} onChange={num('perDay')} /></label>
        <label><span className="label">Input read from cache</span>
          <span className="mp2-pct"><input type="range" min="0" max="100" step="5" value={w.cached}
                 onChange={(e) => setW({ ...w, cached: Number(e.target.value) })} aria-label="Share of input read from cache" />
            <span className="tnum">{w.cached}%</span></span></label>
      </div>
      {cost ? (
        <div className="mp2-costs">
          <div><span>Per call</span><b>{fmtCost(cost.perCall)}</b></div>
          <div><span>Per day</span><b>{fmtCost(cost.perDay)}</b></div>
          <div className="big"><span>Per month ({DAYS_PER_MONTH} days)</span><b>{fmtCost(cost.perMonth)}</b></div>
        </div>
      ) : (
        <p className="mp2-na">
          {m.price_state === 'free' ? 'This is a free variant: OpenRouter lists no charge for it.'
            : 'This model is not priced per token on OpenRouter, so a token workload cannot be priced on it.'}
        </p>
      )}
      <p className="mp2-note">
        List prices times your token counts{cost && cost.cache === 'none' && w.cached > 0
          ? '. No cached-read price is published for this model, so the cached share is priced at the full input rate'
          : cost && cost.cache === 'applied' ? ', with the cached share at the published cached-read price' : ''}.
        Cache writes and batch discounts are not included. For your own text, use the{' '}
        <Link to="/token-counter">token counter</Link>.
      </p>
    </section>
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
  // the rest one click away on this page - the AI model reviews page that held
  // the full list was removed.
  const [all, setAll] = useState(false)
  const every = useMemo(() => (axes || [])
    .map((a) => ({ a, row: a.models.find((x) => x.canonical === m.id) }))
    .filter((x) => x.row && x.row.voices > 0)
    .sort((x, y) => y.row.voices - x.row.voices || y.row.reports - x.row.reports), [axes, m.id])
  const top = all ? every : every.slice(0, 8)

  if (!m.voices) {
    return (
      <section className="card stack stack-2">
        <h2 className="mp2-h">What engineers report</h2>
        <p className="mp2-na">
          No engineer voices yet. {m.in_registry
            ? 'We track this model and nobody we read has reported on it publicly.'
            : 'This model is not yet one we collect reports for.'} That is an absence of reports, not a verdict.
        </p>
      </section>
    )
  }
  return (
    <section className="card stack stack-2">
      <div className="mp2-row">
        <h2 className="mp2-h">What engineers report</h2>
        {/* EVERY COUNT HERE OPENS ITS REPORTS (2026-10-21): the evidence feed,
            narrowed the way the number was counted. */}
        <FeedLink to={evidencePath(m.id)} className="mp2-count ev-open"
              title={`Read the ${m.reports} reports behind this count`}>
          <b>{m.voices}</b> {m.voices === 1 ? 'voice' : 'voices'} · {m.reports} reports
        </FeedLink>
      </div>
      {axes == null ? <div className="skel" style={{ height: 120 }} /> : (
        <ul className="mp2-axes">
          {top.map(({ a, row }) => {
            const s = row.split || {}
            const at = { section: SECTION_OF_KIND[a.kind], slug: a.slug }
            // A zero opens nothing: an empty list says less than the 0 does.
            const side = (k, cls) => (s[k] ? (
              <FeedLink to={evidencePath(m.id, { ...at, polarity: k })} className={`${cls} ev-open`}
                    title={`Read the ${s[k]} ${k} reports on ${a.name}`}>{s[k]}</FeedLink>
            ) : <span className={cls}>0</span>)
            return (
              <li key={`${a.kind}:${a.slug}`}>
                <span className="mp2-kind">{KIND_LABEL[a.kind] || a.kind}</span>
                <FeedLink to={evidencePath(m.id, at)} className="mp2-axis ev-open"
                      title={`Read the ${row.reports} reports on ${a.name}`}>{a.name}</FeedLink>
                {/* A METRIC CARRIES NO POLARITY (2026-10-15): a stated figure is
                    not praised or criticised, so its row shows no split. */}
                {a.kind === 'metric' ? <span /> : (
                  <span className="mp2-split" title="Positive / negative / neutral reports">
                    {side('positive', 'p')}{side('negative', 'n')}{side('neutral', 'z')}
                  </span>
                )}
                <FeedLink to={evidencePath(m.id, at)} className="mp2-v ev-open"
                      title={`Read the reports these ${row.voices} voices wrote on ${a.name}`}>
                  {row.voices} {row.voices === 1 ? 'voice' : 'voices'}
                </FeedLink>
              </li>
            )
          })}
        </ul>
      )}
      {every.length > 8 && (
        <button type="button" className="btn btn-ghost" style={{ alignSelf: 'flex-start' }}
                aria-expanded={all} onClick={() => setAll((v) => !v)}>
          {all ? 'Show the top 8' : `Show all ${every.length} jobs, capabilities and metrics`}
        </button>
      )}
      <p className="mp2-note">Counted, never scored. A voice is one person; a report is one post.</p>
    </section>
  )
}

/** Days from today (UTC) to an ISO date: negative once it has passed. */
function daysUntil(iso) {
  const today = new Date(new Date().toISOString().slice(0, 10) + 'T00:00:00Z')
  return Math.round((new Date(`${iso}T00:00:00Z`) - today) / 86400000)
}

/**
 * LIFECYCLE (2026-10-15): the dates a reader needs before building on a model,
 * each with where it came from. Retirement first, because it is the one that
 * breaks a build. "No retirement announced" is said in those words: an absent
 * date is not a promise the model stays (rule 6).
 */
function Lifecycle({ m }) {
  const lc = m.lifecycle || {}
  const soonest = (lc.retirements || []).slice().sort((a, b) => a.date.localeCompare(b.date))[0]
  const d = soonest ? daysUntil(soonest.date) : null
  const rows = [
    ['Released', lc.released, 'registry'],
    ['Listed on OpenRouter', lc.listed, null],
    ['Knowledge cutoff', lc.knowledge_cutoff, lc.knowledge_cutoff_source],
    ['Deprecated', lc.deprecated, 'registry'],
  ].filter(([, v]) => v)
  return (
    <section className="card stack stack-2">
      <h2 className="mp2-h">Lifecycle</h2>
      <div className={`mp2-retire${soonest ? (d < 0 ? ' gone' : d <= 30 ? ' soon' : '') : ''}`}>
        {soonest ? (
          <>
            <b>{d < 0 ? `Retired ${fmtDate(soonest.date)}` : `Retires ${fmtDate(soonest.date)}`}</b>
            <span>{d < 0 ? `${-d} days ago` : d === 0 ? 'today' : `in ${d} ${d === 1 ? 'day' : 'days'}`}</span>
            <small>
              {lc.retirements.map((r) => `${fmtDate(r.date)} (${r.source})`).join(' · ')}: the date OpenRouter stops serving it
            </small>
          </>
        ) : (
          <><b>No retirement announced</b><small>Neither OpenRouter nor our registry lists a date. That is not a promise it stays.</small></>
        )}
      </div>
      {rows.length > 0 && (
        <dl className="mp2-dl">
          {rows.map(([label, v, src]) => (
            <div key={label}><dt>{label}{src && <span className="mp2-src"> · {src === 'registry' ? 'registry' : src}</span>}</dt><dd>{fmtDate(v)}</dd></div>
          ))}
        </dl>
      )}
      {(lc.newer_from_provider || []).length > 0 && (
        <div className="stack stack-1">
          <span className="label">Listed more recently by {m.provider_name}</span>
          <div className="mp2-newer">
            {lc.newer_from_provider.map((n) => (
              <Link key={n.id} to={modelPagePath(n.id)}>{n.name} <span>{fmtDate(n.listed_at)}</span></Link>
            ))}
          </div>
          <p className="mp2-note">Newer listings of the same kind from the same provider - not a statement that any of them replaces this one.</p>
        </div>
      )}
    </section>
  )
}

/**
 * A FALLBACK PRICE IN ITS OWN UNIT (#602): LiteLLM's community list, for a
 * model OpenRouter does not price. Never shown as "per 1M tokens" and never
 * as the maker's price - the source, the host and the date read beside it.
 * No entry says so rather than leaving a blank (rule 6).
 */
function UnitPrice({ up, reason }) {
  if (reason) return <p className="mp2-note">Fallback prices could not be read: {reason}.</p>
  if (!up) return <p className="mp2-note">LiteLLM's community price list has no entry mapped to this model either.</p>
  return (
    <>
      <dl className="mp2-dl">
        {up.figures.map((f) => (
          <div key={`${f.unit}-${f.direction}-${f.variant}`}>
            <dt>{f.label[0].toUpperCase() + f.label.slice(1)}{f.variant === 'default' ? '' : `, ${f.variant}`}</dt>
            <dd>{fmtUnitUsd(f.usd)}</dd>
          </div>
        ))}
      </dl>
      <p className="mp2-note">
        From <a href={up.source_url} target="_blank" rel="noreferrer">{up.source_label}</a>, for
        the host <code>{up.source_key}</code>, read {fmtDate(up.retrieved_at)}. Community-maintained,
        not the maker's price list; the figure without a resolution is LiteLLM's own base figure.
      </p>
    </>
  )
}

/* ── THE REDRAFT (2026-11-30, anooj; feat/data-representation) ─────────────────
 * Arranged the way Artificial Analysis arranges one model, within our rules:
 * a header, four tiles, a verdict built by code from counts and measured
 * values, a section nav, then the sections. Every "#n of N" is a position on a
 * MEASURED value (price, context) or a count (people) among the catalogue's
 * models of the same type - never a position from a score (rule 3). */

const SECTIONS = [
  ['reports', 'Reports'], ['evidence', 'Evidence'], ['benchmarks', 'Benchmarks'],
  ['price', 'Price & specs'], ['lifecycle', 'Lifecycle'], ['cost', 'Your cost'], ['local', 'Run locally'], ['more', 'More'],
]

/** 1 + how many of `others` are strictly better: a tie shares the place. */
function place(others, value, better) {
  if (value == null) return null
  const vals = others.filter((v) => v != null)
  return { n: 1 + vals.filter((v) => (better === 'lower' ? v < value : v > value)).length, of: vals.length }
}

function Tile({ href, title, big, sub, pos, posWhat }) {
  return (
    <a className="mpx-tile" href={href}>
      <span className="mpx-tile-h">{title}</span>
      <b className="mpx-tile-big">{big}</b>
      {pos && <span className="mpx-tile-pos">#{pos.n} of {pos.of} {posWhat}</span>}
      {sub && <span className="mpx-tile-sub">{sub}</span>}
    </a>
  )
}

/** The verdict: one sentence per fact, each from a count or a measured value,
 *  and each only where the catalogue has it (rule 6: nothing guessed). */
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
  if (to === undefined) return <div className="shell" style={{ minHeight: '40vh' }} />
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

  // NOT A SOFT 404 (2026-10-21): a model the catalogue does not list is "not
  // found" and noindex, not a page with an error line and the site's head -
  // unless it has a page elsewhere (AbsentModel, 2026-12-01).
  if (state.absent) return <AbsentModel id={id} />
  if (state.err) {
    return (
      <div className="shell section-tight stack stack-2">
        <p className="cat-hint">{state.err}</p>
        <Link to="/ai-models">← All models</Link>
      </div>
    )
  }
  if (!m) return <div className="shell section-tight"><div className="skel" style={{ height: 320 }} /></div>

  const type = m.types[0]
  const peers = (catalog?.models || []).filter((x) => x.id !== m.id && (x.types || []).includes(type))
  const priced = peers.filter((x) => x.price_out > 0)
  const withCtx = peers.filter((x) => x.context && x.price_out != null)
  const voiced = peers.filter((x) => x.voices > 0)
  const posPrice = m.price_out > 0 ? place(priced.map((x) => x.price_out), m.price_out, 'lower') : null
  const posCtx = m.context ? place(withCtx.map((x) => x.context), m.context, 'higher') : null
  const posVoices = m.voices > 0 ? place(voiced.map((x) => x.voices), m.voices, 'higher') : null
  const benchValues = bench.model?.series?.[0]?.values || []
  const benchCount = new Set(benchValues.map((v) => v.benchmark)).size
  const ctx = {
    split, typeName: (typeLabel(type) || type).toLowerCase(), benchCount,
    pricedOf: priced.length, cheaperThan: priced.filter((x) => x.price_out > m.price_out).length,
    ctxOf: withCtx.length, smallerThan: withCtx.filter((x) => x.context < m.context).length,
  }
  const more = (catalog?.models || []).filter((x) => x.provider === m.provider && x.id !== m.id)
    .sort((a, b) => b.voices - a.voices || (b.listed_at || '').localeCompare(a.listed_at || '')).slice(0, 6)
  const topBench = benchValues.filter((v) => v.chart && v.percent != null).slice(0, 2)
  const hasLocal = !!local

  return (
    <div className="nx mpx">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <Link to="/ai-models" className="nx-name is-link">Models</Link>
          <span className="nx-date"><Link to={`/ai-models?provider=${encodeURIComponent(m.provider)}`}>{m.provider_name}</Link></span>
          <span className="nx-mast-meta">{m.id}{m.listed_at ? ` · listed ${fmtDate(m.listed_at)}` : ''}</span>
        </div>
      </header>

      <div className="shell mpx-head">
        <div className="mpx-title-row">
          <h1 className="mpx-title">{m.name}</h1>
          <div className="mp2-actions">
            {m.in_registry && <FollowButton id={m.id} name={m.name} />}
            {m.in_registry
              ? <Link to={`/compare?ids=${encodeURIComponent(m.id)}`} className="btn btn-ghost">Compare with…</Link>
              : <span className="mp2-na" title="Comparisons are of what engineers report, so they cover the models we collect reports for">Not comparable yet</span>}
            <a href={m.source} target="_blank" rel="noreferrer" className="btn btn-quiet">On OpenRouter ↗</a>
          </div>
        </div>
        <div className="cat-badges">
          {m.types.map((t) => <span key={t} className={`cat-type t-${t}`}>{typeLabel(t)}</span>)}
        </div>

        <div className="mpx-tiles">
          <Tile href="#reports" title="Engineer reports"
                big={m.voices ? `${m.voices} people` : 'None yet'}
                pos={posVoices} posWhat={`${ctx.typeName} models, by people reporting`}
                sub={m.voices ? (split ? <Sides positive={split.positive} negative={split.negative} neutral={split.neutral} /> : `${m.reports} reports`) : 'An absence of reports, not a verdict'} />
          <Tile href="#price" title="Output price / 1M"
                big={m.price_state === 'free' ? 'Free' : m.price_out == null ? 'Not published' : fmtUsd(m.price_out)}
                pos={posPrice} posWhat={`priced ${ctx.typeName} models, cheapest first`}
                sub={m.price_in != null && m.price_state === 'priced' ? `Input ${fmtUsd(m.price_in)}${m.price_cached_read != null ? ` · cached ${fmtUsd(m.price_cached_read)}` : ''}` : null} />
          <Tile href="#price" title="Context window"
                big={m.context ? `${fmtCtx(m.context)} tokens` : 'Not stated'}
                pos={posCtx} posWhat={`${ctx.typeName} models, largest first`}
                sub={m.max_output_tokens ? `Longest answer ${fmtCtx(m.max_output_tokens)} tokens` : null} />
          <Tile href="#benchmarks" title="Benchmarks"
                big={bench.model === undefined ? '…' : benchCount ? `${benchCount} with a value` : 'None listed'}
                sub={topBench.length ? topBench.map((v) => `${v.label} ${v.display}`).join(' · ') : null} />
        </div>

        <p className="mpx-verdict">{verdict(m, ctx)}</p>
        {m.about ? (
          <p className="mpx-about">{m.about.text} <span className="mp2-about-by">Our wording of the <a href={m.source} target="_blank" rel="noopener noreferrer">OpenRouter listing</a>, checked against it and approved by a person</span></p>
        ) : m.description && (
          <p className="mpx-about">{m.description} <span className="mp2-about-by">(the <a href={m.source} target="_blank" rel="noopener noreferrer">OpenRouter listing</a>, as written)</span></p>
        )}
        <Freshness modelIds={[m.id]} style={{ margin: 0 }} />
      </div>

      <nav className="mpx-nav" aria-label="On this page">
        <div className="shell">
          {SECTIONS.filter(([k]) => k !== 'local' || hasLocal).map(([k, l]) => <a key={k} href={`#${k}`}>{l}</a>)}
        </div>
      </nav>

      <div className="shell mpx-body">
        <section id="reports" className="mpx-sec">
          {/* No heading of its own: Voices, the pulse and the launch verdict each carry theirs. */}
          <Voices m={m} />
          {/* 2026-12-01 (PROPOSED): what the AI communities we watch said, as a count. */}
          <ModelMentions id={m.id} name={m.name} />
          {m.in_registry && <ModelPulse id={m.id} />}
          {m.in_registry && <LaunchVerdict id={m.id} />}
        </section>

        <section id="evidence" className="mpx-sec">
          <h2 className="nx-rule"><span>Evidence feed</span><em>the reports behind the counts, newest first</em></h2>
          <EvidencePreview fixed={m} limit={hubRules?.feed_items || 6} />
        </section>

        <section id="benchmarks" className="mpx-sec">
          <h2 className="nx-rule"><span>Benchmarks</span><em>as each source publishes them</em></h2>
          <ModelBenchmarks model={bench.model} error={bench.error} id={m.id} />
        </section>

        <section id="price" className="mpx-sec">
          {/* The short answer's "<model> pricing" (2026-10-22) lives on as this
              heading: the keyword in the content, not a sentence for it. */}
          <h2 className="nx-rule"><span>{m.name} pricing and specs</span></h2>
          <div className="mp2-grid">
            <div className="stack stack-2">
              <h3 className="nx-day-h">Price</h3>
              {m.price_state === 'not_published' ? (
                <>
                  <p className="mp2-na">OpenRouter publishes no per-token price for this model{m.type_price || m.unit_price ? '' : ', and none we can show'}.</p>
                  <UnitPrice up={m.unit_price} reason={m.unit_price_reason} />
                </>
              ) : (
                <dl className="mp2-dl">
                  <div><dt>Input / 1M tokens</dt><dd>{m.price_state === 'free' ? 'Free' : m.price_in == null ? '—' : fmtUsd(m.price_in)}</dd></div>
                  <div><dt>Output / 1M tokens</dt><dd>{m.price_state === 'free' ? 'Free' : m.price_out == null ? '—' : fmtUsd(m.price_out)}</dd></div>
                  <div><dt>Cached input / 1M</dt><dd>{m.price_cached_read == null ? <span className="mp2-na">Not published</span> : fmtUsd(m.price_cached_read)}</dd></div>
                </dl>
              )}
              {m.type_price && <dl className="mp2-dl"><div><dt>{m.type_price.label} / 1M</dt><dd>{fmtUsd(m.type_price.usd_per_million)}</dd></div></dl>}
              <p className="mp2-note">OpenRouter&apos;s list prices; a provider&apos;s own price can differ.</p>
            </div>
            <div className="stack stack-2">
              <h3 className="nx-day-h">Specs</h3>
              <dl className="mp2-dl">
                <div><dt>Context window</dt><dd>{m.context ? fmtCtx(m.context) : <span className="mp2-na">Not stated</span>}</dd></div>
                <div><dt>Longest answer</dt><dd>{m.max_output_tokens ? `${fmtCtx(m.max_output_tokens)} tokens` : <span className="mp2-na">Not stated</span>}</dd></div>
                <div><dt>Reads</dt><dd>{m.inputs.join(', ') || '—'}</dd></div>
                <div><dt>Writes</dt><dd>{m.outputs.join(', ') || '—'}</dd></div>
                {FEATURES.map(([k, label]) => <div key={k}><dt>{label}</dt><dd><Feature v={m.features[k]} /></dd></div>)}
              </dl>
              <p className="mp2-note">&quot;Not stated&quot; means OpenRouter does not say - not that the model lacks it.</p>
            </div>
          </div>
        </section>

        <section id="lifecycle" className="mpx-sec"><Lifecycle m={m} /></section>

        <section id="cost" className="mpx-sec"><Workload m={m} /></section>

        {hasLocal && (
          <section id="local" className="mpx-sec">
            <h2 className="nx-rule"><span>Run it locally</span><em>file sizes measured from {local.gguf_repo}</em></h2>
            <ul className="mpx-quants">
              {Object.entries(local.quants || {}).map(([q, v]) => (
                <li key={q}><span>{q}</span><b>{fmtGiB(v.bytes)}</b></li>
              ))}
            </ul>
            <p className="mp2-note">
              The weights alone; the memory a run needs also grows with the context you give it.{' '}
              <Link to={`/local-llm-vram-calculator?find=${encodeURIComponent(local.name)}`}>Check it against your hardware →</Link>
            </p>
          </section>
        )}

        {more.length > 0 && (
          <section id="more" className="mpx-sec">
            <h2 className="nx-rule"><span>More from {m.provider_name}</span><em>most reported first</em></h2>
            <div className="mpx-more">
              {more.map((x) => (
                <Link key={x.id} to={modelPagePath(x.id)}>
                  <b>{String(x.name).split(': ').slice(-1)[0]}</b>
                  <span>{x.voices ? `${x.voices} people` : 'no reports yet'} · {x.price_out == null ? 'no rate' : x.price_out === 0 ? 'free' : `${fmtUsd(x.price_out)} out`} · {x.context ? fmtCtx(x.context) : '—'}</span>
                </Link>
              ))}
            </div>
          </section>
        )}
      </div>
    </div>
  )
}


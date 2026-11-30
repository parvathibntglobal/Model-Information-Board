import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { reportsPage, BoardUnreadable } from '../api'
import Freshness from '../components/Freshness'
import { Notice, Unreadable } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { useHead } from '../seo/head'
import { inSentence, reportsIndex } from '../seo/pages'
import { comparePath } from '../compare/path'
import { SECTION_OF_KIND, evidencePath } from '../catalog/format'
import SeatedFeedLink from '../components/FeedLink'
import { GROUPS, KIND, KINDS, MINS, build, modelId, phrase, plural, providerOf, shortName } from '../models/reviewCounts'
import { ReviewAxes, ReviewModels } from '../models/ReviewTables'

/**
 * REPORTS (2026-10-14): the demo's Reports page (model-information-board-home-
 * demo.html) on live data. What engineers report about each AI model, by job,
 * capability and metric - COUNTED, NEVER QUOTED, and a model is shown on an
 * axis only where at least N different people reported on it.
 *
 * THE DATA IS `/reports` (judge/reports.py): the board's own counts over the
 * PUBLIC view, so a withheld source adds nothing here. No quote, link, author
 * or platform name reaches this page. Its one way out is the EVIDENCE FEED
 * (2026-10-21, PROPOSED): the counts on a model's tile and on each ranked row
 * open the reports behind them, narrowed the way they were counted - our
 * paraphrases with their sources, never a quote (routes/Evidence.jsx).
 *
 * THE ADDRESS HOLDS THE STATE: each section is its own page (see the routes
 * above `Reports`), with `?min=3|10` and `?multi=1` for the threshold. A view
 * can be sent to somebody, and the nav's Reports menu opens each page.
 *
 * NOTHING IS A SCORE. The phrases ("Mostly working") are a fixed rule over the
 * counts (`phrase`), and the order on an axis is the board's own.
 */

// ── into the evidence feed ──────────────────────────────────────────────────
// A count opens its reports. Inside a tile or row that is itself clickable, so
// the click and Enter stop here rather than also opening the tile.
// A link only for a seated model (components/FeedLink.jsx).
const stop = (e) => e.stopPropagation()
function FeedLink({ to, title, className = 'ev-open', style, fallback, children }) {
  return (
    <SeatedFeedLink to={to} className={className} style={style} title={title} aria-label={title}
                    fallback={fallback} onClick={stop} onKeyDown={stop}>{children}</SeatedFeedLink>
  )
}

// ── pictures ────────────────────────────────────────────────────────────────
// `to(polarity)`, when given, makes each count open that side's reports in the
// evidence feed; the picture then holds links, so it is a group, not an img.
function VChart({ s, to }) {
  const vals = [['pos', 'positive', s.positive], ['neg', 'negative', s.negative], ['neu', 'neutral', s.neutral]]
  const num = (word, v) => (to && v > 0
    ? <FeedLink to={to(word)} title={`Open the ${v} ${word} ${v === 1 ? 'report' : 'reports'} behind this count`}>{v}</FeedLink>
    : v)
  const nz = vals.filter((v) => v[2] > 0)
  if (nz.length === 1) {
    const [c, word, v] = nz[0]
    const col = c === 'pos' ? 'var(--pass)' : c === 'neg' ? 'var(--fail)' : 'var(--neutral)'
    return (
      <div className="rp-oneline" role={to ? 'group' : 'img'} aria-label={`All ${v} reports ${word}`}>
        <div className="rp-line" style={{ background: col }} />
        <div className="rp-cap" style={{ color: c === 'neu' ? 'var(--rp-text-1)' : col }}>
          {to ? <FeedLink to={to(word)} title={`Open the ${plural(v, 'report')} behind this count`}>All {plural(v, 'report')} {word}</FeedLink>
            : <>All {plural(v, 'report')} {word}</>}
        </div>
      </div>
    )
  }
  const max = Math.max(1, ...vals.map((v) => v[2]))
  return (
    <>
      <div className="rp-vchart" role={to ? 'group' : 'img'} aria-label={`${s.positive} positive, ${s.negative} negative, ${s.neutral} neutral`}>
        {vals.map(([c, word, v]) => (
          <div key={c} className={`rp-vcol rp-v-${v ? c : 'zero'}`}>
            <span className="rp-val">{num(word, v)}</span>
            <span className="rp-vb" style={{ height: v ? Math.max(6, (72 * v) / max) : 2 }} />
          </div>
        ))}
      </div>
      <div className="rp-vlabels"><span>Positive</span><span>Negative</span><span>Neutral</span></div>
      {s.both > 0 && <div className="rp-both-note">{plural(s.both, 'report')} said both, counted in each bar</div>}
    </>
  )
}

function Legend() {
  return (
    <div className="rp-legend">
      <span><i className="rp-c-pos" />positive</span><span><i className="rp-c-neg" />negative</span>
      <span><i className="rp-c-neu" />neutral</span><span><i className="rp-c-both" />both</span>
    </div>
  )
}

/** The ten rules behind every number, worded as the demo words them. Shared by
 *  the "How the reports work" section and the "How we count" drawer. */
function MethodBoxes({ min, multi, withheld }) {
  const box = (no, title, body) => (
    <div className="rp-mbox"><h3><span className="rp-no">{no}</span>{title}</h3>{body}</div>
  )
  return (
    <div className="rp-mgrid2">
      {box('01', 'Who is shown', <p>A model appears on a job, capability or metric only when <b>at least {min} different people</b> reported on that model for it{multi ? <>, <b>on at least two platforms</b></> : ''}. One voice or one report is never enough. An axis is listed when at least one model qualifies.</p>)}
      {box('02', 'Voices and reports', <p>A <b>voice</b> is one distinct author; a <b>report</b> is one distinct source document. Two comments by one person are one voice. An author we cannot identify adds a report but no voice. One person on two platforms is not yet linked, so voices are an upper bound.</p>)}
      {box('03', 'Not shown is not a judgement', <p>A model or axis below the threshold has too few voices <i>yet</i>. Every page says how many were left out, so &quot;not discussed enough&quot; never reads as &quot;bad&quot;.</p>)}
      {box('04', 'Positive, negative, neutral', <><p>Each report is labelled by our classifier, and every label is tied to text that code has checked exists in the source. A report can be both positive and negative; it is counted on both sides and the page says so.</p><div style={{ marginTop: 8 }}><Legend /></div></>)}
      {box('05', 'No scores', <p>Nothing here is a score or a rating. The short phrases are built from the counts by a fixed rule: <i>working</i> when no report took the other side, <i>mostly</i> when one side has at least three times the other, <i>mixed</i> otherwise.</p>)}
      {box('06', 'How models are ranked on an axis', <p>Three groups, in this order: models with at least one report of it working, models with only neutral reports, models with problems and none working. Inside the first group, models whose reports more consistently say it worked rank higher, with more reports giving more confidence. The other groups rank by number of reports. The bars share one scale, so lengths compare across rows.</p>)}
      {box('07', 'Sources', <p>Every source we read is counted in these totals{withheld ? <> (<b>{withheld.toLocaleString()}</b> entries left out)</> : ''}. Some are never quoted, linked or named on public pages, and no count here is split by platform. No quote, link or author is ever shown.</p>)}
      {box('08', 'Counts are floors', <p>Axes are named in an open vocabulary, so one subject can be split across two names until a person merges them. When that happens, counts can only go up.</p>)}
      {box('09', 'Specs and costs are advertised', <p>Context windows, prices and features come from our registry: what providers publish about their own models. They are not evidence and never change what these pages count. A model with no published price shows &quot;—&quot;, never $0.</p>)}
      {box('10', 'Discussions are separate', <p>Comments are readers&apos; own experiences. They appear beside the counts but are never added to them.</p>)}
    </div>
  )
}

function HowWeCount({ min, multi, withheld, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  // ON THE BODY, NOT INSIDE THE PAGE: a parent of the page creates its own
  // stacking and containing box, which put the drawer under the sticky nav and
  // let its header scroll away. A portal keeps it a true full-screen layer.
  return createPortal(
    <div className="rp rp-overlay" onClick={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="rp-drawer" role="dialog" aria-modal="true" aria-label="How we count">
        <div className="rp-dhead">
          <div><h2>How we count</h2><p>The rules behind every number on these pages.</p></div>
          <button type="button" className="rp-btn rp-close" onClick={onClose} aria-label="Close How we count">✕ Close</button>
        </div>
        <MethodBoxes min={min} multi={multi} withheld={withheld} />
      </div>
    </div>,
    document.body,
  )
}

/** A breadcrumb step: reachable by keyboard as well as by mouse. */
/** A breadcrumb is a real link (2026-10-21), so a crawler can climb back up too. */
function Crumb({ to, children }) {
  return <Link to={to} onClick={() => window.scrollTo({ top: 0 })}>{children}</Link>
}

// ── views ───────────────────────────────────────────────────────────────────
function ModelView({ v, id, min, multi, href }) {
  const r = v.models.find((x) => modelId(x) === id || x.key === id)
  const base = r || [...v.all.values()].find((x) => modelId(x) === id || x.key === id)
  // The model's name and the trail back are in the page's masthead (2026-11-30).
  if (!r) {
    return <div className="rp-empty">{base ? `${shortName(base)} has no job, capability or metric with ${min}+ voices${multi ? ' from 2+ platforms' : ''}. Lower the threshold to see it.` : 'There is no model at this address.'}</div>
  }
  return (
    <>
      <div className="rp-mhead">
        <div>
          <div className="rp-prov">{providerOf(r)}</div>
          {r.canonical && <div className="rp-mid">{r.canonical}</div>}
        </div>
        <FeedLink to={evidencePath(modelId(r))} fallback={null}>Every report on {shortName(r)} →</FeedLink>
      </div>
      <div className="rp-chips">
        {KINDS.map((k) => { const n = r.axes[k.id].length; return <span key={k.id} className="rp-chip">{n} {n === 1 ? k.one : k.label.toLowerCase()}</span> })}
      </div>
      {r.below > 0 && (
        <p className="rp-below">Also discussed on {r.below} more {r.below === 1 ? 'job, capability or metric' : 'jobs, capabilities or metrics'} with fewer than {min} voices{multi ? ' or from one platform' : ''}. Not shown, and not a judgement.</p>
      )}
      {KINDS.map((k) => (
        <section key={k.id} className="rp-kind">
          <h3>{k.label} <span className="rp-n">{r.axes[k.id].length}</span></h3>
          {r.axes[k.id].length ? (
            <div className="rp-grid">
              {r.axes[k.id].map(({ axis, m }) => {
                const ph = phrase(m.split)
                return (
                  <Link key={axis.slug} className="rp-tile" to={href(k.tab, axis.slug)}
                        onClick={() => window.scrollTo({ top: 0 })}>
                    <div className="rp-t-name">{axis.name}</div>
                    <div className={`rp-phrase rp-ph-${ph.c}`}>{ph.t}</div>
                    <VChart s={m.split} to={(p) => evidencePath(modelId(r), { section: SECTION_OF_KIND[k.id], slug: axis.slug, polarity: p })} />
                    <div className="rp-nums">
                      <FeedLink to={evidencePath(modelId(r), { section: SECTION_OF_KIND[k.id], slug: axis.slug })}
                                title={`Read the reports these ${m.voices} voices wrote on ${axis.name}`}>
                        <b>{m.voices}</b> voices
                      </FeedLink>
                      <FeedLink to={evidencePath(modelId(r), { section: SECTION_OF_KIND[k.id], slug: axis.slug })}
                                title={`Read the ${m.reports} reports on ${axis.name} for ${shortName(r)}`}>
                        <b>{m.reports}</b> reports
                      </FeedLink>
                      <span><b>{m.platforms}</b> platform{m.platforms === 1 ? '' : 's'}</span>
                      {k.id === 'metric' && m.figures > 0 && <span><b>{m.figures}</b> figures</span>}
                    </div>
                    {m.newest && <div className="rp-date">Newest report {m.newest}</div>}
                  </Link>
                )
              })}
            </div>
          ) : <div className="rp-empty">No {k.one} has {min}+ voices for this model yet.</div>}
        </section>
      ))}
    </>
  )
}

function AxisView({ v, axes, kind, slug, min, multi, href }) {
  const k = KIND[kind]
  const hit = v.byKind[k.id].find((x) => x.axis.slug === slug)
  const a = hit ? hit.axis : axes.find((x) => x.kind === k.id && x.slug === slug)
  // The axis's name and the trail back are in the page's masthead (2026-11-30).
  if (!a) return <div className="rp-empty">There is no {k.one} at this address.</div>
  const models = hit ? hit.models : []
  const hidden = a.models.length - models.length
  const scale = Math.max(1, ...models.map((m) => Math.max(m.split.positive, m.split.negative)))
  // The feed narrowed to this job, capability or metric - the population every row counts.
  const at = { section: SECTION_OF_KIND[k.id], slug: a.slug }
  let rank = 0
  const row = (m) => {
    rank += 1
    const ph = phrase(m.split), s = m.split
    const wp = (40 * s.positive) / scale, wn = (40 * s.negative) / scale
    return (
      <Link key={m.key} className="rp-rrow" to={href('models', modelId(m))}
            onClick={() => window.scrollTo({ top: 0 })}>
        <span className="rp-rk">{String(rank).padStart(2, '0')}</span>
        <span className="rp-nm"><span className="rp-prov">{providerOf(m)}</span>{shortName(m)}</span>
        {/* NOT role="img" since 2026-10-21: its two numbers are links into the
            feed, and an image's children are hidden from assistive technology.
            Each link names its count in its own label. */}
        <span className="rp-div">
          <span className="rp-mid" />
          {s.negative > 0 && <span className="rp-neg" style={{ width: `${wn}%` }} />}
          {s.positive > 0 && <span className="rp-pos" style={{ width: `${wp}%` }} />}
          <FeedLink to={evidencePath(modelId(m), { ...at, polarity: 'negative' })} className="rp-lab rp-l rp-lablink"
                    style={{ right: `calc(50% + ${wn}% + 6px)` }}
                    title={`Open the ${s.negative} negative reports on ${a.name} for ${shortName(m)}`}>{s.negative}</FeedLink>
          <FeedLink to={evidencePath(modelId(m), { ...at, polarity: 'positive' })} className="rp-lab rp-r rp-lablink"
                    style={{ left: `calc(50% + ${wp}% + 6px)` }}
                    title={`Open the ${s.positive} positive reports on ${a.name} for ${shortName(m)}`}>{s.positive}</FeedLink>
        </span>
        <span className="rp-side">
          <FeedLink to={evidencePath(modelId(m), { ...at, polarity: 'neutral' })} className="rp-neu ev-open"
                    title={`Open the ${s.neutral} neutral reports on ${a.name} for ${shortName(m)}`}>{s.neutral} neutral</FeedLink>
          {s.both > 0 && ` · ${s.both} said both`}<br />
          {m.voices} voices · <FeedLink to={evidencePath(modelId(m), at)}
                                        title={`Read the ${m.reports} reports on ${a.name} for ${shortName(m)}`}>{m.reports} reports</FeedLink>
          {k.id === 'metric' && m.figures > 0 && <><br />{m.figures} figures</>}
        </span>
        <span className={`rp-ph rp-ph-${ph.c}`}>{ph.t}</span>
      </Link>
    )
  }
  let body
  if (!models.length) body = <div className="rp-empty" style={{ margin: 16 }}>No model has {min}+ voices on this {k.one} yet.</div>
  else if (k.id === 'metric') body = [...models].sort((x, y) => y.reports - x.reports).map(row)
  else {
    body = GROUPS.map((g) => {
      const ms = models.filter((m) => (m.group || 'neutral') === g.id)
      return ms.length ? (
        <div key={g.id}>
          <div className="rp-group-h"><span className="rp-dot" style={{ background: g.colour }} />{g.label}<span className="rp-n">{ms.length}</span></div>
          {ms.map(row)}
        </div>
      ) : null
    })
  }
  return (
    <>
      <div className="rp-adetail">
        <div className="rp-chips">
          <span className="rp-chip">{plural(models.length, 'model')} ranked</span>
          <span className="rp-chip">{a.voices} voices in all</span>
          <span className="rp-chip">{a.reports} reports in all</span>
        </div>
        {a.definition && <div className="rp-rule"><span className="rp-k">What counts as a report here</span>{a.definition}</div>}
        <div className="rp-rankwrap">
          <div className="rp-rankhead">
            <span>#</span><span>Model</span>
            <span className="rp-axis-scale"><span style={{ color: 'var(--fail)' }}>← negative reports</span><span style={{ color: 'var(--pass)' }}>positive reports →</span></span>
            <span>Also</span><span>Summary</span>
          </div>
          {body}
        </div>
        <p className="rp-order-note">
          {k.id === 'metric'
            ? 'Ranked by number of reports. The figures themselves are not shown on this page.'
            : 'Ranked in three groups: reported working, then neutral only, then problems and none working. Within the first group, models whose reports more consistently say it worked rank higher; more reports give more confidence. Bars share one scale across all rows.'}
          {' '}Click a model to see everything it has been reported for.
        </p>
        {hidden > 0 && (
          <p className="rp-below">{hidden} more model{hidden === 1 ? ' is' : 's are'} discussed here with fewer than {min} voices{multi ? ' or from one platform' : ''}. Not shown, and not a judgement.</p>
        )}
      </div>
    </>
  )
}

/**
 * EACH SECTION IS ITS OWN PAGE (2026-10-14), as Model specs is under Tools:
 *
 *   /reviews, /reviews/models         Models (the first is the nav's Models link)
 *   /reviews/models/<vendor>/<model>  one model, everything it was reported for
 *   /reviews/jobs | capabilities | metrics           the list
 *   /reviews/jobs/<slug> (etc.)                      one job, capability, metric
 *
 * The threshold travels as `?min=3|10` and `?multi=1` on every one of them, so
 * moving between pages keeps the reader's setting. The old `?tab=` addresses
 * the nav first used are redirected to their page.
 */
const SECTIONS = {
  // THE SHORT ANSWERS (2026-10-22, approved draft): keyword-led, and each is
  // also its section's search description (seo/pages.js reportsIndex).
  models: { pill: 'models', title: 'Models', lede: 'AI model reviews from engineers who used them in real work: the jobs, capabilities and benchmarks each model was reported on, counted by person and never quoted.' },
  jobs: { pill: 'job', title: 'Jobs', lede: 'The best AI model for coding, coding agents, RAG or code review, by what engineers reported working at each job, each job named from the reports themselves.' },
  capabilities: { pill: 'capability', title: 'Capabilities', lede: 'Which AI models engineers reported good or poor at reasoning, tool use, vision and long context, counted by person for each capability.' },
  metrics: { pill: 'metric', title: 'Metrics', lede: 'AI model benchmarks, speed and cost that engineers measured themselves, such as SWE-bench, counted by the reports that gave each figure.' },
}

export default function Reports() {
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const [sp] = useSearchParams()
  const rest = pathname.replace(/^\/reviews\/?/, '')
  const [sectionKey, ...itemParts] = rest ? rest.split('/') : []
  // `/reviews` ITSELF IS THE AI MODELS LIST (2026-10-14); there is no hub page.
  const section = sectionKey ? (SECTIONS[sectionKey] || null) : SECTIONS.models
  const pill = section ? section.pill : null
  const item = itemParts.length ? decodeURIComponent(itemParts.join('/')) : null
  const min = MINS.includes(Number(sp.get('min'))) ? Number(sp.get('min')) : 5
  const multi = sp.get('multi') === '1'

  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [unreadable, setUnreadable] = useState(null)
  const [how, setHow] = useState(false)

  // THE FIRST NAV LINKS were `/reviews?tab=jobs`; send them to their page.
  useEffect(() => {
    const tab = sp.get('tab')
    if (!sectionKey && tab && SECTIONS[tab]) {
      const next = new URLSearchParams(sp)
      next.delete('tab')
      const it = next.get('item')
      next.delete('item')
      const qs = next.toString()
      navigate(`/reviews/${tab}${it ? `/${it}` : ''}${qs ? `?${qs}` : ''}`, { replace: true })
    }
  }, [sectionKey, sp, navigate])

  useEffect(() => {
    let alive = true
    reportsPage()
      .then((d) => { if (alive) setData(d) })
      .catch((e) => {
        if (!alive) return
        if (e instanceof BoardUnreadable) setUnreadable(e.message)
        else setErr(e.message || 'The models could not be read.')
      })
    return () => { alive = false }
  }, [])

  const v = useMemo(() => (data ? build(data.axes, min, multi) : null), [data, min, multi])

  // The page's own name, for its title once the item is known.
  const itemName = (() => {
    if (!item || !data) return null
    if (pill === 'models') {
      const m = data.axes.flatMap((a) => a.models).find((x) => modelId(x) === item || x.key === item)
      return m ? shortName(m) : null
    }
    const a = data.axes.find((x) => x.kind === pill && x.slug === item)
    return a ? a.name : null
  })()
  // THE LIST FOR STRUCTURED DATA (2026-10-21): what this page ranks, in its
  // order - the models (first 50) or the jobs, capabilities or metrics. None on
  // one item's page, which is a breakdown rather than a ranking.
  const ranked = (() => {
    if (!v || item || !section) return []
    if (pill === 'models') {
      return v.models.slice(0, 50).map((r) => ({ name: shortName(r), path: `/reviews/models/${modelId(r).split('/').map(encodeURIComponent).join('/')}` }))
    }
    return (v.byKind[pill] || []).map((x) => ({ name: x.axis.name, path: `/reviews/${sectionKey}/${encodeURIComponent(x.axis.slug)}` }))
  })()
  useHead(reportsIndex(section ? { key: sectionKey || 'models', title: section.title, lede: section.lede } : null,
                       item ? { path: itemParts.join('/'), name: itemName } : null, ranked))

  const keep = () => {
    const next = new URLSearchParams()
    if (min !== 5) next.set('min', String(min))
    if (multi) next.set('multi', '1')
    const qs = next.toString()
    return qs ? `?${qs}` : ''
  }
  const TAB_TO_KEY = { models: 'models', jobs: 'jobs', capabilities: 'capabilities', metrics: 'metrics' }
  // EVERY ITEM IS A LINK (2026-10-21): the lists opened their pages from a
  // button's click, which a crawler cannot follow, so no review page was
  // reachable from another. `href` is the address a list item links to, with
  // the reader's threshold kept.
  const href = (key, id) => (key ? `/reviews/${TAB_TO_KEY[key] || key}${id ? `/${id.split('/').map(encodeURIComponent).join('/')}` : ''}` : '/reviews') + keep()
  const setCriteria = (patch) => {
    const next = new URLSearchParams(search)
    for (const [key, val] of Object.entries(patch)) {
      if (val === null || val === undefined || val === '') next.delete(key)
      else next.set(key, String(val))
    }
    const qs = next.toString()
    navigate(pathname + (qs ? `?${qs}` : ''), { replace: true })
  }

  // AI MODEL REVIEWS (2026-10-20): the hub and the Models section read as reviews
  // ranked by engineer reports; each other section is "AI model reviews by ...".
  const REVIEW_BY = { jobs: 'job', capabilities: 'capability', metrics: 'metric' }
  // ONE ITEM OPEN (a model, a job...): the heading names it, as the title does (2026-10-21).
  const heading = item && itemName
    ? `${itemName}: AI model reviews from engineers`
    : !sectionKey || sectionKey === 'models'
    ? 'AI model reviews: ranked by engineer reports'
    : `AI model reviews by ${REVIEW_BY[sectionKey] || (section?.title || 'section').toLowerCase()}`
  // ONE ITEM'S SHORT ANSWER (2026-10-22, approved draft): a job's or a model's
  // page says what it holds; the counts are the page's own, at this threshold.
  // A job's line names no model (a count, not a verdict).
  const itemLede = (() => {
    if (!item || !v || !itemName) return null
    if (pill === 'job') {
      const x = (v.byKind.job || []).find((k) => k.axis.slug === item)
      return x ? `The best AI model for ${inSentence(itemName)}, by what engineers reported: ${plural(x.models.length, 'model')}, each with how many people said it worked or failed.` : null
    }
    if (pill === 'models') {
      const r = v.models.find((m) => modelId(m) === item || m.key === item)
      if (!r) return null
      const n = KINDS.reduce((t, k) => t + r.axes[k.id].length, 0)
      return `${itemName} reviews from engineers: ${plural(n, 'job, capability or metric', 'jobs, capabilities and metrics')}, counted by person and never quoted.`
    }
    return null
  })()
  const lede = itemLede || (section
    ? section.lede
    : 'The jobs they used them for, the capabilities they tested and the figures they measured. Everything is counted from our evidence collection and never quoted.')

  // THE SECTION SWITCH (feat/models-pages, 2026-11-30): the four lists as
  // chips across the top, each a real link that keeps the threshold.
  const TABS = [['models', 'Models'], ['jobs', 'Jobs'], ['capabilities', 'Capabilities'], ['metrics', 'Metrics']]
  const current = sectionKey || 'models'
  // THE MASTHEAD'S COUNTS: the list's on a list, the item's own on an item.
  const mastMeta = (() => {
    const tail = `${min}+ voices${multi ? ' from 2+ platforms' : ''}`
    if (!v) return 'counting'
    if (item && pill === 'models') {
      const r = v.models.find((m) => modelId(m) === item || m.key === item)
      return r ? `${plural(r.total, 'job, capability or metric', 'jobs, capabilities and metrics')} with ${tail}` : `nothing with ${tail}`
    }
    if (item) {
      const x = (v.byKind[pill] || []).find((y) => y.axis.slug === item)
      const a = x ? x.axis : data.axes.find((y) => y.kind === pill && y.slug === item)
      return a ? `${plural(x ? x.models.length : 0, 'model')} with ${tail} · ${a.voices} voices and ${a.reports} reports in all` : 'not found'
    }
    if (pill === 'models') return `${v.models.length} models with ${tail} on a job, capability or metric`
    return `${plural((v.byKind[pill] || []).length, KIND[pill].one, KIND[pill].label.toLowerCase())} with at least one model at ${tail}`
  })()

  return (
    <div className="mx rp">
      <header className="mx-mast">
        <div className="shell mx-mast-row">
          {/* THE TRAIL BACK (2026-11-30): real links, so a crawler can climb too. */}
          <nav className="mx-trail" aria-label="Breadcrumb">
            <Link to="/ai-models">Models</Link> / {item ? <><Crumb to={href(null)}>Reviews</Crumb> / </> : null}
            {item && pill !== 'models' ? <><Crumb to={href(sectionKey)}>{section.title}</Crumb> / </> : null}
          </nav>
          <h1 className="mx-name">{heading}</h1>
          <span className="mx-mast-meta">
            {mastMeta}{data?.newest_report && !item ? ` · newest report ${data.newest_report}` : ''} · counted from public reports, never quoted
          </span>
          <p className="mx-lede">
            {lede} <Link to="/methodology">How we count</Link>.
          </p>
          {/* FRESHNESS (2026-10-21): the board's two dates on a list, one model's
              own on its page. Not on one job's page: the board's dates there
              would read as the job's, and each model row already shows its
              newest report. */}
          {item && pill === 'models' ? <Freshness modelIds={[item]} style={{ margin: 0 }} />
            : !item ? <Freshness style={{ margin: 0 }} /> : null}
        </div>
      </header>

      <div className="shell mx-body">
        <div className="mx-filters">
          <div className="mx-filter">
            <span className="mx-filter-label">Reviews by</span>
            {TABS.map(([key, label]) => (
              <Link key={key} to={href(key)} className={`mx-chip${current === key && !item ? ' is-on' : ''}`}
                    aria-current={current === key && !item ? 'page' : undefined}>{label}</Link>
            ))}
          </div>
          <div className="mx-filter">
            <span className="mx-filter-label">At least</span>
            {MINS.map((n) => (
              <button key={n} type="button" className={`mx-chip${min === n ? ' is-on' : ''}`} aria-pressed={min === n}
                      onClick={() => setCriteria({ min: n === 5 ? null : n })}>{n} voices</button>
            ))}
            <label className="mx-check" title="Require the voices to come from at least two different platforms">
              <input type="checkbox" checked={multi} onChange={(e) => setCriteria({ multi: e.target.checked ? 1 : null })} /> from 2+ platforms
            </label>
            <button type="button" className="mx-clear" onClick={() => setHow(true)}>How we count</button>
          </div>
        </div>

        {unreadable && <Unreadable detail={unreadable} />}
        {err && <Notice icon={<IconAlert />}>{err}</Notice>}
        {!data && !err && !unreadable && <div className="skel" style={{ height: 260 }} />}
        {v && sectionKey && !section && <div className="rp-empty">There is no page at this address.</div>}
        {v && section && item && (
          <section className="rp-part">
            {pill === 'models'
              ? <ModelView v={v} id={item} min={min} multi={multi} href={href} />
              : <AxisView v={v} axes={data.axes} kind={pill} slug={item} min={min} multi={multi} href={href} />}
          </section>
        )}
        {v && section && !item && (
          pill === 'models'
            ? <ReviewModels v={v} min={min} multi={multi} href={href}
                            onCompare={(ids) => navigate(comparePath(ids, { from: 'reports' }))} />
            : <ReviewAxes v={v} kind={pill} min={min} multi={multi} href={href} parents={data.parents} />
        )}

        {/* AT THE FOOT OF THE LISTS: the method behind every number, open on
            the page rather than only behind a button. */}
        {data && !item && (
          <section className="rp-method">
            <h2>How the reports work</h2>
            <p className="rp-intro">Everything on these pages is an output of our research method: collect public reports, check every classified statement against its source text in code, then count. These rules decide what is shown and how.</p>
            <MethodBoxes min={min} multi={multi} withheld={data.withheld_entries} />
          </section>
        )}
      </div>

      {how && <HowWeCount min={min} multi={multi} withheld={data?.withheld_entries} onClose={() => setHow(false)} />}
    </div>
  )
}

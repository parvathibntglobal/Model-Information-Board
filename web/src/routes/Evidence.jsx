import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { evidenceFeed, evidenceOverview, evidenceRecent, evidenceSummary, feedModels, modelCatalog } from '../api'
import { evidencePath, modelPagePath } from '../catalog/format'
import { PolarityChip, Posted, Report, SourceLine } from '../evidence/parts'
import { CategoryMap, Glance, TopicRow } from '../evidence/Overview'
import { useHead } from '../seo/head'
import { evidenceHead } from '../seo/pages'
import '../styles/evidence.css'
import '../styles/evidence-overview.css'
import '../styles/models-pages.css'
import { useFollowed } from '../follow/follow'

/**
 * THE EVIDENCE FEED (2026-10-21, PROPOSED): every report behind a model's
 * counts, in our own words, newest first, each with its source below it.
 *
 *   /evidence                  pick a model (seated, with engineer voices)
 *   /evidence/<vendor>/<model> its feed; ?section=&slug= narrows it to one job,
 *                              capability or metric, ?polarity= to one side,
 *                              ?tab=summary opens the approved summary
 *
 * THE LIST IS THE COUNT'S OWN POPULATION (judge/feed/items.py). Every count on
 * the Models pages links here narrowed the way it was counted, so "3 negative"
 * opens three reports - and the header repeats the numbers in both units the
 * site uses (reports, and Compare's entries) so a reader finds the one they
 * clicked.
 *
 * LIVE: page 1 is asked for again every five minutes and when the tab regains
 * focus. New reports are announced above the list, never inserted under the
 * reader's eyes.
 */

const SECTION_LABEL = { best_for: 'Job', capability: 'Capability', metric: 'Metric' }
const POLARITIES = ['positive', 'negative', 'neutral']
const REFRESH_MS = 5 * 60 * 1000
// How much the glance draws (GET /feed/overview asks for both; no default there).
const OVERVIEW_WEEKS = 26
const OVERVIEW_TOPICS = 12

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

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
  const seen = useRef(new Set())
  const keyOf = (it) => `${it.model.key}:${it.id}`
  useEffect(() => {
    let alive = true
    evidenceRecent()
      .then((d) => {
        if (!alive) return
        seen.current = new Set(d.items.map(keyOf))
        setState({ d, items: d.items, page: 1, err: null, loading: false })
      })
      .catch((e) => alive && setState({ d: null, items: [], page: 1, err: e.message || 'The newest reports could not be read.', loading: false }))
    return () => { alive = false }
  }, [])
  const more = () => {
    const next = state.page + 1
    setState((s) => ({ ...s, loading: true }))
    evidenceRecent(next)
      .then((d) => setState((s) => {
        const add = d.items.filter((x) => !seen.current.has(keyOf(x)))
        add.forEach((x) => seen.current.add(keyOf(x)))
        return { ...s, items: [...s.items, ...add], page: next, loading: false }
      }))
      .catch((e) => setState((s) => ({ ...s, loading: false, err: e.message || 'The next page could not be read.' })))
  }
  if (state.err && !state.d) return <p className="ev-dim">{state.err}</p>
  if (!state.d) return <div className="skel" style={{ height: 420 }} />
  const { d } = state
  return (
    <section className="stack stack-2" aria-labelledby="ev-stream-h">
      <div className="mx-tablebar">
        <h2 id="ev-stream-h" className="mx-count">Newest reports</h2>
        <span className="mx-dim">
          {/* ONCE PER MODEL, SAID (2026-12-01, Parvathi's #702 review): one post
              about seven models was seven of the first 50 items. The count is
              of report-and-model items, which is what the list shows. */}
          {plural(d.dated, 'dated item')} about {plural(d.models, 'model')}, newest posted first · a report about
          several models appears once under each
          {d.undated > 0 ? ` · ${d.undated} with no recorded date are listed last on each model's own feed` : ''}
        </span>
      </div>
      {state.items.length ? (
        <div className="ev-list">
          {state.items.map((it) => (
            <div key={keyOf(it)} className="ev-stream-item">
              <Link to={evidencePath(it.model.canonical || it.model.key)} className="ev-stream-model">{it.model.label}</Link>
              <Report item={it} id={`r-${it.model.key}-${it.id}`} />
            </div>
          ))}
        </div>
      ) : <p className="ev-dim">No dated report yet.</p>}
      {state.err && <p className="ev-dim">{state.err}</p>}
      {state.page < d.page.pages && (
        <button type="button" className="btn btn-ghost" style={{ alignSelf: 'center' }} disabled={state.loading} onClick={more}>
          {state.loading ? 'Loading…' : 'Load more'}
        </button>
      )}
      <p className="ev-note">Showing {state.items.length} of {plural(d.dated, 'dated item')}.</p>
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
        alive && setState({ models: (v.models || []).filter((m) => m.voices > 0 && seated.has(m.id)), err: null })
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
    <section className="stack stack-2">
      <input className="ev-search" type="search" value={q} onChange={(e) => setQ(e.target.value)}
             placeholder="Search models" aria-label="Search models" />
      {!state.models && !state.err && <div className="skel" style={{ height: 220 }} />}
      {state.err && <p className="ev-dim">{state.err}</p>}
      {state.models && (
        shown.length ? (
          <ul className="ev-pick">
            {shown.map((m) => (
              <li key={m.id}>
                <Link to={evidencePath(m.id)}>
                  <span className="ev-pick-name">{m.name}{mine.includes(m.id) && <span className="fl-tag">Following</span>}</span>
                  <span className="ev-dim">{plural(m.voices, 'voice')} · {plural(m.reports, 'report')}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : <p className="ev-dim">No model with engineer reports matches &quot;{q}&quot;.</p>
      )}
    </section>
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

function Feed({ id, section, slug, category, polarity, setParam, scope }) {
  const filter = useMemo(() => ({ section, slug, category, polarity }), [section, slug, category, polarity])
  const [written, more, prepend] = useList(id, filter, 'only')
  const [showRest, setShowRest] = useState(false)
  useEffect(() => { setShowRest(false) }, [filter])
  const [rest, moreRest] = useList(id, filter, showRest ? 'rest' : null)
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
  if (written.err && !head) return <p className="ev-dim">{written.err}</p>
  if (!head) return <div className="skel" style={{ height: 320 }} />
  const c = head.counts
  const w = head.written
  const openTag = (t) => setParam({ section: t.section, slug: t.slug, category: null, polarity: null })

  return (
    <section className="ev-listwrap" aria-labelledby="ev-list-h">
      <div className="ev-listhead">
        <h2 id="ev-list-h" className="ev-h2">
          {scope ? <>Reports on <span className="ev-scope">{scope}</span></> : 'Every report'}
        </h2>
        <div className="ev-seg-ctrl" role="group" aria-label="Show reports by how they read">
          <button type="button" className={!polarity ? 'on' : ''} aria-pressed={!polarity} onClick={() => setParam({ polarity: null })}>
            All <span className="tnum">{c.reports}</span>
          </button>
          {POLARITIES.map((p) => (
            <button key={p} type="button" className={polarity === p ? 'on' : ''} aria-pressed={polarity === p}
                    onClick={() => setParam({ polarity: polarity === p ? null : p })}>
              <i className={`ev-key ev-seg-${p === 'positive' ? 'pos' : p === 'negative' ? 'neg' : 'mid'}`} aria-hidden="true" />
              {p[0].toUpperCase() + p.slice(1)} <span className="tnum">{c.reports_by_polarity[p]}</span>
            </button>
          ))}
        </div>
      </div>
      <p className="ev-listnote">
        <b>{plural(w.only, 'report')}</b> written up in our words{polarity ? ` that took the ${polarity} side` : ''}, newest first
        {w.rest > 0 && <> · {w.rest} not written up yet, listed after them</>}
        {' · '}from {plural(c.voices, 'engineer')}
        {/* ENTRIES, the unit Compare's head-to-head counts in, so a reader
            who followed one of those numbers finds it here (#704 review,
            point 3: the header that showed them was removed). */}
        {' · '}<span title="An entry is one statement filed from a report; one report can hold several. Compare's head-to-head counts entries.">
          {plural(c.entries, 'entry', 'entries')}: {c.entries_by_polarity.positive} positive, {c.entries_by_polarity.negative} negative, {c.entries_by_polarity.neutral} neutral
        </span>
      </p>

      {fresh.length > 0 && (
        <button type="button" className="ev-new" onClick={() => {
          fresh.forEach((x) => seenAll.current?.add(x.id))
          prepend(fresh)
          setFresh([])
        }}>
          {plural(fresh.length, 'new report')} - show
        </button>
      )}

      {written.items.length ? (
        <div className="ev-list">
          {written.items.map((it) => <Report key={it.id} item={it} id={`r-${it.id}`} onTag={openTag} />)}
        </div>
      ) : <p className="ev-dim">None of these is written up yet{w.rest ? '; they are listed below with their source.' : '.'}</p>}

      {written.err && <p className="ev-dim">{written.err}</p>}
      {written.page < head.page.pages && (
        <button type="button" className="btn btn-ghost ev-more" disabled={written.loading} onClick={more}>
          {written.loading ? 'Loading…' : `Show more · ${head.matching - written.items.length} left`}
        </button>
      )}

      {w.rest > 0 && (written.page >= head.page.pages || !written.items.length) && (
        !showRest ? (
          <button type="button" className="ev-rest" onClick={() => setShowRest(true)}>
            <b>{plural(w.rest, 'more report')}</b> not written up yet
            <span>listed with their source, so every report this count includes is here</span>
          </button>
        ) : (
          <div className="ev-reststack">
            <h3 className="ev-h3">Not written up yet <span className="ev-dim tnum">{w.rest}</span></h3>
            {rest.head ? (
              <>
                <div className="ev-list">
                  {rest.items.map((it) => <Report key={it.id} item={it} id={`r-${it.id}`} onTag={openTag} />)}
                </div>
                {rest.page < rest.head.page.pages && (
                  <button type="button" className="btn btn-ghost ev-more" disabled={rest.loading} onClick={moreRest}>
                    {rest.loading ? 'Loading…' : `Show more · ${rest.head.matching - rest.items.length} left`}
                  </button>
                )}
              </>
            ) : rest.err ? <p className="ev-dim">{rest.err}</p> : <div className="skel" style={{ height: 160 }} />}
          </div>
        )
      )}
    </section>
  )
}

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
  if (state.err) return <p className="ev-dim">{state.err}</p>
  if (!state.d) return <div className="skel" style={{ height: 240 }} />
  const { d } = state
  if (d.state === 'awaiting_review') return <p className="ev-dim">A summary has been drafted and is waiting for a person to review it.</p>
  if (d.state !== 'approved' || !d.summary) return <p className="ev-dim">No summary yet.</p>

  const s = d.summary
  // Footnote numbers in the order the reports are first cited.
  const order = []
  for (const p of s.paragraphs) for (const c of p.cites) if (!order.includes(c)) order.push(c)
  const num = Object.fromEntries(order.map((c, i) => [c, i + 1]))
  const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : 'an unrecorded date')

  return (
    <section className="stack stack-2 ev-summary">
      {s.paragraphs.map((p, i) => (
        <p key={i}>
          {p.text}
          {p.cites.map((c) => <sup key={c}><a href={`#cite-${num[c]}`} aria-label={`Report ${num[c]}`}>{num[c]}</a></sup>)}
        </p>
      ))}
      <p className="ev-note">
        {/* PARAPHRASED reports, Admin's word (#558 second review): reports_available
            counts only reports with a current paraphrase, so it is not the Feed tab's
            report count, and must not read as if it were (rule 7). */}
        Written from the newest {s.reports_used} of {plural(s.reports_available, 'paraphrased report')}, up to {day(s.newest_report_at)}.
        {' '}{d.reports_since} {d.reports_since === 1 ? 'report' : 'reports'} posted since {d.reports_since === 1 ? 'is' : 'are'} not in it.
        {/* A WEEKLY REVISION SAYS SO (2026-10-27): its newest points were added by a
            model from newer reports and approved by a person, like the draft. */}
        {' '}{s.revised
          ? `Drafted by a language model, last revised from newer reports, and approved by a person on ${day(s.reviewed_at)}.`
          : `Drafted by a language model and approved by a person on ${day(s.reviewed_at)}.`}
      </p>
      <h3 className="ev-h3">The reports it cites</h3>
      <ol className="ev-cites">
        {order.map((c) => {
          const r = s.cited[c]
          return (
            <li key={c} id={`cite-${num[c]}`}>
              {!r || r.gone ? <span className="ev-dim">This report has since been removed from the board.</span> : (
                <>
                  <div className="ev-meta"><Posted at={r.posted_at} /><PolarityChip polarity={r.polarity} /></div>
                  {r.paraphrase ? <p className="ev-text">{r.paraphrase}</p> : <p className="ev-text ev-dim">Not paraphrased yet. The source is below.</p>}
                  <SourceLine source={r.source} />
                </>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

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
  const model = base && !base.err ? base.model : null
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

  return (
    <div className="mx">
      {/* THE MODELS PAGES' MASTHEAD (feat/models-pages, 2026-11-30). */}
      <header className="mx-mast">
        <div className="shell mx-mast-row">
          <nav className="mx-trail" aria-label="Breadcrumb">
            <Link to="/ai-models">Models</Link> / {id ? <><Link to="/evidence">Evidence</Link> / </> : null}
          </nav>
          <h1 className="mx-name">
            {id ? (model ? model.label : base ? id : '…') : 'The reports behind every count'}
          </h1>
          <span className="mx-mast-meta">
            {id ? 'what engineers reported, by area · in our words, checked in code · every report with its source'
              : 'our own words, checked in code · newest first · every report with its source'}
          </span>
          <p className="mx-lede">
            {id
              ? 'Every report behind this model’s counts. Pick an area to read what engineers said about it; each report is in our own words, with its source below it.'
              : 'The newest reports engineers wrote about every model on the board, each in our own words with its source - and every model’s own feed beside them.'}
            {id && model && <>{' '}<Link to={modelPagePath(model.canonical || id)}>Price, specs and counts for this model →</Link></>}
          </p>
        </div>
      </header>
    <div className="shell section-tight stack stack-4">

      {!id ? (
        <div className="ev-split">
          <Stream />
          <aside className="ev-side" aria-label="Every model's feed">
            <h2 className="mx-count">By model</h2>
            <Picker />
          </aside>
        </div>
      ) : (
        <>
          {base && base.err ? <p className="ev-dim">{base.notFound ? 'There is no model at this address.' : base.err}</p> : (
            <>
              {o && !o.err ? <Glance o={o} /> : o ? null : <div className="skel" style={{ height: 150 }} />}
              {o && !o.err && <CategoryMap o={o} category={area} onCategory={pickArea} onTopic={pickTopic} />}

              <nav className="ev-tabs" aria-label="Evidence">
                <button type="button" className={tab === 'feed' ? 'on' : ''} onClick={() => setParam({ tab: null })}>Reports</button>
                <button type="button" className={tab === 'summary' ? 'on' : ''} onClick={() => setParam({ tab: 'summary' })}>Summary</button>
              </nav>
              {tab === 'feed' ? (
                <>
                  {areaRow && <TopicRow area={areaRow} section={section} slug={slug} onTopic={pickTopic} />}
                  {(section || category) && (
                    <div className="ev-filters" aria-label="Active filters">
                      <button type="button" className="chip chip-on"
                              onClick={() => setParam({ section: null, slug: null, category: null, area: null })}
                              aria-label={`Show every report, not only ${scope || SECTION_LABEL[section] || ''}`}>
                        {scope || `${SECTION_LABEL[section] || section}: ${slug}`} <span className="x">×</span>
                      </button>
                    </div>
                  )}
                  <Feed id={id} section={section} slug={slug} category={category} polarity={polarity}
                        setParam={setParam} scope={scope} />
                </>
              ) : <Summary id={id} />}
              <p className="ev-note">
                Each report is paraphrased by a language model from the excerpts we verified, and checked in code for
                copied wording and added numbers. Open the source to read it in full. Positive, negative and neutral
                say how each report was phrased, not whether it was right.
              </p>
            </>
          )}
        </>
      )}
    </div>
    </div>
  )
}

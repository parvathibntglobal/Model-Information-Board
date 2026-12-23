import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  comparePage, listModels, fetchAll, fmtPrice, BoardUnreadable, modelPath, modelCatalog,
  modelCatalogEntry, aiBenchmarks,
} from '../api'
import CompareLanding from '../compare/CompareLanding'
import {
  Apart, Faq, Glance, Inputs, Marker, Related, Release, Section, SectionNav, SharedBenchmarks, Tear,
} from '../compare/PairSections'
import WeeklyReports from '../compare/WeeklyReports'
import { apart, faq, lede, relatedTo, sharedBenchmarks, tokens } from '../compare/facts'
import '../styles/compare.css'
import { Unreadable } from '../components/ui'
import { IconSearch } from '../components/Icons'
// The design library's plate (design/Shell.jsx frames this page, 2026-12-11).
import { Plate } from '../design/kit/Art'
import benchArt from '../design/art/compare-bench.svg.html?raw'
import Freshness from '../components/Freshness'
import { getSession } from '../auth'
import { useHead } from '../seo/head'
import { comparePage as compareHead } from '../seo/pages'
import { comparePath, isReadable, parsePair, resolveSlugs } from '../compare/path'
import { evidencePath, fmtDate } from '../catalog/format'
import FeedLink from '../components/FeedLink'
import '../styles/models-pages.css'

//: The endpoint's own cap (`COMPARE_MAX` in judge/app.py). Repeated here rather
//: than fetched because the picker has to refuse BEFORE the request: a reader
//: who ticks a fourth model should be told by the control, not by a 422.
const COMPARE_MAX = 3

/**
 * Two or three models side by side — `/compare/<a>-vs-<b>[-vs-<c>]` (compare/path.js);
 * the older `/compare?ids=a,b[,c]` still opens it and moves to the readable path.
 *
 * THE DEMO'S TABLE HAD NINE ROWS AND THIS ONE CANNOT. Verdict, best-for, cost,
 * context and report counts all have a source in the database. Licence,
 * benchmark standing, the one-line blurb and the "core differentiation" line do
 * not — they were written by hand for the mock-up. So they are listed at the
 * bottom with the reason, rather than dropped: a shorter table with no
 * explanation reads as "the board compared everything it could", which is a
 * different and false claim.
 *
 * ADVERTISED AND REPORTED ARE NEVER IN THE SAME BLOCK. A price is the vendor's
 * claim about itself; a report count is what somebody found. The demo put
 * "Cost / M tokens" and "First-hand reports" in one column of one table, which
 * is exactly the mistake that makes a spec look like evidence. Here the two
 * halves are separated with a heading each, and the reported half says plainly
 * when it is empty.
 *
 * NO WINNER IS COMPUTED. There is no highlight on the cheapest cell, no "best
 * value" ribbon, no total. Picking a winner from a spec sheet is the
 * recommendation this board refuses to make without evidence — and with 0
 * reports on every model, a comparison IS a spec sheet and says so.
 */
export default function Compare() {
  const [sp] = useSearchParams()
  // OPENED FROM REPORTS (`?from=reports`, 2026-10-14). Reports is counts only and
  // never quotes, so a comparison started there leaves out "In their words".
  // Opened from the Models list, the page is unchanged.
  //
  // NOT SIGNED IN COUNTS THE SAME (2026-10-15): the backend sends a visitor
  // the counts only (judge/app.py: compare_page), so the page leaves out what
  // it no longer has rather than showing an empty "In their words".
  const fromReports = sp.get('from') === 'reports' || !getSession()
  // `from` travels in the address only when it was asked for, so a visitor's
  // links stay clean - a signed-out visitor gets counts only either way.
  const from = sp.get('from') === 'reports' ? 'reports' : undefined
  const navigate = useNavigate()
  // THE READABLE PATH (2026-10-20): `/compare/grok-4.6-vs-gpt-6-sol`. Its names
  // resolve through the catalogue; until they do there are no ids to compare.
  const { pair } = useParams()
  const [named, setNamed] = useState(null)   // { ids, unknown } for `pair`
  useEffect(() => {
    if (!pair) { setNamed(null); return }
    let alive = true
    const slugs = parsePair(pair)
    modelCatalog()
      .then((c) => { if (alive) setNamed(resolveSlugs(slugs, c.models || [])) })
      .catch(() => { if (alive) setNamed({ ids: [], unknown: slugs }) })
    return () => { alive = false }
  }, [pair])
  const queryIds = (sp.get('ids') || '').split(',').map((s) => s.trim()).filter(Boolean)
  const ids = pair ? (named ? named.ids : []) : queryIds
  // AN OLD `?ids=` LINK MOVES TO THE READABLE PATH, replacing the history entry,
  // when every id has a readable name; internal ids keep the query form.
  useEffect(() => {
    if (!pair && queryIds.length >= 2 && queryIds.every(isReadable)) {
      navigate(comparePath(queryIds, { from }), { replace: true })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pair, sp.get('ids')])
  const [state, setState] = useState({ data: null, err: null, unreadable: null })
  //: The registry, for the picker. Loaded lazily - a reader who never opens
  //: the picker never pays for it, and a comparison that renders is more
  //: urgent than a list nobody has asked for yet.
  const [roster, setRoster] = useState(null)
  // PER-PAGE <head> (seo/pages.js): names once the comparison has loaded.
  useHead(compareHead(ids, (state.data?.models || []).map((m) => m.display_name),
    (state.data?.models || []).map((m) => m.provider)))
  // Each model's catalogue entry and benchmark scores, and the catalogue, for
  // the sections beyond the reports (compare/PairSections.jsx). A part that
  // fails is null, and its section says it could not be read.
  const [extra, setExtra] = useState(null)
  useEffect(() => {
    const ms = state.data?.models
    if (!ms) { setExtra(null); return undefined }
    let alive = true
    const each = (fn) => Promise.all(ms.map((m) => (m.canonical_id ? fn(m.canonical_id).catch(() => null) : Promise.resolve(null))))
    Promise.all([
      each(modelCatalogEntry),
      each((id) => aiBenchmarks(id).then((d) => d?.model || null)),
      modelCatalog().catch(() => null),
    ]).then(([listings, bench, catalog]) => { if (alive) setExtra({ listings, bench, catalog }) })
    return () => { alive = false }
  }, [state.data])

  useEffect(() => {
    if (ids.length < 2) { setState({ data: null, err: null, unreadable: null }); return }
    let alive = true
    comparePage(ids)
      .then((d) => { if (alive) setState({ data: d, err: null, unreadable: null }) })
      .catch((e) => {
        if (!alive) return
        setState({
          data: null,
          err: e instanceof BoardUnreadable ? null : e.message,
          unreadable: e instanceof BoardUnreadable ? e.message : null,
        })
      })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids.join(',')])

  //: ⚠ THE COMPARISON COULD NOT BE CHANGED FROM THE COMPARISON. `?ids=` was
  //:   read once and never written, so swapping one model meant going back to
  //:   /models, re-ticking two or three, and submitting again. The page you
  //:   land on to answer "which of these" was the one page that could not
  //:   answer "what about that one instead".
  //:
  //:   Writing the URL rather than local state on purpose: the URL IS the
  //:   comparison. A picker that held its own list would make the address bar
  //:   describe a different page from the one on screen, and this page's whole
  //:   value is that it can be sent to somebody.
  const setIds = (next) => {
    const trimmed = next.slice(0, COMPARE_MAX)
    if (trimmed.length < 2) return   // the endpoint needs two; refuse here
    // keep `from` so changing the models does not bring the quotes back
    navigate(comparePath(trimmed, { from }))
  }

  // A MODEL IS DROPPED BY EITHER OF ITS IDS. The address may name it by its
  // readable id (`anthropic/claude-sonnet-5`, what every link from the home
  // page and the Models pages uses) or by its registry id (`mv_...`); the
  // chip knows both. Dropping by the registry id alone left a readable-id
  // address untouched, so the x did nothing (2026-10-15).
  const dropModel = (m) => setIds(ids.filter((x) => x !== m.model_version_id && x !== m.canonical_id))
  const addModel = (id) => { if (!ids.includes(id)) setIds([...ids, id]) }

  if (pair && !named) {
    return <div className="tpl-cmp__body"><div className="skel" style={{ height: 320 }} /></div>
  }
  if (pair && named.unknown.length) {
    return (
      <div className="tpl-cmp__body">
        <p className="mib-eyebrow mib-eyebrow--section">AI model comparison</p>
        <h1 className="tpl-h2">Compare models side by side</h1>
        <aside className="mib-callout mib-callout--note" role="note">
          <p className="mib-callout__body">
            No listed model is called {named.unknown.map((m) => `“${m}”`).join(' or ')}.{' '}
            <Link to="/compare">Pick the models to compare</Link>.
          </p>
        </aside>
      </div>
    )
  }

  // NOTHING CHOSEN YET: the comparison landing (compare/CompareLanding.jsx,
  // 2026-12-01, after llm-stats.com) - two model boxes, popular pairs, the
  // most-reported models at a glance.
  if (ids.length < 2) {
    return <CompareLanding picked={ids} onCompare={(chosen) => navigate(comparePath(chosen, { from }))} />
  }

  if (state.unreadable) return <Unreadable detail={state.unreadable} />
  if (state.err) {
    return (
      <div className="tpl-cmp__body">
        <aside className="mib-callout mib-callout--note" role="note">
          <p className="mib-callout__label">That comparison could not be built</p>
          <p className="mib-callout__body">{state.err}</p>
        </aside>
        {!fromReports && (
          <p className="tpl-caption">
            <Link to="/ai-models">← All models</Link>
          </p>
        )}
      </div>
    )
  }
  if (!state.data) {
    return <div className="tpl-cmp__body"><div className="skel" style={{ height: 260 }} /></div>
  }

  // `unsourced` is deliberately not destructured — the payload still carries
  // it and nothing on this page reads it. See the note further down.
  const { models, missing } = state.data
  // ⚠ NOT `reported.reports`, AND GATING ON IT BLANKED THE PAGE. That counter
  //   comes from the legacy `cell` table and is **0 on all 348 models in the
  //   registry** (#194: `cell.status` is `insufficient` on 311 of 311), while
  //   79 models carry real board entries. It used to only add a paragraph
  //   above a table that rendered anyway, so its being permanently zero was
  //   invisible; the moment the table was gated on it, every comparison
  //   rendered empty.
  //
  //   The question this page is asking is "did anybody write about these",
  //   and the answer is in the evidence itself - entries, discovered sections
  //   - not in a score nothing has ever populated.
  const hasEvidence = (m) => {
    const r = m.reported || {}
    return (r.polarity?.entries || 0) > 0
      || (r.best_for || []).length > 0
      || (r.capabilities || []).length > 0
      || (r.discovered?.metrics || []).length > 0
      || (r.categories || []).some((c) => c.state !== 'none')
  }
  const anyReports = models.some(hasEvidence)

  // THE PAGE'S OTHER FACTS (2026-12-01): each model's catalogue entry (release,
  // cutoff, inputs, voices), its published benchmark scores, and the catalogue
  // for the related comparisons. Read after the comparison itself; a part that
  // cannot be read says so where it would show, never a zero (rule 6).
  const listings = extra?.listings || models.map(() => null)
  const benchOk = Boolean(extra?.bench) && extra.bench.every(Boolean)
  const shared = benchOk ? sharedBenchmarks(extra.bench) : null
  const now = Date.now()
  const names = models.map((m) => shortName(m.display_name))
  const catalogModels = (extra?.catalog?.models || [])
  const related = models.map((m) => relatedTo(m.canonical_id, catalogModels, models.map((x) => x.canonical_id), 6))
  const sections = [
    { id: 'overview', label: 'At a glance' },
    { id: 'reports', label: 'Engineer reports' },
    { id: 'benchmarks', label: 'Benchmarks' },
    { id: 'price', label: 'Price' },
    { id: 'limits', label: 'Context & output' },
    { id: 'inputs', label: 'Inputs & outputs' },
    { id: 'release', label: 'Release' },
    { id: 'specs', label: 'All specs' },
    { id: 'faq', label: 'FAQ' },
  ]
  const num = (id) => sections.findIndex((s) => s.id === id) + 1
  const label = (id) => sections.find((s) => s.id === id)?.label
  // PLATE 1's CAPTION counts people from each model's catalogue entry - the
  // same `voices` the glance table shows - and names no model it could not read.
  const counted = models.map((m, i) => (listings[i] ? `${listings[i].voices || 0} on ${names[i]}` : null)).filter(Boolean)

  return (
    // NOT `class="tpl-cmp"`, though template T05 puts it here: batch 03 uses
    // the same name for its inline-flex "compare" toggle, which laid this
    // whole page out as one row 2,641px wide (seen 2026-12-11). Batch 01 gives
    // it no rule of its own we use. A design question for the library.
    <article aria-labelledby="cp-title">
      {/* THE PAIR'S HEADER (template T05's versus header, 2026-12-11): the
          names large, each with its letter, who makes each, how fresh the
          data is. The names drop the vendor prefix ("Anthropic: Claude Opus
          5" -> "Claude Opus 5"): shorter, and the form people search. */}
      <section className="tpl-versus" aria-labelledby="cp-title">
        <div className="tpl-versus__inner">
          <div className="tpl-versus__main">
            {/* THE TRAIL GOES BACK TO THE PICKER ONLY WHEN THE READER CAME FROM
                THERE (`from`, not `fromReports`: that one is also true for every
                signed-out visitor, who may have come from anywhere). */}
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/ai-models">Models</Link></li>
                {from === 'reports' && <li><Link to="/best-ai-model">Model picker</Link></li>}
                <li><Link to="/compare">Compare</Link></li>
                <li><span aria-current="page">{names.join(' vs ')}</span></li>
              </ol>
            </nav>
            <h1 className="tpl-versus__title" id="cp-title">
              {names.map((n, i) => (
                <Fragment key={models[i].model_version_id}>
                  {i > 0 && <span className="tpl-versus__vs">versus</span>}
                  <span className={`tpl-versus__name is-${'abc'[i]}`}>
                    <Marker i={i} size="lg" /><span className="mib-underline">{n}</span>
                  </span>
                </Fragment>
              ))}
            </h1>
            <p className="tpl-versus__meta">
              {models.map((m, i) => (
                <span key={m.model_version_id}>
                  {listings[i]?.provider_name || m.provider}
                  {listings[i]?.listed_at ? ` · listed ${fmtDate(listings[i].listed_at.slice(0, 10))}` : ''}
                </span>
              ))}
              <span>engineer reports, published benchmark scores and each provider&apos;s listing · no overall winner picked</span>
            </p>
            <Freshness modelIds={models.map((m) => m.model_version_id)} />
            <div className="tpl-versus__chips">
              <span className="mib-active__label">Comparing</span>
              <PairChips ids={ids} models={models} onDrop={dropModel} />
            </div>
          </div>
          <aside className="tpl-versus__margin" aria-label="How to read this page">
            <Plate svg={benchArt} tone="t2" small num="Plate 1"
                   caption={counted.length ? `The bench. Engineers reporting: ${counted.join(', ')}.` : 'The bench.'} />
            <p className="mib-note">
              <span className="mib-note__label">Nothing is picked</span>
              The models are set in parallel columns. The board marks where they differ and never names a winner.
            </p>
          </aside>
        </div>
      </section>

      {missing?.length > 0 && (
        <div className="tpl-cmp__top">
          <aside className="mib-callout mib-callout--note" role="note">
            <p className="mib-callout__label">
              {missing.length} of the models asked for {missing.length === 1 ? 'is' : 'are'} not in the registry
            </p>
            <p className="mib-callout__body">
              <span className="mono">{missing.join(', ')}</span>. Named rather than dropped: a
              comparison quietly missing a column is a different comparison.
            </p>
          </aside>
        </div>
      )}

      <div className="tpl-cmp__top">
        {/* HOW THEY DIFFER, where a reference page asks "Which is better?":
            facts with both values, never a verdict (compare/facts.js). */}
        <Apart lede={lede(models, listings)} apart={apart(models, listings)} />
        <section className="tpl-pairpick" id="pick" aria-labelledby="cp-pick">
          <p className="tpl-kicker" id="cp-pick">Add a model</p>
          <AddModel
            ids={ids}
            roster={roster}
            onLoad={() => fetchAll((l, o) => listModels(l, o))
              .then((d) => setRoster(d.models))
              .catch(() => setRoster([]))}
            onAdd={addModel}
          />
        </section>
      </div>

      <SectionNav sections={sections} names={names} />

      <div className="tpl-cmp__body">
        <Section id="overview" num={num('overview')} label={label('overview')} wide title="At a glance"
                 note="The figures most readers came for, side by side. Nothing is highlighted: compare along each row.">
          {extra ? <Glance models={models} listings={listings} now={now}
                           shared={shared || { rows: [], counts: models.map(() => '—') }} />
            : <div className="skel" style={{ height: 320 }} />}
        </Section>

        <Section id="reports" num={num('reports')} label={label('reports')} title="What engineers report"
                 note="Counted from what engineers wrote publicly, read by the extractor; each count opens the reports behind it.">
          {/* ⚠ NOBODY HAS WRITTEN ABOUT THESE: SAY IT ONCE AND STOP. This used to
                 render as a table row reading "nobody has discussed this" in every
                 column - the same sentence three times, under a heading, in a grid
                 built for differences. A row where every cell is identical is a row
                 carrying no comparison, and three of them is not three facts. */}
          {!anyReports ? (
            <aside className="mib-callout mib-callout--note" role="note">
              <p className="mib-callout__label">
                Nobody has written about {models.length === 2 ? 'either' : 'any'} of these yet.
              </p>
              <p className="mib-callout__body">
                So there is no score to show. That is an absence we found rather than a judgement
                we made — a model here may be excellent and simply unwritten-about. What each
                provider advertises is below; it is the provider&apos;s claim, not a finding.
              </p>
            </aside>
          ) : (
            <div className="stack stack-3">
              <HeadToHead models={models} />
              {/* SCORES IN PLACE OF LISTS (2026-10-19, at the product owner's
                  request): one score per category over eight categories, with the
                  counts beside each score. Every job, capability and metric is on
                  each model's own page. */}
              <CategoryScores models={models} method={state.data.category_method} />
              <HowToRead method={state.data.category_method} />
              <WeeklyReports models={models} />
            </div>
          )}
        </Section>

        <Tear />

        <Section id="benchmarks" num={num('benchmarks')} label={label('benchmarks')} wide title="Published benchmark scores"
                 note="The benchmarks every model here has a score on, from the same leaderboard, each as the leaderboard prints it.">
          {!extra ? <div className="skel" style={{ height: 200 }} />
            : shared ? <SharedBenchmarks models={models} listings={listings} shared={shared} />
              : <p className="tpl-caption">The benchmark scores could not be read just now. <Link to="/ai-benchmarks">AI benchmarks →</Link></p>}
        </Section>

        <Section id="price" num={num('price')} label={label('price')} title="Price per 1M tokens"
                 note="Each provider's list price, not measured here. What a job costs depends on the tokens it sends and gets back.">
          <AdvertisedCharts models={models} only="price" />
          {/* WHEN THE PRICES WERE READ (2026-12-07), as the pricing page says it:
              the catalogue's last poll, a UTC date. Nothing when it is not recorded. */}
          {extra?.catalog?.polled_at && (
            <p className="tpl-caption">Prices read <time dateTime={extra.catalog.polled_at}>{fmtDate(extra.catalog.polled_at.slice(0, 10))}</time>.</p>
          )}
          <p className="tpl-caption">Work out a prompt&apos;s cost on each model: <Link to="/token-counter">LLM cost calculator →</Link></p>
        </Section>

        <Section id="limits" num={num('limits')} label={label('limits')} title="Context window and maximum output"
                 note="Tokens, as each provider publishes them, not measured here.">
          <AdvertisedCharts models={models} only="limits" />
        </Section>

        <Section id="inputs" num={num('inputs')} label={label('inputs')} title="Inputs and outputs"
                 note="What each model takes in and gives back, from its listing.">
          {extra ? <Inputs models={models} listings={listings} /> : <div className="skel" style={{ height: 240 }} />}
        </Section>

        <Section id="release" num={num('release')} label={label('release')} title="Release and knowledge cutoff"
                 note="When each model came out and when its training data ends, where the provider says.">
          {extra ? <Release models={models} listings={listings} now={now} /> : <div className="skel" style={{ height: 160 }} />}
        </Section>

        <Tear />

        <Section id="specs" num={num('specs')} label={label('specs')} wide title="Every listed spec">
          {/* ⚠ THE PROVIDER'S SPECIFICATION IS BACK, 2026-10-19, at the product
                 owner's request, in place of the metrics block. A spec sheet beside
                 counted reports reads as a finding, so the table carries its own
                 label - the provider's figures, not measured here - and highlights
                 nothing. */}
          <PriceAndSpecs models={models} />
        </Section>

        <Section id="faq" num={num('faq')} label={label('faq')} title={`${names.join(' vs ')}: common questions`}>
          <Faq items={faq(models, listings, shared)} />
        </Section>

        {catalogModels.length > 0 && (
          <>
            <Tear />
            <Section id="more" label="More" title="More comparisons">
              <Related models={models} lists={related} />
            </Section>
          </>
        )}

        {/* ⚠ THE "WHAT IS NOT HERE" LIST IS GONE, 2026-09-23. It listed fields
               this board never collected (licence, benchmark standing, one-line
               blurb); rule 4 covers an absence we CAUSED, not one we never
               filled. `unsourced` is still in the payload with its reasons. */}
        <p className="tpl-caption">
          {/* /reviews LEFT 2026-12-01: a comparison started from counts came from
              the picker; any other goes back to the models list. */}
          Change the selection above, or on {from === 'reports'
            ? <>the <Link to="/best-ai-model">model picker</Link></>
            : <>the <Link to="/ai-models">models list</Link></>}.
        </p>
      </div>
    </article>
  )
}

/**
 * One comparison table. Models are columns, facts are rows.
 *
 * Models across the top rather than down the side because a reader compares one
 * fact at a time — they scan a row, not a column — and because two or three
 * columns fit where two or three of these tables stacked would not.
 */
/**
 * Change the comparison without leaving it.
 *
 * ⚠ IT WRITES THE URL, NOT LOCAL STATE. The address bar IS the comparison —
 *   this page's value is that it can be sent to somebody — so a picker holding
 *   its own list would put a different comparison on screen from the one the
 *   link describes.
 *
 * ⚠ AND IT REFUSES BEFORE THE REQUEST. The endpoint caps at three and answers
 *   422 above it; a reader who clicks a fourth should be told by the control
 *   rather than by an error. Dropping below two is refused for the same
 *   reason, and the last two chips say so instead of going dead silently.
 */
//: ⚠ THE POLARITY BAR IS GONE FROM THIS PAGE, and so are `PolarityBar`,
//:   `axisPolarity` and the `POLARITY_ORDER` beside them. Removed rather than
//:   left unread: a component nothing renders is the orphan of #438 one layer
//:   down, and it reads as wired from either end.
//:
//:   It showed positive/neutral/negative per axis as a proportional bar.
//:   @parvathibntglobal removed the column 2026-09-25 - the page now shows the
//:   axis and its report count, and nothing else.
//:
//: ⚠ ONE THING WENT WITH IT THAT WAS DOING REAL WORK. The bar was the only
//:   surface on which a `best_for` row whose every report is a complaint was
//:   legible: `2 of 2 negative` under a heading that recommends. 6 of 155
//:   model-axis pairs are in that state, `evidence_for_model` does not filter
//:   them, and this page renders them under the board's heading. That
//:   over-claim is now silent again rather than fixed. It is the open section
//:   question - see @anoojntglobal-sudo's #469, which groups by exactly this.

function PairChips({ ids, models, onDrop }) {
  const atCap = ids.length >= COMPARE_MAX
  const atFloor = ids.length <= 2
  return (
    <>
      <div className="mib-chip-group" role="list" aria-label="Models in this comparison">
        {models.map((m, i) => (
          <span key={m.model_version_id} className="mib-chip mib-chip--removable mib-chip--sm" role="listitem">
            <Marker i={i} size="sm" />{shortName(m.display_name)}
            <button
              type="button"
              className="mib-chip__remove"
              onClick={() => onDrop(m)}
              disabled={atFloor}
              title={atFloor
                ? 'A comparison needs two models. Add one before removing this.'
                : `Remove ${m.display_name} from the comparison`}
              aria-label={`Remove ${m.display_name}`}
            >
              ×
            </button>
          </span>
        ))}
      </div>
      {atCap
        ? <span className="tpl-caption" title="A comparison of more is a table, not a comparison.">{COMPARE_MAX} is the maximum</span>
        : <a className="mib-btn mib-btn--quiet mib-btn--sm" href="#pick">+ Add a model</a>}
    </>
  )
}

/**
 * ADD A MODEL, in the template's pick panel: search the registry and add one.
 * The roster loads the first time the search is used ("open"), never before.
 */
function AddModel({ ids, roster, onLoad, onAdd }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const inputRef = useRef(null)

  useEffect(() => {
    if (open && !roster) onLoad()
  }, [open, roster, onLoad])

  const atCap = ids.length >= COMPARE_MAX

  const matches = useMemo(() => {
    if (!roster) return []
    const q = query.trim().toLowerCase()
    return roster
      .filter((m) => !ids.includes(m.model_version_id) && !ids.includes(m.canonical_id))
      .filter((m) => !q
        || (m.display_name || '').toLowerCase().includes(q)
        || (m.canonical_id || '').toLowerCase().includes(q))
      .slice(0, 8)
  }, [roster, query, ids])

  if (atCap) {
    return (
      <p className="tpl-caption">
        Three models is the maximum — a comparison of more is a table, not a comparison. Remove one above to add another.
      </p>
    )
  }
  return (
    <div className="mib-picker">
      <div className="mib-search mib-search--sm">
        <IconSearch className="mib-search__icon" width={18} height={18} aria-hidden="true" />
        <input
          ref={inputRef}
          className="mib-search__input"
          type="search"
          value={query}
          placeholder="Name or provider"
          aria-label="Find a model to add"
          onFocus={() => setOpen(true)}
          onChange={(e) => { setOpen(true); setQuery(e.target.value) }}
        />
      </div>
      {open && !roster && <div className="skel" style={{ height: 80, marginTop: 8 }} />}
      {open && roster && matches.length === 0 && (
        <p className="mib-picker__none">
          {query.trim()
            ? `No model in the registry matches "${query.trim()}".`
            : 'Every model in the registry is already in this comparison.'}
        </p>
      )}
      {open && roster && matches.length > 0 && (
        <ul className="mib-picker__options" aria-label="Models">
          {matches.map((m) => (
            <li key={m.model_version_id}>
              <button
                type="button"
                className="mib-picker__option"
                onClick={() => { onAdd(m.canonical_id || m.model_version_id); setOpen(false); setQuery('') }}
              >
                {m.display_name}
                <small> {m.canonical_id}</small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}


/**
 * The three counts as chips, in the board's own polarity colours.
 *
 * ⚠ A ZERO IS DROPPED, NOT DIMMED, and that is the one judgement call here.
 *   `3 positive · 2 neutral` is read correctly as "no negatives"; a `0
 *   negative` chip beside it says the same thing louder and turns a scannable
 *   cell into nine chips across three columns. What must never be dropped is a
 *   non-zero, which is why every count present is rendered whatever its size.
 */
function Polarity({ split, open }) {
  if (!split.total) return <span className="mb-none">none</span>
  // The library's legend keys, WITHOUT its bar: the proportional polarity bar
  // left this page on 2026-09-25 (@parvathibntglobal), and a legend is the
  // counts alone. Glyph and word as well as colour: three coloured numbers
  // with no labels is identity by colour alone, and red/green is the pair
  // most readers lose.
  const keys = [
    ['positive', 'working', '▲'],
    ['negative', 'problems', '▼'],
    ['neutral', 'neutral', '–'],
  ].filter(([k]) => split[k] > 0)

  return (
    <ul className="mib-tribar__legend mb-polarity">
      {keys.map(([k, tone, glyph]) => {
        const body = (
          <>
            <span className="mib-tribar__glyph" aria-hidden="true">{glyph}</span>
            <b>{split[k]}</b> {k}
          </>
        )
        // EACH COUNT OPENS ITS REPORTS (2026-10-21): the evidence feed, one side.
        // These are ENTRIES; the feed lists the reports holding them and says both.
        return (
          <li key={k} className={`mib-tribar__key mib-tribar__key--${tone}`}>
            {open ? (
              <FeedLink to={open(k)} className="ev-chiplink" fallback={<span>{body}</span>}
                    title={`Open the reports behind these ${split[k]} ${k} entries`}>{body}</FeedLink>
            ) : body}
          </li>
        )
      })}
    </ul>
  )
}

/* ══════════════════════════════════════════════════════════════════════
   THE SHOWCASE PARTS, added 2026-10-01: the method text collapsed, a
   head-to-head header, and a names bar that stays on screen. None of them
   scores or ranks: every number on them is a count. The one score on this
   page is the category score, further down, under its own conditions.
   ══════════════════════════════════════════════════════════════════════ */

/** The score for `p` positive of `n` sided reports, worked out from the
 *  contract's z (judge/category_scores.py does the same in Python), so the
 *  examples in the method note are computed, never typed (rule 11). */
function wilsonExample(p, n, z) {
  const ph = p / n
  const zz = z * z
  const lo = (ph + zz / (2 * n) - z * Math.sqrt((ph * (1 - ph) + zz / (4 * n)) / n)) / (1 + zz / n)
  return `${p} positive of ${n} scores ${Math.round(100 * lo)}`
}

/** The page's method, kept but folded away: the short line above says it.
 *  The minimum comes from the payload (`category_method`, read from
 *  contract/category_scores.yaml), never typed here. */
function HowToRead({ method }) {
  return (
    <details className="mib-details">
      <summary><span>How to read this comparison</span></summary>
      <div className="mib-details__body">
        <ul>
          <li>
            Each category score, out of 100, sums up the reports engineers wrote about a model in that area. It is
            the lower bound of a confidence interval on the share of reports calling the model working: few reports
            score lower than the same share from many.
            {method?.wilson_z != null && <> {wilsonExample(3, 3, method.wilson_z)} and {wilsonExample(20, 20, method.wilson_z)}.</>}
          </li>
          <li>
            {method?.min_sided_reports != null
              ? `Below ${method.min_sided_reports} reports that took a side, there is no score, only the counts.`
              : 'With too few reports that took a side, there is no score, only the counts.'}
            {' '}No reports at all is shown as no reports: nobody wrote about it, which is not a low score.
          </li>
          <li>Compare models within a category. A model&apos;s scores in different categories are not comparable.</li>
          <li>A bigger number is more writing, not a better model: the counts on the cards track how widely a model
            is used as much as how well it works.</li>
          <li>Positive, negative and neutral say how each report was phrased, not whether it was right.</li>
          <li>Price and specs are what each provider advertises, not measured here.</li>
          <li>No overall winner is picked.</li>
        </ul>
      </div>
    </details>
  )
}

// THE MODEL'S PAGE IN THE NEW DESIGN (2026-10-15): price, workload cost, specs
// and voices (/ai-models/...). Was /models, the roster behind sign-in.
const modelLink = (m) => `/ai-models/${modelPath(m.canonical_id || m.model_version_id)}`
// The evidence feed takes either id shape (judge/feed/items.py resolve_model).
const feedId = (m) => m.canonical_id || m.model_version_id

/** One card per model: who it is and what was written about it, counted. */
function HeadToHead({ models }) {
  return (
    <div className="tpl-voices mb-voices" style={{ '--n': models.length }}>
      {models.map((m, i) => {
        const pol = m.reported?.polarity || {}
        const platforms = (pol.platforms || []).length
        const split = { positive: pol.positive || 0, negative: pol.negative || 0, neutral: pol.neutral || 0,
                        other: 0, total: pol.entries || 0 }
        return (
          <section key={m.model_version_id} className="tpl-voices__col" aria-labelledby={`cp-vc-${i}`}>
            <h3 className="tpl-voices__head" id={`cp-vc-${i}`}>
              <Marker i={i} size="lg" />
              <b><Link to={modelLink(m)}>{shortName(m.display_name)}</Link></b>
              <small>{m.provider}{m.canonical_id && <> · {m.canonical_id}</>}</small>
            </h3>
            {split.total ? (
              <>
                <p className="mb-voices-n">
                  <FeedLink to={evidencePath(feedId(m))} className="tnum ev-open"
                        title={`Read the ${pol.documents ?? split.total} posts behind these counts`}>
                    <b>{split.total}</b> {split.total === 1 ? 'entry' : 'entries'}
                    {pol.documents != null && <> · <b>{pol.documents}</b> {pol.documents === 1 ? 'post' : 'posts'}</>}
                    {platforms > 0 && <> · <b>{platforms}</b> {platforms === 1 ? 'platform' : 'platforms'}</>}
                  </FeedLink>
                </p>
                <Polarity split={split} open={(k) => evidencePath(feedId(m), { polarity: k })} />
              </>
            ) : (
              <p className="tpl-caption">Nobody has written about it yet.</p>
            )}
          </section>
        )
      })}
    </div>
  )
}

/** The model names with their colours, kept on screen beside the section bar
 *  while the tables scroll (2026-12-01: one sticky strip, names and sections). */
/* ══════════════════════════════════════════════════════════════════════
   THE ADVERTISED FIGURES AS CHARTS (feat/models-pages, 2026-11-30, anooj:
   the Models pages laid out the way Artificial Analysis lays out model
   data). Price and context side by side, one colour per model, from the
   same registry fields as the specs table below and labelled the same way:
   the provider's figures, not measured here. A figure the provider does not
   publish is said, never drawn as zero (rule 6); a free model says free.
   Nothing is highlighted: the bars share a scale and the reader compares.
   Kept OUTSIDE the score and specs grids on purpose - those are the cells a
   winner must never be marked in (tests/test_category_scores.py).
   ══════════════════════════════════════════════════════════════════════ */

function AdvertisedBars({ models, rows, fmt, unit }) {
  // ONE SCALE PER FIGURE (2026-12-01): input and output prices differ by ~5x,
  // so a shared scale drew every input bar as a sliver. A figure compares the
  // models on one fact, in the library's paired-bar figure (template T05).
  const topOf = (r) => {
    const values = models.map((m) => r.read(m.advertised || {})).filter((v) => v != null && v > 0)
    return values.length ? Math.max(...values) : 1
  }
  const shown = (v) => (v == null ? 'not published' : v === 0 ? 'free' : fmt(v))
  return (
    <>
      <div className="tpl-pairs">
        {rows.map((r) => {
          const top = topOf(r)
          return (
            <figure key={r.label} className="tpl-pair"
                    aria-label={`${r.label}: ${models.map((m) => `${shortName(m.display_name)} ${shown(r.read(m.advertised || {}))}`).join(', ')}`}>
              <figcaption className="tpl-pair__title">{r.label}</figcaption>
              <ol className="tpl-pair__list">
                {models.map((m, i) => {
                  const v = r.read(m.advertised || {})
                  return (
                    <li key={m.model_version_id} className="tpl-pair__row">
                      <span className="tpl-pair__name"><Marker i={i} size="sm" />{shortName(m.display_name)}</span>
                      <span className="tpl-pair__track" aria-hidden="true">
                        {v > 0 && <span className={`tpl-pair__bar is-${'abc'[i]}`} style={{ '--_v': v / top }} />}
                      </span>
                      <span className="tpl-pair__val">{v == null ? <span className="mb-none">not published</span> : shown(v)}</span>
                    </li>
                  )
                })}
              </ol>
            </figure>
          )
        })}
      </div>
      {unit && <p className="tpl-caption">{unit}</p>}
    </>
  )
}

function AdvertisedCharts({ models, only }) {
  // ONE CHART PER SECTION on the pair page (2026-12-01): the section above it
  // carries the heading and the "not measured here" line.
  if (only === 'price') {
    return (
      <AdvertisedBars models={models} fmt={fmtPrice}
                      rows={[{ label: 'Input', read: (a) => a.price_in }, { label: 'Output', read: (a) => a.price_out },
                        { label: 'Cached input', read: (a) => a.price_cached_read }]} />
    )
  }
  if (only === 'limits') {
    return (
      <AdvertisedBars models={models} fmt={tokens}
                      rows={[{ label: 'Context window', read: (a) => a.context }, { label: 'Max output', read: (a) => a.max_output_tokens }]} />
    )
  }
  return (
    <div className="mx-charts">
      <section className="mx-chart">
        <h2 className="mx-chart-h">
          Price per 1M tokens
          <span className="mx-chart-note">each provider&apos;s list price, not measured here</span>
        </h2>
        <AdvertisedBars models={models} fmt={fmtPrice}
                        rows={[{ label: 'Input', read: (a) => a.price_in }, { label: 'Output', read: (a) => a.price_out }]} />
      </section>
      <section className="mx-chart">
        <h2 className="mx-chart-h">
          Context and output limits
          <span className="mx-chart-note">tokens, as each provider publishes them, not measured here</span>
        </h2>
        <AdvertisedBars models={models} fmt={tokens}
                        rows={[{ label: 'Context window', read: (a) => a.context }, { label: 'Max output', read: (a) => a.max_output_tokens }]} />
      </section>
    </div>
  )
}

/* ══════════════════════════════════════════════════════════════════════
   PRICE AND SPECS (2026-10-19, at the product owner's request). The metrics
   block ("measured in the same test") is replaced by what each provider
   advertises. These are the provider's own figures from the model registry,
   not measurements and not evidence, and the label says so. A value the
   provider does not publish says "not published" - never "No", never $0
   (rule 6). Nothing is highlighted as cheaper or bigger: the reader compares.
   ══════════════════════════════════════════════════════════════════════ */

const yesNo = (v) => (v == null ? 'Not published' : v ? 'Yes' : 'No')
const SPEC_ROWS = [
  ['Input price', 'per 1M tokens', (a) => (a.price_in == null ? 'Not published' : fmtPrice(a.price_in))],
  ['Output price', 'per 1M tokens', (a) => (a.price_out == null ? 'Not published' : fmtPrice(a.price_out))],
  ['Cached input', 'per 1M tokens', (a) => (a.price_cached_read == null ? 'Not published' : fmtPrice(a.price_cached_read))],
  ['Context window', 'tokens', (a) => (a.context == null ? 'Not published' : tokens(a.context))],
  ['Max output', 'tokens', (a) => (a.max_output_tokens == null ? 'Not published' : tokens(a.max_output_tokens))],
  ['Tool calling', null, (a) => yesNo(a.tools)],
  ['Vision', null, (a) => yesNo(a.vision)],
  ['Structured output', null, (a) => yesNo(a.structured_output)],
  ['Prompt caching', null, (a) => yesNo(a.caching)],
  // No "Status" row: `advertised.lifecycle` is read from model_version, where it
  // was NULL on all 270 registry models on 2026-10-19 (the lifecycle lives in
  // the model catalog). A row saying "not published" for every model says nothing.
]

function PriceAndSpecs({ models }) {
  const n = models.length
  return (
    <div className="stack stack-2" style={{ marginTop: 'var(--s4)' }}>
      <p className="mib-eyebrow">Price and specs</p>
      <aside className="mib-callout mib-callout--note" role="note">
        <p className="mib-callout__body">
          What each provider advertises, from the model registry: list prices per million tokens and the published
          limits and features. The provider&apos;s own figures, not measured here.
        </p>
      </aside>
      <div className="st-grid" style={{ '--n': n }}>
        <div className="st-tr st-th">
          <span>Spec</span>
          {models.map((m) => <span key={m.model_version_id}>{shortName(m.display_name)}</span>)}
        </div>
        {SPEC_ROWS.map(([label, unit, read]) => (
          <div key={label} className="st-tr">
            <span className="st-axis-cell"><b>{label}</b>{unit && <span className="st-src">{unit}</span>}</span>
            {models.map((m) => {
              const v = read(m.advertised || {})
              return (
                <span key={m.model_version_id} className="st-cell">
                  <span className="st-cell-name">{shortName(m.display_name)}</span>
                  <span className={v === 'Not published' ? 'st-none' : 'st-fig'}>{v}</span>
                </span>
              )
            })}
          </div>
        ))}
      </div>
    </div>
  )
}

/* ══════════════════════════════════════════════════════════════════════
   SCORE PER CATEGORY (2026-10-19): CLAUDE.md rule 3's second exception, and
   the only visible score on the board. Replaces the lists of every job,
   capability and metric with their counts.

   The score and its formula are judge/category_scores.py and
   contract/category_scores.yaml. What this component must do, by the rule:
     - show the counts beside every score - a score alone is the breach;
     - show no score below the minimum, and say "too few reports" - distinct
       from "no reports" (rules 4 and 6);
     - say in words what it is: a summary of what engineers reported here,
       not a benchmark; and that it compares MODELS within a category.
   No cell is highlighted as the winner.
   ══════════════════════════════════════════════════════════════════════ */

// EACH COUNT OPENS ITS REPORTS (2026-10-21): the evidence feed filtered to this
// category (judge/category_scores.py `filer`, the same filing as the score) and
// one side, counted as the score counts it - a metric entry is neutral here. A
// zero links nowhere. `both` does not link: no one filter is "both sides", and
// the positive and negative lists each already include those reports.
function CountLink({ id, category, polarity, n }) {
  if (!n) return <>{n} {polarity}</>
  return (
    <FeedLink to={evidencePath(id, { category, polarity })} className="ev-open"
          title={`Open the ${n} ${polarity} ${n === 1 ? 'report' : 'reports'} behind this count`}>
      {n} {polarity}
    </FeedLink>
  )
}

function ScoreCell({ c, id }) {
  if (!c || c.state === 'none') return <span className="cs-none">No reports</span>
  const counts = (
    <span className="cs-counts">
      <CountLink id={id} category={c.key} polarity="positive" n={c.positive} /> ·{' '}
      <CountLink id={id} category={c.key} polarity="negative" n={c.negative} /> ·{' '}
      <CountLink id={id} category={c.key} polarity="neutral" n={c.neutral} />
      {c.both > 0 && <> · {c.both} both</>}
    </span>
  )
  // THE DENOMINATOR (rule 7): `sided` as the scorer counted it, positive +
  // negative - both (judge/category_scores.py). Read from the payload, never
  // added up here; an older payload without it shows no line rather than a
  // sum this page made (rule 6).
  const sided = c.sided != null && (
    <span className="cs-sided">
      {c.state === 'scored' ? `Scored from the ${c.sided} that took a side` : `${c.sided} took a side`}
    </span>
  )
  // THE SCORE OPENS THE WHOLE CATEGORY: every report it was computed from.
  const all = `Open the ${c.reports} ${c.reports === 1 ? 'report' : 'reports'} in ${c.name}`
  if (c.state === 'too_few') {
    return (
      <>
        <FeedLink to={evidencePath(id, { category: c.key })} className="cs-few ev-open" title={all}>
          Too few reports to score
        </FeedLink>
        {counts}
        {sided}
      </>
    )
  }
  return (
    <>
      <FeedLink to={evidencePath(id, { category: c.key })} className="cs-score tnum ev-open" title={all}>
        {c.score}<span className="cs-of">/100</span>
      </FeedLink>
      {counts}
      {sided}
    </>
  )
}

/**
 * ONE CATEGORY'S SCORES ON ONE 0-100 LINE (2026-12-16): a lane per model, its
 * marker at its score, so a reader sees the gap between models in a category
 * without reading three numbers.
 *
 *   - A ROW PER CATEGORY, NEVER ONE SHAPE PER MODEL. CLAUDE.md rule 3 (second
 *     exception, condition 4): a model's scores in different categories are
 *     not comparable. A radar joins exactly those into one outline, so this is
 *     a strip per category and nothing joins the strips.
 *   - IT ADDS NO FIGURE. Each marker sits at the score its own cell prints,
 *     with the counts that cell prints beside it (condition 2); the strip is
 *     those scores, placed.
 *   - NOT SCORED IS NOT ZERO (rules 4 and 6): a model with too few reports or
 *     none has no marker on the line; its lane is empty and says which, in
 *     words.
 *   - NOTHING IS RANKED: no marker is the winner, and the lanes stay in the
 *     page's model order.
 */
function ScoreStrip({ cat, models, cellOf }) {
  const rows = models.map((m, i) => ({ m, i, c: cellOf(m, cat.key) }))
  const words = rows.map(({ m, c }) => `${shortName(m.display_name)}: ${
    c?.state === 'scored' ? `${c.score} out of 100` : c?.state === 'too_few' ? 'too few reports to score' : 'no reports'}`)
  return (
    <span className="cs-strip" role="img" aria-label={`${cat.name}, score out of 100. ${words.join('; ')}.`}>
      {rows.map(({ m, i, c }) => (
        <span key={m.model_version_id} className="cs-lane"
              title={`${shortName(m.display_name)}: ${c?.state === 'scored'
                ? `${c.score} out of 100 in ${cat.name}${c.sided != null ? `, from the ${c.sided} reports that took a side` : ''}`
                : c?.state === 'too_few' ? `too few reports to score in ${cat.name}` : `no reports in ${cat.name}`}`}>
          {c?.state === 'scored'
            ? <span className="cs-dot" style={{ '--_at': c.score }}><Marker i={i} size="sm" /></span>
            : <span className="cs-lane-none">{c?.state === 'too_few' ? 'too few to score' : 'no reports'}</span>}
        </span>
      ))}
      <span className="cs-axis" aria-hidden="true"><span>0</span><span>50</span><span>100</span></span>
    </span>
  )
}

function CategoryScores({ models, method }) {
  const n = models.length
  const cats = (models[0]?.reported?.categories || []).map((c) => ({ key: c.key, name: c.name }))
  const of = (m, key) => (m.reported?.categories || []).find((c) => c.key === key)
  return (
    <div className="stack stack-2">
      <p className="mib-eyebrow">Score per category</p>
      <aside className="mib-callout mib-callout--note" role="note">
        <p className="mib-callout__body">
          <b>
            Compare models along a row.
            A model&apos;s scores in different categories are not comparable with each other.
          </b>{' '}
          Each score sums up what engineers reported about a model in that area on this board, out of 100: more reports
          saying it worked, against fewer saying it failed, scores higher, and a share drawn from few reports scores lower
          than the same share from many. It is not a benchmark. A report that says both counts as positive and as negative, and once among
          the reports that took a side.
          {method?.min_sided_reports != null && <> Below {method.min_sided_reports} reports that took a side there is no score, only the counts.</>}
        </p>
      </aside>
      <div className="st-grid" style={{ '--n': n }}>
        <div className="st-tr st-th">
          <span>Category</span>
          {models.map((m) => <span key={m.model_version_id}>{shortName(m.display_name)}</span>)}
        </div>
        {cats.map((cat) => (
          <div key={cat.key} className="st-tr">
            <span className="st-axis-cell"><b>{cat.name}</b><ScoreStrip cat={cat} models={models} cellOf={of} /></span>
            {models.map((m) => (
              <span key={m.model_version_id} className="st-cell cs-cell">
                <span className="st-cell-name">{shortName(m.display_name)}</span>
                <ScoreCell c={of(m, cat.key)} id={feedId(m)} />
              </span>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

/** "Anthropic: Claude Opus 5" -> "Claude Opus 5". A name with no prefix is kept. */
function shortName(name) {
  const n = String(name || '')
  return n.includes(': ') ? n.split(': ').slice(1).join(': ') : n
}

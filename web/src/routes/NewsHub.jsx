import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { newsEdition, newsReports, newsStories } from '../api'
import { modelPagePath } from '../catalog/format'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import pressArt from '../design/art/news-press.svg.html?raw'
import { applyEdition, editionDate, oneSourceFill } from '../news/edition'
import {
  AnalysisCard, AnalysisItem, BlindspotsDesign, KindChips, LatestItem, LatestTop, StoryItem, StoryLead, WhoFigure, headlinePath,
} from '../news/hubParts'
import { kindOf } from '../news/paper'
import { Debate, Report, Sides, clock, dayLabel, shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsHub } from '../seo/pages'
import '../styles/news-stories.css'

/**
 * THE PUBLIC NEWS PAGE (/ai-news), in the design library's news hub template
 * (T13, templates/batch-06/news/index.html; feat/design-phase-01): a
 * masthead with the window's counts and the window tabs, Fig. 1 (who is
 * reporting), then three columns - Analysis | Most discussed | Latest - and
 * the bands the template has no part for (Blindspots, Two views, Split
 * opinions, Earlier) as numbered sections in the library's parts.
 *
 *   analysis        journalistic reports written from everything the board
 *                   holds (judge/news_reports.py), newest first, each
 *                   approved by a person
 *   most discussed  stories two or more sources carried, most widely covered
 *                   first: the story told from its sources' own briefs, then
 *                   the outlets, community posts and engineer reports. In a
 *                   quiet window, one-source stories follow under their own
 *                   heading (news/edition.js `oneSourceFill`)
 *   latest          every headline, newest first
 *   split opinions  models engineers reported on from both sides, one report
 *                   each way (the evidence feed's checked paraphrases)
 *   earlier         the headlines past the latest list, by day
 *
 * Grouped, matched and ordered by code (judge/news_stories.py). When a person
 * has approved an edition (judge/news_edition.py, 2026-11-30, PROPOSED), its
 * approved items change the page: the editor's order for Most discussed, a
 * paragraph per story marked as the editor's, joined stories, attached posts
 * and a Two views band. Every such change is labelled where it shows, and the
 * page says which edition it is (rule 2: an LLM may propose, never decide).
 * Each order is said in words where it applies (rule 3).
 */

// "24 hours", not "Today" (2026-12-07): the window is the last 24 hours
// (judge/news_stories.py `since`), while the river's "Today" is the UTC calendar
// day, so the button and the headings named two different things.
const WINDOWS = [[1, '24 hours'], [7, '7 days'], [30, '30 days']]
const LATEST = 14
// Analysis reports shown as picture cards; the rest are a plain list.
const CARDS = 3

function today() {
  return new Date().toLocaleDateString('en-GB', {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
  })
}

/** The masthead's "Updated": the newest headline's date and time, UTC. Read
 *  off the newest dated headline the page holds: /news-stories sends no
 *  `latest_at`, so reading that field said "No headline in this window" beside
 *  a count of 327 (found 2026-12-11; the page on main does the same). */
function updated(iso) {
  return iso ? `Updated ${shortDate(iso)} ${clock(iso)} UTC` : 'No headline in this window'
}

/** The window as the library's tabs: arrow keys move between them. */
function WindowTabs({ days, onPick }) {
  const list = useRef(null)
  const keys = (e) => {
    const at = WINDOWS.findIndex(([d]) => d === days)
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const next = WINDOWS[(at + step + WINDOWS.length) % WINDOWS.length][0]
    onPick(next)
    requestAnimationFrame(() => list.current?.querySelector('[aria-selected="true"]')?.focus())
  }
  return (
    <div className="mib-tabs__list tpl-nwin" role="tablist" aria-label="Window" ref={list} onKeyDown={keys}>
      {WINDOWS.map(([d, label]) => (
        <button key={d} type="button" role="tab" className="mib-tab" aria-selected={d === days}
                tabIndex={d === days ? 0 : -1} onClick={() => onPick(d)}>
          <span className="mib-tab__label">{label}</span>
        </button>
      ))}
    </div>
  )
}

export default function NewsHub() {
  useHead(newsHub())
  const [params, setParams] = useSearchParams()
  const days = WINDOWS.some(([d]) => d === Number(params.get('days'))) ? Number(params.get('days')) : 7
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  // The edition is a layer, never a dependency: if it fails or there is none,
  // the code-built page is shown as before and says so in the footer.
  const [edition, setEdition] = useState(undefined)
  // Our reports: undefined while loading, null when the read failed - said in
  // the column, never shown as "no reports" (rule 4).
  const [reports, setReports] = useState(undefined)

  useEffect(() => {
    let live = true
    newsEdition().then((d) => { if (live) setEdition(d?.edition || null) }).catch(() => { if (live) setEdition(null) })
    newsReports().then((d) => { if (live) setReports(d) }).catch(() => { if (live) setReports(null) })
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    setError(null)
    newsStories(days).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [days])

  const pickDays = (d) => setParams(d === 7 ? {} : { days: String(d) }, { replace: true })
  const edited = useMemo(() => applyEdition(data?.stories || [], edition), [data, edition])
  const discussed = useMemo(() => edited.stories.filter((s) => s.sources > 1), [edited])
  const single = useMemo(() => oneSourceFill(edited.stories, data?.discussed_min), [edited, data])
  const debates = edition?.debates || []
  // A story of one headline IS that headline, so its approved paragraph stands
  // in for the source's brief in Latest too; a headline inside a larger story
  // keeps its own brief (the paragraph is about the whole story).
  const all = useMemo(() => edited.stories.flatMap((s) => s.headlines.map((h) => ({
    ...h, storyKey: s.key, sources: s.sources, paragraph: s.headlines.length === 1 ? s.paragraph : null,
  })))
    .sort((a, b) => Number(a.undated) - Number(b.undated) || (b.at || '').localeCompare(a.at || '')), [edited])
  // LATEST BY SOURCE TYPE (2026-12-02): the river, narrowed to one kind of
  // source when the reader picks one; Earlier follows the same choice.
  const [kind, setKind] = useState(null)
  const river = useMemo(() => (kind ? all.filter((h) => kindOf(h) === kind) : all), [all, kind])
  const latest = river.slice(0, LATEST)
  const earlier = useMemo(() => {
    const out = []
    for (const h of river.slice(LATEST)) {
      const label = h.undated ? 'Undated' : dayLabel(h.at)
      if (!out.length || out[out.length - 1][0] !== label) out.push([label, []])
      out[out.length - 1][1].push(h)
    }
    return out
  }, [river])
  const top = latest[0]
  const pop = data?.population
  const spots = data?.blindspots
  let n = 4

  return (
    <div className="mb-news">
      <section className="mib-masthead mib-masthead--news tpl-nhub__head" aria-labelledby="nh-title">
        <div className="mib-masthead__inner">
          <div className="tpl-nhub__grid">
            <div>
              <nav className="mib-breadcrumb" aria-label="Breadcrumb">
                <ol>
                  <li><Link to="/">Home</Link></li>
                  <li><span aria-current="page">News</span></li>
                </ol>
              </nav>
              <h1 className="mib-masthead__title tpl-nhub__title" id="nh-title">
                {/* THE WINDOW, NEVER "TODAY'S" (Parvathi, #834 review): the page
                    opens on 7 days and can show 24 hours or 30, so "Today's" was
                    untrue on every first visit. The heading names the tab shown. */}
                AI news from the past {WINDOWS.find(([d]) => d === days)?.[1] || `${days} days`}, with what{' '}
                <span className="mib-underline">engineers report</span> about it
              </h1>
              <p className="tpl-nhub__date">
                <time dateTime={new Date().toISOString().slice(0, 10)}>{today()}</time>
                {/* Only while that edition's order is in use (writing handover,
                    2026-12-22): a carried edition weeks old beside today's date
                    read as two dates for one page. The footnote says which
                    editions the paragraphs came from. */}
                {edition && edition.order_live && <> · Edition of {editionDate(edition)}</>}
              </p>
              {data && (
                <p className="tpl-nhub__meta">
                  {updated(all.find((h) => !h.undated && h.at)?.at)} · {pop.headlines} headlines from {pop.sources_in_window} of {pop.sources_listed} sources
                </p>
              )}
              <p className="mib-masthead__lead tpl-nhub__lead">
                {/* What the reader gets, not how it is made (writing handover,
                    2026-12-22, 1D). The count is the page's own payload. */}
                AI stories from {data ? `${pop.sources_listed} sources` : 'the sources we read'}, grouped by story, with{' '}
                <span className="mib-highlight">what engineers say about the models in them</span>.
                {data && <> In this window <span className="mib-circle">{discussed.length}</span> {discussed.length === 1 ? 'story was' : 'stories were'} carried by two or more sources.</>}
              </p>
              <WindowTabs days={days} onPick={pickDays} />
            </div>
            <aside className="tpl-nhub__margin" aria-label="Notes">
              <Plate svg={pressArt} tone="t2" small num="Plate 1"
                     caption={data ? `The press. ${pop.headlines} headlines set in this window, from ${pop.sources_in_window} sources.` : 'The press.'} />
              <p className="mib-note mib-note--left">
                <span className="mib-note__label">Whose picture</span>A headline shows the picture its publisher sets for
                link previews. An Analysis shows a credited photograph or an AI-generated illustration, labelled as such.
              </p>
              <p className="mib-note">
                <span className="mib-note__label">Who is a source</span>News sites, AI labs and vendors, writers and release
                notes are counted apart and never merged.
              </p>
            </aside>
          </div>
        </div>
      </section>

      <div className="tpl-wrap">
        {error && <p className="mib-callout mib-callout--note" role="alert">The news couldn&apos;t be loaded just now: {error.message}</p>}
        {!data && !error && <p className="tpl-nores__p" role="status">Loading today&apos;s stories…</p>}

        {data && (
          <>
            <WhoFigure headlines={all} kinds={data.kinds} days={data.days} sources={pop.sources_in_window} />

            <div className="tpl-ncols">
              <section className="tpl-ncol" aria-labelledby="nh-analysis">
                <h2 className="tpl-ncol__h" id="nh-analysis">Analysis</h2>
                <p className="mb-ncol-note">Written from this board&apos;s data, approved by a person.</p>
                {reports === undefined && <p className="tpl-nores__p">Loading analysis…</p>}
                {reports === null && <p className="tpl-nores__p">The analysis couldn&apos;t be loaded just now.</p>}
                {reports && reports.reports.length === 0 && (
                  <p className="tpl-nores__p">
                    {reports.reason === 'not migrated' ? 'Analysis is not switched on here yet.' : 'No analysis has been approved yet.'}
                  </p>
                )}
                {/* The template's three picture cards, then the rest as its plain list. */}
                {reports?.reports.length > 0 && (
                  <ol className="tpl-ancards">
                    {reports.reports.slice(0, CARDS).map((r) => <li key={r.id}><AnalysisCard r={r} label={reports.picture_label} /></li>)}
                  </ol>
                )}
                {reports?.reports.length > CARDS && (
                  <ol className="tpl-nlist mb-more-analysis" aria-label="Earlier analysis">
                    {reports.reports.slice(CARDS).map((r) => <AnalysisItem key={r.id} r={r} />)}
                  </ol>
                )}
              </section>

              <section className="tpl-ncol" aria-labelledby="nh-discussed">
                <h2 className="tpl-ncol__h" id="nh-discussed">Most discussed</h2>
                <p className="mb-ncol-note">
                  {edited.ordered ? "In our editor's order, approved by a person." : 'By how many sources carried it.'}
                </p>
                {discussed.length === 0
                  ? <p className="tpl-nores__p">No story was carried by two or more sources in this window.</p>
                  : (
                    <>
                      <StoryLead story={discussed[0]} kinds={data.kinds} />
                      {discussed.length > 1 && (
                        <ol className="tpl-nlist">
                          {discussed.slice(1).map((s) => <StoryItem key={s.key} story={s} kinds={data.kinds} />)}
                        </ol>
                      )}
                    </>
                  )}
                {single.length > 0 && (
                  <div className="mb-single">
                    <h3 className="tpl-h3">Carried by one source</h3>
                    <p className="mb-ncol-note">Stories about models engineers are reporting on, most reports first.</p>
                    <ol className="tpl-nlist">
                      {single.map((s) => <StoryItem key={s.key} story={s} kinds={data.kinds} />)}
                    </ol>
                  </div>
                )}
              </section>

              <section className="tpl-ncol" aria-labelledby="nh-latest">
                <h2 className="tpl-ncol__h" id="nh-latest">Latest</h2>
                <p className="mb-ncol-note">Newest first.</p>
                <KindChips headlines={all} kinds={data.kinds} value={kind} onChange={setKind} />
                {!top && <p className="tpl-nores__p">No headline from this kind of source in this window.</p>}
                {top && <LatestTop h={top} />}
                {latest.length > 1 && (
                  <ol className="tpl-nlist tpl-nlatest">
                    {latest.slice(1).map((h) => <LatestItem key={h.id} h={h} kinds={data.kinds} />)}
                  </ol>
                )}
              </section>
            </div>

            {spots && (spots.engineers.length > 0 || spots.labs_only.length > 0) && (
              <section className="tpl-sec mb-band" aria-labelledby="nh-blindspots">
                <header className="tpl-chapter__head">
                  <Eyebrow num={n++} label="Blindspots" />
                  <h2 className="tpl-h2" id="nh-blindspots">What one side carries and the other does not</h2>
                </header>
                <BlindspotsDesign spots={spots} days={data.days} />
              </section>
            )}

            {debates.length > 0 && (
              <section className="tpl-sec mb-band" aria-labelledby="nh-two-views">
                <header className="tpl-chapter__head">
                  <Eyebrow num={n++} label="Two views" count={debates.length} />
                  <h2 className="tpl-h2" id="nh-two-views">Opposite reports, side by side</h2>
                  <p className="tpl-dek">Paired by our editor and approved by a person; each links to its source.</p>
                </header>
                <div className="nx-debates">
                  {debates.map((d, i) => <Debate key={i} d={d} />)}
                </div>
              </section>
            )}

            {data.split.length > 0 && (
              <section className="tpl-sec mb-band" aria-labelledby="nh-split">
                <header className="tpl-chapter__head">
                  <Eyebrow num={n++} label="Split opinions" count={`${data.split.length} of ${data.split_candidates}`} />
                  <h2 className="tpl-h2" id="nh-split">Models engineers report on from both sides</h2>
                  <p className="tpl-dek">
                    Models engineers reported on at least {data.split_min_side} times each way,{' '}
                    {data.days === 1 ? 'today' : `last ${data.days} days`}: one report each way.
                  </p>
                </header>
                <div className="mb-split-grid">
                  {data.split.map((m) => (
                    <div key={m.id} className="mb-split">
                      <h3 className="tpl-h3">{m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}</h3>
                      <Sides {...m.reports} />
                      <Report r={m.working} side="working" />
                      <Report r={m.problems} side="problems" />
                    </div>
                  ))}
                </div>
              </section>
            )}

            {earlier.length > 0 && (
              <section className="tpl-sec mb-band" aria-labelledby="nh-earlier">
                <header className="tpl-chapter__head">
                  <Eyebrow num={n++} label="Earlier" count={river.length - latest.length} />
                  <h2 className="tpl-h2" id="nh-earlier">Earlier headlines, by day</h2>
                </header>
                <div className="mb-earlier">
                  {earlier.map(([label, list]) => (
                    <div key={label}>
                      <h3 className="tpl-h3">{label}</h3>
                      <ol className="tpl-nlist tpl-nlatest">
                        {list.map((h) => (
                          <li key={h.id}>
                            <Link to={headlinePath(h)}>{h.title}</Link>
                            <time dateTime={h.at}>{h.undated ? 'undated' : clock(h.at)}</time>
                            <small>{h.source_label}</small>
                          </li>
                        ))}
                      </ol>
                    </div>
                  ))}
                </div>
              </section>
            )}

            <p className="tpl-caption mb-news-foot">
              Stories are grouped by code when headlines share rare words, or a rare pair of words, within two days; each story page lists the words it was
              grouped on. A story&apos;s text is its sources&apos; own briefs, each credited. Engineer counts are this board&apos;s own;
              community posts come from the communities and searches our agents follow, shown only as their platforms allow.{' '}
              {edition && edition.order_live
                ? <>Paragraphs marked <b>Editor</b>, the order of Most discussed, joined stories and Two views come from the edition of {editionDate(edition)}: written by an AI editor, checked by code against each story&apos;s own sources (numbers, copying, links), and approved item by item by a person. A story keeps its approved paragraph for {edition.carry_days} days; the order and Two views are the newest edition&apos;s only, for {edition.window_days} days after it ({edition.items_in_use} approved items from {edition.editions_in_use} {edition.editions_in_use === 1 ? 'edition' : 'editions'} in use). Everything else is code-built. </>
                : edition
                ? <>Paragraphs marked <b>Editor</b> and joined stories come from approved editions, the newest of {editionDate(edition)}: written by an AI editor, checked by code against each story&apos;s own sources (numbers, copying, links), and approved item by item by a person. A story keeps its approved paragraph for {edition.carry_days} days. That edition is more than {edition.window_days} days old, so its order and Two views are no longer used: Most discussed is in order of how many sources carried each story ({edition.items_in_use} approved items from {edition.editions_in_use} {edition.editions_in_use === 1 ? 'edition' : 'editions'} in use). Everything else is code-built. </>
                : edition === null ? 'No edition has been approved yet, so nothing here is written by AI. ' : ''}
              Community posts read: {pop.community_posts_read.toLocaleString()}.
            </p>
          </>
        )}
      </div>
    </div>
  )
}

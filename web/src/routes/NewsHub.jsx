import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { newsEdition, newsReports, newsStories } from '../api'
import { modelPagePath } from '../catalog/format'
import { applyEdition, editionDate } from '../news/edition'
import { Blindspots, KindFilter, WhoReporting, kindOf } from '../news/paper'
import { ReportCard } from '../news/reports'
import { Cluster, Debate, EditorParagraph, Pic, Report, Sides, clock, dayLabel, shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsHub } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/news-paper.css'

/**
 * THE PUBLIC NEWS PAGE (/ai-news), arranged as the reference sites arrange
 * news (redrafted 2026-11-29; split into two equal halves 2026-11-30, anooj:
 * "divide and give equal space for discussed news and latest news").
 *
 *   masthead        the page's name and date, when it was counted, the window
 *   most discussed  stories two or more sources carried, most widely covered
 *                   first: picture, headline, the story told from its sources'
 *                   own briefs, then the outlets, community posts and engineer
 *                   reports nested under it
 *   latest          every headline, newest first, with its picture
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
 *
 * THREE COLUMNS since 2026-11-30 (anooj): Analysis | Most discussed |
 * Latest. Analysis is journalistic reports written from everything the
 * board holds (judge/news_reports.py), newest first, each approved by a person.
 */

// "24 hours", not "Today" (2026-12-07): the window is the last 24 hours
// (judge/news_stories.py `since`), while the river's "Today" is the UTC calendar
// day, so the button and the headings named two different things.
const WINDOWS = [[1, '24 hours'], [7, '7 days'], [30, '30 days']]
const LATEST = 14

function today() {
  return new Date().toLocaleDateString('en-GB', {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
  })
}

/** The masthead's "Updated": the newest headline's date and time, UTC. */
function updated(iso) {
  return iso ? `Updated ${shortDate(iso)} ${clock(iso)} UTC` : 'No headline in this window'
}

const headlinePath = (h) => `/news/${encodeURIComponent(h.slug || h.id)}`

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

  return (
    <div className="nx nxp">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <h1 className="nx-name">AI News</h1>
          <span className="nx-date">{today()}</span>
          {data && (
            <span className="nx-mast-meta">
              {updated(data.latest_at)} · {data.population.headlines} headlines from {data.population.sources_in_window} of {data.population.sources_listed} sources
              {edition && <> · Edition of {editionDate(edition)}</>}
            </span>
          )}
          <nav className="nx-window" aria-label="Window">
            {WINDOWS.map(([d, label]) => (
              <button key={d} type="button" aria-pressed={d === days} className={d === days ? 'on' : ''} onClick={() => pickDays(d)}>{label}</button>
            ))}
          </nav>
        </div>
      </header>

      <div className="shell">
        {error && <p className="nx-quiet" role="alert">The news couldn&apos;t be loaded just now: {error.message}</p>}
        {!data && !error && <div className="nx-loading" role="status">Loading today&apos;s stories…</div>}
      </div>

      {data && (
        <>
          <div className="shell">
            <WhoReporting headlines={all} kinds={data.kinds} days={data.days} sources={data.population.sources_in_window} />
          </div>
          <div className="shell nx-halves is-three">
            <section aria-labelledby="nx-ours" className="nx-half">
              <h2 id="nx-ours" className="nx-rule"><span>Analysis</span><em>written from this board&apos;s data, approved by a person</em></h2>
              {reports === undefined && <p className="nx-quiet">Loading analysis…</p>}
              {reports === null && <p className="nx-quiet">The analysis couldn&apos;t be loaded just now.</p>}
              {reports && reports.reports.length === 0 && (
                <p className="nx-quiet">
                  {reports.reason === 'not migrated'
                    ? 'Analysis is not switched on here yet.'
                    : 'No analysis has been approved yet.'}
                </p>
              )}
              {reports?.reports.map((r, i) => <ReportCard key={r.id} r={r} label={reports.picture_label} lead={i === 0} />)}
            </section>

            <section aria-labelledby="nx-discussed" className="nx-half">
              <h2 id="nx-discussed" className="nx-rule"><span>Most discussed</span><em>{edited.ordered ? "in our editor's order, approved by a person" : 'by how many sources carried it'}</em></h2>
              {discussed.length === 0
                ? <p className="nx-quiet">No story was carried by two or more sources in this window.</p>
                : discussed.map((s, i) => <Cluster key={s.key} story={s} kinds={data.kinds} lead={i === 0} />)}
            </section>

            <section aria-labelledby="nx-latest" className="nx-half">
              <h2 id="nx-latest" className="nx-rule"><span>Latest</span><em>newest first</em></h2>
              <KindFilter headlines={all} kinds={data.kinds} value={kind} onChange={setKind} />
              {!top && <p className="nx-quiet">No headline from this kind of source in this window.</p>}
              {top && (
                <article className="nx-latest-top">
                  <Pic url={top.image_url} lead />
                  <p className="nx-byline">
                    <a href={top.url} target="_blank" rel="noopener noreferrer">{top.source_label}</a>
                    <span className="nx-dim"> · {top.undated ? 'undated' : `${shortDate(top.at)}, ${clock(top.at)}`}</span>
                  </p>
                  <h3 className="nx-head is-big"><Link to={headlinePath(top)}>{top.title}</Link></h3>
                  {top.paragraph
                    ? <EditorParagraph text={top.paragraph} />
                    : top.summary && <p className="nx-brief">{top.summary}</p>}
                </article>
              )}
              <ol className="nx-feed">
                {latest.slice(1).map((h) => (
                  <li key={h.id} className={h.image_url ? 'has-pic' : ''}>
                    <div>
                      <p className="nx-byline">
                        <span>{h.source_label}</span>
                        <span className="nx-dim"> · {h.undated ? 'undated' : clock(h.at)}</span>
                        {h.sources > 1 && <Link className="nx-in-story" to={`/ai-news/${encodeURIComponent(h.storyKey)}`}>in a story with {h.sources} sources</Link>}
                      </p>
                      <h3 className="nx-head is-small"><Link to={headlinePath(h)}>{h.title}</Link></h3>
                      {h.paragraph
                        ? <EditorParagraph text={h.paragraph} className="nx-feed-sum" />
                        : h.summary && <p className="nx-feed-sum">{h.summary}</p>}
                    </div>
                    {h.image_url && <Pic url={h.image_url} />}
                  </li>
                ))}
              </ol>
            </section>
          </div>

          {data.blindspots && (data.blindspots.engineers.length > 0 || data.blindspots.labs_only.length > 0) && (
            <section className="shell nx-band" aria-labelledby="nx-blindspots">
              <h2 id="nx-blindspots" className="nx-rule">
                <span>Blindspots</span>
                <em>what one side carries and the other does not, counted</em>
              </h2>
              <Blindspots spots={data.blindspots} days={data.days} />
            </section>
          )}

          {debates.length > 0 && (
            <section className="shell nx-band" aria-labelledby="nx-two-views">
              <h2 id="nx-two-views" className="nx-rule">
                <span>Two views</span>
                <em>opposite reports paired by our editor and approved by a person; each links to its source</em>
              </h2>
              <div className="nx-debates">
                {debates.map((d, i) => <Debate key={i} d={d} />)}
              </div>
            </section>
          )}

          {data.split.length > 0 && (
            <section className="shell nx-band" aria-labelledby="nx-split">
              <h2 id="nx-split" className="nx-rule">
                <span>Split opinions</span>
                <em>models engineers reported on at least {data.split_min_side} times each way, {data.days === 1 ? 'today' : `last ${data.days} days`}; {data.split.length} of {data.split_candidates}</em>
              </h2>
              <div className="nx-split-grid">
                {data.split.map((m) => (
                  <div key={m.id} className="nx-split">
                    <p className="nx-split-name">{m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}</p>
                    <Sides {...m.reports} />
                    <Report r={m.working} side="working" />
                    <Report r={m.problems} side="problems" />
                  </div>
                ))}
              </div>
            </section>
          )}

          {earlier.length > 0 && (
            <section className="shell nx-band" aria-labelledby="nx-earlier">
              <h2 id="nx-earlier" className="nx-rule"><span>Earlier</span></h2>
              <div className="nx-earlier">
                {earlier.map(([label, list]) => (
                  <div key={label} className="nx-day">
                    <h3 className="nx-day-h">{label}</h3>
                    <ul>
                      {list.map((h) => (
                        <li key={h.id}>
                          <time className="nx-time" dateTime={h.at}>{h.undated ? '—' : clock(h.at)}</time>
                          <span><Link to={headlinePath(h)}>{h.title}</Link><span className="nx-src">{h.source_label}</span></span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </section>
          )}

          <p className="shell nx-foot">
            Stories are grouped by code when headlines share rare words within two days; each story page lists the words it was
            grouped on. A story&apos;s text is its sources&apos; own briefs, each credited. Engineer counts are this board&apos;s own;
            community posts come from the communities and searches our agents follow, shown only as their platforms allow.
            {edition
              ? <>Paragraphs marked <b>Editor</b>, the order of Most discussed, joined stories and Two views come from the edition of {editionDate(edition)}: written by an AI editor, checked by code against each story&apos;s own sources (numbers, copying, links), and approved item by item by a person. A story keeps its approved paragraph for {edition.carry_days} days; the order and Two views are the newest edition&apos;s only ({edition.items_in_use} approved items from {edition.editions_in_use} {edition.editions_in_use === 1 ? 'edition' : 'editions'} in use). Everything else is code-built. </>
              : edition === null ? 'No edition has been approved yet, so nothing here is written by AI. ' : ''}
            Community posts read: {data.population.community_posts_read.toLocaleString()}.
          </p>
        </>
      )}
    </div>
  )
}

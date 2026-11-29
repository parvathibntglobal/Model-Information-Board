import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { newsStories } from '../api'
import { modelPagePath } from '../catalog/format'
import { Cluster, Pic, Report, Sides, clock, dayLabel, shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsHub } from '../seo/pages'
import '../styles/news-stories.css'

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
 * Grouped, matched and ordered by code (judge/news_stories.py); nothing here
 * is written by a model. Each order is said in words where it applies (rule 3).
 */

const WINDOWS = [[1, 'Today'], [7, '7 days'], [30, '30 days']]
const LATEST = 14

function today() {
  return new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
}

const headlinePath = (h) => `/news/${encodeURIComponent(h.slug || h.id)}`

export default function NewsHub() {
  useHead(newsHub())
  const [params, setParams] = useSearchParams()
  const days = WINDOWS.some(([d]) => d === Number(params.get('days'))) ? Number(params.get('days')) : 7
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let live = true
    setError(null)
    newsStories(days).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [days])

  const pickDays = (d) => setParams(d === 7 ? {} : { days: String(d) }, { replace: true })
  const discussed = useMemo(() => (data?.stories || []).filter((s) => s.sources > 1), [data])
  const all = useMemo(() => (data?.stories || []).flatMap((s) => s.headlines.map((h) => ({ ...h, storyKey: s.key, sources: s.sources })))
    .sort((a, b) => Number(a.undated) - Number(b.undated) || (b.at || '').localeCompare(a.at || '')), [data])
  const latest = all.slice(0, LATEST)
  const earlier = useMemo(() => {
    const out = []
    for (const h of all.slice(LATEST)) {
      const label = h.undated ? 'Undated' : dayLabel(h.at)
      if (!out.length || out[out.length - 1][0] !== label) out.push([label, []])
      out[out.length - 1][1].push(h)
    }
    return out
  }, [all])
  const top = latest[0]

  return (
    <div className="nx">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <h1 className="nx-name">AI News</h1>
          <span className="nx-date">{today()}</span>
          {data && (
            <span className="nx-mast-meta">
              Updated {clock(data.generated_at)} · {data.population.headlines} headlines from {data.population.sources_in_window} of {data.population.sources_listed} sources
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
          <div className="shell nx-halves">
            <section aria-labelledby="nx-discussed" className="nx-half">
              <h2 id="nx-discussed" className="nx-rule"><span>Most discussed</span><em>by how many sources carried it</em></h2>
              {discussed.length === 0
                ? <p className="nx-quiet">No story was carried by two or more sources in this window.</p>
                : discussed.map((s, i) => <Cluster key={s.key} story={s} kinds={data.kinds} lead={i === 0} />)}
            </section>

            <section aria-labelledby="nx-latest" className="nx-half">
              <h2 id="nx-latest" className="nx-rule"><span>Latest</span><em>newest first</em></h2>
              {top && (
                <article className="nx-latest-top">
                  <Pic url={top.image_url} lead />
                  <p className="nx-byline">
                    <a href={top.url} target="_blank" rel="noopener noreferrer">{top.source_label}</a>
                    <span className="nx-dim"> · {top.undated ? 'undated' : `${shortDate(top.at)}, ${clock(top.at)}`}</span>
                  </p>
                  <h3 className="nx-head is-big"><Link to={headlinePath(top)}>{top.title}</Link></h3>
                  {top.summary && <p className="nx-brief">{top.summary}</p>}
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
                      {h.summary && <p className="nx-feed-sum">{h.summary}</p>}
                    </div>
                    {h.image_url && <Pic url={h.image_url} />}
                  </li>
                ))}
              </ol>
            </section>
          </div>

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
            Nothing here is written by AI. Community posts read: {data.population.community_posts_read.toLocaleString()}.
          </p>
        </>
      )}
    </div>
  )
}

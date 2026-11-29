import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { newsStories } from '../api'
import { modelPagePath } from '../catalog/format'
import { Cluster, KIND_ORDER, Report, Sides, clock, dayLabel } from '../news/stories'
import { useHead } from '../seo/head'
import { newsHub } from '../seo/pages'
import '../styles/news-stories.css'

/**
 * THE PUBLIC NEWS PAGE (/ai-news). Redrafted 2026-11-29 after anooj rejected
 * the first build: it opened like every page on the site (a label pill, a big
 * heading, an intro sentence, tabs). This one is arranged the way the two
 * reference sites arrange news - Techmeme's dense river of story clusters with
 * the other outlets and the reactions nested under each lead, and Ground News'
 * coverage strip per story - and nothing else above the news but a dated
 * masthead line.
 *
 *   masthead   the page's name and date, when it was counted, the window
 *   river      stories two or more sources carried, most widely covered first
 *   headlines  every other headline, by day, newest first
 *   aside      latest headlines; split opinions (models engineers reported on
 *              from both sides, one report each way); sources by kind
 *
 * Grouped, matched and ordered by code (judge/news_stories.py); nothing here
 * is written by a model. The order is said in words where it applies (rule 3).
 */

const WINDOWS = [[1, 'Today'], [7, '7 days'], [30, '30 days']]

function today() {
  return new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
}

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
  const river = useMemo(() => (data?.stories || []).filter((s) => s.sources > 1), [data])
  const singles = useMemo(() => (data?.stories || []).filter((s) => s.sources === 1)
    .sort((a, b) => (b.first_at || '').localeCompare(a.first_at || '')), [data])
  const byDay = useMemo(() => {
    const out = []
    for (const s of singles) {
      const label = s.lead_undated ? 'Undated' : dayLabel(s.first_at)
      if (!out.length || out[out.length - 1][0] !== label) out.push([label, []])
      out[out.length - 1][1].push(s)
    }
    return out
  }, [singles])
  const latest = useMemo(() => (data?.stories || []).flatMap((s) => s.headlines.map((h) => ({ ...h, key: s.key })))
    .filter((h) => !h.undated).sort((a, b) => (b.at || '').localeCompare(a.at || '')).slice(0, 12), [data])
  const kindTotals = useMemo(() => {
    const t = {}
    for (const s of data?.stories || []) for (const h of s.headlines) t[h.kind || 'other'] = (t[h.kind || 'other'] || 0) + 1
    return t
  }, [data])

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

      <div className="shell nx-body">
        <main className="nx-main">
          {error && <p className="nx-quiet" role="alert">The news couldn&apos;t be loaded just now: {error.message}</p>}
          {!data && !error && <div className="nx-loading" role="status">Loading today&apos;s stories…</div>}

          {data && (
            <>
              <section aria-labelledby="nx-top">
                <h2 id="nx-top" className="nx-rule"><span>Top news</span><em>most widely covered first</em></h2>
                {river.length === 0
                  ? <p className="nx-quiet">No story was carried by two or more sources in this window.</p>
                  : river.map((s, i) => <Cluster key={s.key} story={s} kinds={data.kinds} lead={i === 0} />)}
              </section>

              <section aria-labelledby="nx-more" className="nx-more">
                <h2 id="nx-more" className="nx-rule"><span>More headlines</span><em>one source so far</em></h2>
                {byDay.map(([label, list]) => (
                  <div key={label} className="nx-day">
                    <h3 className="nx-day-h">{label}</h3>
                    <ul>
                      {list.map((s) => (
                        <li key={s.key}>
                          <time className="nx-time" dateTime={s.first_at}>{s.lead_undated ? '—' : clock(s.first_at)}</time>
                          <Link to={`/news/${encodeURIComponent(s.headlines[0].slug || s.headlines[0].id)}`}>{s.title}</Link>
                          <span className="nx-src">{s.headlines[0].source_label}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </section>

              <p className="nx-foot">
                Stories are grouped by code when headlines share rare words within two days; each story page lists the words it was
                grouped on. Engineer counts are this board&apos;s own; community posts come from the communities and searches our agents
                follow, shown only as their platforms allow. Nothing here is written by AI.
                {' '}Community posts read: {data.population.community_posts_read.toLocaleString()}.
              </p>
            </>
          )}
        </main>

        <aside className="nx-aside">
          {data && (
            <>
              <section>
                <h2 className="nx-rule"><span>Latest</span></h2>
                <ol className="nx-latest">
                  {latest.map((h) => (
                    <li key={h.id}>
                      <time className="nx-time" dateTime={h.at}>{clock(h.at)}</time>
                      <span>
                        <Link to={`/news/${encodeURIComponent(h.slug || h.id)}`}>{h.title}</Link>
                        <span className="nx-src">{h.source_label}</span>
                      </span>
                    </li>
                  ))}
                </ol>
              </section>

              {data.split.length > 0 && (
                <section>
                  <h2 className="nx-rule"><span>Split opinions</span><em>{data.days === 1 ? 'today' : `last ${data.days} days`}</em></h2>
                  {data.split.map((m) => (
                    <div key={m.id} className="nx-split">
                      <p className="nx-split-name">
                        {m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}
                      </p>
                      <Sides {...m.reports} />
                      <Report r={m.working} side="working" />
                      <Report r={m.problems} side="problems" />
                    </div>
                  ))}
                  <p className="nx-dim nx-small">
                    Models engineers reported on at least {data.split_min_side} times each way, most reports first;
                    {' '}{data.split.length} of {data.split_candidates} shown. Each report is our paraphrase, linked to its source.
                  </p>
                </section>
              )}

              <section>
                <h2 className="nx-rule"><span>Sources</span></h2>
                <ul className="nx-kinds">
                  {KIND_ORDER.filter((k) => kindTotals[k]).map((k) => (
                    <li key={k}><i className={`nx-k-${k}`} aria-hidden="true" />{data.kinds[k] || k}<b>{kindTotals[k]}</b></li>
                  ))}
                </ul>
              </section>
            </>
          )}
        </aside>
      </div>
    </div>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { newsStories } from '../api'
import { modelPagePath } from '../catalog/format'
import { ReportsBar, StoryCard, storyPath } from '../news/stories'
import { full } from '../news/parts'
import { useHead } from '../seo/head'
import { newsHub } from '../seo/pages'
import News from './News'
import '../styles/news.css'
import '../styles/news-stories.css'

/**
 * THE PUBLIC NEWS PAGE (/ai-news, 2026-11-29, anooj; feat/data-representation).
 * Ground News-style: the headlines from our feeds GROUPED by event, each story
 * showing how many sources carried it and of what kind, what engineers on the
 * board reported about the models it names since it broke, and how many
 * AI Watch / AI in Industries posts discuss it. All from judge/news_stories.py,
 * grouped and matched by code - nothing on this page is written by a model.
 *
 * TABS. Top stories (carried by two or more sources), Blindspots (stories
 * naming a model engineers have not reported on since, and models engineers
 * report on that no headline names), and All headlines (the News list itself,
 * routes/News.jsx, which the signed-in /news shows too).
 *
 * THE ORDER IS SAID IN WORDS (rule 3): by how many sources carried each story,
 * then newest. Every count says what it counts (rule 7) in the line under the
 * tabs.
 */

const TABS = [
  { key: 'top', label: 'Top stories' },
  { key: 'blindspots', label: 'Blindspots' },
  { key: 'all', label: 'All headlines' },
]
const WINDOWS = [7, 14, 30]

export default function NewsHub() {
  useHead(newsHub())
  const [params, setParams] = useSearchParams()
  const tab = TABS.some((t) => t.key === params.get('tab')) ? params.get('tab') : 'top'
  const days = WINDOWS.includes(Number(params.get('days'))) ? Number(params.get('days')) : 7
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    if (tab === 'all') return undefined
    let live = true
    setData(null)
    setError(null)
    newsStories(days).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [days, tab])

  const set = (key, value) => {
    const next = new URLSearchParams(params)
    if (value == null) next.delete(key); else next.set(key, String(value))
    setParams(next, { replace: true })
  }

  const multi = useMemo(() => (data?.stories || []).filter((s) => s.sources > 1), [data])
  const single = useMemo(() => (data?.stories || []).filter((s) => s.sources === 1), [data])
  const blind = useMemo(() => (data?.stories || []).filter((s) => s.blindspot), [data])

  return (
    <div className="shell section-tight nsg-page">
      <header className="nsg-masthead">
        <p className="nsg-label">News</p>
        <h1 className="nsg-h1">AI news, and who is covering it</h1>
        <p className="nsg-standfirst">
          Headlines from AI labs, news sites, writers and release notes, grouped by event. Each story shows
          how many sources carried it, what engineers on this board reported about the models it names,
          and how many posts in the communities we follow discuss it.
        </p>
        <div className="tabstrip nsg-tabs" role="tablist" aria-label="News">
          {TABS.map((t) => (
            <button key={t.key} type="button" role="tab" aria-selected={tab === t.key}
                    onClick={() => set('tab', t.key === 'top' ? null : t.key)}>
              {t.label}
            </button>
          ))}
        </div>
      </header>

      {tab === 'all' ? <News embedded /> : (
        <>
          <div className="nsg-bar-row">
            <div className="nsg-window" role="group" aria-label="Window">
              {WINDOWS.map((d) => (
                <button key={d} type="button" className={`chip${d === days ? ' chip-on' : ''}`}
                        aria-pressed={d === days} onClick={() => set('days', d === 7 ? null : d)}>
                  Last {d} days
                </button>
              ))}
            </div>
            {data && (
              <p className="nsg-population">
                {data.population.headlines} headlines from {data.population.sources_in_window} of
                {' '}{data.population.sources_listed} sources we read, grouped into {data.population.stories} stories
                ({data.population.multi_source_stories} carried by two or more sources).
                {' '}Community posts read: {data.population.community_posts_read.toLocaleString()}
                {data.population.community_capped_at ? ` (capped at ${data.population.community_capped_at.toLocaleString()})` : ''}.
                {' '}Counted {full(data.generated_at)}.
              </p>
            )}
          </div>

          {error && <p className="nsg-notice" role="alert">The stories couldn&apos;t be loaded: {error.message}</p>}
          {!data && !error && <p className="nsg-notice" role="status">Grouping the headlines…</p>}

          {data && tab === 'top' && (
            <>
              <p className="nsg-order">Ordered by how many sources carried each story, then newest.</p>
              {multi.length === 0
                ? <p className="nsg-notice">No story was carried by two or more sources in this window.</p>
                : (
                  <div className="nsg-grid">
                    {multi.map((s, i) => <StoryCard key={s.key} story={s} kinds={data.kinds} lead={i === 0} />)}
                  </div>
                )}
              {single.length > 0 && (
                <section className="nsg-more">
                  <h2 className="nsg-h2">One source so far</h2>
                  <ul className="nsg-list">
                    {single.slice(0, 40).map((s) => (
                      <li key={s.key}>
                        <Link to={storyPath(s.key)}>{s.title}</Link>
                        <span className="nsg-dim"> · {s.headlines[0].source_label}</span>
                      </li>
                    ))}
                  </ul>
                  {single.length > 40 && (
                    <p className="nsg-dim">
                      {single.length - 40} more in <button type="button" className="nsg-linkish" onClick={() => set('tab', 'all')}>All headlines</button>.
                    </p>
                  )}
                </section>
              )}
            </>
          )}

          {data && tab === 'blindspots' && (
            <div className="nsg-blindspots">
              <section>
                <h2 className="nsg-h2">Covered by the news, not yet by engineers</h2>
                <p className="nsg-dim">
                  Stories naming a model we track that no engineer has reported on, on this board, since the story broke.
                  No reports yet is not a verdict either way.
                </p>
                {blind.length === 0
                  ? <p className="nsg-notice">None in this window: every story naming a model we track has engineer reports since.</p>
                  : <div className="nsg-grid">{blind.map((s) => <StoryCard key={s.key} story={s} kinds={data.kinds} />)}</div>}
              </section>
              <section>
                <h2 className="nsg-h2">Reported on by engineers, not named in a headline</h2>
                <p className="nsg-dim">
                  Models with at least {data.engineers_only_min_reports} engineer reports in the last {data.days} days
                  that no headline here names by their exact name. A headline naming only the family (&quot;Claude&quot;,
                  &quot;GPT&quot;) is not counted as naming the model.
                </p>
                {data.engineers_only.length === 0
                  ? <p className="nsg-notice">None in this window.</p>
                  : (
                    <ul className="nsg-quiet">
                      {data.engineers_only.map((m) => (
                        <li key={m.id}>
                          <span className="nsg-quiet-name">
                            {m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}
                          </span>
                          <ReportsBar {...m.reports} />
                        </li>
                      ))}
                    </ul>
                  )}
              </section>
            </div>
          )}

          <details className="nsg-how">
            <summary>How this page is built</summary>
            <p>
              Headlines are grouped by code: a headline joins a story when it shares rare words with the story&apos;s first
              headline within two days. Each story lists the words it was grouped on, so a wrong group is visible. Engineer
              reports are this board&apos;s own counts for the models a story names by exact name. Community posts come from the
              communities, accounts and keyword searches our agents follow, matched by shared phrases, and only for stories
              two or more headlines carried. Nothing on this page is written by AI.
            </p>
          </details>
        </>
      )}
    </div>
  )
}

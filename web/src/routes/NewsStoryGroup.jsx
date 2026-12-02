import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsEdition, newsStoryGroup } from '../api'
import { modelPagePath } from '../catalog/format'
import useModelHome from '../catalog/useModelHome'
import { Badge } from '../components/ui'
import { editStory } from '../news/edition'
import { Brief, Coverage, EditorParagraph, EmbedToggle, KIND_ORDER, Pic, Report, Sides, clock, shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsStoryGroupHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/news-paper.css'

/**
 * ONE STORY (/ai-news/<key>), arranged as the reference sites arrange full
 * coverage: the headline and its excerpt, the coverage strip, then every
 * outlet that carried it grouped by kind of source, and beside it what
 * engineers on the board report and what the communities we follow posted.
 * A Reddit or X post appears only as the platform's own embed, loaded when the
 * reader asks; any other source by its title with credit and a link
 * (judge/news_stories.py `pointer`). The rest are counted, never shown.
 *
 * An approved edition (judge/news_edition.py) adds the editor's paragraph,
 * marked as such, and its attached or removed posts; nothing else here.
 */

export default function NewsStoryGroup() {
  const { key } = useParams()
  // A model's reports open on its own page since /reviews left (2026-12-01).
  const home = useModelHome()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [edition, setEdition] = useState(null)
  useHead(newsStoryGroupHead(data?.story, key))

  useEffect(() => {
    let live = true
    newsEdition().then((d) => { if (live) setEdition(d?.edition || null) }).catch(() => {})
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    newsStoryGroup(key).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [key])

  const story = useMemo(() => editStory(data?.story, edition), [data, edition])
  const byKind = useMemo(() => {
    if (!story) return []
    return KIND_ORDER.map((k) => [k, story.headlines.filter((h) => (h.kind || 'other') === k)]).filter(([, l]) => l.length)
  }, [story])

  return (
    <div className="nx nxp">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <Link to="/ai-news" className="nx-name is-link">AI News</Link>
          {story && <span className="nx-date">First reported {shortDate(story.first_at)}, {clock(story.first_at)}</span>}
        </div>
      </header>

      <div className="shell">
        {error && (
          <p className="nx-quiet" role="alert">
            {error.status === 404 ? 'This story has left the 30 days we group. ' : `The story couldn't be loaded: ${error.message}. `}
            <Link to="/ai-news">Today&apos;s news →</Link>
          </p>
        )}
        {!data && !error && <div className="nx-loading" role="status">Loading the story…</div>}
      </div>

      {story && (
        <div className="shell nx-body">
          <main>
            <h1 className="nx-story-title">{story.title}</h1>
            <Pic url={story.image?.url} lead />
            {story.paragraph && <EditorParagraph text={story.paragraph} className="nx-story-excerpt" />}
            {story.paragraph && <p className="nx-dim nx-small nx-from">From its sources:</p>}
            <Brief story={story} className={story.paragraph ? 'nx-brief' : 'nx-story-excerpt'} />
            <div className="nx-story-cov"><Coverage story={story} kinds={data.kinds} wide /></div>

            <h2 className="nx-rule"><span>Full coverage</span><em>{story.headlines.length} {story.headlines.length === 1 ? 'headline' : 'headlines'}</em></h2>
            {byKind.map(([k, list]) => (
              <div key={k} className="nx-kind-group">
                <h3 className="nx-day-h"><i className={`nx-k-${k}`} aria-hidden="true" />{data.kinds[k] || k} · {list.length}</h3>
                <ul className="nx-coverage-list">
                  {list.map((h) => (
                    <li key={h.id}>
                      <span className="nx-src">{h.source_label}</span>
                      <a href={h.url} target="_blank" rel="noopener noreferrer">{h.title}</a>
                      {h.sponsored?.length > 0 && <> <Badge>Sponsored</Badge></>}
                      <time className="nx-time" dateTime={h.at}>{h.undated ? 'undated' : `${shortDate(h.at)}, ${clock(h.at)}`}</time>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            {story.grouped_on.length > 0 && <p className="nx-dim nx-small">Grouped on: {story.grouped_on.join(', ')}</p>}

            {/* IN THE MAIN COLUMN (2026-11-30): an X or Reddit embed needs
                ~550px; the 320px side column clipped it. */}
            <section className="nx-community-section">
              <h2 className="nx-rule"><span>In the communities</span></h2>
              {story.community.shown?.length > 0 ? (
                <ul className="nx-posts">
                  {story.community.shown.map((p, i) => (
                    <li key={`${p.post_id || p.status_id || p.url}-${i}`}>
                      <time className="nx-time" dateTime={p.at}>{shortDate(p.at)}</time>
                      <div>
                        {p.kind === 'embed'
                          ? <EmbedToggle ptr={p} label={`${p.platform === 'x' ? 'X' : 'Reddit'} post`} />
                          : <a href={p.url} target="_blank" rel="noopener noreferrer">{p.title} <span className="nx-src">{p.platform} ↗</span></a>}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="nx-dim">
                  {story.headlines.length < 2
                    ? 'Community posts are matched only for stories two or more headlines carried.'
                    : 'No community post matched in the days around it.'}
                </p>
              )}
              {(story.community.not_shown > 0 || story.community.loose > 0) && (
                <p className="nx-dim nx-small">
                  {story.community.not_shown > 0 && `${story.community.not_shown} more counted, not shown (a source we don't show publicly, people's own lives, or past the first few). `}
                  {story.community.loose > 0 && `${story.community.loose} more posts share some of its words.`}
                </p>
              )}
            </section>
          </main>

          <aside className="nx-aside">
            <section>
              <h2 className="nx-rule"><span>Engineers on this board</span></h2>
              {story.engineers.state === 'no_tracked_model'
                ? <p className="nx-dim">This story names no model we track.</p>
                : story.models.map((m) => (
                  <div key={m.id} className="nx-split">
                    <p className="nx-split-name">{m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}</p>
                    <Sides {...m.reports} />
                    <p className="nx-dim nx-small">Since {shortDate(story.engineers.since)} · <Link to={home(m.id)}>what it was reported on →</Link></p>
                  </div>
                ))}
              {story.two_sides && (
                <>
                  <Report r={story.two_sides.working} side="working" />
                  <Report r={story.two_sides.problems} side="problems" />
                </>
              )}
            </section>
          </aside>
        </div>
      )}
    </div>
  )
}

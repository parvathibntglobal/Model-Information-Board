import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsStoryGroup } from '../api'
import { loadEmbeds } from '../board/embeds'
import { modelPagePath, reportsPath } from '../catalog/format'
import { Badge } from '../components/ui'
import { embedMarkup } from '../evidence/parts'
import { CommunityLine, CoverageBar, EngineersLine, ReportsBar } from '../news/stories'
import { ago, full } from '../news/parts'
import { useHead } from '../seo/head'
import { newsStoryGroupHead } from '../seo/pages'
import '../styles/news.css'
import '../styles/news-stories.css'

/**
 * ONE STORY OF THE PUBLIC NEWS PAGE (/ai-news/<key>, 2026-11-29). Every
 * headline that carried it, with its source and kind; the words it was
 * grouped on; the models it names with this board's engineer counts; and the
 * community posts a public page may show - a Reddit or X post only as the
 * platform's own embed, loaded when the reader asks, any other source by its
 * title with credit and a link (judge/news_stories.py `pointer`). The rest are
 * counted, never shown.
 */

const PLATFORM_NAME = { reddit: 'Reddit', x: 'X' }

function Embed({ ptr }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const markup = open ? embedMarkup(ptr) : ''
  useEffect(() => { if (ref.current && markup) loadEmbeds(ref.current) }, [markup])
  if (!open) {
    return (
      <button type="button" className="btn btn-ghost nsg-show" onClick={() => setOpen(true)}>
        Show the post on {PLATFORM_NAME[ptr.platform] || ptr.platform}
      </button>
    )
  }
  if (!markup) return <span className="nsg-dim">This post can&apos;t be embedded.</span>
  // eslint-disable-next-line react/no-danger -- built by embedMarkup from validated ids, every value escaped
  return <div ref={ref} className="nsg-embed" dangerouslySetInnerHTML={{ __html: markup }} />
}

function Post({ ptr }) {
  return (
    <li className="nsg-post">
      <span className="nsg-dim nsg-post-when">{ago(ptr.at)}</span>
      {ptr.kind === 'embed'
        ? <Embed ptr={ptr} />
        : (
          <span>
            <a href={ptr.url} target="_blank" rel="noopener noreferrer">{ptr.title}</a>
            <span className="nsg-dim"> · {ptr.platform} ↗</span>
          </span>
        )}
    </li>
  )
}

export default function NewsStoryGroup() {
  const { key } = useParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useHead(newsStoryGroupHead(data?.story, key))

  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    newsStoryGroup(key).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [key])

  if (error) {
    return (
      <div className="shell section-tight nsg-page">
        <Link className="ns-crumb" to="/ai-news">← All news</Link>
        <p className="nsg-notice" role="alert">
          {error.status === 404 ? 'This story is no longer in the window we group.' : `The story couldn't be loaded: ${error.message}`}
        </p>
      </div>
    )
  }
  if (!data) return <div className="shell section-tight nsg-page"><p className="nsg-notice" role="status">Loading the story…</p></div>
  const { story, kinds } = data
  const c = story.community || {}

  return (
    <div className="shell section-tight nsg-page">
      <Link className="ns-crumb" to="/ai-news">← All news</Link>
      <header className="nsg-story-head">
        <p className="nsg-meta">
          <span>{story.sources} {story.sources === 1 ? 'source' : 'sources'}</span>
          <span aria-hidden="true">·</span>
          <time dateTime={story.first_at} title={full(story.first_at)}>first reported {ago(story.first_at)}</time>
        </p>
        <h1 className="nsg-h1">{story.title}</h1>
        <CoverageBar story={story} kinds={kinds} />
        {story.grouped_on.length > 0 && (
          <p className="nsg-dim nsg-grouped">Grouped on the words: {story.grouped_on.join(', ')}</p>
        )}
      </header>

      <div className="nsg-story-body">
        <section>
          <h2 className="nsg-h2">Who carried it</h2>
          <ol className="nsg-headlines">
            {story.headlines.map((h) => (
              <li key={h.id}>
                <span className={`nsg-dot nsg-k-${h.kind || 'other'}`} aria-hidden="true" />
                <div>
                  <Link to={`/news/${encodeURIComponent(h.slug || h.id)}`}>{h.title}</Link>
                  {h.sponsored?.length > 0 && <> <Badge>Sponsored</Badge></>}
                  <p className="nsg-dim">
                    {h.source_label} · {kinds[h.kind] || kinds.other} ·{' '}
                    <time dateTime={h.at} title={full(h.at)}>{h.undated ? `first seen ${ago(h.at)}` : ago(h.at)}</time>
                    {' '}· <a href={h.url} target="_blank" rel="noopener noreferrer">source ↗</a>
                  </p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <aside className="nsg-side">
          <section className="nsg-panel">
            <h2 className="nsg-h3">What engineers report</h2>
            <EngineersLine story={story} />
            {story.models.map((m) => (
              <div key={m.id} className="nsg-model">
                <div className="nsg-model-name">{m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}</div>
                <ReportsBar {...m.reports} />
                <Link className="nsg-dim" to={reportsPath(m.id)}>Every report →</Link>
              </div>
            ))}
          </section>
          <section className="nsg-panel">
            <h2 className="nsg-h3">In the communities we follow</h2>
            <CommunityLine story={story} />
            {c.shown?.length > 0 && (
              <ul className="nsg-posts">{c.shown.map((p, i) => <Post key={`${p.kind}-${p.post_id || p.status_id || p.url}-${i}`} ptr={p} />)}</ul>
            )}
            {c.not_shown > 0 && (
              <p className="nsg-dim">
                {c.not_shown} more {c.not_shown === 1 ? 'post is' : 'posts are'} counted and not shown: from a source we
                don&apos;t show publicly, about people&apos;s own lives, or beyond the {c.shown?.length || 0} shown.
              </p>
            )}
            <p className="nsg-dim">Posts from {full(c.from)} to {full(c.to)}.</p>
          </section>
        </aside>
      </div>
    </div>
  )
}

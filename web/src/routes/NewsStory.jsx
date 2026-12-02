import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsStory } from '../api'
import { modelPagePath } from '../catalog/format'
import useModelHome from '../catalog/useModelHome'
import { Badge } from '../components/ui'
import { siteOf } from '../news/parts'
import { Pic, clock, shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/news-paper.css'

/**
 * ONE HEADLINE'S PAGE (/news/<id>; anooj, 2026-10-28). Redrafted 2026-11-30 on
 * the same structure as a grouped story's page (routes/NewsStoryGroup.jsx), so
 * a headline opened from Latest reads like a story opened from Most discussed:
 * the dated masthead, the headline, its picture and the source's own brief in
 * the main column; what engineers on the board report about the models it
 * names beside it; related headlines under it.
 *
 * NOTHING HERE IS WRITTEN BY A MODEL. The headline, brief and picture are the
 * source's, credited to it. The models are matched by code on exact registry
 * names (judge/news.py `mentioned_models`); a family name like "GPT-6" is never
 * linked to one model. ONLY WHAT THE FEED AND THE PREVIEW TAG GIVE: the
 * article's text is never shown.
 */

const list = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`)

function Related({ title, items, sources }) {
  if (!items.length) return null
  return (
    <section>
      <h2 className="nx-rule"><span>{title}</span></h2>
      <ol className="nx-latest">
        {items.map((it) => (
          <li key={it.id}>
            <time className="nx-time" dateTime={it.published_at || it.first_seen_at}>{shortDate(it.published_at || it.first_seen_at)}</time>
            <span>
              <Link to={`/news/${encodeURIComponent(it.slug || it.id)}`}>{it.title}</Link>
              <span className="nx-src">{sources[it.source_key]?.label || it.source_key}</span>
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}

export default function NewsStory() {
  const { id } = useParams()
  // A model's reports open on its own page since /reviews left (2026-12-01).
  const home = useModelHome()
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  useHead({ ...PRIVATE.news, title: data ? `${data.story.title} | AI news` : PRIVATE.news.title })

  useEffect(() => {
    let alive = true
    setData(null)
    setErr(null)
    newsStory(id).then((d) => alive && setData(d)).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [id])

  const story = data?.story
  const at = story?.published_at || story?.first_seen_at
  return (
    <div className="nx nxp">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <Link to="/ai-news" className="nx-name is-link">AI News</Link>
          {story && (
            <span className="nx-date">
              {story.published_at ? `Published ${shortDate(at)}, ${clock(at)}` : `Undated by the source; first seen ${shortDate(at)}`}
            </span>
          )}
        </div>
      </header>

      <div className="shell">
        {err && <p className="nx-quiet" role="alert">This headline could not be read: {err}. <Link to="/ai-news">Today&apos;s news →</Link></p>}
        {!data && !err && <div className="nx-loading" role="status">Loading the story…</div>}
      </div>

      {data && (() => {
        const { source, models, related, sources } = data
        const site = siteOf(story.url)
        return (
          <div className="shell nx-body">
            <main>
              <p className="nx-byline">
                <a href={story.url} target="_blank" rel="noopener noreferrer">{source.label}</a>
                {story.author && <span className="nx-dim"> · by {story.author}</span>}
                {story.llm_keywords.length > 0 && <Badge tone="pass" title={`Matched: ${story.llm_keywords.join(', ')}`}>LLM</Badge>}
                {(story.sponsored || []).length > 0 && <Badge tone="warn" title={`The publisher labels this: ${story.sponsored.join(', ')}`}>Sponsored</Badge>}
              </p>
              <h1 className="nx-story-title">{story.title}</h1>
              <Pic url={story.image_url} lead />
              {story.summary ? (
                <p className="nx-story-excerpt">
                  {story.summary}{' '}
                  <a className="nx-cite" href={story.url} target="_blank" rel="noopener noreferrer">
                    {source.label}{story.summary_source === 'page_description' ? ', the article’s own description' : ''}
                  </a>
                </p>
              ) : <p className="nx-dim">{source.label}&apos;s feed gives no summary for this story.</p>}
              <p><a href={story.url} target="_blank" rel="noopener noreferrer">Read the full story on {site} ↗</a></p>
              {story.categories.length > 0 && (
                <p className="nx-dim nx-small">Filed by {source.label} under: {story.categories.slice(0, 8).join(', ')}</p>
              )}
              <p className="nx-foot">
                The headline{story.summary ? ', brief' : ''}{story.image_url ? ' and picture' : ''} {story.summary || story.image_url ? 'are' : 'is'}{' '}
                {source.label}&apos;s; this page links to the original and shows nothing more of it. Nothing on this page is written by AI.
              </p>
            </main>

            <aside className="nx-aside">
              <section>
                <h2 className="nx-rule"><span>Engineers on this board</span></h2>
                {models.length === 0 ? <p className="nx-dim">This story names no model we track.</p> : models.map((m) => (
                  <div key={m.id} className="nx-split">
                    <p className="nx-split-name">{m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : m.name}</p>
                    {m.voices > 0
                      ? <p className="nx-dim nx-small"><b>{m.voices}</b> {m.voices === 1 ? 'engineer' : 'engineers'} · {m.reports} {m.reports === 1 ? 'report' : 'reports'} · <Link to={home(m.id)}>what it was reported on →</Link></p>
                      : <p className="nx-dim nx-small">No engineer reports on the board yet.</p>}
                  </div>
                ))}
                {models.length > 0 && <p className="nx-dim nx-small">Matched by code on exact model names; a family name such as &quot;GPT-6&quot; is never linked to one model.</p>}
              </section>
              <Related title={`More on ${list([...new Set(related.same_model.flatMap((r) => r.shares))].slice(0, 3))}`} items={related.same_model} sources={sources} />
              <Related title={`More from ${source.label}`} items={related.same_source} sources={sources} />
            </aside>
          </div>
        )
      })()}
    </div>
  )
}

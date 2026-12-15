import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { adminIndustryBlogStory, industryBlogStory } from '../api'
import { loadEmbeds } from '../board/embeds'
import { embedBlock } from '../board/views'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { industryBlogStory as storyHead } from '../seo/pages'
import { useReadProgress } from './readProgress'
import { BASE, Cover, storyDate, to, useLoad } from './industryKit'
import '../design/blogs.css'
import { KitePulseNote, KitePulseTag } from '../components/KitePulseNote'

/**
 * ONE INDUSTRY STORY, in the team's T09 article frame (anooj, 2026-12-14;
 * local draft). `/blogs/ai-in-industries/:industry/:slug`, and Admin's
 * preview of it with `?preview=1`, which reads the story in any state with the
 * sign-in token.
 *
 * The frame is the one the board's blog posts use (board/views.js vPost
 * 't09'): the header, the reading bar, the sheet, and a rail with "On this
 * page", the share box and "Keep reading". The story itself is the reviewed
 * HTML judge/industry_blogs.py stored (its `validate` refuses scripts, frames
 * and event handlers before it is stored); design/blogs.css draws its parts
 * (lede, numbered sections, figures, checklists, myths, sources) in the
 * library's type and colours.
 *
 * NOT READ HERE (rule 9): a story's `style` and `mark` choose one of the
 * demo's six header looks. The library frame has one header, so this page
 * does not read them; the writer still sets them, and their reader returns if
 * the team brings the looks back.
 */

/** A Reddit post the database no longer holds: the board's embed block with the
 *  evidence feed's fixed label, since there is no title or community to show. */
const escHtml = (t) => String(t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
function redditByLabel(e) {
  const id = (String(e.url).match(/\/comments\/([a-z0-9]+)\//) || [])[1]
  if (!id) return ''
  return `<figure class="es-embed es-embed-reddit"><blockquote class="reddit-embed-bq" style="height:316px">`
    + `<a href="https://www.reddit.com/comments/${id}/">View this post on Reddit</a></blockquote>`
    + `<figcaption><span class="cap">${escHtml(e.caption)}</span><span class="prov">Embedded from Reddit. The author, text and date are shown by`
    + ` Reddit; if the post is deleted it disappears here too.</span></figcaption></figure>`
}

export default function IndustryStory({ domain, slug }) {
  const [params] = useSearchParams()
  const preview = params.get('preview') === '1'
  const state = useLoad(() => (preview ? adminIndustryBlogStory(domain, slug) : industryBlogStory(domain, slug)), [domain, slug, preview])
  const post = state.data?.post
  useHead(storyHead(post, state.data?.domain))
  const body = useRef(null)
  const navigate = useNavigate()
  const [copied, setCopied] = useState(false)
  useEffect(() => setCopied(false), [domain, slug])

  // X AND REDDIT AS THE BOARD'S BLOG POSTS SHOW THEM: each placeholder becomes
  // the board's own embed block (board/views.js embedBlock) - the platform's
  // blockquote, our caption and where it is embedded from - from the story's
  // `embeds`. A Reddit post the database no longer holds has no community, so
  // it gets the same block with the fixed label.
  const html = useMemo(() => {
    if (!post) return ''
    return post.body_html.replace(/<figure class="ib-embed" data-embed="(\d+)"><\/figure>/g, (m, n) => {
      const e = post.embeds[Number(n)]
      if (!e) return ''
      return embedBlock(e) || (e.platform === 'reddit' ? redditByLabel(e) : '')
    })
  }, [post])
  // ONE OBJECT PER STRING (board/BoardView.jsx, 2026-10-14): a fresh `{ __html }`
  // on every render rewrites the DOM and wipes the posts the platforms drew.
  const inner = useMemo(() => ({ __html: html }), [html])
  useEffect(() => { if (body.current && html) loadEmbeds(body.current) }, [html])
  useReadProgress(html)

  if (state.error?.status === 404) return <NotFound />
  // A PREVIEW READS ADMIN'S ENDPOINT, which needs the sign-in held by the tab that
  // signed in (sessionStorage, src/auth.js); say what to do, not the API's words.
  if (preview && (state.error?.status === 401 || state.error?.status === 403)) {
    return (
      <div className="mb-blogs tpl-wrap">
        <aside className="mib-callout mib-callout--note mb-story__state" role="note">
          <p className="mib-callout__label">Sign-in needed</p>
          <p className="mib-callout__body">
            This preview needs your Admin sign-in. Open it with Preview in Admin → AI in industries blogs, in the tab
            where you signed in.
          </p>
        </aside>
      </div>
    )
  }
  if (!post) {
    return (
      <div className="mb-blogs tpl-wrap">
        {state.loading
          ? <div className="mb-blogs__skel mb-story__state" aria-hidden="true" />
          : <p className="mb-blogs__err mb-story__state">The story could not be loaded: {state.error?.message}</p>}
      </div>
    )
  }

  // A link inside the story to another board page stays in the app.
  const onBodyClick = (e) => {
    const a = e.target.closest('a')
    if (!a || a.target === '_blank' || e.metaKey || e.ctrlKey) return
    const href = a.getAttribute('href') || ''
    if (href.startsWith('/')) { e.preventDefault(); navigate(href) }
    else if (href.startsWith('#')) {
      e.preventDefault()
      document.getElementById(href.slice(1))?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }
  const dname = state.data.domain?.name || post.domain
  // The share box links the page as readers see it, never Admin's preview.
  const pageUrl = typeof window === 'undefined' ? '' : `${window.location.origin}${to(post.domain, post.slug)}`
  const copy = () => { navigator.clipboard?.writeText(pageUrl).then(() => setCopied(true), () => {}) }
  const jump = (e, id) => {
    e.preventDefault()
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
  const related = state.data.related || []

  return (
    <div className="mb-blogs">
      {preview && (
        <aside className="mib-callout mib-callout--disclosure mb-story__preview" role="note">
          <p className="mib-callout__label">Preview from Admin</p>
          <p className="mib-callout__body">
            This story is <b>{state.data.status}</b>{state.data.status !== 'approved' ? ' and not shown to readers' : ''}.
          </p>
        </aside>
      )}
      <article className="tpl-blog mb-post mb-story" aria-labelledby="st-h1">
        <header>
          <div className="tpl-bloghead__inner">
            <p className="tpl-bloghead__all">
              <Link className="mib-link mib-link--mono" to={to(post.domain)}>← All {dname} stories</Link>
            </p>
            <p className="tpl-kickerfmt">{post.kind} · {dname}</p>
            {post.hook && <p className="mb-story__hook">{post.hook}</p>}
            <h1 className="tpl-bloghead__title" id="st-h1">
              {post.title} {post.accent && <span className="mb-story__accent">{post.accent}</span>}
            </h1>
            {post.dek && <p className="tpl-bloghead__dek">{post.dek}</p>}
            <KitePulseNote piece={post} kind="story" />
            <p className="tpl-bloghead__meta">
              <span>By Model Information Board</span>
              <time dateTime={post.written_on}>{storyDate(post.written_on)}</time>
              <span>{post.read_minutes} min read</span>
            </p>
          </div>
        </header>
        <div className="tpl-blog__body">
          <div className="tpl-blog__sheet">
            <div className="tpl-readbar">
              <span className="tpl-readbar__t"><b>{post.read_minutes} min read</b>Sources are listed at the end. Posts from X and Reddit are shown by their own platform.</span>
              <span className="tpl-readbar__track" aria-hidden="true"><i /></span>
            </div>
            <figure className="mb-story__cover">
              <Cover cover={post.cover} eager />
              {post.cover.caption && <figcaption>{post.cover.caption}</figcaption>}
            </figure>
            {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
            {/* The story ends with its own sources and its "How this post was made"
                note (`.refs`, `.method`), so the frame adds no footer. */}
            <div className="mb-story__body" ref={body} onClick={onBodyClick} dangerouslySetInnerHTML={inner} />
          </div>
          <aside className="tpl-blog__rail" aria-label="Side rail">
            {post.toc.length > 0 && (
              <nav className="mib-rail tpl-toc" aria-label="In this story">
                <p className="mib-rail__title">In this story</p>
                <ol>
                  {post.toc.map((t, i) => (
                    <li key={t.id}>
                      <a href={`#${t.id}`} data-toc={t.id} onClick={(e) => jump(e, t.id)}>
                        <span className="mib-rail__num">{String(i + 1).padStart(2, '0')}</span>{t.label}
                      </a>
                    </li>
                  ))}
                </ol>
              </nav>
            )}
            <section className="tpl-railcard" aria-labelledby="st-share">
              <h2 className="tpl-railcard__title" id="st-share">Share</h2>
              <p className="mb-story__share">
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={copy}>{copied ? 'Link copied' : 'Copy link'}</button>
                <a className="mib-btn mib-btn--quiet mib-btn--sm" href={`https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(pageUrl)}`}
                   target="_blank" rel="noopener noreferrer">Share on LinkedIn</a>
              </p>
            </section>
            {related.length > 0 && (
              <nav className="tpl-railcard" aria-labelledby="st-more">
                <h2 className="tpl-railcard__title" id="st-more">Keep reading</h2>
                <ol className="tpl-contlist">
                  {related.map((p) => (
                    <li key={p.slug}><Link to={to(p.domain, p.slug)}><span>{p.kind}</span>{p.title} {p.accent}<KitePulseTag piece={p} /></Link></li>
                  ))}
                </ol>
                <p className="tpl-railcard__note"><Link to={to(post.domain)}>All {dname} stories</Link> · <Link to={BASE}>Every industry</Link></p>
              </nav>
            )}
          </aside>
        </div>
      </article>
    </div>
  )
}

import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { adminIndustryBlogStory, industryBlogDomain, industryBlogStory, industryBlogs } from '../api'
import { loadEmbeds } from '../board/embeds'
import { embedBlock } from '../board/views'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { industryBlogStory as storyHead, industryBlogsDomain, industryBlogsHub } from '../seo/pages'
import '../styles/industry-blogs.css'
import { KitePulseNote, KitePulseTag } from '../components/KitePulseNote'

/**
 * BLOGS -> AI IN INDUSTRIES (2026-12-01, PROPOSED with feat/industry-blogs).
 *
 *   /blogs/ai-in-industries                   every industry, with its stories' count
 *   /blogs/ai-in-industries/:industry         one industry's stories, as a magazine
 *   /blogs/ai-in-industries/:industry/:slug   one story
 *
 * The industries are contract/industry_ai.yaml's domains; the stories come from
 * GET /industry-blogs (judge/industry_blogs.py), approved ones only. Admin's
 * preview adds `?preview=1`, which reads the story in any state with the
 * sign-in token.
 *
 * THE DEMO'S DESIGN (Parvathi, 2026-12-01: "look the same as in the demo",
 * healthcare-life-sciences-blogs-demo-kite.html): an industry page is the demo's
 * magazine - masthead, labelled sections, a lead story, three top stories, the
 * big question on a dark panel, the rest in a grid; a story is the demo's long
 * read - a centred head in one of six styles, the cover, the contents box, the
 * story and a share box, then three related stories. Cabinet Grotesk for
 * display, Switzer for text, cream paper, ink and forest green. BOTH THEMES:
 * the board's light / dark switch picks the paper palette or a dark one built
 * from the board's own dark tokens. Styles: styles/industry-blogs.css, all
 * under `.ib` so nothing leaks into the rest of the board.
 */

const BASE = '/blogs/ai-in-industries'
const to = (domain, slug) => (slug ? `${BASE}/${encodeURIComponent(domain)}/${encodeURIComponent(slug)}` : `${BASE}/${encodeURIComponent(domain)}`)
const n = (x) => Number(x || 0).toLocaleString('en-GB')
/** Formats a band story is given first: the ones that weigh two sides. */
const BAND_KINDS = ['Debate', 'Myth vs reality', 'Essay']
/** Tab labels, plural, in the order the plan lists the formats. */
const KIND_TABS = [
  ['Field guide', 'Field guides'], ['Field report', 'Field reports'], ['Tutorial', 'Tutorials'],
  ['Explainer', 'Explainers'], ['Analysis', 'Analysis'], ['Research radar', 'Research radar'],
  ['Debate', 'Debates'], ['Myth vs reality', 'Myth vs reality'], ['Roundup', 'Roundups'], ['Essay', 'Essays'],
]

const longDate = (iso) => {
  if (!iso) return ''
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
}

/** The cover as an image: one copy per card, no shared ids, and nothing in it runs. */
function Cover({ cover, eager = false }) {
  const src = useMemo(() => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(cover.svg)}`, [cover.svg])
  return <img className="ib-cover-img" src={src} alt={cover.alt} loading={eager ? 'eager' : 'lazy'} decoding="async" />
}

function useLoad(fn, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  useEffect(() => {
    let live = true
    setState({ data: null, error: null, loading: true })
    fn().then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState({ data: null, error, loading: false }))
    return () => { live = false }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  return state
}

function Status({ state, what }) {
  if (state.loading) return <div className="ib-status">Loading {what}…</div>
  if (state.error) return <div className="ib-status ib-status-err">{what[0].toUpperCase() + what.slice(1)} could not be loaded: {state.error.message}</div>
  return null
}

export default function IndustryBlogs({ rest }) {
  const [, domain, slug, extra] = rest.split('/')
  let page
  if (extra !== undefined) page = <NotFound />
  else if (slug) page = <Story domain={domain} slug={slug} />
  else if (domain) page = <Industry domainKey={domain} />
  else page = <Hub />
  return <div className="ib">{page}</div>
}

/** A section label, as in the demo: a green diamond, the label, a hairline to the edge. */
function SecLabel({ children, light = false }) {
  return <div className={`ib-sec-label${light ? ' ib-sec-label-light' : ''}`}>{children}</div>
}

/** The demo's masthead: a line of where you are and the edition, the title, a tag line. */
function Mast({ crumbs, edition, title, tail, tag, children }) {
  return (
    <header className="ib-mast">
      <div className="ib-mast-top"><span>{crumbs}</span>{edition && <span>{edition}</span>}</div>
      <h1 className="ib-mast-title"><em>AI</em> {title}{tail && <span>{tail}</span>}</h1>
      {tag && <p className="ib-mast-tag">{tag}</p>}
      {children}
    </header>
  )
}

/* ── the hub: every industry ──────────────────────────────────────────── */

function Hub() {
  useHead(industryBlogsHub())
  const state = useLoad(() => industryBlogs(), [])
  const groups = useMemo(() => {
    const ds = state.data?.domains || []
    return [['Industries', ds.filter((d) => d.kind !== 'function')], ['Roles', ds.filter((d) => d.kind === 'function')]]
  }, [state.data])
  const total = (state.data?.domains || []).reduce((s, d) => s + d.stories, 0)
  const live = state.data && !state.data.reason
  return (
    <div className="ib-wrap ib-mag">
      <Mast
        crumbs={<>Model Information Board · <Link to="/blogs">Blogs</Link> · AI in industries</>}
        edition={live ? `${n(total)} ${total === 1 ? 'story' : 'stories'} across ${n(state.data.domains.filter((d) => d.stories).length)} industries` : ''}
        title="in industries"
        tag="Stories on how AI is changing real work, one industry at a time, written from what the people in each industry report." />
      <Status state={state} what="the industries" />
      {state.data?.reason && <div className="ib-status">{state.data.reason}</div>}
      {live && groups.map(([label, ds]) => ds.length > 0 && (
        <section key={label} className="ib-sec">
          <SecLabel>{label}</SecLabel>
          <div className="ib-domains">
            {ds.map((d) => (
              <Link key={d.key} to={to(d.key)} className={`ib-domain${d.stories ? '' : ' ib-domain-empty'}`}>
                <span className="ib-domain-name">{d.name}</span>
                <span className="ib-domain-count">{d.stories ? `${n(d.stories)} ${d.stories === 1 ? 'story' : 'stories'}` : 'No stories yet'}</span>
                <span className="ib-domain-go" aria-hidden="true">→</span>
              </Link>
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}

/* ── one industry: the demo's magazine ────────────────────────────────── */

function StoryCard({ p, variant = 'card' }) {
  const href = to(p.domain, p.slug)
  return (
    <article className={`ib-card ib-card-${variant}`} data-kind={p.kind}>
      <Link className="ib-card-img" to={href} tabIndex={-1} aria-hidden="true"><Cover cover={p.cover} eager={variant === 'lead'} /></Link>
      <div className="ib-card-body">
        <span className="ib-kind">{p.kind}</span>
        <p className="ib-card-hook">{p.hook}</p>
        <h3 className="ib-card-title"><Link to={href}>{p.title} {p.accent}</Link></h3>
        <p className="ib-card-dek">{p.dek}</p>
        <KitePulseTag piece={p} />
        <p className="ib-meta">
          <span>Industry Desk</span>
          <span>{p.read_minutes} min read</span>
        </p>
      </div>
    </article>
  )
}

function Industry({ domainKey }) {
  const state = useLoad(() => industryBlogDomain(domainKey), [domainKey])
  useHead(industryBlogsDomain(state.data?.domain || { key: domainKey }))
  const [kind, setKind] = useState('')
  useEffect(() => setKind(''), [domainKey])
  if (state.error?.status === 404) return <NotFound />
  const posts = state.data?.posts || []
  const name = state.data?.domain?.name
  const tabs = KIND_TABS.filter(([k]) => posts.some((p) => p.kind === k))
  const shown = kind ? posts.filter((p) => p.kind === kind) : posts
  // The newest story's date is the edition's, as the demo's masthead shows it.
  const latest = posts.reduce((d, p) => (p.written_on > d ? p.written_on : d), '')
  // The demo's order: the first story leads, three top stories follow, a story
  // that weighs two sides is the big question on the dark panel, and the rest
  // fill the grid, each in its `position` in the industry's edition (the server
  // sends them in that order). A format tab shows that format's stories alone.
  let lead = null, band = null, top = [], more = []
  if (!kind && posts.length) {
    lead = posts[0]
    const rest = posts.slice(1)
    band = rest.find((p) => BAND_KINDS.includes(p.kind)) || null
    const others = rest.filter((p) => p !== band)
    top = others.slice(0, 3)
    more = others.slice(3)
  }
  return (
    <div className="ib-wrap ib-mag">
      <Mast
        crumbs={<>Model Information Board · <Link to="/blogs">Blogs</Link> · <Link to={BASE}>AI in industries</Link>{name && <> · {name}</>}</>}
        edition={latest ? `Edition of ${longDate(latest)} · ${n(posts.length)} ${posts.length === 1 ? 'story' : 'stories'}` : ''}
        title={name || ''} tail={name ? 'Industry' : ''}
        tag={name ? `Reporting on how AI is changing ${name.toLowerCase()}, written for the people who work in it.` : ''}>
        {tabs.length > 1 && (
          <nav className="ib-tabs" aria-label="Story formats">
            <button type="button" className={kind ? '' : 'on'} onClick={() => setKind('')}>All stories</button>
            {tabs.map(([k, label]) => (
              <button key={k} type="button" className={kind === k ? 'on' : ''} onClick={() => setKind(k)}>{label}</button>
            ))}
          </nav>
        )}
      </Mast>
      <Status state={state} what="the stories" />
      {state.data?.reason && <div className="ib-status">{state.data.reason}</div>}
      {state.data && !state.data.reason && posts.length === 0 && (
        <div className="ib-empty">
          <h2>No stories on {name} yet.</h2>
          <p>Stories are written from the posts the board collects for this industry, and each one is approved by a person before it appears here.</p>
          <Link className="ib-btn" to={BASE}>See every industry</Link>
        </div>
      )}
      {lead && <section className="ib-sec"><SecLabel>Lead story</SecLabel><StoryCard p={lead} variant="lead" /></section>}
      {top.length > 0 && <section className="ib-sec"><SecLabel>Top stories</SecLabel><div className="ib-row3">{top.map((p) => <StoryCard key={p.slug} p={p} />)}</div></section>}
      {band && <section className="ib-sec ib-band"><SecLabel light>The big question</SecLabel><StoryCard p={band} variant="wide" /></section>}
      {more.length > 0 && <section className="ib-sec"><SecLabel>More from the desk</SecLabel><div className="ib-grid">{more.map((p) => <StoryCard key={p.slug} p={p} />)}</div></section>}
      {kind && <section className="ib-sec"><div className="ib-grid">{shown.map((p) => <StoryCard key={p.slug} p={p} />)}</div></section>}
      {posts.length > 0 && (
        <div className="ib-note">
          <b>How these stories are made.</b> Each one is written from public posts the board collected on AI in {name ? name.toLowerCase() : 'this industry'}, in our own words, with its sources at the end. Posts from X and Reddit appear as the platforms’ own embeds. Nothing here is advice. A person approves every story before it is shown here.
        </div>
      )}
    </div>
  )
}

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

/* ── one story ────────────────────────────────────────────────────────── */

function useReadingProgress() {
  const [p, setP] = useState(0)
  useEffect(() => {
    const on = () => {
      const h = document.documentElement
      const max = h.scrollHeight - h.clientHeight
      setP(max > 0 ? Math.min(1, h.scrollTop / max) : 0)
    }
    on()
    window.addEventListener('scroll', on, { passive: true })
    window.addEventListener('resize', on)
    return () => { window.removeEventListener('scroll', on); window.removeEventListener('resize', on) }
  }, [])
  return p
}

function useActiveSection(ids, root) {
  const [active, setActive] = useState(null)
  useEffect(() => {
    if (!root.current || !ids.length || typeof IntersectionObserver === 'undefined') return undefined
    const els = ids.map((id) => root.current.querySelector(`[id="${CSS.escape(id)}"]`)).filter(Boolean)
    const seen = new Map()
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => seen.set(e.target.id, e.isIntersecting ? e.boundingClientRect.top : null))
      const visible = els.filter((el) => seen.get(el.id) != null)
      if (visible.length) setActive(visible[0].id)
    }, { rootMargin: '-80px 0px -60% 0px' })
    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [ids, root])
  return active
}

function Story({ domain, slug }) {
  const [params] = useSearchParams()
  const preview = params.get('preview') === '1'
  const state = useLoad(() => (preview ? adminIndustryBlogStory(domain, slug) : industryBlogStory(domain, slug)), [domain, slug, preview])
  const post = state.data?.post
  useHead(storyHead(post, state.data?.domain))
  const body = useRef(null)
  const navigate = useNavigate()
  const progress = useReadingProgress()
  const ids = useMemo(() => (post?.toc || []).map((t) => t.id), [post])
  const active = useActiveSection(ids, body)
  const [copied, setCopied] = useState(false)
  useEffect(() => setCopied(false), [domain, slug])

  // X AND REDDIT AS THE BOARD'S BLOG POSTS SHOW THEM: each placeholder becomes
  // the board's own embed block (board/views.js embedBlock) - the platform's
  // blockquote, our caption and where it is embedded from - drawn now, in the
  // page's theme, from the story's `embeds`. A Reddit post the database no
  // longer holds has no community, so it gets the same block with the fixed label.
  const html = useMemo(() => {
    if (!post) return ''
    return post.body_html.replace(/<figure class="ib-embed" data-embed="(\d+)"><\/figure>/g, (m, n) => {
      const e = post.embeds[Number(n)]
      if (!e) return ''
      return embedBlock(e) || (e.platform === 'reddit' ? redditByLabel(e) : '')
    })
  }, [post])

  // ONE OBJECT PER STRING, as board/BoardView.jsx learned (2026-10-14, React
  // 19.2): a fresh `{ __html }` on every render rewrites the DOM even when the
  // string is the same, and the reading-progress bar re-renders on every scroll,
  // which wiped every X and Reddit post their scripts had drawn.
  const inner = useMemo(() => ({ __html: html }), [html])

  useEffect(() => {
    if (body.current && html) loadEmbeds(body.current)
  }, [html])

  if (state.error?.status === 404) return <NotFound />
  // A PREVIEW READS ADMIN'S ENDPOINT, which needs the sign-in. That lives in the tab
  // that signed in (sessionStorage, src/auth.js), so a preview opened anywhere else
  // is refused; say what to do rather than show the API's own words.
  if (preview && (state.error?.status === 401 || state.error?.status === 403)) {
    return (
      <div className="ib-status ib-status-err">
        This preview needs your Admin sign-in. Open it with Preview in Admin → AI in industries blogs, in the tab
        where you signed in.
      </div>
    )
  }
  if (!post) return <Status state={state} what="the story" />

  // A link inside the story to another board page stays in the app.
  const onBodyClick = (e) => {
    const a = e.target.closest('a')
    if (!a || a.target === '_blank' || e.metaKey || e.ctrlKey) return
    const href = a.getAttribute('href') || ''
    if (href.startsWith('/')) { e.preventDefault(); navigate(href) }
  }
  const dname = state.data.domain?.name || post.domain
  // The demo's share box links the page as readers see it, never Admin's preview.
  const pageUrl = typeof window === 'undefined' ? '' : `${window.location.origin}${to(post.domain, post.slug)}`
  const copy = () => {
    navigator.clipboard?.writeText(pageUrl).then(() => setCopied(true), () => {})
  }
  return (
    <>
      <div className="ib-progress" style={{ transform: `scaleX(${progress})` }} aria-hidden="true" />
      {preview && (
        <div className="ib-preview">Preview from Admin · this story is <b>{state.data.status}</b>{state.data.status !== 'approved' ? ' and not shown to readers' : ''}.</div>
      )}
      <header className={`ib-head ib-head-${post.style}`} data-mark={post.mark || ''}>
        <nav className="ib-crumbs" aria-label="Breadcrumb">
          <Link to="/blogs">Blogs</Link><span aria-hidden="true">›</span>
          <Link to={BASE}>AI in industries</Link><span aria-hidden="true">›</span>
          <Link to={to(post.domain)}>{dname}</Link>
        </nav>
        <span className="ib-kicker">{post.kind} · {dname}</span>
        <p className="ib-hook">{post.hook}</p>
        <h1 className="ib-title">{post.title} <em>{post.accent}</em></h1>
        <p className="ib-dek">{post.dek}</p>
        <KitePulseNote piece={post} kind="story" />
        <p className="ib-byline">
          <span className="ib-av" aria-hidden="true" />
          <span>By <b>Model Information Board</b></span>
          <span className="ib-dot" aria-hidden="true" />
          <span>{longDate(post.written_on)}</span>
          <span className="ib-dot" aria-hidden="true" />
          <span>~{post.read_minutes} min read</span>
        </p>
      </header>
      <figure className="ib-cover">
        <Cover cover={post.cover} eager />
        {post.cover.caption && <figcaption>{post.cover.caption}</figcaption>}
      </figure>
      <div className="ib-layout">
        {/* THE CONTENTS BOX, as in the demo: the sections in a sticky list beside
            the story, the one being read marked as you scroll. */}
        <aside className="ib-toc" aria-label="In this story">
          <p className="ib-toc-label">In this story</p>
          {post.toc.map((t) => (
            <a key={t.id} href={`#${t.id}`} className={active === t.id ? 'on' : ''}
               onClick={(e) => { e.preventDefault(); document.getElementById(t.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }}>
              {t.label}
            </a>
          ))}
        </aside>
        {/* The reviewed story, stored as HTML (judge/industry_blogs.py validate
            refuses scripts, frames and event handlers before it is stored). */}
        {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
        <article className="ib-article" ref={body} onClick={onBodyClick} dangerouslySetInnerHTML={inner} />
        {/* THE SHARE BOX, as in the demo: copy the link, share it on LinkedIn, or go
            back to the industry's stories. */}
        <aside className="ib-share" aria-label="Share">
          <p className="ib-toc-label">Share</p>
          <button type="button" onClick={copy}>{copied ? 'Link copied' : 'Copy link'}</button>
          <a href={`https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(pageUrl)}`} target="_blank" rel="noopener noreferrer">Share on LinkedIn</a>
          <Link to={to(post.domain)}>All {dname.toLowerCase()} stories</Link>
        </aside>
      </div>
      {state.data.related.length > 0 && (
        <section className="ib-related">
          <h2>Keep reading</h2>
          <div className="ib-rel-grid">
            {state.data.related.map((p) => (
              <Link key={p.slug} className="ib-rel" to={to(p.domain, p.slug)}>
                <Cover cover={p.cover} />
                <span className="ib-rel-body"><small>{p.kind}</small><b>{p.title} {p.accent}</b><KitePulseTag piece={p} /></span>
              </Link>
            ))}
          </div>
          <p className="ib-rel-all"><Link to={to(post.domain)}>All {dname.toLowerCase()} stories →</Link></p>
        </section>
      )}
    </>
  )
}

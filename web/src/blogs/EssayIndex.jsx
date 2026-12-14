import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import cardsArt from '../design/art/blogs-cards.svg.html?raw'
import { isGuide } from './guideKinds'
import '../design/blogs.css'

/**
 * THE BLOGS INDEX ON THE TEAM'S T10 TEMPLATE (anooj, 2026-12-14; local draft,
 * T10 is "Pending Design Approval" in the handover).
 *
 *   masthead     breadcrumb, title, counts, a lead, the card-box plate and notes
 *   callout      how an essay is made and who approved it
 *   format bar   one chip per format, with its count; any number may be on
 *   sections     newest first: this week, last week, then one per month
 *
 * Replaces board/views.js `vBlogs` for /blogs; a post (/blogs/:slug) still
 * renders through vPost. Guides stay out of this list and are pointed to,
 * exactly as vBlogs did (blogs/guideKinds.js).
 *
 * THE ORDER IS THE APPROVAL DATE (`published_at`), newest first: the home's
 * shelf shows the latest uploads, and this list must agree with it. A post
 * with no approval date (only in Admin's preview) falls back to the date it
 * was written, and its card says "draft".
 */

const STEP = 24
const DAY = 86400000

const whenOf = (p) => String(p.published_at || p.provenance?.generated_at || '')
const formatOf = (p) => p.kicker || p.tag || ''
const approved = (p) => Boolean(p.published_at) || p.review === 'approved'

function dayLabel(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

/** The section a post files under: this week, last week, or its month. */
function sectionOf(iso, now) {
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return 'Undated'
  const age = (now - t) / DAY
  if (age < 7) return 'This week'
  if (age < 14) return 'Last week'
  return new Date(t).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
}

/** A post's picture, or nothing: the same two shapes vBlogs accepted. */
function coverSrc(p) {
  const c = p.cover
  const src = String(c?.src || '')
  const ok = c?.kind === 'figure'
    ? /^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/.test(src)
    : /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(src)
  return ok ? { src, alt: c.alt || '', drawn: c.kind === 'figure' } : null
}

function PostCard({ p }) {
  const c = coverSrc(p)
  const on = p.published_at ? dayLabel(p.published_at) : null
  return (
    <li>
      <article className={`tpl-guide tpl-post${c ? '' : ' mb-post--bare'}`}>
        {c && (
          <div className={`tpl-guide__art mb-post__art${c.drawn ? ' is-drawn' : ''}`}>
            <img src={c.src} alt={c.alt} loading="lazy" decoding="async" />
          </div>
        )}
        <div className="tpl-guide__body">
          <p className="tpl-guide__kicker">{formatOf(p)}{!approved(p) && <span className="mb-post__draft">draft</span>}</p>
          <h3 className="tpl-guide__title">
            <Link to={`/blogs/${encodeURIComponent(p.slug)}`}><span className="mib-highlight--swipe">{p.title}</span></Link>
          </h3>
          {p.dek && <p className="tpl-guide__dek">{p.dek}</p>}
          <p className="tpl-guide__meta">
            {on && <>Published <time dateTime={p.published_at}>{on}</time></>}
            {on && p.read ? ' · ' : ''}
            {p.read ? `${p.read} min read` : ''}
          </p>
        </div>
      </article>
    </li>
  )
}

function Masthead({ n, formats, guides, children }) {
  const known = n != null
  return (
    <section className="tpl-mx tpl-mx--blogs" aria-labelledby="bl-title">
      <div className="tpl-mx__inner">
        <div className="tpl-mx__main">
          <nav className="mib-breadcrumb" aria-label="Breadcrumb">
            <ol>
              <li><Link to="/">Home</Link></li>
              <li><span aria-current="page">Blogs</span></li>
            </ol>
          </nav>
          <h1 className="tpl-mx__title" id="bl-title">
            <span className="mib-underline mib-underline--ink">Blogs</span>
          </h1>
          <p className="tpl-mx__meta">
            {known ? `${n} essays · ${formats} formats · newest first` : 'Reading the essays…'}
          </p>
          <p className="tpl-mx__lead">
            Long reads on putting AI to work: <span className="mib-highlight">what held up when engineers
            tried it, what it cost them, and where it broke</span>. Each essay is built from public reports and
            published research, and every quote in it is matched to its source in code.
          </p>
          <p className="tpl-bidx__links">
            {known && n > 0 && (
              <Link className="mib-link mib-link--mono" to="/blogs/directory">
                <span className="mib-link__text">Find a post: all {n}</span>
                <span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            )}
            <Link className="mib-link mib-link--mono" to="/blogs/guides">
              <span className="mib-link__text">{guides ? `Guides: ${guides}` : 'Guides'}</span>
              <span className="mib-link__arrow" aria-hidden="true">→</span>
            </Link>
            <Link className="mib-link mib-link--mono" to="/blogs/ai-in-industries">
              <span className="mib-link__text">AI in industries</span>
              <span className="mib-link__arrow" aria-hidden="true">→</span>
            </Link>
            <Link className="mib-link mib-link--mono" to="/glossary">
              <span className="mib-link__text">Glossary</span>
              <span className="mib-link__arrow" aria-hidden="true">→</span>
            </Link>
          </p>
          {children}
        </div>
        <aside className="tpl-mx__margin" aria-label="Notes">
          <Plate svg={cardsArt} tone="t2" small num="Plate 1"
                 caption={known ? `The card box. ${n} essays filed by format, the newest at the front.` : 'The card box.'} />
          <p className="mib-note mib-note--left">
            <span className="mib-note__label">Formats</span>
            Each format answers a different question: a field guide says how to do a job, a head-to-head
            weighs two options, a cost teardown follows the bill, a paper walkthrough reads one study closely.
          </p>
          <p className="mib-note">
            <span className="mib-note__label">Guides live apart</span>
            Migration guides, developer guides and tutorials are listed under Guides, not here. Their
            addresses are the same.
          </p>
        </aside>
      </div>
    </section>
  )
}

export default function EssayIndex({ ready, posts, meta, err }) {
  const [on, setOn] = useState(() => new Set())
  const [limit, setLimit] = useState(STEP)

  const essays = useMemo(() => (posts || []).filter((p) => !isGuide(p))
    .sort((a, b) => whenOf(b).localeCompare(whenOf(a)) || String(a.title).localeCompare(String(b.title))), [posts])
  const guides = (posts || []).length - essays.length

  const formats = useMemo(() => {
    const c = new Map()
    for (const p of essays) {
      const f = formatOf(p)
      if (f) c.set(f, (c.get(f) || 0) + 1)
    }
    return [...c.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }, [essays])

  const matching = on.size ? essays.filter((p) => on.has(formatOf(p))) : essays
  const shown = matching.slice(0, limit)

  // The sections, in order of their newest post (the list is already sorted).
  const sections = useMemo(() => {
    const now = Date.now()
    const out = []
    for (const p of shown) {
      const k = sectionOf(whenOf(p), now)
      const last = out[out.length - 1]
      if (last && last.k === k) last.items.push(p)
      else out.push({ k, items: [p] })
    }
    return out
  }, [shown])

  const toggle = (f) => {
    setOn((s) => {
      const n = new Set(s)
      if (n.has(f)) n.delete(f)
      else n.add(f)
      return n
    })
    setLimit(STEP)
  }

  const skipped = meta?.skipped || []

  return (
    <div className="mb-blogs">
      <Masthead n={ready ? essays.length : null} formats={formats.length} guides={ready ? guides : 0}>
        {ready && essays.length > 0 && (
          <aside className="mib-callout mib-callout--disclosure" role="note" aria-label="How an essay is made">
            <p className="mib-callout__label">
              {essays.every(approved) ? 'Approved by the team' : 'Drafts for team review'}
            </p>
            <p className="mib-callout__body">
              Written by a language model (since 16 October 2026, by Claude Code) from engineers&rsquo; public
              reports and published research, then checked in code: every quote is matched against its source
              text, and every figure against the source or the price registry. Pictures say how they were made.{' '}
              {essays.every(approved)
                ? 'A person on the team read each essay and approved it before it appeared here.'
                : 'Essays marked draft have not been approved by a person yet.'}
            </p>
          </aside>
        )}
      </Masthead>
      <div className="tpl-wrap tpl-blogs">
        {err && <p className="mb-blogs__err">The essays could not be read: {err}</p>}

        {!ready && (
          <ol className="tpl-guides__list tpl-posts" aria-hidden="true">
            {[0, 1, 2].map((i) => <li key={i}><div className="mb-blogs__skel" /></li>)}
          </ol>
        )}

        {ready && !err && essays.length === 0 && (
          <p className="tpl-nores__p">{meta?.reason || 'No essays yet.'}</p>
        )}

        {ready && essays.length > 0 && (
          <>
            <div className="tpl-postbar" role="group" aria-label="Show formats">
              <span className="tpl-index__k">Show</span>
              <div className="mib-chip-group">
                {formats.map(([f, c]) => (
                  <button key={f} type="button" className="mib-chip mib-chip--sm"
                          aria-pressed={on.has(f)} onClick={() => toggle(f)}>
                    {f}<span className="mib-chip__count">{c}</span>
                  </button>
                ))}
              </div>
              <span className="tpl-postcount" role="status">
                {shown.length < matching.length
                  ? `${shown.length} of ${matching.length} essays shown`
                  : `${matching.length} of ${essays.length} essays`}
              </span>
            </div>

            {sections.map((s, i) => (
              <section key={s.k} className="tpl-sec" aria-labelledby={`bl-sec-${i}`}>
                <div className="tpl-sec__head">
                  <header className="tpl-chapter__head">
                    <Eyebrow num={i + 1} label={s.k.includes('week') ? 'Week' : 'Month'} count={s.items.length} />
                    <h2 className="tpl-h2" id={`bl-sec-${i}`}>{s.k}</h2>
                  </header>
                </div>
                <ol className="tpl-guides__list tpl-posts">
                  {s.items.map((p) => <PostCard key={p.slug} p={p} />)}
                </ol>
              </section>
            ))}

            {shown.length < matching.length && (
              <p className="mb-blogs__more">
                <button type="button" className="mib-btn mib-btn--secondary" onClick={() => setLimit((l) => l + STEP)}>
                  Show {Math.min(STEP, matching.length - shown.length)} older essays
                </button>
                <Link className="mib-link mib-link--mono" to="/blogs/directory">
                  <span className="mib-link__text">Or find one in the directory</span>
                  <span className="mib-link__arrow" aria-hidden="true">→</span>
                </Link>
              </p>
            )}
          </>
        )}

        {skipped.length > 0 && (
          <p className="mb-blogs__err">
            Could not be read: {skipped.map((x) => `${x.file} (${x.why})`).join('; ')}
          </p>
        )}
      </div>
    </div>
  )
}

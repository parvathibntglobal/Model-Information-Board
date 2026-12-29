import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { loadEmbeds } from '../board/embeds'
import { modelPagePath } from '../catalog/format'
import { newsReportPictureUrl } from '../api'
import { embedMarkup } from '../evidence/parts'
import { shortDate } from './stories'
import { KitePulseTag } from '../components/KitePulseNote'

/**
 * THE ANALYSIS PIECES (2026-11-30, PROPOSED; judge/news_reports.py). Shown to
 * readers as "Analysis" (anooj, 2026-11-30: not "Our reports"; "Editorial"
 * reads as the publication's opinion, and these report what sources and the
 * board's data say). The code still calls each one a report. A report
 * is written by our reporter (Claude Code), checked by code - every number
 * against the sources its paragraph cites, every quote word for word - and
 * approved by a person before it appears. Each paragraph shows its sources;
 * a quote comes only from a publisher or our own blog; an engineer's post
 * appears as its platform's embed or a link, never quoted.
 */

export const reportPath = (slug) => `/ai-news/reports/${encodeURIComponent(slug)}`

const PLATFORM = { reddit: 'Reddit', x: 'X' }

/** A LINK TO A PAGE OF THIS SITE STAYS ON IT (Parvathi, #825 review): the
 *  product source is `/#kite-pulse`, a site path, since there is no product
 *  site. It opens here, like any other page of ours, not in a new tab. Every
 *  place that renders a `link` source asks this: the paragraph credits below
 *  and the report's Sources list (routes/NewsReport.jsx, `Reference`). */
export const isSitePath = (url) => typeof url === 'string' && url.startsWith('/') && !url.startsWith('//')

/** One credited source: a publisher's link, a post, this board, or one of our pages. */
export function Credit({ c, n, cls = 'nx-cite' }) {
  if (!c) return null
  // `n` numbers two sources that would otherwise read as one ("dev.to 1",
  // "dev.to 2"), so a reader can tell the paragraph drew on both.
  const suffix = n ? ` ${n}` : ''
  if (c.kind === 'board') return <Link className={cls} to={modelPagePath(c.model)}>This board{suffix}</Link>
  if (c.kind === 'page') return <Link className={cls} to={c.path}>{c.label}{suffix}</Link>
  if (c.kind === 'embed') return <span className={cls}>{PLATFORM[c.platform] || c.platform} post{suffix}</span>
  if (c.kind === 'link' && isSitePath(c.url)) {
    return <Link className={cls} to={c.url} title={c.title || undefined}>{c.label || c.platform}{suffix}</Link>
  }
  if (c.kind === 'link' && c.url) {
    return <a className={cls} href={c.url} target="_blank" rel="noopener noreferrer" title={c.title || c.url}>{c.label || c.platform}{suffix}</a>
  }
  return null
}

const creditName = (c) => (c ? `${c.kind}:${c.label || c.platform || c.model || ''}` : '')

/** A list of credits, numbered only where two share a name. */
export function Credits({ list, cls }) {
  const total = {}
  for (const c of list) total[creditName(c)] = (total[creditName(c)] || 0) + 1
  const seen = {}
  return list.map((c, j) => {
    const k = creditName(c)
    seen[k] = (seen[k] || 0) + 1
    return <Credit key={j} c={c} n={total[k] > 1 ? seen[k] : null} cls={cls} />
  })
}

/** A post inside a report: the platform's own embed, shown in place. */
export function Embed({ ptr, at }) {
  const ref = useRef(null)
  const markup = ptr?.kind === 'embed' ? embedMarkup(ptr) : ''
  useEffect(() => { if (ref.current && markup) loadEmbeds(ref.current) }, [markup])
  if (!ptr) return null
  if (ptr.kind === 'link') {
    return (
      <p className="rp-linkcard">
        {/* A source with no title is named by its platform, never shown as a bare URL. */}
        <a href={ptr.url} target="_blank" rel="noopener noreferrer">{ptr.title || `Read the post on ${ptr.platform} ↗`}</a>
        <span className="nx-dim">{ptr.title ? ` · ${ptr.platform}` : ''}{at ? ` · ${shortDate(at)}` : ''}</span>
      </p>
    )
  }
  // eslint-disable-next-line react/no-danger -- built by embedMarkup from validated ids, every value escaped
  return markup ? <div ref={ref} className="rp-embed" dangerouslySetInnerHTML={{ __html: markup }} /> : null
}

/** The report's picture: the publisher's, credited - or a generated one
 *  (judge/news_report_pictures.py), which carries `label` ON the picture at
 *  every size, so a thumbnail never reads as a photograph of the event.
 *  `src` overrides the address (Admin passes a signed-in copy of a draft's). */
export function ReportPicture({ pic, label, lead = false, src }) {
  const [broken, setBroken] = useState(false)
  if (!pic || broken) return null
  const generated = pic.kind === 'generated'
  const photo = pic.kind === 'photo'
  const url = src || (generated ? newsReportPictureUrl(pic.id) : pic.url)
  if (!url) return null
  return (
    <figure className={`rp-pic${lead ? ' is-lead' : ''}`}>
      <img src={url} alt={generated || photo ? pic.alt : ''} loading={lead ? 'eager' : 'lazy'}
        referrerPolicy="no-referrer" onError={() => setBroken(true)} />
      {/* A generated picture says so once, on the badge; its description is
          the image's alt text, not a caption under it (slop audit, 2026-12-23:
          the label printed twice, then the alt text in full). */}
      {generated && <span className="rp-ai-badge">{label}</span>}
      {!generated && <figcaption>
        {/* UNSPLASH'S ATTRIBUTION, as its terms ask: the photographer and
            Unsplash, both linked (judge/news_report_photos.py). */}
        {photo && (
          <>Photo by{' '}
            <a href={pic.credit.photographer_url} target="_blank" rel="noopener noreferrer">{pic.credit.photographer}</a>
            {' '}on{' '}
            <a href={pic.credit.provider_url} target="_blank" rel="noopener noreferrer">Unsplash</a>
          </>
        )}
        {!generated && !photo && <>Picture: <Credit c={pic.credit} /></>}
      </figcaption>}
    </figure>
  )
}

/** A report as an item in the News page's column. */
export function ReportCard({ r, label, lead = false }) {
  return (
    <article className={`rp-card${lead ? ' is-lead' : ''}`}>
      {lead && <ReportPicture pic={r.picture} label={label} lead />}
      <div className="rp-card-body">
        <p className="nx-byline">
          <span className="rp-desk">{r.follows ? 'Follow-up' : 'Analysis'}</span>
          <span className="nx-dim"> · {shortDate(r.approved_at || r.report_date)}</span>
        </p>
        <h3 className={`nx-head${lead ? '' : ' is-small'}`}><Link to={reportPath(r.slug)}>{r.headline}</Link></h3>
        <p className={lead ? 'nx-brief' : 'nx-feed-sum'}>{r.standfirst}</p>
        <KitePulseTag piece={r} />
        <p className="nx-dim nx-small">{r.words} words · {r.sources.length} sources</p>
      </div>
      {!lead && r.picture && <ReportPicture pic={r.picture} label={label} />}
    </article>
  )
}

const postKey = (p) => `${p.platform}:${p.post_id || p.status_id || ''}`

/**
 * THE POSTS A REPORT CITES BUT DOES NOT EMBED (anooj, 2026-12-08: a report citing
 * six Reddit posts showed one). A Reddit or X post is credited as "Reddit post"
 * beside a paragraph and can be shown only as its platform's embed, never linked
 * or quoted; so the Sources section offers every cited post the body did not
 * already embed. Behind a button: nothing loads from the platform until asked.
 */
export function CitedPosts({ r, buttonClass = 'nx-chip' }) {
  const [open, setOpen] = useState(false)
  const inBody = new Set(r.body.filter((b) => b.kind === 'embed' && b.pointer).map((b) => postKey(b.pointer)))
  const seen = new Set()
  const posts = (r.sources || []).filter((s) => {
    if (s.kind !== 'embed' || !embedMarkup(s)) return false
    const k = postKey(s)
    if (inBody.has(k) || seen.has(k)) return false
    seen.add(k)
    return true
  })
  if (!posts.length) return null
  const where = [...new Set(posts.map((p) => PLATFORM[p.platform] || p.platform))].join(' and ')
  if (!open) {
    return (
      <p className="rp-cited">
        <button type="button" className={buttonClass} aria-expanded={false} onClick={() => setOpen(true)}>
          Show the {posts.length} {where} {posts.length === 1 ? 'post' : 'posts'} this report also cites
        </button>
      </p>
    )
  }
  return (
    <div className="rp-cited">
      {posts.map((p) => <Embed key={postKey(p)} ptr={p} />)}
    </div>
  )
}

/** The report's body: paragraphs with their sources, quotes, posts. */
export function ReportBody({ r }) {
  return (
    <div className="rp-body">
      {r.body.map((b, i) => {
        if (b.kind === 'h') return <h2 key={i} className="rp-h">{b.text}</h2>
        if (b.kind === 'p') {
          return (
            <p key={i} className="rp-p">
              {b.text}{' '}
              <Credits list={b.cites} />
            </p>
          )
        }
        if (b.kind === 'quote') {
          return (
            <blockquote key={i} className="rp-quote">
              <p>{b.text}</p>
              <footer><Credit c={b.credit} /></footer>
            </blockquote>
          )
        }
        return <Embed key={i} ptr={b.pointer} at={b.at} />
      })}
    </div>
  )
}

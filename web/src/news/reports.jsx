import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { loadEmbeds } from '../board/embeds'
import { modelPagePath } from '../catalog/format'
import { embedMarkup } from '../evidence/parts'
import { shortDate } from './stories'

/**
 * OUR REPORTS' PIECES (2026-11-30, PROPOSED; judge/news_reports.py). A report
 * is written by our reporter (Claude Code), checked by code - every number
 * against the sources its paragraph cites, every quote word for word - and
 * approved by a person before it appears. Each paragraph shows its sources;
 * a quote comes only from a publisher or our own blog; an engineer's post
 * appears as its platform's embed or a link, never quoted.
 */

export const reportPath = (slug) => `/ai-news/reports/${encodeURIComponent(slug)}`

const PLATFORM = { reddit: 'Reddit', x: 'X' }

/** One credited source: a publisher's link, a post, this board, or one of our pages. */
export function Credit({ c }) {
  if (!c) return null
  if (c.kind === 'board') return <Link className="nx-cite" to={modelPagePath(c.model)}>This board</Link>
  if (c.kind === 'page') return <Link className="nx-cite" to={c.path}>{c.label}</Link>
  if (c.kind === 'embed') return <span className="nx-cite">{PLATFORM[c.platform] || c.platform} post</span>
  if (c.kind === 'link' && c.url) {
    return <a className="nx-cite" href={c.url} target="_blank" rel="noopener noreferrer">{c.label || c.platform}</a>
  }
  return null
}

/** A post inside a report: the platform's own embed, shown in place. */
function Embed({ ptr, at }) {
  const ref = useRef(null)
  const markup = ptr?.kind === 'embed' ? embedMarkup(ptr) : ''
  useEffect(() => { if (ref.current && markup) loadEmbeds(ref.current) }, [markup])
  if (!ptr) return null
  if (ptr.kind === 'link') {
    return (
      <p className="rp-linkcard">
        <a href={ptr.url} target="_blank" rel="noopener noreferrer">{ptr.title || ptr.url}</a>
        <span className="nx-dim"> · {ptr.platform}{at ? `, ${shortDate(at)}` : ''}</span>
      </p>
    )
  }
  // eslint-disable-next-line react/no-danger -- built by embedMarkup from validated ids, every value escaped
  return markup ? <div ref={ref} className="rp-embed" dangerouslySetInnerHTML={{ __html: markup }} /> : null
}

/** The report's picture: the publisher's, credited - or, once phase 2 is
 *  built, a generated one carrying `label` wherever it shows. */
export function ReportPicture({ pic, label, lead = false }) {
  const [broken, setBroken] = useState(false)
  if (!pic || broken) return null
  return (
    <figure className={`rp-pic${lead ? ' is-lead' : ''}`}>
      <img src={pic.url} alt="" loading={lead ? 'eager' : 'lazy'} referrerPolicy="no-referrer" onError={() => setBroken(true)} />
      <figcaption>
        {pic.kind === 'generated'
          ? <span className="rp-ai-label">{label}</span>
          : <>Picture: <Credit c={pic.credit} /></>}
      </figcaption>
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
          <span className="rp-desk">Our report</span>
          <span className="nx-dim"> · {shortDate(r.approved_at || r.report_date)}</span>
        </p>
        <h3 className={`nx-head${lead ? '' : ' is-small'}`}><Link to={reportPath(r.slug)}>{r.headline}</Link></h3>
        <p className={lead ? 'nx-brief' : 'nx-feed-sum'}>{r.standfirst}</p>
        <p className="nx-dim nx-small">{r.words} words · {r.sources.length} sources</p>
      </div>
      {!lead && r.picture && <ReportPicture pic={r.picture} label={label} />}
    </article>
  )
}

/** The report's body: paragraphs with their sources, quotes, posts. */
export function ReportBody({ r }) {
  return (
    <div className="rp-body">
      {r.body.map((b, i) => {
        if (b.kind === 'p') {
          return (
            <p key={i} className="rp-p">
              {b.text}{' '}
              {b.cites.map((c, j) => <Credit key={j} c={c} />)}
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

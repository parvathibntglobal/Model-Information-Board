import { useState } from 'react'
import { Link } from 'react-router-dom'
import { modelPagePath } from '../catalog/format'
import { KIND_COLOUR } from './hubParts'
import { KIND_ORDER } from './paper'
import { EmbedToggle, clock, shortDate } from './stories'

/**
 * THE NEWS ARTICLE PAGES' PIECES IN THE DESIGN LIBRARY (T14 news article and
 * its headline variant, T15 analysis report; feat/design-phase-01). Used by
 * routes/NewsStoryGroup.jsx, routes/NewsStory.jsx and routes/NewsReport.jsx.
 *
 * Only what the board holds is drawn. The templates' sample parts the board
 * has no data for are left out rather than filled: a story category stamp,
 * an author for a story code grouped, a reading time, a corrections line, a
 * summary of findings. Every count says what it counts (rules 3 and 7).
 */

const PLATFORM = { reddit: 'Reddit', x: 'X' }

/** "8 Dec 2026, 14:20 UTC": a stored time as the page prints it. */
export function fullDate(iso, withTime = true) {
  if (!iso) return ''
  const day = new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
  return withTime ? `${day}, ${clock(iso)} UTC` : day
}

/** An outbound link, marked as one. */
export function Out({ href, children, className = 'tpl-a', title }) {
  return <a className={className} href={href} target="_blank" rel="noopener noreferrer" title={title}>{children}</a>
}

/** Working / problems / neutral as the library's count row. No total: on the
 *  story pages a post that reported both counts on each side, so the three do
 *  not add up to posts. */
export function Tricount({ positive = 0, negative = 0, neutral = 0, label = 'Posts by what they reported' }) {
  return (
    <span className="mib-tricount" role="group" aria-label={label}>
      <span className="mib-tricount__item mib-tribar__key--working">
        <span aria-hidden="true">▲</span>{positive}<span className="mib-sr-only"> working</span>
      </span>
      <span className="mib-tricount__item mib-tribar__key--problems">
        <span aria-hidden="true">▼</span>{negative}<span className="mib-sr-only"> problems</span>
      </span>
      <span className="mib-tricount__item mib-tribar__key--neutral">
        <span aria-hidden="true">–</span>{neutral}<span className="mib-sr-only"> neutral</span>
      </span>
    </span>
  )
}

/** A publisher's picture, as the figure the templates put a plate in. It is
 *  the picture the publisher sets for link previews, loaded from the
 *  publisher; no picture, or one that fails to load, and no figure. */
export function PictureFig({ url, num, source, className = '' }) {
  const [broken, setBroken] = useState(false)
  if (!url || broken) return null
  return (
    <figure className={`mb-art-pic ${className}`.trim()}>
      <div className="mb-art-pic__frame">
        <img src={url} alt="" loading="eager" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
      </div>
      <figcaption>
        <span className="tpl-figure__num">{num}</span>
        <span>Picture: {source}, the one it sets for link previews.</span>
      </figcaption>
    </figure>
  )
}

/** Fig.: the sources that carried a story, by kind, each counted once. The
 *  key carries every count, so a kind is never told by colour alone. */
export function CoverageFig({ story, kinds, num }) {
  const shown = KIND_ORDER.filter((k) => story.coverage?.[k] > 0)
  if (!shown.length) return null
  const label = (k) => kinds?.[k] || 'Other'
  const say = (k) => `${label(k)}: ${story.coverage[k]} of ${story.sources}`
  return (
    <figure className="tpl-fig mb-art-cov">
      <p className="tpl-figlabel"><b>{num}</b>Who carried it: the {story.sources} {story.sources === 1 ? 'source' : 'sources'}, by kind</p>
      <div className="tpl-whobar" role="img" aria-label={shown.map(say).join('; ')}>
        {shown.map((k) => (
          <span key={k} className="tpl-whobar__seg" title={say(k)} style={{ '--_c': KIND_COLOUR[k], flexGrow: story.coverage[k] }} />
        ))}
      </div>
      <ul className="tpl-wk__keys">
        {shown.map((k) => (
          <li key={k}>
            <span className="tpl-wk__key" style={{ '--_c': KIND_COLOUR[k] }} aria-hidden="true" />
            {label(k)} <b>{story.coverage[k]}</b>
          </li>
        ))}
      </ul>
      <figcaption className="tpl-caption">
        Each source counted once, among the sources this board reads. Colour marks the kind of source only.
      </figcaption>
    </figure>
  )
}

/** One report from the evidence feed: our checked paraphrase of it, the side
 *  the extractor read (never the paraphraser's), and its source. */
export function SideReport({ r, side }) {
  const src = r.source || {}
  return (
    <li className={`mb-side is-${side}`}>
      <p className="mb-side__label">
        <span className={`mib-tribar__key--${side}`} aria-hidden="true">{side === 'working' ? '▲' : '▼'}</span>
        {side === 'working' ? 'Working' : 'Problems'}
      </p>
      <p className="mb-side__text">{r.paraphrase}</p>
      <p className="mb-side__src">
        {src.kind === 'link' && <Out href={src.url}>{src.platform} ↗</Out>}
        {src.kind === 'embed' && <EmbedToggle ptr={src} label={`${PLATFORM[src.platform] || src.platform} post`} className="mib-chip mib-chip--sm" />}
        {r.posted_at && <span> · {shortDate(r.posted_at)}</span>}
      </p>
    </li>
  )
}

/** The model's name, linked to its file when it has one. */
export function ModelName({ m }) {
  return m.has_page === false ? <>{m.name}</> : <Link to={modelPagePath(m.id)}>{m.name}</Link>
}

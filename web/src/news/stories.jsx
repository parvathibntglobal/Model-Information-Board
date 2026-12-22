import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { loadEmbeds } from '../board/embeds'
import { embedMarkup } from '../evidence/parts'

/**
 * THE NEWS PAGE'S PIECES (2026-11-29 redraft, after anooj rejected the first
 * build as the house template with new data in it). Arranged the way the
 * reference sites arrange news: a story is a CLUSTER - its lead headline and
 * the source's own excerpt, then lines nested under it: the other outlets
 * that carried it, the community posts that discuss it, what engineers on the
 * board report, and two sides when the board has both. Every figure is a
 * count from judge/news_stories.py, beside what it counts (rules 3 and 7).
 */

export const KIND_ORDER = ['vendor', 'press', 'newsletter', 'release', 'other']
export const storyPath = (key) => `/ai-news/${encodeURIComponent(key)}`

const PLATFORM = { reddit: 'Reddit', x: 'X' }

// EVERY NEWS DATE AND TIME IS UTC (2026-12-07), as web/src/dates.js does for the
// rest of the site: the masthead's time, the river's "Today / Yesterday" and the
// cards' dates were in the reader's timezone while the data is stored in UTC, so
// near midnight one page named two different days.
export function clock(iso) {
  return iso
    ? new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' })
    : ''
}
export function dayLabel(iso, now = new Date()) {
  if (!iso) return 'Undated'
  const d = new Date(iso)
  const a = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())
  const b = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate())
  const diff = Math.round((b - a) / 86400000)
  if (diff === 0) return 'Today'
  if (diff === 1) return 'Yesterday'
  return d.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', timeZone: 'UTC' })
}
export const shortDate = (iso) => (iso
  ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
  : '')

/** "A, B and C" from a list of nodes. */
function joined(nodes) {
  return nodes.reduce((acc, n, i) => {
    if (i === 0) return [n]
    return [...acc, i === nodes.length - 1 ? ' and ' : ', ', n]
  }, [])
}

// A COUNT OF SOURCES OF ONE KIND, IN WORDS (writing handover, 2026-12-22).
// The contract's kind labels are plural HEADINGS ("AI labs & vendors"), and a
// count lower-cased them, so one source read "1 ai labs & vendors". These are
// the same kinds as a phrase after a number, singular and plural. A kind not
// listed keeps its contract label as written, never lower-cased.
const COUNTED = {
  vendor: ['AI lab or vendor', 'AI labs and vendors'],
  press: ['news site', 'news sites'],
  newsletter: ['writer or newsletter', 'writers and newsletters'],
  release: ['release note', 'release notes'],
  other: ['other source', 'other sources'],
}
const counted = (k, n, kinds) => `${n} ${COUNTED[k] ? COUNTED[k][n === 1 ? 0 : 1] : (kinds?.[k] || k)}`

/** The coverage strip: one segment per source, coloured by kind, with the
 *  count spelled out beside it (Ground News' bar, our kinds). */
export function Coverage({ story, kinds, wide = false }) {
  const parts = KIND_ORDER.flatMap((k) => Array.from({ length: story.coverage?.[k] || 0 }, () => k))
  if (!parts.length) return null
  const words = KIND_ORDER.filter((k) => story.coverage?.[k]).map((k) => counted(k, story.coverage[k], kinds))
  return (
    <span className={`nx-cov${wide ? ' is-wide' : ''}`} title={words.join(', ')}>
      <span className="nx-cov-strip" aria-hidden="true">
        {parts.map((k, i) => <i key={i} className={`nx-k-${k}`} />)}
      </span>
      <span className="nx-cov-n">{story.sources} {story.sources === 1 ? 'source' : 'sources'}</span>
    </span>
  )
}

/** Working / problems / neutral as a thin bar and three counts. */
export function Sides({ positive = 0, negative = 0, neutral = 0 }) {
  const total = positive + negative + neutral
  return (
    <span className="nx-sides">
      {total > 0 && (
        <span className="nx-sides-bar" aria-hidden="true">
          <i className="nx-pos" style={{ flexGrow: positive }} />
          <i className="nx-neg" style={{ flexGrow: negative }} />
          <i className="nx-neu" style={{ flexGrow: neutral }} />
        </span>
      )}
      <span className="nx-sides-n"><b className="nx-pos-t">{positive}</b> working · <b className="nx-neg-t">{negative}</b> problems · {neutral} neutral</span>
    </span>
  )
}

/** A Reddit or X post: the platform's own embed, loaded only when asked. */
export function EmbedToggle({ ptr, label, className = 'nx-chip' }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const markup = open ? embedMarkup(ptr) : ''
  useEffect(() => { if (ref.current && markup) loadEmbeds(ref.current) }, [markup])
  return (
    <>
      <button type="button" className={className} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {label || PLATFORM[ptr.platform] || ptr.platform} {open ? '▾' : '▸'}
      </button>
      {open && (markup
        // eslint-disable-next-line react/no-danger -- built by embedMarkup from validated ids, every value escaped
        ? <div ref={ref} className="nx-embed" dangerouslySetInnerHTML={{ __html: markup }} />
        : <span className="nx-dim">This post can&apos;t be embedded.</span>)}
    </>
  )
}

/** One report from the evidence feed: our checked paraphrase and its source. */
export function Report({ r, side }) {
  const src = r.source || {}
  return (
    <div className={`nx-report is-${side}`}>
      <span className="nx-report-side">{side === 'working' ? 'Working' : 'Problems'}</span>
      <p className="nx-report-text">{r.paraphrase}</p>
      <span className="nx-report-src">
        {src.kind === 'link'
          ? <a href={src.url} target="_blank" rel="noopener noreferrer">{src.platform} ↗</a>
          : src.kind === 'embed' ? <EmbedToggle ptr={src} label={`${PLATFORM[src.platform] || src.platform} post`} /> : null}
        {r.posted_at && <span className="nx-dim"> · {shortDate(r.posted_at)}</span>}
      </span>
    </div>
  )
}

/** The lines nested under a cluster's lead, Techmeme-style. */
export function Lines({ story }) {
  const others = story.headlines.slice(1)
  const seen = new Set([story.headlines[0].source_key])
  const outlets = others.filter((h) => !seen.has(h.source_key) && seen.add(h.source_key))
  const c = story.community || {}
  const shown = c.shown || []
  const e = story.engineers || {}
  return (
    <div className="nx-lines">
      {outlets.length > 0 && (
        <p><span className="nx-tag">More</span>{joined(outlets.map((h) => (
          <a key={h.id} href={h.url} target="_blank" rel="noopener noreferrer">{h.source_label}</a>
        )))}</p>
      )}
      {story.joined?.length > 0 && (
        <p className="nx-dim nx-small">Joined with {story.joined.length} more {story.joined.length === 1 ? 'group' : 'groups'} of headlines by our editor, approved by a person.</p>
      )}
      {story.regrouped && (
        <p className="nx-dim nx-small">Headlines about another event were taken out of this story by our editor, approved by a person.</p>
      )}
      {(shown.length > 0 || c.loose > 0) && (
        <p className="nx-community">
          <span className="nx-tag" title={story.edited_posts ? 'Posts chosen by our editor, approved by a person' : undefined}>Community</span>
          {shown.map((p, i) => (p.kind === 'embed'
            ? <EmbedToggle key={`${p.post_id || p.status_id}-${i}`} ptr={p} />
            : <a key={p.url} className="nx-chip is-link" href={p.url} target="_blank" rel="noopener noreferrer" title={p.title}>{p.platform} ↗</a>))}
          {c.not_shown > 0 && <span className="nx-dim">+{c.not_shown} counted, not shown</span>}
          {c.loose > 0 && <span className="nx-dim">· {c.loose} more posts share some of its words</span>}
        </p>
      )}
      {e.state === 'counted' && story.models.length > 0 && (
        <p>
          <span className="nx-tag">Engineers</span>
          <span className="nx-dim">{story.models.map((m) => m.name).join(', ')} since {shortDate(e.since)}:</span>{' '}
          {(e.positive + e.negative + e.neutral) > 0
            ? <Sides {...e} />
            : <span className="nx-dim">no reports on this board yet</span>}
        </p>
      )}
      {story.two_sides && (
        <div className="nx-two">
          <Report r={story.two_sides.working} side="working" />
          <Report r={story.two_sides.problems} side="problems" />
        </div>
      )}
    </div>
  )
}

/** The story told from its sources: each source's own brief, the repeats
 *  dropped, each part credited to the outlet it came from (judge/news_stories.py
 *  `brief`). Code-joined, never written by a model. */
export function Brief({ story, className = 'nx-brief' }) {
  const parts = story.brief?.length ? story.brief : (story.excerpt ? [{ source: story.lead_source, url: story.lead_url, text: story.excerpt }] : [])
  if (!parts.length) return null
  return (
    <p className={className}>
      {parts.map((p, i) => (
        <span key={i}>
          {p.text}{' '}
          <a className="nx-cite" href={p.url} target="_blank" rel="noopener noreferrer">{p.source}</a>
          {i < parts.length - 1 ? ' ' : ''}
        </span>
      ))}
    </p>
  )
}

/** A story's picture: the feed's own or the article's link-preview picture
 *  (judge/news.py's rules), never drawn here - no picture, no frame. */
export function Pic({ url, lead = false }) {
  const [broken, setBroken] = useState(false)
  if (!url || broken) return null
  return (
    <div className={`nx-pic${lead ? ' is-lead' : ''}`}>
      <img src={url} alt="" loading={lead ? 'eager' : 'lazy'} referrerPolicy="no-referrer" onError={() => setBroken(true)} />
    </div>
  )
}

/** One story cluster. */
export function Cluster({ story, kinds, lead = false }) {
  const first = story.headlines[0]
  return (
    <article className={`nx-cluster${lead ? ' is-lead' : ''}`}>
      {lead && <Pic url={story.image?.url} lead />}
      <div className="nx-cluster-body">
        {!lead && <Pic url={story.image?.url} />}
        <div>
          <p className="nx-byline">
            <a href={first.url} target="_blank" rel="noopener noreferrer">{first.source_label}</a>
            <span className="nx-dim"> · {story.lead_undated ? `first seen ${shortDate(story.first_at)}` : `${shortDate(story.first_at)}, ${clock(story.first_at)}`}</span>
            <Coverage story={story} kinds={kinds} />
          </p>
          <h3 className="nx-head"><Link to={storyPath(story.key)}>{story.title}</Link></h3>
          {story.sources > 1 && <FirstReported story={story} />}
          {story.paragraph ? <EditorParagraph text={story.paragraph} /> : <Brief story={story} />}
        </div>
      </div>
      <Lines story={story} />
    </article>
  )
}

/** FIRST REPORTED BY (2026-12-02, the reference's "broke the news"): the source
 *  whose headline is earliest, and how long before the next source carried it.
 *  Read off the headlines' own times; an undated headline takes no part, and
 *  with fewer than two dated sources nothing is said (rule 6). */
export function firstReported(story) {
  const firstBySource = new Map()
  for (const h of story.headlines) {
    if (h.undated || !h.at) continue
    const seen = firstBySource.get(h.source_key)
    if (!seen || h.at < seen.at) firstBySource.set(h.source_key, h)
  }
  const dated = [...firstBySource.values()].sort((a, b) => a.at.localeCompare(b.at))
  if (dated.length < 2) return null
  const [a, b] = dated
  const hours = (new Date(b.at) - new Date(a.at)) / 3.6e6
  const gap = hours < 1 ? `${b.source_label} within the hour`
    : hours < 48 ? `${Math.round(hours)} h before ${b.source_label}`
      : `${Math.round(hours / 24)} days before ${b.source_label}`
  return { a, b, hours, gap }
}

export function FirstReported({ story }) {
  const f = firstReported(story)
  if (!f) return null
  const { a, hours, gap } = f
  return (
    <p className="nxp-first" title="Among the sources this board reads, by the times their headlines carry.">
      First among the sources we read: <b>{a.source_label}</b>, {hours < 1 ? `with ${gap}` : gap}
    </p>
  )
}

/** The editor's paragraph for a story (judge/news_edition.py): written by an
 *  AI editor, checked by code against the story's own headlines and briefs,
 *  approved by a person. Marked as such wherever it shows. */
export function EditorParagraph({ text, className = 'nx-brief' }) {
  return (
    <p className={`${className} nx-editor`}>
      <span className="nx-editor-tag" title="Written by our AI editor, checked by code against this story's sources, approved by a person">Editor</span>
      {text}
    </p>
  )
}

/** One side of a pair: an evidence-feed report (our checked paraphrase, the
 *  extractor's polarity) or a community post shown as its platform allows. */
function DebateSide({ s }) {
  if (s.kind === 'feed') {
    return (
      <div>
        <p className="nx-debate-model">{s.model_name}</p>
        <Report r={s} side={s.polarity === 'negative' ? 'problems' : 'working'} />
      </div>
    )
  }
  const p = s.pointer || {}
  return (
    <div className="nx-report is-post">
      <span className="nx-report-side">Community post</span>
      <span className="nx-report-src">
        {p.kind === 'embed'
          ? <EmbedToggle ptr={p} label={`${PLATFORM[p.platform] || p.platform} post`} />
          : <a href={p.url} target="_blank" rel="noopener noreferrer">{p.title} <span className="nx-src">{p.platform} ↗</span></a>}
        {s.at && <span className="nx-dim"> · {shortDate(s.at)}</span>}
      </span>
    </div>
  )
}

/** A pair of opposite views the editor chose, under the question it answers. */
export function Debate({ d }) {
  return (
    <article className="nx-debate">
      <h3 className="nx-debate-q">{d.label}</h3>
      <div className="nx-two">
        {d.sides.map((s, i) => <DebateSide key={i} s={s} />)}
      </div>
    </article>
  )
}

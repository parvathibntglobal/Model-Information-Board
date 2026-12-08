import { useEffect, useRef, useState } from 'react'
import { loadEmbeds } from '../board/embeds'
import { currentTheme } from '../theme'
// The report card's polarity edge and marker (2026-12-01) travel with the card.
import '../styles/evidence-overview.css'

/**
 * THE EVIDENCE FEED'S PARTS (2026-10-21, PROPOSED): when a report was posted,
 * how it was filed, and where it came from. Shared by the feed page and
 * Admin -> Feed summaries, so a reviewer sees each cited report exactly as a
 * reader will.
 *
 * NO QUOTE IS EVER RENDERED HERE. The payload carries none (judge/feed/items.py)
 * and nothing in this file would show one if it did: a report is our
 * paraphrase, and its source is a link or the platform's own embed.
 */

const UNITS = [
  ['y', 365 * 24 * 3600],
  ['mo', 30 * 24 * 3600],
  ['w', 7 * 24 * 3600],
  ['d', 24 * 3600],
  ['h', 3600],
  ['m', 60],
]

/** "5h ago", "1d ago", "3w ago". A future time (clock skew) reads "just now". */
export function relTime(iso, now = Date.now()) {
  const s = Math.floor((now - new Date(iso).getTime()) / 1000)
  if (!Number.isFinite(s) || s < 60) return 'just now'
  for (const [u, n] of UNITS) if (s >= n) return `${Math.floor(s / n)}${u} ago`
  return 'just now'
}

const exact = (iso) => new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC', timeZoneName: 'short',
})

/**
 * WHEN IT WAS POSTED - by its author, not when we collected it. A report with
 * no recorded date says so; it never borrows one (rule 6).
 */
export function Posted({ at }) {
  if (!at) return <span className="ev-when ev-dim">date not recorded</span>
  return <time className="ev-when" dateTime={at} title={`Posted ${exact(at)}`}>{relTime(at)}</time>
}

// THE WORD AND A SHAPE, NOT JUST THE COLOUR (2026-12-01): the diverging pair
// (--div-pos blue, --div-neg red, --div-mid gray), not the green/red that
// red-green colour-blind readers lose; the shape (up, down, both, level)
// carries the side again. `both` said it worked and that it failed: "mixed".
const POL = {
  positive: ['positive', '▲'],
  negative: ['negative', '▼'],
  both: ['mixed', '◆'],
  neutral: ['neutral', '●'],
}

export function PolarityChip({ polarity }) {
  const [word, mark] = POL[polarity] || ['unlabelled', '○']
  return <span className={`ev-polw ev-polw-${POL[polarity] ? polarity : 'none'}`}><span aria-hidden="true">{mark}</span>{word}</span>
}

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

/**
 * The platform's own markup, built from the post's IDS ALONE and only for ids
 * of the expected shape - anything else draws nothing. Our API sends no URL
 * (2026-10-23, #558 second review): a Reddit permalink names the community and
 * carries the title's words in its slug, an X URL the author's handle. So the
 * address is rebuilt here without them, in the forms each platform resolves:
 *   Reddit  /comments/<post>/ (comment: /comments/<post>/_/<comment>/) - Reddit
 *           redirects these to the full permalink; its embed script reads the
 *           link's path
 *   X       /i/status/<id> - X's widget script takes the status id from the
 *           `/status/<id>` in the link, whatever precedes it
 * The platform's script turns the blockquote into the post and shows its title,
 * author and community itself. The blog's `embedBlock` (web/src/board/views.js)
 * still rebuilds those from its reviewed drafts, which is a different payload.
 * Exported for the News page's community posts (routes/NewsStoryGroup.jsx),
 * which receive the same id-only shape from judge/news_stories.py `pointer`.
 *
 * THE SHORT REDDIT FORM DREW A BLANK BOX on the News page (anooj, 2026-12-08),
 * so News pointers now also carry `url`, the post's full address, added when
 * the page is served and never stored (judge/news_stories.py
 * `with_reddit_addresses`; the Industry stories did the same in #705). It is
 * used only when it is the full address of this very post id; anything else
 * falls back to the short form.
 */
const REDDIT_FULL = /^https:\/\/www\.reddit\.com\/r\/\w+\/comments\/([a-z0-9]+)\/[\w%./-]*$/i

export function embedMarkup(s) {
  if (s.platform === 'reddit') {
    const post = String(s.post_id || '')
    const comment = s.comment_id == null ? '' : String(s.comment_id)
    if (!/^[a-z0-9]+$/i.test(post) || (comment && !/^[a-z0-9]+$/i.test(comment))) return ''
    const full = !comment && String(s.url || '').match(REDDIT_FULL)
    const u = full && full[1].toLowerCase() === post.toLowerCase()
      ? s.url
      : `https://www.reddit.com/comments/${post}/${comment ? `_/${comment}/` : ''}`
    return `<blockquote class="reddit-embed-bq" style="height:316px"><a href="${esc(u)}">View this post on Reddit</a></blockquote>`
  }
  if (s.platform === 'x') {
    const id = String(s.status_id || '')
    if (!/^\d+$/.test(id)) return ''
    // In the site's theme when the post is drawn (2026-10-28).
    return `<blockquote class="twitter-tweet" data-theme="${currentTheme()}" data-dnt="true"><a href="https://twitter.com/i/status/${esc(id)}">View this post on X</a></blockquote>`
  }
  return ''
}

/** Loaded only when asked: an embed fetches the platform's script and the post. */
function Embed({ source }) {
  const ref = useRef(null)
  const markup = embedMarkup(source)
  useEffect(() => { if (ref.current && markup) loadEmbeds(ref.current) }, [markup])
  if (!markup) return <span className="ev-dim">The original post can&apos;t be embedded.</span>
  // eslint-disable-next-line react/no-danger -- built above from validated fields, every value escaped
  return <div ref={ref} className="ev-embed" dangerouslySetInnerHTML={{ __html: markup }} />
}

const PLATFORM_NAME = { reddit: 'Reddit', x: 'X' }

/** Where the report came from, below its text. */
export function SourceLine({ source }) {
  const [open, setOpen] = useState(false)
  if (!source) return null
  if (source.kind === 'link') {
    return (
      <div className="ev-source">
        <a href={source.url} target="_blank" rel="noopener noreferrer">Read the original on {source.platform} ↗</a>
        {source.acknowledgement && <span className="ev-ack">{source.acknowledgement}</span>}
      </div>
    )
  }
  if (source.kind === 'embed') {
    const name = PLATFORM_NAME[source.platform] || source.platform
    return (
      <div className="ev-source">
        {open
          ? <Embed source={source} />
          : <button type="button" className="btn btn-ghost ev-show" onClick={() => setOpen(true)}>Show the original post on {name}</button>}
      </div>
    )
  }
  if (source.kind === 'pending') {
    return <div className="ev-source ev-dim">{source.platform}: original post not resolved yet</div>
  }
  if (source.kind === 'unavailable') {
    return (
      <div className="ev-source ev-dim">
        {source.platform}: {source.reason === 'no_link'
          ? 'no link recorded'
          : "the original post can't be embedded (deleted, removed or a link post)"}
      </div>
    )
  }
  if (source.kind === 'withheld') return <div className="ev-source ev-dim">From a source this feed does not show</div>
  return null
}

/**
 * One report: how it reads (an edge in its side's colour, and the word), where
 * and when it was posted, our paraphrase, the topics it was filed under, and
 * its source. `onTag`, when given, makes each topic open its own reports.
 */
export function Report({ item, id, onTag }) {
  const where = item.source?.kind === 'withheld' ? null : PLATFORM_NAME[item.source?.platform] || item.source?.platform
  return (
    <article className={`ev-item ev-edge-${POL[item.polarity] ? item.polarity : 'none'}`} id={id}>
      <div className="ev-meta">
        <PolarityChip polarity={item.polarity} />
        {where && <span className="ev-where">{where}</span>}
        <Posted at={item.posted_at} />
      </div>
      {item.paraphrase
        ? <p className="ev-text">{item.paraphrase}</p>
        : <p className="ev-text ev-dim">Not written up yet. The source is below.</p>}
      {(item.tags || []).length > 0 && (
        <div className="ev-tags">
          {item.tags.map((t) => (onTag ? (
            <button key={`${t.section}:${t.slug}`} type="button" className="ev-tag ev-tag-btn"
                    onClick={() => onTag(t)} title={`Every report on ${t.name || t.slug}`}>{t.name || t.slug}</button>
          ) : (
            <span key={`${t.section}:${t.slug}`} className="ev-tag">{t.name || t.slug}</span>
          )))}
        </div>
      )}
      <SourceLine source={item.source} />
    </article>
  )
}

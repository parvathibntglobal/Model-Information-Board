import { Link } from 'react-router-dom'
import { evidencePath, modelPagePath } from '../catalog/format'
import { KIND_ORDER, kindOf } from './paper'
import { ReportPicture, reportPath } from './reports'
import { KitePulseTag } from '../components/KitePulseNote'
import { Brief, Coverage, EditorParagraph, FirstReported, Lines, Pic, Sides, clock, shortDate, storyPath } from './stories'

/**
 * THE NEWS HUB'S PIECES IN THE DESIGN LIBRARY'S TEMPLATE (T13,
 * templates/batch-06/news/index.html; feat/design-phase-01). Only /ai-news
 * uses this file. news/paper.jsx, news/stories.jsx and news/reports.jsx keep
 * their own markup, because pages outside the library's scope (the Models hub,
 * Community trends) still render them; the pieces nested inside a story here
 * (its outlets, community posts, engineer counts, two sides) are theirs,
 * reused as they are.
 *
 * Every figure is the count the page already printed, beside its denominator
 * (rules 3 and 7). The template's "drawn, not photographed" note is not used:
 * headlines carry their publisher's link-preview picture and Analysis carries
 * credited photographs.
 */

/** A kind of source in a fixed series colour (the library's categorical
 *  palette, by position: never re-cycled; "other" is the neutral ninth). */
export const KIND_COLOUR = {
  vendor: 'var(--series-1)',
  press: 'var(--series-4)',
  newsletter: 'var(--series-2)',
  release: 'var(--series-3)',
  other: 'var(--series-9)',
}

const pct = (n, of) => (of ? Math.round((100 * n) / of) : 0)
export const headlinePath = (h) => `/news/${encodeURIComponent(h.slug || h.id)}`

function countKinds(headlines) {
  const counts = Object.fromEntries(KIND_ORDER.map((k) => [k, 0]))
  for (const h of headlines) counts[kindOf(h)] += 1
  return counts
}

/** Fig. 1: the window's headlines by the kind of source that carried them,
 *  each counted once; the key carries every count, so identity is never
 *  colour alone. */
export function WhoFigure({ headlines, kinds, days, sources }) {
  const counts = countKinds(headlines)
  const total = headlines.length
  if (!total) return null
  const shown = KIND_ORDER.filter((k) => counts[k] > 0)
  const label = (k) => kinds[k] || 'Other'
  const say = (k) => `${label(k)}: ${counts[k]} of ${total} headlines (${pct(counts[k], total)}%)`
  const window = days === 1 ? 'last 24 hours' : `last ${days} days`
  return (
    <figure className="tpl-fig tpl-who">
      <p className="tpl-figlabel"><b>Fig. 1</b>Who&apos;s reporting: the {total} headlines of the {window}, by kind of source</p>
      <div className="tpl-whobar" role="img" aria-label={shown.map(say).join('; ')}>
        {shown.map((k) => (
          <span key={k} className="tpl-whobar__seg" title={say(k)}
                style={{ '--_c': KIND_COLOUR[k], flexGrow: counts[k] }} />
        ))}
      </div>
      <ul className="tpl-wk__keys">
        {shown.map((k) => (
          <li key={k}>
            <span className="tpl-wk__key" style={{ '--_c': KIND_COLOUR[k] }} aria-hidden="true" />
            {label(k)} <b>{counts[k]}</b> <small>{pct(counts[k], total)}%</small>
          </li>
        ))}
      </ul>
      <figcaption className="tpl-caption">
        Each headline counted once, by the kind of source that carried it; {sources} sources had a headline in this
        window. Colour marks the kind of source only.
      </figcaption>
    </figure>
  )
}

/** One Analysis report, as the template's card: picture with its credit,
 *  desk and date, headline, standfirst, length and sources. */
export function AnalysisCard({ r, label }) {
  return (
    <article className="tpl-ancard">
      <ReportPicture pic={r.picture} label={label} lead />
      <p className="tpl-ancard__k">
        <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat">{r.follows ? 'Follow-up' : 'Analysis'}</span>
        <span>{shortDate(r.approved_at || r.report_date)}</span>
      </p>
      <h3 className="tpl-ancard__t"><Link to={reportPath(r.slug)}>{r.headline}</Link></h3>
      <p className="tpl-ancard__d">{r.standfirst}</p>
      <KitePulseTag piece={r} />
      <p className="tpl-ancard__m">{r.words.toLocaleString()} words · {r.sources.length} sources</p>
    </article>
  )
}

/** A report past the picture cards: the template's plain list item. */
export function AnalysisItem({ r }) {
  return (
    <li>
      <Link to={reportPath(r.slug)}>{r.headline}</Link>
      <KitePulseTag piece={r} />
      <small>
        {r.follows ? 'Follow-up' : 'Analysis'} · {shortDate(r.approved_at || r.report_date)} · {r.words.toLocaleString()} words · {r.sources.length} sources
      </small>
    </li>
  )
}

/** The kicker over a story: its first source, when, and its coverage strip. */
function StoryKicker({ story, kinds, className }) {
  const first = story.headlines[0]
  return (
    <p className={className}>
      <a href={first.url} target="_blank" rel="noopener noreferrer">{first.source_label}</a>
      <span> · {story.lead_undated ? `first seen ${shortDate(story.first_at)}` : `${shortDate(story.first_at)}, ${clock(story.first_at)}`}</span>
      <Coverage story={story} kinds={kinds} />
    </p>
  )
}

/** A story carried by two or more sources. The first is the template's lead,
 *  with its picture; the rest are list items. Each keeps the story told from
 *  its sources' briefs (or the editor's approved paragraph) and the lines
 *  under it: outlets, community posts, engineer counts, two sides. */
export function StoryLead({ story, kinds }) {
  return (
    <article className="tpl-nlead mb-story">
      <Pic url={story.image?.url} lead />
      <StoryKicker story={story} kinds={kinds} className="tpl-nlead__k mb-kicker" />
      <h3 className="tpl-nlead__t"><Link to={storyPath(story.key)}>{story.title}</Link></h3>
      <FirstReported story={story} />
      {story.paragraph ? <EditorParagraph text={story.paragraph} className="mb-brief" /> : <Brief story={story} className="mb-brief" />}
      <Lines story={story} />
    </article>
  )
}

export function StoryItem({ story, kinds }) {
  return (
    <li className="mb-story">
      <StoryKicker story={story} kinds={kinds} className="mb-kicker" />
      <Link to={storyPath(story.key)}>{story.title}</Link>
      <FirstReported story={story} />
      {story.paragraph ? <EditorParagraph text={story.paragraph} className="mb-brief" /> : <Brief story={story} className="mb-brief" />}
      <Lines story={story} />
    </li>
  )
}

/** Latest narrowed to one kind of source: the template's pill group. The
 *  counts are over the whole river, so a chip says what it holds first. */
export function KindChips({ headlines, kinds, value, onChange }) {
  const counts = countKinds(headlines)
  return (
    <div className="mib-chip-group tpl-npills" role="group" aria-label="Show headlines from">
      <button type="button" className="mib-chip mib-chip--sm" aria-pressed={!value} onClick={() => onChange(null)}>
        All {headlines.length}
      </button>
      {KIND_ORDER.filter((k) => counts[k] > 0).map((k) => (
        <button key={k} type="button" className="mib-chip mib-chip--sm" aria-pressed={value === k}
                onClick={() => onChange(value === k ? null : k)}>
          {kinds[k] || 'Other'} {counts[k]}
        </button>
      ))}
    </div>
  )
}

/** The newest headline, with its picture and brief. */
export function LatestTop({ h }) {
  return (
    <article className="tpl-nlead mb-story">
      <Pic url={h.image_url} lead />
      <p className="tpl-nlead__k mb-kicker">
        <a href={h.url} target="_blank" rel="noopener noreferrer">{h.source_label}</a>
        <span> · {h.undated ? 'undated' : `${shortDate(h.at)}, ${clock(h.at)}`}</span>
      </p>
      <h3 className="tpl-nlead__t"><Link to={headlinePath(h)}>{h.title}</Link></h3>
      {h.paragraph
        ? <EditorParagraph text={h.paragraph} className="mb-brief" />
        : h.summary && <p className="mb-brief">{h.summary}</p>}
    </article>
  )
}

/** One headline in the river: kind and source, headline, time. */
export function LatestItem({ h, kinds }) {
  const k = kindOf(h)
  return (
    <li>
      <span className="tpl-nlatest__k" style={{ '--_c': KIND_COLOUR[k] }}>{kinds[k] || 'Other'} · {h.source_label}</span>
      <Link to={headlinePath(h)}>{h.title}</Link>
      <time dateTime={h.at}>{h.undated ? 'undated' : `${shortDate(h.at)}, ${clock(h.at)}`}</time>
      {h.sources > 1 && <Link className="mb-in-story" to={storyPath(h.storyKey)}>In a story with {h.sources} sources</Link>}
    </li>
  )
}

/** BLINDSPOTS: what one side carries and the other does not
 *  (judge/news_stories.py `blindspots`). The words and populations are those
 *  of news/paper.jsx's Blindspots, in the library's parts. */
export function BlindspotsDesign({ spots, days }) {
  const window = days === 1 ? 'today' : `in the last ${days} days`
  const eng = spots.engineers || []
  const labs = spots.labs_only || []
  const unreadable = spots.unreadable || []
  return (
    <div className="mb-spots">
      <div>
        <h3 className="tpl-h3">Engineers are talking. No headline names it in full.</h3>
        <p className="tpl-dek">
          Models with at least {spots.min_reports} engineer reports on this board {window} whose full name no headline {window} uses,
          most reported first.
        </p>
        {eng.length ? (
          <ol className="tpl-nlist">
            {eng.map((m) => (
              <li key={m.id}>
                {m.has_page ? <Link to={modelPagePath(m.id)}>{m.name}</Link> : <span>{m.name}</span>}
                <Sides {...m.reports} />
                <small><Link to={evidencePath(m.id)}>Read the reports →</Link></small>
              </li>
            ))}
          </ol>
        ) : <p className="tpl-nores__p">Every model with {spots.min_reports}+ reports {window} is named in full by a headline.</p>}
        <p className="tpl-caption">
          {spots.engineers_total} of the {spots.models_over_min} models with {spots.min_reports}+ reports ({spots.models_reported} models
          had any) are named in full by no headline{eng.length < spots.engineers_total ? `; the first ${eng.length} are listed` : ''}. A
          headline names a model when the model&rsquo;s full name, with its version number, appears in its headline or brief. A
          shortened name, another version of the model, or a story about a company does not count.
          {unreadable.length ? <> Not checked, because their names carry no version number to match: {unreadable.map((m) => m.name).join(', ')}.</> : null}
        </p>
      </div>
      <div>
        <h3 className="tpl-h3">Only the labs said it</h3>
        <p className="tpl-dek">Posts from AI labs and vendors that no news site and no writer carried {window}, newest first.</p>
        {labs.length ? (
          <ol className="tpl-nlist">
            {labs.map((s) => (
              <li key={s.key}>
                <Link to={storyPath(s.key)}>{s.title}</Link>
                <small>{s.lead_source} · {shortDate(s.first_at)}</small>
              </li>
            ))}
          </ol>
        ) : <p className="tpl-nores__p">Every announcement {window} was also carried by a news site or a writer.</p>}
        <p className="tpl-caption">
          {spots.labs_only_total} of the {spots.stories_total} stories {window} came only from a lab or vendor, as this page
          groups stories{labs.length < spots.labs_only_total ? `; the newest ${labs.length} are listed` : ''}. When a news
          site&rsquo;s article about the same event is not grouped with the lab&rsquo;s post, the post is listed here although
          the press carried it. Release notes on their own are not counted here.
        </p>
      </div>
    </div>
  )
}

import { Link } from 'react-router-dom'
import { ago, full } from './parts'

/**
 * THE PUBLIC NEWS PAGE'S PARTS (2026-11-29, feat/data-representation): one
 * story's coverage, engineer reports and community counts, as the API sends
 * them (judge/news_stories.py). Every figure on screen is a count from the
 * payload, beside what it counts (rules 3 and 7). Nothing here is computed but
 * a bar's width, which is the count it stands beside.
 */

export const KIND_ORDER = ['vendor', 'press', 'newsletter', 'release', 'other']

export const storyPath = (key) => `/ai-news/${encodeURIComponent(key)}`

/** Sources by kind as one stacked bar, each segment labelled with its count. */
export function CoverageBar({ story, kinds, compact = false }) {
  const parts = KIND_ORDER.map((k) => [k, story.coverage?.[k] || 0]).filter(([, n]) => n > 0)
  const total = parts.reduce((s, [, n]) => s + n, 0)
  if (!total) return null
  return (
    <div className={`nsg-coverage${compact ? ' is-compact' : ''}`}>
      <div className="nsg-bar" role="img"
           aria-label={`${total} ${total === 1 ? 'source' : 'sources'}: ${parts.map(([k, n]) => `${n} ${kinds?.[k] || k}`).join(', ')}`}>
        {parts.map(([k, n]) => (
          <span key={k} className={`nsg-seg nsg-k-${k}`} style={{ flexGrow: n }} title={`${kinds?.[k] || k}: ${n}`} />
        ))}
      </div>
      <ul className="nsg-legend">
        {parts.map(([k, n]) => (
          <li key={k}><span className={`nsg-dot nsg-k-${k}`} aria-hidden="true" />{kinds?.[k] || k} <b>{n}</b></li>
        ))}
      </ul>
    </div>
  )
}

/** Working / problems / neutral reports as a bar with its three counts. */
export function ReportsBar({ positive = 0, negative = 0, neutral = 0, label }) {
  const total = positive + negative + neutral
  return (
    <div className="nsg-reports">
      {label && <span className="nsg-reports-label">{label}</span>}
      {total > 0 && (
        <div className="nsg-bar nsg-bar-thin" role="img"
             aria-label={`${positive} working, ${negative} problems, ${neutral} neutral`}>
          {positive > 0 && <span className="nsg-seg nsg-pos" style={{ flexGrow: positive }} />}
          {negative > 0 && <span className="nsg-seg nsg-neg" style={{ flexGrow: negative }} />}
          {neutral > 0 && <span className="nsg-seg nsg-neu" style={{ flexGrow: neutral }} />}
        </div>
      )}
      <span className="nsg-reports-counts">
        <span className="nsg-pos-t">{positive} working</span> · <span className="nsg-neg-t">{negative} problems</span> · {neutral} neutral
      </span>
    </div>
  )
}

/** What engineers on the board reported about the models a story names - or
 *  why there is nothing to say (rule 4: "names no model we track" is not
 *  "no reports"). */
export function EngineersLine({ story }) {
  const e = story.engineers || {}
  if (e.state === 'no_tracked_model') {
    return <p className="nsg-line nsg-dim">Engineer reports: this story names no model we track.</p>
  }
  const total = (e.positive || 0) + (e.negative || 0) + (e.neutral || 0)
  if (total === 0) {
    return (
      <p className="nsg-line nsg-blind">
        <b>Blindspot:</b> no engineer has reported on {story.models.map((m) => m.name).join(', ')} on this board since this story broke ({ago(e.since)}).
      </p>
    )
  }
  return <ReportsBar {...e} label={`Engineer reports since it broke (${ago(e.since)})`} />
}

/** How many AI Watch / AI in Industries posts discuss the story, in the
 *  payload's three tiers, each said as what it is. */
export function CommunityLine({ story }) {
  const c = story.community || {}
  const single = (story.headlines?.length || 0) < 2
  const bits = []
  if (c.about) bits.push(<span key="a"><b>{c.about}</b> community {c.about === 1 ? 'post discusses' : 'posts discuss'} it</span>)
  if (c.loose) bits.push(<span key="l">{c.loose} more share some of its words</span>)
  if (c.naming_model) bits.push(<span key="n">{c.naming_model} named {story.models.find((m) => m.id === c.naming_model_id)?.name || 'its model'} that week</span>)
  if (!bits.length) {
    return (
      <p className="nsg-line nsg-dim">
        {single
          ? 'Community posts: matched only for stories two or more headlines carried.'
          : 'Community posts: none matched in the days around it.'}
      </p>
    )
  }
  return <p className="nsg-line">{bits.reduce((acc, b, i) => (i ? [...acc, ' · ', b] : [b]), [])}</p>
}

/** One story as a card on the News page. */
export function StoryCard({ story, kinds, lead = false }) {
  const first = story.headlines[0]
  return (
    <article className={`nsg-card${lead ? ' is-lead' : ''}`}>
      <p className="nsg-meta">
        <span>{story.sources} {story.sources === 1 ? 'source' : 'sources'}</span>
        <span aria-hidden="true">·</span>
        <time dateTime={story.first_at} title={full(story.first_at)}>
          {story.lead_undated ? `first seen ${ago(story.first_at)}` : `first reported ${ago(story.first_at)}`}
        </time>
        <span aria-hidden="true">·</span>
        <span>by {first.source_label}</span>
      </p>
      <h3 className="nsg-title"><Link to={storyPath(story.key)}>{story.title}</Link></h3>
      <CoverageBar story={story} kinds={kinds} compact={!lead} />
      {story.models.length > 0 && (
        <p className="nsg-models">
          Names: {story.models.map((m) => m.name).join(', ')}
        </p>
      )}
      <EngineersLine story={story} />
      <CommunityLine story={story} />
    </article>
  )
}

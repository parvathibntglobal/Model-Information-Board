import { useState } from 'react'
import { Link } from 'react-router-dom'
import { evidencePath, modelPagePath } from '../catalog/format'
import { Sides, shortDate } from './stories'

/**
 * THE NEWS PAGE'S SUB-DIVISIONS, ON THE REFERENCE LAYOUT'S IDEA (2026-12-02, anooj:
 * "try to find more sub divisions like ground.news, not exactly the same but
 * using the same philosophy"). The reference shows who covered a story and who
 * did not. This board's sides are not political: they are the KINDS OF SOURCE
 * that carry AI news (news sites, AI labs & vendors, writers & newsletters,
 * release notes) and the ENGINEERS who report on models here.
 *
 *   WhoReporting   the window's headlines by the kind of source that carried
 *                  them - the reference's coverage bar, for the whole page
 *   KindFilter     Latest narrowed to one kind - its per-story Left / Center /
 *                  Right tabs, applied to the river
 *   Blindspots     what one side carries and the other does not: models
 *                  engineers report on that no headline names, and stories
 *                  only the labs announced
 *
 * Every figure is a count the page states with its denominator (rules 3, 7).
 */

/** The kinds in a FIXED order (dataviz: categorical hues by position, never
 *  re-cycled); "other" is neutral, last. */
export const KIND_ORDER = ['press', 'vendor', 'newsletter', 'release', 'other']

export function kindOf(h) {
  return KIND_ORDER.includes(h.kind) ? h.kind : 'other'
}

const pct = (n, of) => (of ? Math.round((100 * n) / of) : 0)

/** The reference's coverage bar, for the page: each headline counted once, by
 *  the kind of its source. A part-of-whole bar with a legend that carries the
 *  counts, so identity is never colour alone; hover or focus a segment for
 *  its share. */
export function WhoReporting({ headlines, kinds, days, sources }) {
  const [tip, setTip] = useState(null)
  const counts = Object.fromEntries(KIND_ORDER.map((k) => [k, 0]))
  for (const h of headlines) counts[kindOf(h)] += 1
  const total = headlines.length
  const shown = KIND_ORDER.filter((k) => counts[k] > 0)
  if (!total) return null
  const label = (k) => kinds[k] || 'Other'
  const say = (k) => `${label(k)}: ${counts[k]} of ${total} headlines (${pct(counts[k], total)}%)`
  return (
    <section className="nxp-who" aria-labelledby="nxp-who-h">
      <div className="nxp-who-head">
        <b id="nxp-who-h">Who&apos;s reporting</b>
        <span>
          the {total} headlines of the {days === 1 ? 'day' : `last ${days} days`}, from {sources} sources,
          each counted once by the kind of source that carried it
        </span>
      </div>
      <div className="nxp-who-bar" role="img" aria-label={shown.map(say).join('; ')}>
        {shown.map((k) => (
          <i key={k} className={`nx-k-${k}`} style={{ flexGrow: counts[k] }} tabIndex={0}
             aria-label={say(k)}
             onMouseEnter={(e) => setTip({ k, x: e.clientX, y: e.clientY })}
             onMouseMove={(e) => setTip({ k, x: e.clientX, y: e.clientY })}
             onMouseLeave={() => setTip(null)}
             onFocus={(e) => { const r = e.target.getBoundingClientRect(); setTip({ k, x: r.left + r.width / 2, y: r.top }) }}
             onBlur={() => setTip(null)} />
        ))}
      </div>
      <ul className="nxp-who-key">
        {shown.map((k) => (
          <li key={k}><i className={`nx-k-${k}`} aria-hidden="true" />{label(k)} <b>{counts[k]}</b> <span>({pct(counts[k], total)}%)</span></li>
        ))}
      </ul>
      {tip && <span className="nxp-tip" style={{ left: tip.x + 12, top: tip.y - 34 }} role="presentation">{say(tip.k)}</span>}
    </section>
  )
}

/** Latest narrowed to one kind of source. `counts` are over the whole river,
 *  so a chip says how many it holds before it is pressed. */
export function KindFilter({ headlines, kinds, value, onChange }) {
  const counts = Object.fromEntries(KIND_ORDER.map((k) => [k, 0]))
  for (const h of headlines) counts[kindOf(h)] += 1
  return (
    <div className="nxp-kinds" role="group" aria-label="Show headlines from">
      <button type="button" className={value ? '' : 'on'} aria-pressed={!value} onClick={() => onChange(null)}>
        All <span>{headlines.length}</span>
      </button>
      {KIND_ORDER.filter((k) => counts[k] > 0).map((k) => (
        <button key={k} type="button" className={value === k ? 'on' : ''} aria-pressed={value === k}
                onClick={() => onChange(value === k ? null : k)}>
          <i className={`nx-k-${k}`} aria-hidden="true" />{kinds[k] || 'Other'} <span>{counts[k]}</span>
        </button>
      ))}
    </div>
  )
}

/** BLINDSPOTS: what one side carries and the other does not
 *  (judge/news_stories.py `blindspots`). Two lists, each with its population. */
export function Blindspots({ spots, days }) {
  if (!spots) return null
  const window = days === 1 ? 'today' : `in the last ${days} days`
  const eng = spots.engineers || []
  const labs = spots.labs_only || []
  const unreadable = spots.unreadable || []
  if (!eng.length && !labs.length) return null
  return (
    <div className="nxp-spots">
      <div className="nxp-spot">
        <h3>Engineers are talking. No headline names it in full.</h3>
        <p>
          Models with at least {spots.min_reports} engineer reports on this board {window} whose full name no headline {window} uses,
          most reported first.
        </p>
        {eng.length ? (
          <ol>
            {eng.map((m) => (
              <li key={m.id}>
                {m.has_page
                  ? <Link className="nxp-spot-name" to={modelPagePath(m.id)}>{m.name}</Link>
                  : <span className="nxp-spot-name">{m.name}</span>}
                <Sides {...m.reports} />
                <Link className="nxp-spot-meta" to={evidencePath(m.id)}>Read the reports →</Link>
              </li>
            ))}
          </ol>
        ) : <p className="nxp-spot-meta">Every model with {spots.min_reports}+ reports {window} is named in full by a headline.</p>}
        <p className="nxp-spot-foot">
          {spots.engineers_total} of the {spots.models_over_min} models with {spots.min_reports}+ reports ({spots.models_reported} models
          had any) are named in full by no headline{eng.length < spots.engineers_total ? `; the first ${eng.length} are listed` : ''}. A
          headline names a model when the model&rsquo;s full name, with its version number, appears in its headline or brief. A
          shortened name, another version of the model, or a story about a company does not count.
          {unreadable.length ? (
            <> Not checked, because their names carry no version number to match: {unreadable.map((m) => m.name).join(', ')}.</>
          ) : null}
        </p>
      </div>
      <div className="nxp-spot">
        <h3>Only the labs said it</h3>
        <p>Posts from AI labs and vendors that no news site and no writer carried {window}, newest first.</p>
        {labs.length ? (
          <ol>
            {labs.map((s) => (
              <li key={s.key}>
                <Link className="nxp-spot-name" to={`/ai-news/${encodeURIComponent(s.key)}`}>{s.title}</Link>
                <span className="nxp-spot-meta">{s.lead_source} · {shortDate(s.first_at)}</span>
              </li>
            ))}
          </ol>
        ) : <p className="nxp-spot-meta">Every announcement {window} was also carried by a news site or a writer.</p>}
        <p className="nxp-spot-foot">
          {spots.labs_only_total} of the {spots.stories_total} stories {window} came only from a lab or vendor, as this page
          groups stories{labs.length < spots.labs_only_total ? `; the newest ${labs.length} are listed` : ''}. When a news
          site&rsquo;s article about the same event is not grouped with the lab&rsquo;s post, the post is listed here although
          the press carried it. Release notes on their own are not counted here.
        </p>
      </div>
    </div>
  )
}

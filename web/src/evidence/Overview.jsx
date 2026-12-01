import { useState } from 'react'

/**
 * ONE MODEL'S FEED AT A GLANCE (2026-12-01, anooj: "people should trust the
 * feed from taking a glance on it", and a reader looking for coding reports
 * should find them). Drawn from GET /feed/overview (judge/feed/items.py
 * `overview`): every figure is a count over the reports the list below shows,
 * and every mark that can be followed opens exactly those reports.
 *
 * COLOUR, by the dataviz method (validated 2026-12-01):
 *   polarity   a DIVERGING pair, --div-neg / --div-mid / --div-pos (red, gray,
 *              blue), never the site's green/red badge pair, which is the pair
 *              red-green colour-blind readers lose. Every bar carries its counts
 *              as text, so colour is never the only channel.
 *   platforms  a bar list in one neutral ink (#704 review): the series blue
 *              read as "positive" beside the polarity bars, and the legend
 *              already names each platform.
 *   text       in text inks; the shape or swatch beside a word carries its
 *              colour (#704 review: the coloured words fell under 4.5:1).
 * Marks: 2px gaps between segments, columns at most 24px with a rounded top
 * and square base, hover on every mark.
 */

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`
// A topic says whether it is a job or a capability: "Coding" can be both (2026-12-01).
const KIND = { best_for: 'job', capability: 'capability', metric: 'metric' }
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : null)

/** Negative | neutral | positive, each segment its share of the reports, with 2px surface gaps. */
export function SplitBar({ split, total, height = 10 }) {
  const parts = [
    ['negative', split.negative - split.both, 'neg'],
    ['said both', split.both, 'both'],
    ['neutral', split.neutral, 'mid'],
    ['positive', split.positive - split.both, 'pos'],
  ].filter(([, n]) => n > 0)
  if (!total || !parts.length) return <div className="ev-bar ev-bar-empty" style={{ height }} />
  return (
    <div className="ev-bar" style={{ height }} role="img"
         aria-label={`${split.negative} negative, ${split.neutral} neutral, ${split.positive} positive${split.both ? `, ${split.both} of them said both` : ''}`}>
      {parts.map(([label, n, cls]) => (
        <i key={label} className={`ev-seg ev-seg-${cls}`} style={{ flexGrow: n }} title={`${n} ${label}`} />
      ))}
    </div>
  )
}

/** The words under a split bar: the counts the bar is drawn from. */
export function SplitWords({ split }) {
  return (
    <span className="ev-splitw">
      <span><i className="ev-key ev-seg-neg" aria-hidden="true" />{split.negative} negative</span>
      <span><i className="ev-key ev-seg-mid" aria-hidden="true" />{split.neutral} neutral</span>
      <span><i className="ev-key ev-seg-pos" aria-hidden="true" />{split.positive} positive</span>
    </span>
  )
}

/** Reports per week: columns <= 24px, rounded tops, square base; weeks before the first report are left off. */
function WeekBars({ weeks }) {
  const [hover, setHover] = useState(null)
  const first = weeks.findIndex((w) => w.reports > 0)
  const shown = first < 0 ? [] : weeks.slice(first)
  if (!shown.length) return <span className="ev-dim">no dated reports</span>
  const top = Math.max(...shown.map((w) => w.reports))
  const W = 220, H = 44, gap = 2
  const bw = W / shown.length
  const cw = Math.min(24, bw - gap)
  const r = Math.min(3, cw / 2)
  const h = hover == null ? null : shown[hover]
  return (
    <div className="ev-weeks">
      <svg viewBox={`0 0 ${W} ${H}`} className="ev-weeks-svg" role="img"
           aria-label={`Reports per week, ${shown.length} weeks: ${shown.map((w) => w.reports).join(', ')}`}
           onMouseLeave={() => setHover(null)}>
        {shown.map((w, i) => {
          const bh = w.reports ? Math.max(2, (w.reports / top) * (H - 2)) : 0
          const x = i * bw + (bw - cw) / 2
          const y = H - bh
          return (
            <g key={w.week}>
              {/* a hit target the full column tall, so a short week is easy to point at */}
              <rect x={i * bw} y={0} width={bw} height={H} fill="transparent" onMouseEnter={() => setHover(i)} />
              {bh > 0 && (
                <path className={`ev-col${hover === i ? ' on' : ''}`} pointerEvents="none"
                      d={`M${x},${H} L${x},${y + r} Q${x},${y} ${x + r},${y} L${x + cw - r},${y} Q${x + cw},${y} ${x + cw},${y + r} L${x + cw},${H} Z`} />
              )}
            </g>
          )
        })}
      </svg>
      <span className="ev-weeks-read">
        {h ? <>week of {fmtDay(h.week)}: <b>{plural(h.reports, 'report')}</b></>
          : <>busiest week: <b>{plural(top, 'report')}</b></>}
      </span>
    </div>
  )
}

/**
 * Reports per platform, as a bar list in ONE ink (#704 review, point 4): a
 * stacked bar in the series colours put the first platform in the same blue
 * as "positive" one card over, and needed a hue per platform the legend
 * already names. Magnitude per named row is a bar list's job. Past the sixth,
 * platforms fold into "Other".
 */
function SourceMix({ platforms, total }) {
  const MAX = 6
  const main = platforms.slice(0, platforms.length > MAX ? MAX - 1 : MAX)
  const rest = platforms.slice(main.length)
  const rows = rest.length
    ? [...main, { source: 'other', name: `Other (${rest.length})`, reports: rest.reduce((n, p) => n + p.reports, 0),
      listed_without_text: rest.reduce((n, p) => n + p.listed_without_text, 0) }]
    : main
  const top = Math.max(1, ...rows.map((p) => p.reports))
  return (
    <div className="ev-mix">
      <ul className="ev-mix-rows">
        {rows.map((p) => (
          <li key={p.source} title={`${p.name}: ${plural(p.reports, 'report')}`}>
            <span className="ev-mix-name">{p.name}</span>
            <span className="ev-mix-track"><i style={{ width: `${(100 * p.reports) / top}%` }} /></span>
            <b className="tnum">{p.reports}</b>
            {p.listed_without_text > 0 && (
              <span className="ev-mix-note" title="This source's terms do not let the feed show its text; its reports are listed and counted.">
                {p.listed_without_text === p.reports ? 'text not shown' : `${p.listed_without_text} with text not shown`}
              </span>
            )}
          </li>
        ))}
      </ul>
      <span className="ev-dim ev-mix-note">{plural(total, 'report')} in all</span>
    </div>
  )
}

/** The glance strip: who wrote, when, where, and what code checked. */
export function Glance({ o }) {
  const [how, setHow] = useState(false)
  const share = o.reports ? Math.round((100 * o.paraphrased) / o.reports) : 0
  return (
    <div className="ev-glance">
      <div className="ev-stat">
        <span className="ev-stat-k">Engineers reporting</span>
        <b className="ev-stat-v tnum">{o.voices.toLocaleString('en-GB')}</b>
        <span className="ev-stat-s">different people, in {plural(o.reports, 'report')}</span>
        <SplitBar split={o.split} total={o.reports} height={8} />
        <SplitWords split={o.split} />
      </div>
      <div className="ev-stat">
        <span className="ev-stat-k">When</span>
        <b className="ev-stat-v ev-stat-dates">{fmtDay(o.first_posted) || '—'} – {fmtDay(o.last_posted) || '—'}</b>
        <WeekBars weeks={o.weeks} />
        {/* BEFORE THE WEEKS SHOWN, SAID (#704 review, point 2): the bars cover
            the last weeks only, so the reports before them are counted here. */}
        {o.earlier > 0 && <span className="ev-stat-s">{plural(o.earlier, 'earlier report')}, before the weeks shown</span>}
        {o.undated > 0 && <span className="ev-stat-s">{plural(o.undated, 'report')} with no recorded date</span>}
      </div>
      <div className="ev-stat">
        <span className="ev-stat-k">Where it was written</span>
        <SourceMix platforms={o.platforms} total={o.reports} />
      </div>
      {/* "WRITTEN UP", NOT "CHECKED IN CODE" (#704 review, point 1): every
          report's excerpts are checked, written up or not; this counts the
          written ones. The list says exactly what code checks - CLAUDE.md
          rule 2's evidence-feed entry - and what it does not. */}
      <div className="ev-stat ev-stat-check">
        <span className="ev-stat-k">Written up</span>
        <b className="ev-stat-v tnum">{o.paraphrased.toLocaleString('en-GB')}<span className="ev-stat-of"> of {o.reports.toLocaleString('en-GB')}</span></b>
        <span className="ev-stat-s">in our own words so far ({share}%)</span>
        <button type="button" className="ev-how" aria-expanded={how} onClick={() => setHow((v) => !v)}>
          <span aria-hidden="true">✓</span> What code checks, and what it does not
        </button>
        {how && (
          <ul className="ev-how-list">
            <li>Each excerpt is copied from the post and must match it character for character, or it is not stored.</li>
            <li>A paraphrase may share no run of more than {o.checks?.max_copied_words ?? '—'} words with those excerpts.</li>
            <li>Every number written in digits must appear in the excerpts; no link and no @, u/ or r/ handle.</li>
            <li>Not checked: number words such as “one” or “half”, a community named without r/, and whether the
              paraphrase is faithful - which is why every report links its source.</li>
            <li>Positive, negative and neutral are how the report was phrased, read by the extractor - not whether it was right.</li>
          </ul>
        )}
      </div>
    </div>
  )
}

/**
 * THE AREAS: Compare's eight categories, each a card a reader can open. A card
 * opens the reports filed under it; its topics open one job or capability.
 */
export function CategoryMap({ o, category, onCategory, onTopic }) {
  return (
    <section className="ev-areas" aria-labelledby="ev-areas-h">
      <div className="ev-areas-head">
        <h2 id="ev-areas-h" className="ev-h2">What engineers reported about</h2>
        <span className="ev-dim">a report about several areas is counted in each · pick one to read its reports</span>
      </div>
      <div className="ev-area-grid">
        {o.categories.map((c) => (
          <div key={c.key} className={`ev-area${category === c.key ? ' on' : ''}${c.reports ? '' : ' none'}`}>
            <button type="button" className="ev-area-btn" disabled={!c.reports}
                    aria-pressed={category === c.key} onClick={() => onCategory(category === c.key ? null : c.key)}>
              <span className="ev-area-name">{c.name}</span>
              <span className="ev-area-n tnum">{c.reports ? plural(c.reports, 'report') : 'no reports'}</span>
              <SplitBar split={c.split} total={c.reports} />
              {c.reports > 0 && <SplitWords split={c.split} />}
            </button>
            {c.topics.length > 0 && (
              <div className="ev-area-topics">
                {c.topics.slice(0, 3).map((t) => (
                  <button key={`${t.section}:${t.slug}`} type="button" className="ev-topic-mini"
                          onClick={() => onTopic(c.key, t)} title={`${plural(t.reports, 'report')} on ${t.name}`}>
                    {t.name} <span className="tnum">{t.reports}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      {o.unfiled > 0 && (
        <p className="ev-dim ev-areas-foot">{plural(o.unfiled, 'report')} filed under none of these areas, listed under All.</p>
      )}
    </section>
  )
}

/** Inside one area: every topic it holds, each with its count and split. */
export function TopicRow({ area, section, slug, onTopic }) {
  if (!area) return null
  return (
    <div className="ev-topics" role="group" aria-label={`Topics in ${area.name}`}>
      <span className="ev-topics-k">Topics in {area.name}</span>
      {area.topics.map((t) => {
        const on = section === t.section && slug === t.slug
        return (
          <button key={`${t.section}:${t.slug}`} type="button" className={`ev-topic${on ? ' on' : ''}`}
                  aria-pressed={on} onClick={() => onTopic(area.key, on ? null : t)}>
            <span><em className="ev-kind">{KIND[t.section] || t.section}</em>{t.name}</span>
            <span className="ev-topic-n tnum">{t.reports}</span>
            <SplitBar split={t.split} total={t.reports} height={4} />
          </button>
        )
      })}
    </div>
  )
}

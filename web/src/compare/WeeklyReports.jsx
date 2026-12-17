import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelPath, watchModels } from '../api'
import { Marker } from './PairSections'

/**
 * REPORTS PER WEEK, ONE SMALL CHART PER MODEL (2026-12-17). The same weekly
 * counts a model's own page draws (judge/watch.py, GET /watch), side by side
 * for the models compared: same weeks, and ONE scale for every chart, so a
 * tall column means more reports whichever model it belongs to.
 *
 * Counts only (rule 3): nothing is ranked or highlighted. A model with no
 * report in these weeks says so in words (rule 4), and a model the registry
 * does not hold says that instead of drawing empty weeks (rule 6).
 */

const SIDES = [['positive', 'working'], ['negative', 'problems'], ['neutral', 'neutral']]
const fmtShort = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const total = (w) => w.positive + w.negative + w.neutral

function Weeks({ m, scale }) {
  const released = m.release_date ? m.release_date.slice(0, 10) : null
  const last = m.trend.length - 1
  return (
    <div className="cw-weeks">
      {m.trend.map((w, i) => {
        const end = new Date(new Date(w.week).getTime() + 7 * 86400000).toISOString().slice(0, 10)
        const launch = released && released >= w.week && released < end
        const h = (k) => `${(w[k] / scale) * 100}%`
        return (
          <span key={w.week} className="cw-week"
                title={`Week of ${fmtShort(w.week)}${i === last ? ' (so far)' : ''}: ${w.posts} ${w.posts === 1 ? 'post' : 'posts'}; ${w.positive} working, ${w.negative} problems, ${w.neutral} neutral`}>
            <span className="cw-n">{w.posts || ''}</span>
            <span className="cw-col">
              <span className="cw-rest" style={{ height: h('neutral') }} />
              <span className="cw-pos" style={{ height: h('positive') }} />
              <span className="cw-neg" style={{ height: h('negative') }} />
            </span>
            <span className="cw-lab">{launch ? 'launch' : i === 0 ? fmtShort(w.week) : i === last ? 'now' : ''}</span>
          </span>
        )
      })}
    </div>
  )
}

export default function WeeklyReports({ models }) {
  const ids = models.map((m) => m.canonical_id).filter(Boolean)
  const key = ids.join(',')
  const [state, setState] = useState({ key: null, by: null, failed: false })
  useEffect(() => {
    if (!key) return undefined
    let alive = true
    watchModels(key.split(','))
      .then((d) => alive && setState({ key, by: Object.fromEntries(d.models.map((x) => [x.id, x])), failed: false }))
      .catch(() => alive && setState({ key, by: null, failed: true }))
    return () => { alive = false }
  }, [key])

  if (!key) return null
  const ready = state.key === key
  if (ready && state.failed) return <p className="tpl-caption">The weekly counts could not be read just now.</p>
  if (!ready) return <div className="skel" style={{ height: 180 }} />

  const drawn = models.map((m) => state.by[m.canonical_id] || null)
  const weeks = drawn.find(Boolean)?.trend.length
  if (!weeks) return null
  // One scale for every chart: the busiest week of any model here.
  const scale = Math.max(1, ...drawn.flatMap((d) => (d ? d.trend.map(total) : [])))

  return (
    <figure className="cw">
      <h3 className="cw-h">Posts per week, last {weeks} weeks</h3>
      <ul className="cw-key" aria-hidden="true">
        {SIDES.map(([k, word]) => <li key={k}><i className={`cw-sw cw-sw-${k}`} />{word}</li>)}
      </ul>
      <div className="cw-grid" style={{ '--_n': models.length }}>
        {models.map((m, i) => {
          const d = drawn[i]
          const sums = d && SIDES.map(([k, word]) => `${d.trend.reduce((a, w) => a + w[k], 0)} ${word}`)
          const any = d && d.trend.some((w) => total(w) > 0)
          return (
            <section key={m.model_version_id} className="cw-cell" aria-label={`${m.display_name}, reports per week`}>
              <h4 className="cw-name"><Marker i={i} size="sm" /> {m.display_name}</h4>
              {!d ? <p className="cw-none">Not in the registry, so its reports are not counted by week.</p>
                : !any ? <p className="cw-none">No dated report in these {weeks} weeks.</p>
                  : (
                    <>
                      <Weeks m={d} scale={scale} />
                      <p className="cw-sum">{sums.join(' · ')}</p>
                    </>
                  )}
              {d && m.canonical_id && (
                <p className="cw-more"><Link to={`/ai-models/${modelPath(m.canonical_id)}`}>Open a week on its page →</Link></p>
              )}
            </section>
          )
        })}
      </div>
      <figcaption className="tpl-caption">
        The number over a week is its posts, by the post&apos;s own date. A post that says both is drawn on both sides, so a column can stand a little taller than its number. Every chart here uses one scale.
        Counts follow how often we collect and how much a model is talked about, and a launch week is usually
        the busiest, so a taller chart means more was written, not that the model is better.
      </figcaption>
    </figure>
  )
}

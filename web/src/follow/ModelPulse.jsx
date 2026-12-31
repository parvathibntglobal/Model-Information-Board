import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { launchVerdictWeek, modelNewsMarks, watchModels } from '../api'
import { storyPath } from '../news/stories'
import { lastLook, markLook, useFollowed } from './follow'
import { Period } from './LaunchVerdict'

/**
 * ONE MODEL'S PULSE, on its page (2026-11-02, prototype): the two things no
 * other page shows - what is NEW since this browser last looked, and reports
 * per week over the last weeks by the post's own date, the launch week marked
 * (judge/watch.py). Prices, retirement and the reports themselves stay where
 * they already are: the price card, Lifecycle, the voices and the feed.
 *
 * EACH WEEK SHOWS ITS THREE SIDES and opens (2026-11-03 review: "not very
 * interactive, does not show how many positive or negative"): working,
 * problems and neutral are separate parts of the bar with their counts, and a
 * click on a week shows that week's people, topics and quotes
 * (judge/verdict.py, /verdict/week).
 *
 * Counts only (rule 3). A busy problem week is shown, never flagged: the
 * busiest weeks are launch weeks, and counts follow how often we collect.
 */

const fmtShort = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')

// The Monday (UTC) of a moment's week, as the trend's weeks are dated
// (judge/verdict.py POST_WEEK: date_trunc('week', ... AT TIME ZONE 'UTC')).
const mondayOf = (iso) => {
  const d = new Date(iso)
  const back = (d.getUTCDay() + 6) % 7
  return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() - back)).toISOString().slice(0, 10)
}

/**
 * NEWS MARKS (site review phase 6 part D, #798): the stories of one week whose
 * headline TITLE names this model (judge/news_marks.py, measured before it was
 * drawn). Each shows the headline that names the model, which may not be its
 * story's lead, and links to the story.
 */
function WeekNews({ stories }) {
  if (!stories?.length) return null
  return (
    <div className="pl-news">
      <h3 className="pl-news-h">Headlines naming this model<small>named in the title, which is not always the story&apos;s subject</small></h3>
      <ul>
        {stories.map((s) => (
          <li key={s.key}>
            <Link to={storyPath(s.key)}>{s.headline}</Link>
            <span className="pl-news-src">
              {s.headline_source}
              {s.sources > 1 && `, in a story with ${s.sources} sources`}
              {s.undated && '; the source gave no date, so it is placed when we first saw it'}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function WeekDetail({ id, week, column }) {
  const [w, setW] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let alive = true
    setW(null)
    setFailed(false)
    launchVerdictWeek(id, week)
      .then((d) => alive && setW(d))
      .catch(() => alive && setFailed(true))
    return () => { alive = false }
  }, [id, week])
  if (failed) return <p className="lv-none">That week could not be read.</p>
  if (!w) return <div className="skel" style={{ height: 120 }} />
  return (
    <div className="pl-week">
      <header className="lv-win-h">
        <h3>Week of {fmtShort(w.from)}</h3>
        {/* An open window ends on a day that has not come: say where it starts, never that date. */}
        <span>{w.state === 'open' ? `From ${fmtShort(w.from)}, so far` : `${fmtShort(w.from)} – ${fmtShort(w.to)}`}</span>
      </header>
      {/* The column's own figures (#791): one count of the week on one page. */}
      <Period w={w} modelId={id} column={column} />
    </div>
  )
}

function Trend({ id, m }) {
  const [open, setOpen] = useState(null)
  // The marks come on their own and never hold the line up: null while they
  // load, false if they could not be read, `ready: false` until the News side
  // has grouped its 30 days (the route never builds that itself, #814 review) -
  // each said in words, never shown as a week with no news (rule 4).
  const [news, setNews] = useState(null)
  useEffect(() => {
    let alive = true
    setNews(null)
    modelNewsMarks(id).then((d) => alive && setNews(d)).catch(() => alive && setNews(false))
    return () => { alive = false }
  }, [id])
  const byWeek = {}
  for (const s of news?.ready ? news.marks : []) {
    if (s.first_at) (byWeek[mondayOf(s.first_at)] ||= []).push(s)
  }
  // A post that said both is in positive AND negative (judge/watch.py
  // _week_split), so a column is drawn in four parts and is exactly posts tall.
  const max = Math.max(1, ...m.trend.map((w) => w.posts))
  const released = m.release_date ? m.release_date.slice(0, 10) : null
  const last = m.trend.length - 1
  const sums = m.trend.reduce((a, w) => ({ positive: a.positive + w.positive, negative: a.negative + w.negative,
    neutral: a.neutral + w.neutral, both: a.both + w.both }), { positive: 0, negative: 0, neutral: 0, both: 0 })
  return (
    <figure className="pl-trend">
      <p className="pl-key">
        Over these {m.trend.length} weeks: <span className="pl-key-pos">{sums.positive} working</span>
        <span className="pl-key-neg">{sums.negative} {sums.negative === 1 ? 'problem' : 'problems'}</span>
        <span className="pl-key-rest">{sums.neutral} neutral</span>
        {sums.both > 0 && <span className="pl-key-rest">{sums.both} said both</span>}
      </p>
      <div className="pl-bars" role="group" aria-label="Reports per week; choose a week to see what was reported">
        {m.trend.map((w, i) => {
          const all = w.posts
          const end = new Date(new Date(w.week).getTime() + 7 * 86400000).toISOString().slice(0, 10)
          const launch = released && released >= w.week && released < end
          const on = open === w.week
          const h = (n) => `${(n / max) * 100}%`
          const k = (byWeek[w.week] || []).length
          return (
            <button key={w.week} type="button" className={`pl-bar${on ? ' pl-on' : ''}`} aria-pressed={on}
                    disabled={!all && !k} onClick={() => setOpen(on ? null : w.week)}
                    title={`Week of ${fmtShort(w.week)}${i === last ? ' (so far)' : ''}: ${w.posts} ${w.posts === 1 ? 'post' : 'posts'}; ${w.positive} working, ${w.negative} problems, ${w.neutral} neutral${w.both ? `; ${w.both} said both and count on each side` : ''}`}>
              <span className="pl-bar-n">{w.posts || ''}</span>
              <span className="pl-bar-col">
                <span className="pl-bar-rest" style={{ height: h(w.neutral) }} />
                <span className="pl-bar-pos" style={{ height: h(w.positive - w.both) }} />
                <span className="pl-bar-both" style={{ height: h(w.both) }} />
                <span className="pl-bar-neg" style={{ height: h(w.negative - w.both) }} />
              </span>
              <span className="pl-bar-lab">{launch ? 'launch' : i === last ? 'now' : fmtShort(w.week)}</span>
              <span className="pl-bar-news" aria-hidden="true">{k ? `● ${k}` : ''}</span>
              {k > 0 && <span className="sr-only">{`, ${k} news ${k === 1 ? 'story' : 'stories'} whose headline names this model`}</span>}
            </button>
          )
        })}
      </div>
      <figcaption>
        Posts per week by the post&apos;s own date, each drawn once: <span className="pl-key-pos">working</span>,
        said both (striped), <span className="pl-key-neg">problems</span> and <span className="pl-key-rest">neutral</span>.
        A column is as tall as the week&apos;s posts. Counts follow how often we collect, and a launch week is usually the busiest.
        {news === null && ' News marks are loading.'}
        {news === false && ' The news marks could not be read.'}
        {news && !news.ready && ' News marks are not ready yet: they appear once the News page has grouped the last 30 days of stories.'}
        {news?.ready && (
          <>
            {' '}News stories are kept {news.days} days, so no week before {fmtShort(news.since)} can carry a mark.
            {' '}● marks a week in which a News story began with a headline whose title names this model
            ({news.marks.length} in the {news.days} days{news.grouped_at ? ` to ${fmtShort(news.grouped_at)}` : ''}).
            {' '}A headline that names a model is not always about it.
          </>
        )}
        {!open && ' Choose a week to see who reported what.'}
      </figcaption>
      {open && <WeekDetail id={id} week={open} column={m.trend.find((w) => w.week === open)} />}
      {open && <WeekNews stories={byWeek[open]} />}
    </figure>
  )
}

export default function ModelPulse({ id }) {
  // A last look exists only for a followed model (follow.js); for any other
  // model the line covers the contract's window.
  const [, , isFollowed] = useFollowed()
  const [since] = useState(() => lastLook(id))
  const [m, setM] = useState(null)
  const [windowDays, setWindowDays] = useState(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    watchModels([id], since)
      .then((d) => {
        if (!alive) return
        setWindowDays(d.window_days)
        setM(d.models?.[0] || false)  // false: not in the registry
      })
      .catch(() => alive && setFailed(true))
    return () => { alive = false }
  }, [id, since])

  useEffect(() => {
    if (!m || !isFollowed(id)) return undefined
    const t = setTimeout(() => markLook(id), 4000)
    return () => clearTimeout(t)
  }, [m, id, isFollowed])

  if (failed || m === false) return null
  if (!m) return <section className="card"><div className="skel" style={{ height: 150 }} /></section>
  const ns = m.new_since
  const all = m.reports.positive + m.reports.negative + m.reports.neutral
  return (
    <section className="card stack stack-2" aria-label="What is new on this model">
      <h2 className="mp2-h">What&apos;s new</h2>
      <p className="pl-since">
        {ns
          ? <>Since you last looked ({fmtShort(since)}): <b className="pl-neg">{ns.negative}</b> new problem {ns.negative === 1 ? 'report' : 'reports'}, <b className="pl-pos">{ns.positive}</b> working, <b>{ns.neutral}</b> neutral.</>
          // NO REPORTS IS ONE PLAIN SENTENCE, not three zeros and a dash
          // (writing handover, 2026-12-22). It still says so (rule 4).
          : <>{all
            ? <>In the last {windowDays} days: <b className="pl-neg">{m.reports.negative}</b> problem {m.reports.negative === 1 ? 'report' : 'reports'}, <b className="pl-pos">{m.reports.positive}</b> working, <b>{m.reports.neutral}</b> neutral.</>
            : <>No reports in the last {windowDays} days.</>}
            {isFollowed(id) ? ' Next time you open this page, it shows what is new since now.' : ' Follow it, and next time this shows what is new since your last look.'}</>}
      </p>
      <Trend id={id} m={m} />
    </section>
  )
}

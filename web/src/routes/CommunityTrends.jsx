import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { communityTrends, communityTrendsTerm } from '../api'
import { modelPagePath } from '../catalog/format'
import { DailyColumns, Spark, fmtDay, postDay } from '../community/charts'
import { EmbedToggle } from '../news/stories'
import { useHead } from '../seo/head'
import { communityTrendsHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/community-trends.css'

/**
 * COMMUNITY TRENDS (/ai-community, 2026-12-01, anooj, feat/community-trends;
 * PROPOSED). What the communities, accounts and lists AI Watch follows are
 * talking about: how many posts named each AI tool, model or topic, day by day.
 *
 * ARRANGED AS GOOGLE TRENDS' "TRENDING NOW" (anooj's reference, 2026-12-01):
 * one row of filters, then a table - the term, its post count for the window,
 * a small line of the last 30 days - and a row opens its detail beside the table
 * (below it on a phone): the daily columns, the counted / shown numbers, and the
 * posts that passed our filters. A term's page has its own address.
 *
 * COUNTED AND SHOWN ARE DIFFERENT (anooj, 2026-12-01). Every post counts, from
 * every platform AI Watch reads; only posts that pass the show rule appear, in
 * the form the publication rules allow. The panel prints both numbers and says
 * why they differ (rule 4). Nothing here is a score (rule 3): every figure is a
 * count of posts, and the order is said in words.
 */

const KINDS = [['all', 'All'], ['model', 'Models'], ['term', 'Topics and tools']]
const SORTS = [['posts', 'Most posts'], ['name', 'Name']]
const FIRST_ROWS = 50
const PLATFORM_NAME = { x: 'X', reddit: 'Reddit', hackernews: 'Hacker News' }

function Window({ w }) {
  if (!w) return null
  const span = w.from === w.to ? fmtDay(w.from) : `${fmtDay(w.from)}–${fmtDay(w.to)}`
  return <>{span} ({w.days === 1 ? '1 complete day' : `${w.days} complete days`}{w.days < w.of_days ? ` of ${w.of_days}` : ''})</>
}

// A FAMILY (#703 review, point 1): a term that is the start of tracked models' names
// ("Claude Opus", "GPT-6") counts every version, so it never reads as one model.
const KIND_LABEL = { model: 'Model', family: 'Model family, any version' }
const inKind = (r, kind) => kind === 'all' || r.kind === kind || (kind === 'model' && r.kind === 'family')

/** Days after collection began that a missed run left partly collected (#703 review,
 *  point 2): named, so a gap never reads as a quiet day (rule 4). */
function Gaps({ w }) {
  if (!w?.gaps?.length) return null
  return <> Not fully collected, so left out: {w.gaps.map(fmtDay).join(', ')}.</>
}

function PostLine({ p }) {
  if (p.kind === 'embed') {
    return (
      <li className="ct-post">
        <EmbedToggle ptr={p} label={`${p.platform === 'x' ? 'X' : 'Reddit'} post`} />
        <span className="ct-dim">{postDay(p.at)}</span>
      </li>
    )
  }
  return (
    <li className="ct-post">
      <a href={p.url} target="_blank" rel="noopener noreferrer">{p.title}</a>
      <span className="ct-dim">{p.platform} · {postDay(p.at)}</span>
    </li>
  )
}

function TermPanel({ termKey, onClose, seriesDays }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let live = true
    setD(null); setErr(null)
    communityTrendsTerm(termKey).then((v) => live && setD(v)).catch((e) => live && setErr(e))
    return () => { live = false }
  }, [termKey])
  if (err) return <aside className="ct-panel"><p className="ct-dim" role="alert">{err.status === 404 ? `No term by that name in the last ${seriesDays} days.` : `This term couldn’t be loaded: ${err.message}`}</p></aside>
  if (!d) return <aside className="ct-panel"><p className="ct-dim" role="status">Loading…</p></aside>
  if (d.state !== 'ok') return <aside className="ct-panel"><p className="ct-dim">Nothing has been collected yet.</p></aside>
  const { row, window: w } = d
  const notShown = d.counted - d.may_show
  // Held back on quality (contract `show.hide_platforms`), named so the gap is said (rule 4).
  const heldBack = (d.method?.held_back_platforms || []).map((p) => PLATFORM_NAME[p] || p)
  // The show rule's last hand check, a dated record from the contract (#703 review, point 5).
  const measured = d.method?.show_measured
  return (
    <aside className="ct-panel" aria-labelledby="ct-panel-h">
      <div className="ct-panel-head">
        <h2 id="ct-panel-h">{row.label}</h2>
        <button type="button" className="ct-close" onClick={onClose} aria-label="Close">×</button>
      </div>
      <p className="ct-panel-kind">
        {row.kind === 'model'
          ? (row.model_page ? <Link to={modelPagePath(row.model_id)}>A model we track: its page ↗</Link> : 'A model we track')
          : row.kind === 'family'
            ? 'A model family: every version is counted here; each version we track has its own row'
            : 'A topic or tool'}
      </p>
      <p className="ct-panel-figure"><strong>{row.recent.toLocaleString('en-GB')}</strong> posts named it, <Window w={w} /><Gaps w={w} /></p>

      <h3 className="ct-panel-sub">Posts per day{row.series[0]?.posts == null ? `, since collection began on ${fmtDay(w.collection_began)}` : ''}</h3>
      <DailyColumns series={row.series} recentFrom={w.from} />

      <h3 className="ct-panel-sub">Posts</h3>
      <p className="ct-counted">
        {d.counted.toLocaleString('en-GB')} counted since {fmtDay(d.series_from > w.collection_began ? d.series_from : w.collection_began)} · {d.passed_filters.toLocaleString('en-GB')} passed our filters · {d.may_show.toLocaleString('en-GB')} can be shown here
      </p>
      {d.shown.length > 0
        ? <ul className="ct-posts">{d.shown.map((p) => <PostLine key={p.post_id || p.status_id || p.url} p={p} />)}</ul>
        : <p className="ct-dim">None of the posts that named it can be shown here; every one of them is still counted above.</p>}
      {notShown > 0 && (
        <p className="ct-note">
          {notShown.toLocaleString('en-GB')} of the {d.counted.toLocaleString('en-GB')} are counted but not shown: a question or an
          opinion rather than a how-to, a use or a tool; a post our filters flag (low engagement, a repeat, product
          support); or a platform whose posts we don&apos;t show here.
          {heldBack.length > 0 && <> {heldBack.join(' and ')} posts are held back for now: in a hand check, too few of them were worth reading. They still count.</>}
          {measured && <>{' '}In a hand check of {measured.checked} shown posts on {fmtDay(measured.date)}, readers wanted {measured.wanted}, so
          read them as posts that passed our filters, not as the best ones.</>}
        </p>
      )}
    </aside>
  )
}

export default function CommunityTrends() {
  const { key } = useParams()
  const nav = useNavigate()
  const [params, setParams] = useSearchParams()
  const kind = KINDS.some(([k]) => k === params.get('kind')) ? params.get('kind') : 'all'
  const sort = SORTS.some(([k]) => k === params.get('sort')) ? params.get('sort') : 'posts'
  const q = params.get('q') || ''
  const [all, setAll] = useState(false)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const panelRef = useRef(null)
  useHead(communityTrendsHead(key, data?.rows?.find((r) => r.key === key)))

  useEffect(() => {
    let live = true
    communityTrends().then((v) => live && setData(v)).catch((e) => live && setError(e))
    return () => { live = false }
  }, [])
  useEffect(() => {
    // On a phone the panel sits under the table: bring it into view.
    if (key && panelRef.current && window.matchMedia('(max-width: 900px)').matches) panelRef.current.scrollIntoView({ block: 'start' })
  }, [key])

  const set = (k, v, dflt) => {
    const next = new URLSearchParams(params)
    if (v === dflt || v === '') next.delete(k); else next.set(k, v)
    setParams(next, { replace: true })
  }
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const out = (data?.rows || []).filter((r) => inKind(r, kind) && (!needle || r.label.toLowerCase().includes(needle)))
    return sort === 'name' ? [...out].sort((a, b) => a.label.localeCompare(b.label)) : out
  }, [data, kind, sort, q])
  const shown = all ? rows : rows.slice(0, FIRST_ROWS)
  const w = data?.window
  const search = params.toString() ? `?${params}` : ''
  const open = (k) => nav(`/ai-community/${encodeURIComponent(k)}${search}`)
  const close = () => nav(`/ai-community${search}`)

  return (
    <div className="nx ct">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <h1 className="nx-name">Trending in AI communities</h1>
          {data?.state === 'ok' && (
            <span className="nx-mast-meta">
              {/* THE DATA'S OWN DATES, not when the answer was counted (2026-12-07):
                  `counted_at` is when the kept answer was built (up to an hour old,
                  judge/industry_ai/cache.py) and printed as a local time with no date
                  beside UTC days. The window ends on the last complete day collected. */}
              {w?.to ? <>Counted to {fmtDay(w.to)} UTC · </> : null}{data.posts_counted.toLocaleString('en-GB')} posts, <Window w={w} />
            </span>
          )}
        </div>
      </header>

      <div className="shell">
        {error && <p className="nx-quiet" role="alert">This page couldn&apos;t be loaded just now: {error.message}</p>}
        {!data && !error && <div className="nx-loading" role="status">Counting…</div>}
        {data && data.state !== 'ok' && <p className="nx-quiet">Nothing has been collected yet: the count starts once AI Watch has run on two days.</p>}
      </div>

      {data?.state === 'ok' && (
        <div className={`shell ct-body${key ? ' has-panel' : ''}`}>
          <div className="ct-main">
            <div className="ct-filters" role="group" aria-label="Filter the terms">
              <div className="nx-window" aria-label="Kind">
                {KINDS.map(([k, label]) => (
                  <button key={k} type="button" aria-pressed={k === kind} className={k === kind ? 'on' : ''} onClick={() => set('kind', k, 'all')}>{label}</button>
                ))}
              </div>
              <label className="ct-search">
                <span className="ct-vh">Find a term</span>
                <input type="search" placeholder="Find a term" value={q} onChange={(e) => set('q', e.target.value, '')} />
              </label>
              <label className="ct-sort">
                Sort
                <select value={sort} onChange={(e) => set('sort', e.target.value, 'posts')}>
                  {SORTS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              </label>
            </div>

            <p className="ct-order">
              {sort === 'posts' ? 'Ordered by how many posts named each term' : 'In alphabetical order'}, <Window w={w} />.
              {!w.previous_whole && <> The week before appears once {w.of_days * 2} complete days are collected; collection began {fmtDay(w.collection_began)}.</>}
              <Gaps w={w} />
            </p>

            <table className="ct-table-main">
              <thead>
                <tr>
                  <th scope="col">Term</th>
                  <th scope="col" className="num">Posts</th>
                  {/* The window before, as a count beside the count - never a % or a
                      score (rule 3); only when every day of it is whole (#703 review, point 6). */}
                  {w.previous_whole && <th scope="col" className="num">Week before</th>}
                  <th scope="col" className="ct-col-spark">
                    {w.collection_began > (data.rows[0]?.series[0]?.day || '') ? `Per day since ${fmtDay(w.collection_began)}` : `Last ${data.method.series_days} days`}
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.key} className={r.key === key ? 'on' : ''} onClick={() => open(r.key)}>
                    <th scope="row">
                      <Link to={`/ai-community/${encodeURIComponent(r.key)}${search}`} onClick={(e) => e.stopPropagation()}>{r.label}</Link>
                      {KIND_LABEL[r.kind] && <span className="ct-kind">{KIND_LABEL[r.kind]}</span>}
                    </th>
                    <td className="num">{r.recent.toLocaleString('en-GB')}</td>
                    {w.previous_whole && <td className="num">{r.previous == null ? '–' : r.previous.toLocaleString('en-GB')}</td>}
                    <td className="ct-col-spark"><Spark series={r.series} recentFrom={w.from} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length && <p className="ct-dim">No term matches.</p>}
            {rows.length > FIRST_ROWS && !all && (
              <button type="button" className="btn btn-ghost ct-more" onClick={() => setAll(true)}>Show all {rows.length} terms</button>
            )}

            <section className="ct-how" aria-labelledby="ct-how-h">
              <h2 id="ct-how-h" className="nx-rule"><span>How this is counted</span></h2>
              <ul>
                <li>The posts are the ones AI Watch collects each day from the communities, accounts and lists it follows. Every post is counted, whatever platform it came from; no figure here is split by platform.</li>
                <li>A term is counted once per post, however often the post repeats it. Spellings that differ only in capitals, spaces or hyphens are one term; a plural and its singular are joined only where a person decided they name the same thing.</li>
                <li>A model is counted by its full name: a post about Claude Opus 5.5 does not count for Claude Opus 5. A name that starts several models&apos; names, like Claude Opus or GPT-6, is a model family: its row counts every version.</li>
                <li>A day counts once a later collection run has covered it. Each run looks back {data.method.lookback_days} days; the day collection began, the latest day, and any day a missed run left uncovered are left out and shown as not collected, never as zero.</li>
                {/* #703 review, A: the busiest communities are read as one newest page per run
                    (measured in docs/measurements/community-trends-collection-reach-2026-12-01.md). */}
                <li>The busiest communities are read as their newest page of posts on each run, and on a busy day that page reaches back less than a day. For them, a day&apos;s count is what those pages reached, not every post they had. The other sources are read back over the whole window.</li>
                {data.method.sources_left_out_of_counts && <li>Posts from some sources are not counted on this page.</li>}
                <li>A term needs {data.min_posts} posts in the window to be listed; {data.under_min.toLocaleString('en-GB')} more were named fewer times.</li>
                <li>A count says how often a term came up, not whether people liked it.</li>
                {data.method.posts_without_text > 0 && (
                  <li>{data.method.posts_without_text.toLocaleString('en-GB')} posts in the window no longer hold their text (people’s own lives, cleared after {data.method.text_cleared_after_days} days), so they count for topics but cannot be read for a model’s name.</li>
                )}
              </ul>
            </section>
          </div>

          {key && <div ref={panelRef} className="ct-side"><TermPanel termKey={key} onClose={close} seriesDays={data.method.series_days} /></div>}
        </div>
      )}
    </div>
  )
}

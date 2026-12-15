import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { communityTrends, communityTrendsTerm } from '../api'
import { modelPagePath } from '../catalog/format'
import { collectedPart, fmtDay, postDay } from '../community/charts'
import { IconSearch } from '../components/Icons'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import boardArt from '../design/art/community-board.svg.html?raw'
import { EmbedToggle } from '../news/stories'
import { useHead } from '../seo/head'
import { communityTrendsHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../design/community.css'

/**
 * COMMUNITY TRENDS (/ai-community, 2026-12-01, anooj, feat/community-trends;
 * PROPOSED). What the communities, accounts and lists AI Watch follows are
 * talking about: how many posts named each AI tool, model or topic, day by day.
 *
 * ON THE TEAM'S LIBRARY (T17, handover batch 05; anooj, 2026-12-15): the
 * masthead with the notice-board plate, then one section holding the terms
 * table and, once a term is chosen, its panel beside it (below it on a phone,
 * `tpl-md is-open`): posts a day, the posts we may show and how they are
 * counted. A term keeps its own address, /ai-community/<key>, so the panel can
 * be shared and reloaded; Escape closes it and focus goes back to its row.
 *
 * COUNTED AND SHOWN ARE DIFFERENT (anooj, 2026-12-01). Every post counts, from
 * every platform AI Watch reads; only posts that pass the show rule appear, in
 * the form the publication rules allow. The panel prints both numbers and says
 * why they differ (rule 4). Nothing here is a score (rule 3): every figure is a
 * count of posts, and the order is said in words.
 *
 * A DAY BEFORE COLLECTION BEGAN IS NOT ZERO (rule 6): both charts start at the
 * first collected day (`collectedPart`), and a later day a missed run left
 * partly read is a shaded band and "not collected" in the table, never a 0.
 */

const KINDS = [['all', 'All'], ['model', 'Models'], ['term', 'Topics and tools']]
const SORTS = [['posts', 'Most posts'], ['name', 'Name']]
const FIRST_ROWS = 50
const PLATFORM_NAME = { x: 'X', reddit: 'Reddit', hackernews: 'Hacker News' }
const num = (n) => n.toLocaleString('en-GB')

// A FAMILY (#703 review, point 1): a term that is the start of tracked models' names
// ("Claude Opus", "GPT-6") counts every version, so it never reads as one model.
const inKind = (r, kind) => kind === 'all' || r.kind === kind || (kind === 'model' && r.kind === 'family')

function windowText(w) {
  if (!w) return ''
  const span = w.from === w.to ? fmtDay(w.from) : `${fmtDay(w.from)} – ${fmtDay(w.to)}`
  return `${span} (${w.days === 1 ? '1 complete day' : `${w.days} complete days`}${w.days < w.of_days ? ` of ${w.of_days}` : ''})`
}

/** Days after collection began that a missed run left partly collected (#703 review,
 *  point 2): named, so a gap never reads as a quiet day (rule 4). */
const gapsText = (w) => (w?.gaps?.length ? ` Not fully collected, so left out: ${w.gaps.map(fmtDay).join(', ')}.` : '')

/** Clean ticks for a count axis: 0 and one or two round steps up to the max. */
function ticks(max) {
  if (max <= 0) return [0]
  const raw = max / 2
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw
  const out = []
  for (let v = 0; v <= max + step / 2 && out.length < 4; v += step) out.push(v)
  return out
}

/** A row's line: posts a day on the row's own scale, the library's `tpl-spark`.
 *  A gap breaks the line (#703 review, point 2) and is shaded, never drawn as 0. */
function TermSpark({ series: all }) {
  const series = collectedPart(all)
  const n = series.length
  if (n === 0) return <span className="mb-ct__dim">Not collected</span>
  if (n === 1) return <span className="mb-ct__dim">One day so far</span>
  const W = 120, H = 26, pad = 3
  const max = Math.max(1, ...series.map((d) => d.posts || 0))
  const x = (i) => 2 + (i * (W - 4)) / (n - 1)
  const y = (v) => H - pad - (v * (H - 2 * pad)) / max
  const runs = []
  let run = []
  series.forEach((d, i) => {
    if (d.posts == null) { if (run.length) runs.push(run); run = [] } else run.push(i)
  })
  if (run.length) runs.push(run)
  const last = series[n - 1]
  const slot = (W - 4) / (n - 1)
  return (
    <>
      <svg className="tpl-spark" viewBox={`0 0 ${W} ${H}`} aria-hidden="true" focusable="false">
        {series.map((d, i) => d.posts == null && <rect key={d.day} x={x(i) - slot / 2} y={0} width={slot} height={H} className="mb-ct__gap" />)}
        {runs.filter((r) => r.length > 1).map((r) => (
          <polyline key={r[0]} points={r.map((i) => `${x(i).toFixed(1)},${y(series[i].posts).toFixed(1)}`).join(' ')} />
        ))}
        {runs.filter((r) => r.length === 1).map((r) => <circle key={r[0]} cx={x(r[0])} cy={y(series[r[0]].posts)} r={1.4} />)}
        {last.posts != null && <circle cx={x(n - 1)} cy={y(last.posts)} r={2.2} />}
      </svg>
      <span className="mib-sr-only">
        {last.posts == null ? `${fmtDay(last.day)} not fully collected` : `${num(last.posts)} posts on ${fmtDay(last.day)}`}
      </span>
    </>
  )
}

/** A term's posts a day as the library's bar figure (`tpl-sc`), with every value
 *  in the table under it, so no value is reached only by hovering. */
function DayBars({ series: all, recentFrom, label }) {
  const tableId = useId()
  const series = collectedPart(all)
  const n = series.length
  if (!n) return <p className="mb-ct__dim">No day has been collected yet.</p>
  const W = 560, H = 160, left = 30, right = 6, top = 8, axis = 26
  const plotH = H - top - axis
  const slot = (W - left - right) / n
  const bar = Math.max(2, Math.min(22, slot - 2))
  const max = Math.max(1, ...series.map((d) => d.posts || 0))
  const tk = ticks(max)
  const topV = Math.max(max, tk[tk.length - 1])
  const y = (v) => top + plotH - (v * plotH) / topV
  const cx = (i) => left + slot * i + slot / 2
  const every = n > 14 ? 7 : 1
  const hasGap = series.some((d) => d.posts == null)
  const hasOld = series.some((d) => d.day < recentFrom)
  return (
    <figure className="tpl-fig tpl-detail__fig">
      <p className="tpl-figlabel"><b>Fig. 1</b>Posts a day, {fmtDay(series[0].day)} to {fmtDay(series[n - 1].day)}</p>
      <svg className="tpl-sc" viewBox={`0 0 ${W} ${H}`} role="img" aria-describedby={tableId}
           aria-label={`Posts a day about ${label}, ${n} days; the table below has every day.`}>
        {tk.map((v) => (
          <g key={v}>
            <line x1={left} x2={W - right} y1={y(v)} y2={y(v)} className="mb-ct__grid" />
            <text x={left - 6} y={y(v) + 4} textAnchor="end" className="tpl-sc__tick">{num(v)}</text>
          </g>
        ))}
        {series.map((d, i) => (
          <g key={d.day}>
            {d.posts == null
              ? <rect x={left + slot * i} y={top} width={slot} height={plotH} className="mb-ct__gap"><title>{`${fmtDay(d.day)}: not fully collected`}</title></rect>
              : d.posts > 0 && (
                <rect x={cx(i) - bar / 2} y={y(d.posts)} width={bar} height={y(0) - y(d.posts)}
                      className={d.day >= recentFrom ? 'tpl-dbar' : 'tpl-dbar mb-ct__old'}>
                  <title>{`${fmtDay(d.day)}: ${num(d.posts)} posts`}</title>
                </rect>
              )}
            {(i % every === 0 || i === n - 1) && (n - 1 - i >= 3 || i === n - 1) && (
              <text x={cx(i)} y={H - 6} textAnchor="middle" className="tpl-sc__tick">{fmtDay(d.day)}</text>
            )}
          </g>
        ))}
      </svg>
      <details className="mib-details">
        <summary><span className="mib-details__num" aria-hidden="true">≡</span><span>Show as a table</span></summary>
        <div className="mib-details__body">
          <div className="tpl-tablewrap tpl-detail__tab">
            <table className="mib-table" id={tableId}>
              <thead><tr><th scope="col">Day</th><th scope="col" className="mib-num">Posts</th></tr></thead>
              <tbody>
                {series.map((d) => (
                  <tr key={d.day}><th scope="row">{fmtDay(d.day)}</th><td className="mib-num">{d.posts == null ? 'not collected' : num(d.posts)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>
      <figcaption className="tpl-caption">
        Posts naming the term, by UTC day, from the sources AI Watch reads: a count of posts, not of people, and not a verdict.
        {hasOld && ' The darker bars are the complete days counted above; the lighter ones came before.'}
        {hasGap && ' A shaded day was not fully collected; it is not a zero.'}
      </figcaption>
    </figure>
  )
}

function PostItem({ p }) {
  if (p.kind === 'embed') {
    const name = PLATFORM_NAME[p.platform] || p.platform
    return (
      <li className="mb-ct__post">
        <span className="tpl-dpost__src">{name} post</span>
        <EmbedToggle ptr={p} label="Show the post here" className="mb-ct__show" />
        <time dateTime={p.at}>{postDay(p.at)}</time>
      </li>
    )
  }
  return (
    <li className="mb-ct__post">
      <span className="tpl-dpost__src">{p.platform} post</span>
      <a href={p.url} target="_blank" rel="noopener noreferrer">{p.title}</a>
      <time dateTime={p.at}>{postDay(p.at)}</time>
    </li>
  )
}

function TermPanel({ termKey, onClose, seriesDays, panelRef }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let live = true
    setD(null); setErr(null)
    communityTrendsTerm(termKey).then((v) => live && setD(v)).catch((e) => live && setErr(e))
    return () => { live = false }
  }, [termKey])
  const shell = (body, labelled) => (
    <aside className="tpl-detail" ref={panelRef} tabIndex={-1} aria-labelledby={labelled ? 'ct-dt' : undefined}
           aria-label={labelled ? undefined : 'Term'} onKeyDown={(e) => { if (e.key === 'Escape') onClose() }}>
      <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm tpl-detail__close" onClick={onClose} aria-label="Close the term panel">
        ×<span aria-hidden="true"> Close</span>
      </button>
      {body}
    </aside>
  )
  if (err) return shell(<p className="mb-ct__wait" role="alert">{err.status === 404 ? `No term by that name in the last ${seriesDays} days.` : `This term couldn’t be loaded: ${err.message}`}</p>)
  if (!d) return shell(<p className="mb-ct__wait" role="status">Loading…</p>)
  if (d.state !== 'ok') return shell(<p className="mb-ct__wait">Nothing has been collected yet.</p>)
  const { row, window: w } = d
  const notShown = d.counted - d.may_show
  // Held back on quality (contract `show.hide_platforms`), named so the gap is said (rule 4).
  const heldBack = (d.method?.held_back_platforms || []).map((p) => PLATFORM_NAME[p] || p)
  // The show rule's last hand check, a dated record from the contract (#703 review, point 5).
  const measured = d.method?.show_measured
  return shell(
    <>
      <p className="tpl-detail__kind">
        {row.kind === 'term' ? 'A topic or tool' : 'Model'}
        {row.kind === 'family' && <> <span className="tpl-family">Model family, any version</span></>}
      </p>
      <h2 className="tpl-detail__name" id="ct-dt">{row.label}</h2>
      {row.kind === 'model' && (row.model_page
        ? <p className="mb-ct__model">A model we track. <Link to={modelPagePath(row.model_id)}>Open its model page</Link></p>
        : <p className="mb-ct__model">A model we track.</p>)}
      {row.kind === 'family' && <p className="mb-ct__model">Every version is counted here; each version we track has its own row.</p>}
      <p className="tpl-detail__big">
        <b>{num(row.recent)}</b> posts named it, {windowText(w)}
        {w.previous_whole && row.previous != null && <span className="tpl-detail__chg">{num(row.previous)} the week before</span>}
        {w.gaps?.length > 0 && <span className="tpl-detail__chg">{gapsText(w).trim()}</span>}
      </p>
      <DayBars series={row.series} recentFrom={w.from} label={row.label} />

      <h3 className="tpl-h3">Posts</h3>
      <p className="mb-ct__counted">
        {num(d.counted)} counted since {fmtDay(d.series_from > w.collection_began ? d.series_from : w.collection_began)} ·{' '}
        {num(d.passed_filters)} passed our filters · {num(d.may_show)} can be shown here
      </p>
      {d.shown.length > 0
        ? <ul className="tpl-dposts">{d.shown.map((p) => <PostItem key={p.post_id || p.status_id || p.url} p={p} />)}</ul>
        : <p className="mb-ct__dim">None of the posts that named it can be shown here; every one of them is still counted above.</p>}
      {notShown > 0 && (
        <p className="tpl-detail__method">
          <b>Why fewer are shown.</b> {num(notShown)} of the {num(d.counted)} are counted but not shown: a question or an
          opinion rather than a how-to, a use or a tool; a post our filters flag (low engagement, a repeat, product
          support); or a platform whose posts we don&apos;t show here.
          {heldBack.length > 0 && <> {heldBack.join(' and ')} posts are held back for now: in a hand check, too few of them were worth reading. They still count.</>}
          {measured && <>{' '}In a hand check of {measured.checked} shown posts on {fmtDay(measured.date)}, readers wanted {measured.wanted}, so
          read them as posts that passed our filters, not as the best ones.</>}
        </p>
      )}
    </>,
    true,
  )
}

/** The masthead's sentence, from the rows on the page: counts only (rule 3). */
function Lead({ data }) {
  const w = data.window
  const top = data.rows[0]
  // The biggest rise is said only when the week before is whole (#703 review, point 6),
  // and as two counts, never a percentage.
  const rise = w.previous_whole
    ? data.rows.filter((r) => r.previous != null && r.recent > r.previous)
      .sort((a, b) => (b.recent - b.previous) - (a.recent - a.previous))[0]
    : null
  return (
    <p className="tpl-mx__lead">
      {num(data.rows.length)} terms named in at least {data.min_posts} posts each, out of{' '}
      <span className="mib-circle">{num(data.posts_counted)} posts</span> over {w.days === 1 ? 'one complete day' : `${w.days} complete days`} to {fmtDay(w.to)}.
      {top && <> Named most: <span className="mib-highlight">{top.label}, in {num(top.recent)} posts</span>.</>}
      {rise && <> The biggest rise on the week before: {rise.label}, {num(rise.recent)} posts against {num(rise.previous)}.</>}
    </p>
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
  const moved = useRef(false)   // focus moves only after a reader opens or closes a term
  const lastKey = useRef(null)
  useHead(communityTrendsHead(key, data?.rows?.find((r) => r.key === key)))

  useEffect(() => {
    let live = true
    communityTrends().then((v) => live && setData(v)).catch((e) => live && setError(e))
    return () => { live = false }
  }, [])
  useEffect(() => {
    if (!moved.current) return
    moved.current = false
    if (key && panelRef.current) {
      const narrow = window.matchMedia('(max-width: 960px)').matches
      panelRef.current.focus({ preventScroll: !narrow })
      if (narrow) panelRef.current.scrollIntoView({ block: 'start' })
    } else if (!key && lastKey.current) {
      document.querySelector(`[data-term-open="${CSS.escape(lastKey.current)}"]`)?.focus()
    }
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
  const kindCounts = useMemo(() => Object.fromEntries(KINDS.map(([k]) => [k, (data?.rows || []).filter((r) => inKind(r, k)).length])), [data])
  const shown = all ? rows : rows.slice(0, FIRST_ROWS)
  const w = data?.window
  const search = params.toString() ? `?${params}` : ''
  const open = (k) => { moved.current = true; lastKey.current = k; nav(`/ai-community/${encodeURIComponent(k)}${search}`) }
  const close = () => { moved.current = true; nav(`/ai-community${search}`) }
  const onTabKey = (e, i) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const [k] = KINDS[(i + step + KINDS.length) % KINDS.length]
    set('kind', k, 'all')
    document.getElementById(`ctk-${k}`)?.focus()
  }
  const ok = data?.state === 'ok'
  const sparkHead = ok && (w.collection_began > (data.rows[0]?.series[0]?.day || '') ? `Per day since ${fmtDay(w.collection_began)}` : `Per day, last ${data.method.series_days} days`)

  return (
    <div className="mb-ct">
      <section className="tpl-mx tpl-mx--tool" aria-labelledby="h1-ct">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/discussions">Community</Link></li>
                <li><span aria-current="page">Trending in AI communities</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-ct"><span className="mib-underline mib-underline--ink">Trending</span> in AI communities</h1>
            {ok && <p className="tpl-mx__meta">{num(data.rows.length)} terms · {num(data.posts_counted)} posts, {windowText(w)} · counted by posts, not people</p>}
            {ok && <Lead data={data} />}
            {ok && (
              // THE DATA'S OWN DATES, not when the answer was counted (2026-12-07):
              // `counted_at` is when the kept answer was built (up to an hour old,
              // judge/industry_ai/cache.py). The window ends on the last complete day collected.
              <p className="tpl-updated">
                Counted to {fmtDay(w.to)} UTC, from the communities, accounts and lists AI Watch follows.{gapsText(w)}
              </p>
            )}
            {error && <p className="mb-ct__wait" role="alert">This page couldn&apos;t be loaded just now: {error.message}</p>}
            {!data && !error && <p className="mb-ct__wait" role="status">Counting…</p>}
            {data && !ok && <p className="mb-ct__wait">Nothing has been collected yet: the count starts once AI Watch has run on two days.</p>}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={boardArt} tone="t2" small num="Plate 1"
                   caption={ok ? `The notice board. ${num(data.posts_counted)} posts pinned under ${num(data.rows.length)} terms.` : 'The notice board.'} />
            <p className="mib-note mib-note--left"><span className="mib-note__label">Posts, not people</span>A trend counts how much a term is discussed, not how many people discussed it.</p>
            <p className="mib-note"><span className="mib-note__label">Model families</span>&quot;Any version&quot; gathers every version of a model under one name, like Claude or GPT-6.</p>
          </aside>
        </div>
      </section>

      {ok && (
        <div className="tpl-wrap tpl-tools5">
          <section className="tpl-sec" aria-labelledby="h-ct-1">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={1} label="Terms" count={num(data.rows.length)} />
                <h2 className="tpl-h2" id="h-ct-1">What the communities are talking about</h2>
              </header>
            </div>
            <div className={key ? 'tpl-md is-open' : 'tpl-md'}>
              <div className="tpl-md__master">
                <div className="tpl-termbar">
                  <div className="mib-tabs__list tpl-termtabs" role="tablist" aria-label="Kind of term">
                    {KINDS.map(([k, label], i) => (
                      <button key={k} type="button" role="tab" className="mib-tab" id={`ctk-${k}`}
                              aria-selected={k === kind} aria-controls="ct-terms" tabIndex={k === kind ? 0 : -1}
                              onClick={() => set('kind', k, 'all')} onKeyDown={(e) => onTabKey(e, i)}>
                        <span className="mib-tab__label">{label}</span><span className="mib-tab__count">{num(kindCounts[k])}</span>
                      </button>
                    ))}
                  </div>
                  <div className="mib-field tpl-termq">
                    <label className="mib-sr-only" htmlFor="ct-q">Find a term</label>
                    <div className="mib-search mib-search--sm" data-filled={q ? '' : undefined}>
                      <IconSearch className="mib-search__icon" width={18} height={18} aria-hidden="true" />
                      <input className="mib-search__input" id="ct-q" type="search" placeholder="Find a term" value={q}
                             onChange={(e) => set('q', e.target.value, '')} />
                      {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => set('q', '', '')}>×</button>}
                    </div>
                  </div>
                  <div className="mib-field tpl-terms">
                    <label className="mib-field__label" htmlFor="ct-sort">Sort</label>
                    <div className="mib-select mib-select--sm">
                      <select id="ct-sort" value={sort} onChange={(e) => set('sort', e.target.value, 'posts')}>
                        {SORTS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                      </select>
                    </div>
                  </div>
                </div>
                <p className="tpl-dek tpl-termexpl">
                  {sort === 'posts' ? 'Ordered by how many posts named each term.' : 'In alphabetical order.'} Choose a term to open
                  its panel: posts a day, the posts we can show and how they are counted.
                  {!w.previous_whole && <> The week before appears once {w.of_days * 2} complete days are collected.</>}
                </p>
                <figure className="tpl-fig tpl-termfig" role="tabpanel" id="ct-terms" aria-labelledby={`ctk-${kind}`}>
                  <p className="tpl-figlabel">
                    <b>Table 1</b>Terms, {sort === 'posts' ? 'by posts' : 'by name'}, {windowText(w)}
                    <span className="tpl-termcount" role="status">{rows.length === data.rows.length ? `${num(rows.length)} terms` : `${num(rows.length)} of ${num(data.rows.length)} terms`}</span>
                  </p>
                  {rows.length > 0 && (
                    <div className="tpl-tablewrap">
                      <table className="mib-table tpl-terms__t">
                        <thead>
                          <tr>
                            <th scope="col">Term</th>
                            <th scope="col" className="mib-num">Posts · {w.days === 1 ? '1 day' : `${w.days} days`}</th>
                            {/* The window before, as a count beside the count - never a % or a
                                score (rule 3); only when every day of it is whole (#703 review, point 6). */}
                            {w.previous_whole && <th scope="col" className="mib-num">Week before</th>}
                            <th scope="col">{sparkHead}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {shown.map((r) => (
                            <tr key={r.key} className={r.key === key ? 'mb-ct__on' : undefined} onClick={() => open(r.key)}>
                              <th scope="row">
                                <Link className="tpl-term__a" to={`/ai-community/${encodeURIComponent(r.key)}${search}`} data-term-open={r.key}
                                      aria-current={r.key === key ? 'true' : undefined}
                                      onClick={(e) => { e.stopPropagation(); if (!e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); open(r.key) } }}>
                                  {r.label}
                                </Link>
                                <small>{r.kind === 'term' ? 'Topic or tool' : 'Model'}</small>
                                {r.kind === 'family' && <span className="tpl-family">Model family, any version</span>}
                              </th>
                              <td className="mib-num">{num(r.recent)}</td>
                              {w.previous_whole && <td className="mib-num">{r.previous == null ? '–' : num(r.previous)}</td>}
                              <td className="tpl-term__spark"><TermSpark series={r.series} /></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {!rows.length && <p className="tpl-nores__p">No term matches. Clear the search or choose All.</p>}
                  {rows.length > FIRST_ROWS && !all && (
                    <div className="mib-showmore">
                      <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => {
                        setAll(true)
                        // the button goes; focus goes to the first term it brought in
                        requestAnimationFrame(() => document.querySelectorAll('.tpl-terms__t tbody .tpl-term__a')[FIRST_ROWS]?.focus())
                      }}>Show all {num(rows.length)} terms</button>
                      <span className="mib-showmore__status" aria-live="polite">Showing {FIRST_ROWS} of {num(rows.length)}</span>
                    </div>
                  )}
                  <figcaption className="tpl-caption">
                    Counts of posts naming each term, {windowText(w)}. The line on each row is posts a day, on that row&apos;s own scale; a shaded day was not fully collected.
                  </figcaption>
                </figure>
              </div>
              {key && <TermPanel termKey={key} onClose={close} seriesDays={data.method.series_days} panelRef={panelRef} />}
            </div>
          </section>

          <div className="tpl-endnotes">
            <div className="tpl-endnotes__cols">
              <div>
                <h3 className="tpl-sources__title">How this is counted</h3>
                <ul className="tpl-endnotes__fn mb-ct__how">
                  <li>The posts are the ones AI Watch collects each day from the communities, accounts and lists it follows. Every post is counted, whatever platform it came from; no figure here is split by platform.</li>
                  <li>A term is counted once per post, however often the post repeats it. Spellings that differ only in capitals, spaces or hyphens are one term; a plural and its singular are joined only where a person decided they name the same thing.</li>
                  <li>A model is counted by its full name: a post about Claude Opus 5.5 does not count for Claude Opus 5. A name that starts several models&apos; names, like Claude Opus or GPT-6, is a model family: its row counts every version.</li>
                  <li>A day counts once a later collection run has covered it. Each run looks back {data.method.lookback_days} days; the day collection began, the latest day, and any day a missed run left uncovered are left out and shown as not collected, never as zero.</li>
                  {/* #703 review, A: the busiest communities are read as one newest page per run
                      (measured in docs/measurements/community-trends-collection-reach-2026-12-01.md). */}
                  <li>The busiest communities are read as their newest page of posts on each run, and on a busy day that page reaches back less than a day. For them, a day&apos;s count is what those pages reached, not every post they had. The other sources are read back over the whole window.</li>
                  {data.method.sources_left_out_of_counts && <li>Posts from some sources are not counted on this page.</li>}
                  <li>A term needs {data.min_posts} posts in the window to be listed; {num(data.under_min)} more were named fewer times.</li>
                  <li>A count says how often a term came up, not whether people liked it.</li>
                  {data.method.posts_without_text > 0 && (
                    <li>{num(data.method.posts_without_text)} posts in the window no longer hold their text (people’s own lives, cleared after {data.method.text_cleared_after_days} days), so they count for topics but cannot be read for a model’s name.</li>
                  )}
                </ul>
              </div>
              <div className="tpl-sources">
                <h3 className="tpl-sources__title">More</h3>
                <ul className="mb-ct__more">
                  <li><Link to="/discussions">Discussions</Link></li>
                  <li><Link to="/evidence">Evidence feed</Link></li>
                  <li><Link to="/ai-news-headlines">AI model updates</Link></li>
                </ul>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

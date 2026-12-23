import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'
import { useFollowed } from '../follow/follow'
import { approvedUpdates, modelPath } from '../api'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import calendarArt from '../design/art/tools-calendar.svg.html?raw'
import { useHead } from '../seo/head'
import { aiUpdates } from '../seo/pages'
import { labelNow } from '../models/updateLabel'
import '../design/updates.css'

/**
 * AI UPDATES, /ai-news-headlines (2026-10-30, Parvathi): public. Short headlines on what changed in
 * AI models - launches, price changes, retirements, benchmark results, weekly
 * round-ups - each one approved on the signed-in Updates page
 * (routes/Updates.jsx, Manage). The home page's strip shows the few that were
 * also published; this page is the longer record, `window_days` back.
 *
 * The words are Manage's as they are now: the chosen style, or a person's edit.
 * Every price headline carries "Verify with the provider": a listed price can be
 * the provider's own change or only the router's.
 *
 * ON THE TEAM'S LIBRARY (T16, handover batch 06; anooj, 2026-12-15), top to
 * bottom: the masthead with the calendar plate; §1 the last 7 days by kind,
 * every kind printed and a zero in grey, never hidden; §2 what is announced
 * and not in effect yet, as "In N days" rows; §3 the feed, with kind tabs
 * (arrow keys) and stamped cards grouped by week, newest first. Every update
 * is a headline and one line with no story behind it, so no card is a teaser.
 * A headline about one model links to that model's page (a benchmark result to
 * its AI benchmarks page). The kind lives in the address (`?section=pricing`)
 * so a view can be sent to somebody.
 *
 * ONE TAB AGAIN (2026-11-29, anooj): the "General AI news" tab (2026-11-24,
 * Parvathi) moved to the News page, /ai-news, so a headline is on one page
 * only. `?tab=news` redirects there; `?tab=models` and `?section=` still work.
 */

/** The page's kinds, each `of` the update kinds it shows; the three price kinds
 *  read as one, "Price". (`of`, not `kinds`: that is an API field's name, and the
 *  field audit reads `.kinds` here as its reader.) `stat` is its word in §1. */
const SECTIONS = [
  { key: 'all', label: 'All', of: null },
  { key: 'launches', label: 'Launch', stat: 'Launch', of: ['launch'] },
  { key: 'retiring', label: 'Retiring', stat: 'Retiring', of: ['retiring'] },
  { key: 'pricing', label: 'Price', stat: 'Price', of: ['price_cut', 'price_rise', 'price_change'] },
  { key: 'benchmarks', label: 'Benchmark', stat: 'Benchmark', of: ['benchmark'] },
  { key: 'roundups', label: 'Round-up', stat: 'Round-up', of: ['roundup'] },
]
/** T16's stamp per kind: its class and glyph. The word is the update's own
 *  label ("Price cut", "Retiring"), so a price card still says which way. */
const STAMP = {
  launch: ['mib-stamp mib-stamp--launch mib-stamp--sm', '↑'],
  retiring: ['mib-stamp mib-stamp--retiring mib-stamp--sm', '↓'],
  price_cut: ['mib-stamp mib-stamp--roundup mib-stamp--sm', '$'],
  price_rise: ['mib-stamp mib-stamp--roundup mib-stamp--sm', '$'],
  price_change: ['mib-stamp mib-stamp--roundup mib-stamp--sm', '$'],
  benchmark: ['mib-stamp mib-stamp--benchmark mib-stamp--sm', '◇'],
  roundup: ['mib-stamp mib-stamp--roundup mib-stamp--sm', '≡'],
}
const OTHER_STAMP = ['mib-stamp mib-stamp--neutral mib-stamp--sm', '·']
const PAGE = 24
const DAY = 86400000

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
// A model name never breaks at its hyphen ("GPT-" / "6.1 Sol"): non-breaking
// hyphens look the same and keep the name on one line.
const keep = (text) => (text || '').replace(/(\w)-(?=\w)/g, '$1‑')

const utcDay = (iso) => new Date(`${iso}T00:00:00Z`)
const todayIso = () => new Date().toISOString().slice(0, 10)
const daysFrom = (iso) => Math.round((utcDay(iso) - utcDay(todayIso())) / DAY)
const fmtShort = (iso) => utcDay(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const fmtLong = (iso) => utcDay(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
/** A card's date as a reader says it: Today, Yesterday, or "Wed 28 Oct". */
function friendly(iso) {
  const d = daysFrom(iso)
  if (d === 0) return 'Today'
  if (d === -1) return 'Yesterday'
  return utcDay(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' })
}
/** How far off an announced change is. */
function countdown(iso) {
  const d = daysFrom(iso)
  if (d <= 0) return 'Today'
  if (d === 1) return 'Tomorrow'
  return `In ${d} days`
}
// UTC, the same clock as the cards' "Today / Yesterday" (`todayIso` above):
// in the reader's timezone the header and the cards could name different days.
const today = () => new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const checked = (iso) => `${new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
})} UTC`
const inSection = (u, s) => !s.of || s.of.includes(u.kind)

/** The Monday that starts a date's week (UTC), as an ISO date. */
function weekOf(iso) {
  const d = utcDay(iso)
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
  return d.toISOString().slice(0, 10)
}
function weekLabel(week) {
  const now = weekOf(todayIso())
  const prev = utcDay(now)
  prev.setUTCDate(prev.getUTCDate() - 7)
  if (week === now) return 'This week'
  if (week === prev.toISOString().slice(0, 10)) return 'Last week'
  return `Week of ${utcDay(week).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' })}`
}
/** Updates by week, newest first. */
function byWeek(items) {
  const groups = []
  for (const u of items) {
    const week = weekOf(u.date)
    const last = groups[groups.length - 1]
    if (last && last.week === week) last.items.push(u)
    else groups.push({ week, items: [u] })
  }
  return groups
}

/** Where a headline leads: the one model's page, its benchmarks for a benchmark
 *  result, the latest releases for a group of launches; a round-up and a group
 *  of price moves have no single page and stay plain text. */
function linkOf(u) {
  const ids = u.models || []
  if (ids.length === 1) {
    return u.kind === 'benchmark' ? `/ai-benchmarks/${modelPath(ids[0])}` : `/ai-models/${modelPath(ids[0])}`
  }
  if (u.kind === 'launch') return '/ai-models/latest'
  return null
}

/** A headline, linked when it has somewhere to go. */
function Head({ u, as: Tag, className }) {
  const to = linkOf(u)
  return <Tag className={className}>{to ? <Link to={to}>{keep(u.headline)}</Link> : keep(u.headline)}</Tag>
}

/** "Listed price - verify with the provider", under every price headline. */
function Verify() {
  return (
    <p className="mb-up__verify">
      <span className="mib-evidence mib-evidence--claim" tabIndex={0}
            title="Seen in OpenRouter's listed price. Confirm on the provider's own pricing page before relying on it.">
        <span className="mib-evidence__glyph" aria-hidden="true">?</span>
        <span className="mib-evidence__text">Listed price - verify with the provider</span>
      </span>
    </p>
  )
}

/** One update as T16's stamped card. */
function Card({ u }) {
  const [cls, glyph] = STAMP[u.kind] || OTHER_STAMP
  return (
    <article className="tpl-ucard">
      <p className="tpl-ucard__meta">
        <span className={cls}><span className="mib-stamp__glyph" aria-hidden="true">{glyph}</span>{labelNow(u)}</span>
        <time dateTime={u.date}>{friendly(u.date)}</time>
      </p>
      <Head u={u} as="h4" className="tpl-ucard__t" />
      <p className="tpl-ucard__d">{u.detail}</p>
      {u.verify && <Verify />}
    </article>
  )
}

/**
 * The last 7 days, counted by kind (T16 §1). Every kind is printed and a zero
 * is grey, never hidden; a count opens its kind below. When the benchmarks
 * data could not be read, its count is "—", never 0 (rule 6). Not "This week":
 * the cards group by calendar week, and a Saturday launch counted here on a
 * Friday sits under "Last week" there.
 */
function lastWeek(items, unread) {
  const since = new Date(Date.now() - 6 * DAY).toISOString().slice(0, 10)
  return SECTIONS.filter((s) => s.of).map((s) => ({
    ...s,
    n: items.filter((u) => inSection(u, s) && (u.upcoming || u.date >= since)).length,
    unknown: unread && s.key === 'benchmarks',
  }))
}

function Stats({ stats, onPick }) {
  return (
    <dl className="tpl-ustats">
      {stats.map((c) => (
        <div key={c.key} className={c.n || c.unknown ? 'tpl-ustat' : 'tpl-ustat is-zero'}>
          <dt>{c.stat}</dt>
          <dd>
            {c.unknown ? <span title="The benchmarks data isn't reachable right now">—</span>
              : c.n ? (
                <button type="button" className="mb-up__statn" onClick={() => onPick(c.key)}
                        aria-label={`${plural(c.n, 'update')}: ${c.stat}. Show them`}>{c.n}</button>
              ) : 0}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** The masthead's sentence, from the same counts as §1. */
function leadOf(stats, next) {
  const words = { launches: ['launch', 'launches'], retiring: ['retirement', 'retirements'], pricing: ['price change', 'price changes'],
    benchmarks: ['benchmark result', 'benchmark results'], roundups: ['round-up', 'round-ups'] }
  const known = stats.filter((c) => !c.unknown && c.n)
  const total = known.reduce((n, c) => n + c.n, 0)
  const parts = known.map((c) => `${c.n} ${c.n === 1 ? words[c.key][0] : words[c.key][1]}`)
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]
  return (
    <>
      {/* ONE COUNT AND ONE DATE (writing handover, 2026-12-22): "3 updates
          ...: 3 launches" said one number twice, and the next change carried
          both a countdown and its date. */}
      {!total ? 'No updates in the last seven days.'
        : parts.length > 1 ? `${plural(total, 'update')} in the last seven days or still ahead: ${list}.`
          : `${list[0].toUpperCase()}${list.slice(1)} in the last seven days or still ahead.`}
      {next && (
        <>
          {' '}<span className="mib-highlight">The next change lands on <span className="mib-circle">{fmtShort(next.date)}</span></span>:{' '}
          {keep(next.headline)}.
        </>
      )}
    </>
  )
}

export default function AiUpdates() {
  useHead(aiUpdates())
  const [params, setParams] = useSearchParams()
  // GENERAL AI NEWS MOVED OUT (2026-11-29, anooj): it lives on the News page
  // (/ai-news) only, so one headline is never on two pages. An old link to the
  // news tab lands there.
  const toNews = params.get('tab') === 'news'
  const section = SECTIONS.find((s) => s.key === params.get('section')) || SECTIONS[0]
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [shown, setShown] = useState(PAGE)

  useEffect(() => {
    let live = true
    approvedUpdates().then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [])
  useEffect(() => { setShown(PAGE) }, [section.key])

  // ONLY MY MODELS (2026-11-02, prototype): the visitor's Follow list
  // (follow/follow.js) narrows every kind to updates about those models.
  // Shown only when something is followed; kept in the address as ?mine=1.
  const [mineIds] = useFollowed()
  const mine = params.get('mine') === '1' && mineIds.length > 0
  const everything = useMemo(() => data?.updates || [], [data])
  const all = useMemo(() => (mine
    ? everything.filter((u) => (u.models || []).some((id) => mineIds.includes(id)))
    : everything), [everything, mine, mineIds])
  const upcoming = useMemo(() => all.filter((u) => u.upcoming).sort((a, b) => a.date.localeCompare(b.date)), [all])
  // On "All" the announced changes are §2's rows, not cards too.
  const cards = useMemo(() => (section.key === 'all'
    ? all.filter((u) => !u.upcoming)
    : all.filter((u) => inSection(u, section))), [all, section])
  // Each tab's count is the cards it shows, so "All" leaves out §2's rows as
  // its cards do; otherwise "All 1" sat over "Nothing of this kind".
  const counts = useMemo(() => Object.fromEntries(SECTIONS.map((s) => [s.key,
    s.key === 'all' ? all.filter((u) => !u.upcoming).length : all.filter((u) => inSection(u, s)).length])), [all])
  // AN OUTAGE IS SAID (rule 6, #592 review): without the benchmarks data no
  // benchmark update can be worded, and "nothing in this kind" would be false.
  const unread = !!data?.benchmarks_unread
  const stats = useMemo(() => lastWeek(all, unread), [all, unread])
  const unreadNote = unread && (
    <p className="mb-up__notice" role="status">
      Benchmark results can&apos;t be shown right now: the benchmarks data isn&apos;t reachable. They&apos;ll be back shortly.
    </p>
  )

  const toggleMine = () => {
    const next = new URLSearchParams(params)
    if (mine) next.delete('mine'); else next.set('mine', '1')
    setParams(next, { replace: true })
  }
  const pick = (key) => {
    const next = new URLSearchParams(params)
    if (key === 'all') next.delete('section'); else next.set('section', key)
    setParams(next, { replace: true })
  }
  const pickAndShow = (key) => {
    pick(key)
    document.getElementById('h-u-3')?.scrollIntoView({ block: 'start' })
  }
  const move = (e, i) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    e.preventDefault()
    const s = SECTIONS[(i + step + SECTIONS.length) % SECTIONS.length]
    pick(s.key)
    document.getElementById(`ut-${s.key}`)?.focus()
  }

  if (toNews) return <Navigate to="/ai-news" replace />

  const filed = everything.filter((u) => !u.upcoming).length
  const ahead = everything.filter((u) => u.upcoming).length

  return (
    <article className="mb-up" aria-labelledby="h1-u">
      <section className="tpl-mx tpl-mx--upd" aria-labelledby="h1-u">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            {/* THE TRAIL BACK (feat/models-pages, 2026-11-30): this page sits
                in the Models menu, so it climbs to Models like its siblings. */}
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/ai-models">Models</Link></li>
                <li><span aria-current="page">AI model updates</span></li>
              </ol>
            </nav>
            {/* The page's browser title already said this better (writing
                handover, 2026-12-22, 1C). */}
            <h1 className="tpl-mx__title" id="h1-u">AI model launches, price changes and <span className="mib-underline mib-underline--ink">retirements</span></h1>
            {/* When the list was last checked, not the reader's date (2026-12-07):
                a kept list under today's date read as "issued today". */}
            <p className="tpl-mx__meta">
              {data?.built_at ? `List checked ${checked(data.built_at)}` : today()}
              {data && !data.updates_unread && <> · {plural(filed, 'update')} in the last {data.window_days} days · {ahead} coming up</>}
            </p>
            {data && !data.updates_unread && all.length > 0 && <p className="tpl-mx__lead">{leadOf(stats, upcoming[0])}</p>}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={calendarArt} tone="t2" small num="Plate 1"
                   caption={data && !data.updates_unread
                     ? `The calendar. ${plural(filed, 'update')} filed in the last ${data.window_days} days; ${plural(ahead, 'date')} still ahead.`
                     : 'The calendar: launches, price moves, retirements and results, by date.'} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Coming up</span>
              An announced retirement is listed with its date until it lands, then moves into the feed.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">From the source</span>
              Each headline comes from data we track: listings and prices from OpenRouter, and the public benchmark
              leaderboards we follow.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-upd">
        {error && <p className="mb-up__wait" role="alert">The updates could not be loaded just now. Please try again in a minute.</p>}
        {!data && !error && <p className="mb-up__wait">Reading the updates…</p>}
        {/* The review tables missing (#592 review, point 5): said, never "no updates yet". */}
        {data?.updates_unread && (
          <p className="mb-up__notice" role="status">The updates can&apos;t be shown right now. Please check back shortly.</p>
        )}
        {data && !everything.length && !data.updates_unread && (unreadNote || <p className="mb-up__wait">No updates from the last {data.window_days} days yet. Check back soon.</p>)}

        {data && everything.length > 0 && (
          <>
            <section className="tpl-sec" aria-labelledby="h-u-1">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={1} label="Last 7 days" />
                  <h2 className="tpl-h2" id="h-u-1">The last seven days, by kind</h2>
                </header>
              </div>
              <Stats stats={stats} onPick={pickAndShow} />
              <p className="tpl-caption">
                Each count is of the updates a person on the team approved, dated in the last seven days, and of the
                announced changes still ahead. A model added without an approved update is not counted here;{' '}
                <Link to="/ai-models">Models</Link> lists every release date in the catalogue.
              </p>
            </section>

            <section className="tpl-sec" aria-labelledby="h-u-2">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={2} label="Coming up" count={upcoming.length} />
                  <h2 className="tpl-h2" id="h-u-2">Announced, not yet in effect</h2>
                </header>
              </div>
              {upcoming.length ? (
                <ol className="tpl-coming">
                  {upcoming.map((u) => (
                    <li key={u.key} className="tpl-coming__row">
                      <p className="tpl-coming__in"><b>{countdown(u.date)}</b></p>
                      <p className="tpl-coming__date"><time dateTime={u.date}>{fmtLong(u.date)}</time></p>
                      <div className="mb-up__comingt">
                        <Head u={u} as="p" className="tpl-coming__t" />
                        <p className="tpl-ucard__d">{u.detail}</p>
                      </div>
                    </li>
                  ))}
                </ol>
              ) : <p className="mb-up__wait">Nothing announced{mine ? ' for the models you follow' : ''} is still ahead.</p>}
            </section>

            <section className="tpl-sec" aria-labelledby="h-u-3">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={3} label="The feed" count={cards.length} />
                  <h2 className="tpl-h2" id="h-u-3">Every update, by week</h2>
                </header>
              </div>
              <div className="mb-up__bar">
                <div className="mib-tabs__list tpl-utabs" role="tablist" aria-label="Kind of update">
                  {SECTIONS.map((s, i) => (
                    <button key={s.key} type="button" role="tab" className="mib-tab" id={`ut-${s.key}`}
                            aria-selected={section.key === s.key} aria-controls="up-feed" tabIndex={section.key === s.key ? 0 : -1}
                            onClick={() => pick(s.key)} onKeyDown={(e) => move(e, i)}>
                      <span className="mib-tab__label">{s.label}</span>
                      <span className="mib-tab__count">{unread && s.key === 'benchmarks' ? '—' : counts[s.key]}</span>
                    </button>
                  ))}
                </div>
                {mineIds.length > 0 && (
                  <button type="button" className="mib-chip mib-chip--sm" aria-pressed={mine} onClick={toggleMine}
                          title="The models you follow (on a model's page)">
                    Only my models <span className="mib-chip__count">{mineIds.length}</span>
                  </button>
                )}
              </div>
              <div role="tabpanel" id="up-feed" aria-labelledby={`ut-${section.key}`}>
                {(section.key === 'all' || section.key === 'benchmarks') && unreadNote}
                {mine && !all.length && (
                  <p className="mb-up__wait">None of the updates in the last {data.window_days} days is about a model you follow.{' '}
                    <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={toggleMine}>Show all updates</button></p>
                )}
                {cards.length ? byWeek(cards.slice(0, shown)).map((g) => (
                  <section key={g.week} className="tpl-ugroup" aria-labelledby={`ug-${g.week}`}>
                    <h3 className="tpl-ugroup__h" id={`ug-${g.week}`}>{weekLabel(g.week)}<small>{g.items.length}</small></h3>
                    <ul className="tpl-ucards">
                      {g.items.map((u) => <li key={u.key}><Card u={u} /></li>)}
                    </ul>
                  </section>
                )) : all.length > 0 && !(unread && section.key === 'benchmarks') && (
                  <p className="mb-up__wait">
                    {section.key === 'all' && upcoming.length
                      ? `Nothing has taken effect in the last ${data.window_days} days; what is announced is under Coming up, above.`
                      : `Nothing of this kind in the last ${data.window_days} days.`}
                  </p>
                )}
                {cards.length > shown && (
                  <div className="mib-showmore">
                    <span className="mib-showmore__status" aria-live="polite">Showing {shown} of {cards.length}</span>
                    <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setShown((n) => n + PAGE)}>
                      Show older ({cards.length - shown} more)
                    </button>
                  </div>
                )}
              </div>
            </section>

            <div className="tpl-endnotes">
              <div className="tpl-endnotes__cols">
                <div>
                  <h3 className="tpl-sources__title">About these updates</h3>
                  <p className="tpl-sources__note">
                    Each headline comes from data we track: new and retiring models and listed prices from OpenRouter, and
                    results from the public benchmark leaderboards we follow. A price headline compares the new price with the
                    price that had held before it, so a brief blip is not news. A listed price can be the provider&apos;s own
                    change or only the router&apos;s, so confirm it on the provider&apos;s pricing page before relying on it.
                  </p>
                </div>
                <div className="tpl-sources">
                  <h3 className="tpl-sources__title">More</h3>
                  <ul className="mb-up__more">
                    <li><Link to="/ai-models/latest">Latest AI model releases</Link></li>
                    <li><Link to="/ai-model-pricing">AI model pricing</Link></li>
                    <li><Link to="/ai-benchmarks">AI benchmarks</Link></li>
                  </ul>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </article>
  )
}

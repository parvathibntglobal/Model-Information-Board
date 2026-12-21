import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import PageLinks, { ADMIN } from '../components/PageLinks'
import IndustryAIInfo from '../components/IndustryAIInfo'
import { aiWatch, aiWatchPosts } from '../api'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import { fmtDayUtc } from '../dates'
import { Bars, KIND_LABEL, PLATFORM_LABEL, REASON_LABEL, STAGE_LABEL, TYPE_LABEL, countedAt, jumpTo, n } from '../industry-ai/parts'
import { FLAG_LABEL, FilteredNotStored, Item, JEV_FILTER_LABEL, JEV_KIND_LABEL, SORT_LABEL, flagLabel, shorten } from '../industry-ai/posts'
import '../styles/industry-ai.css'

/**
 * AI WATCH (2026-11-25, Parvathi; anooj's proposal on #667): what the AI Watch
 * pipeline found - the newest posts of the watched communities, accounts and lists,
 * read with no keyword. Signed in. Every post a watch list found is counted here,
 * whether or not the old keyword search also found it (iai-20, 2026-12-15;
 * judge/industry_ai/view.py WATCH_ARM). The keyword search saves no posts now.
 *
 * KEPT POSTS ONLY (Parvathi, 2026-12-15): dropped and not-readable posts are counted
 * (the totals and "What was not kept"), never listed.
 *
 * TABS: Feed (General AI posts, AI Watch's main yield; or every kept post),
 * Sources (each watched community, account and list: what it found, kept and lost),
 * People (one person across platforms, `watch.people`), Mentions (watched posts that
 * name an industry, linking to its page), Filtered (what the rules removed, and why).
 * The Info view explains the pipeline and lists its watch lists from the contract.
 *
 * Counts come from GET /ai-watch, posts from GET /ai-watch/posts; both say when they
 * were counted (rule 11). No number is written here: every figure is from the API.
 */

const TABS = ['feed', 'sources', 'people', 'mentions']
const TAB_LABEL = { feed: 'Feed', sources: 'Sources', people: 'People', mentions: 'Mentions an industry' }
/** What a not-readable post's media was (`media_kind`, collect/industry_ai/media.py). */
const MEDIA_LABEL = { image: 'A picture', gallery: 'Several pictures', video: 'A video' }
/** What reading a not-readable picture's text did (`ocr_status`, #679 step 3, shadow
 *  mode). `not_tried` is a picture nobody tried to read - not "no text" (rule 4). */
const PICTURE_READ_LABEL = {
  ok: 'Text read', no_text: 'No text found', failed: 'Could not be read', too_large: 'Too large',
  over_cap: 'Over the run’s limit', refused: 'Refused by robots.txt', not_tried: 'Not tried',
}
// The filters the industry pages had and AI Watch lacked - flag, sub-group, industry
// word, AI term, use-case stage - and "found in run" (Parvathi, 2026-12-15).
const FILTERS = ['type', 'platform', 'kind', 'flag', 'not_flag', 'domain', 'group', 'term', 'ai_term', 'stage', 'jev',
  'run', 'source', 'account', 'person', 'q']
const FILTER_LABEL = {
  type: 'Content type', platform: 'Platform', kind: 'Post form', domain: 'Industry', flag: 'Flag',
  not_flag: 'Without flag',
  group: 'Sub-group', term: 'Industry word', ai_term: 'AI term', stage: 'Use-case stage', run: 'Found in run',
  source: 'Source', account: 'X account', person: 'Person', q: 'Text contains', jev: 'Jev says',
}
/** A run id ("iai-20261214T132211-71ec88") as its UTC start: "14 Dec 2026, 13:22 UTC". */
function runWords(id) {
  const m = /^iai-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})/.exec(String(id))
  if (!m) return id
  const month = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m[2]) - 1]
  return `${Number(m[3])} ${month} ${m[1]}, ${m[4]}:${m[5]} UTC`
}
const PAGE = 25
/** AI Watch's orders (judge/industry_ai/view.py WATCH_SORTS): the domain pages' four,
 * plus `in_turn`, the default (2026-11-27, the AI Watch review, item 8). */
const WATCH_SORT_LABEL = { in_turn: 'Sources in turn', ...SORT_LABEL }
// The post list every click that changes it scrolls to (jumpTo).
const POSTS_ID = 'aiw-posts'
const PLATFORM_ORDER = ['x', 'reddit', 'bluesky', 'hackernews', 'instagram']
// `watch.people` keys are snake_case names (simon_willison -> Simon Willison).
const personName = (k) => k.split('_').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')
const plat = (p) => PLATFORM_LABEL[p] || p
const sorted = (counts) => Object.fromEntries(
  Object.entries(counts || {}).filter(([, v]) => v).sort((x, y) => y[1] - x[1]))

/** A source key ("watch:reddit:r/ClaudeAI") or an X handle, as the reader names it. */
function sourceWords(name, v) {
  if (name === 'source') {
    const [, p, ...rest] = String(v).split(':')
    const s = rest.join(':').replace(/^from:/, '').replace(/^ig:/, '@').replace(/^hn:list:/, '')
      .replace(/^hn:author:/, 'by ')
    return `${plat(p)} ${s}`
  }
  if (name === 'account') return `@${v}`
  if (name === 'person') return personName(v)
  if (name === 'flag' || name === 'not_flag') return flagLabel(v)
  if (name === 'run') return runWords(v)
  return v
}

function Select({ name, rows, value, onChange, labels, word, counts = true }) {
  const options = (rows || []).filter((r) => r.value)
  // The chosen value stays a choice even when the list's own filter takes it out of
  // the facet ("Without flag": no post left carries it; review of #801).
  if (value && !options.some((o) => o.value === value)) options.unshift({ value, items: null })
  if (!options.length && !value) return null
  return (
    <label className="iai-filter">
      <span>{FILTER_LABEL[name]}</span>
      <select value={value} onChange={(e) => onChange({ [name]: e.target.value })}>
        <option value="">Any</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>{shorten(labels?.[o.value] || (word ? word(o.value) : o.value))}{counts && o.items != null ? ` (${n(o.items)})` : ''}</option>
        ))}
      </select>
    </label>
  )
}

/** One list of AI Watch's posts, with its filters, in `scope`. */
function Posts({ scope, params, update }) {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [loading, setLoading] = useState(true)
  const [text, setText] = useState(params.get('q') || '')
  const sort = params.get('sort') || 'in_turn'
  const offset = Math.max(0, Number(params.get('offset')) || 0)
  const filters = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f, params.get(f) || ''])), [params])

  useEffect(() => {
    let alive = true
    setLoading(true)
    aiWatchPosts({ scope, sort, offset, limit: PAGE, ...filters })
      .then((d) => { if (alive) { setData(d); setErr(null) } })
      .catch((e) => alive && setErr(e.message))
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [scope, sort, offset, filters])

  if (err) return <p id={POSTS_ID} className="iai-error iai-anchor">Could not load the posts: {err}</p>
  if (!data) return <p id={POSTS_ID} className="dim iai-anchor">Loading posts…</p>
  const f = data.facets || {}
  const names = data.domain_names || {}
  const groupNames = data.group_names || {}
  // A post's groups come back as the bare group key (judge/industry_ai/view.py _items),
  // the filter's values as "<industry>/<group>": one name map for each.
  const postGroupNames = Object.fromEntries(Object.entries(groupNames).map(([k, v]) => [k.split('/')[1], v]))
  const active = FILTERS.filter((x) => filters[x])
  const last = Math.min(offset + PAGE, data.matching)
  const word = (name, v) => ({ type: TYPE_LABEL, platform: PLATFORM_LABEL, kind: KIND_LABEL, stage: STAGE_LABEL,
    domain: names, group: groupNames, jev: JEV_FILTER_LABEL }[name]?.[v] || sourceWords(name, v))

  return (
    <section id={POSTS_ID} className="stack stack-2 iai-anchor">
      <div className="iai-filterbar">
        <form className="iai-search" onSubmit={(e) => { e.preventDefault(); update({ q: text.trim() }) }}>
          <input type="search" value={text} onChange={(e) => setText(e.target.value)}
                 placeholder="Search the text" aria-label="Search the post text" />
        </form>
        <Select name="type" rows={f.type} value={filters.type} onChange={update} labels={TYPE_LABEL} />
        <Select name="platform" rows={f.platform} value={filters.platform} onChange={update} labels={PLATFORM_LABEL} />
        <Select name="kind" rows={f.kind} value={filters.kind} onChange={update} labels={KIND_LABEL} />
        <Select name="flag" rows={f.flag} value={filters.flag} onChange={update} word={flagLabel} />
        {/* No counts here: a flag's count is of posts WITH it (review of #801). */}
        <Select name="not_flag" rows={f.flag} value={filters.not_flag} onChange={update} word={flagLabel} counts={false} />
        {scope !== 'general' && <Select name="domain" rows={f.domain} value={filters.domain} onChange={update} labels={names} />}
        {scope !== 'general' && <Select name="group" rows={f.group} value={filters.group} onChange={update} labels={groupNames} />}
        <Select name="term" rows={f.term} value={filters.term} onChange={update} />
        <Select name="ai_term" rows={f.ai_term} value={filters.ai_term} onChange={update} />
        <Select name="stage" rows={f.stage} value={filters.stage} onChange={update} labels={STAGE_LABEL} />
        <Select name="jev" rows={f.jev} value={filters.jev} onChange={update} labels={JEV_FILTER_LABEL} />
        <Select name="run" rows={f.run} value={filters.run} onChange={update} word={runWords} />
        <label className="iai-filter">
          <span>Order</span>
          <select value={sort} onChange={(e) => update({ sort: e.target.value === 'in_turn' ? '' : e.target.value })}>
            {Object.entries(WATCH_SORT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
      </div>
      {active.length > 0 && (
        <div className="iai-active">
          <span className="dim iai-note">Filtered by</span>
          {active.map((name) => (
            <button type="button" key={name} className="chip" onClick={() => update({ [name]: '' })} title="Remove this filter">
              {FILTER_LABEL[name]}: {shorten(word(name, filters[name]), 50)} ×
            </button>
          ))}
          <button type="button" className="btn btn-ghost"
                  onClick={() => { setText(''); update(Object.fromEntries(FILTERS.map((x) => [x, '']))) }}>
            Clear all
          </button>
        </div>
      )}
      {sort === 'in_turn' && (
        <p className="dim iai-note">Sources in turn: platforms take turns, and within a platform each community, account
          or list gives its newest post, then its next newest, and so on, so a busy source cannot fill the first pages.
          Every post is still listed; choose &quot;Newest posted&quot; for strict date order.</p>
      )}
      {sort === 'engaged' && (
        <p className="dim iai-note">Most engaged: ordered by the platform&apos;s own counts (views, likes, comments and so on) added together, so X posts with view counts tend to come first.</p>
      )}
      {/* JEV DECIDES (2026-12-21): the list leaves out the posts Jev's hide rule names, and
          says how many. They stay stored and counted in every total; one click lists them. */}
      {data.jev_rule?.error && (
        <p className="iai-error iai-note">Jev&apos;s hide rule cannot be read, so nothing is hidden from this list: {data.jev_rule.error}.</p>
      )}
      {data.jev_rule?.hidden > 0 && (
        <p className="dim iai-note">
          Jev hid <b className="tnum">{n(data.jev_rule.hidden)}</b> post{data.jev_rule.hidden === 1 ? '' : 's'} from this list:
          it read {data.jev_rule.hidden === 1 ? 'it' : 'them'} as {(data.jev_rule.kinds || []).map((k) => (JEV_KIND_LABEL[k] || k).toLowerCase()).join(' or ')} and
          was at least <span className="tnum">{Math.round(data.jev_rule.min_confidence * 100)}%</span> sure.{' '}
          <button type="button" className="btn btn-ghost" onClick={() => update({ jev: 'would_hide' })}>List them</button>
        </p>
      )}
      {data.matching === 0
        ? <p className="dim">No posts match{active.length ? ' these filters' : ''}.</p>
        : <p className="dim iai-note">Showing {n(offset + 1)}–{n(last)} of {n(data.matching)}{loading ? ' · loading…' : ''}</p>}
      <ul className="iai-items">
        {data.items.map((it) => (
          <Item key={it.id} it={it} domainNames={names} groupNames={postGroupNames} domainKey={filters.domain || null} />
        ))}
      </ul>
      {data.matching > PAGE && (
        <div className="iai-pager">
          <button type="button" className="btn btn-ghost" disabled={offset === 0}
                  onClick={() => { update({ offset: String(Math.max(0, offset - PAGE)) }); jumpTo(POSTS_ID) }}>← Previous</button>
          <button type="button" className="btn btn-ghost" disabled={last >= data.matching}
                  onClick={() => { update({ offset: String(offset + PAGE) }); jumpTo(POSTS_ID) }}>Next →</button>
        </div>
      )}
      <p className="dim iai-note">
        Each post shows its text up to its first {n(data.excerpt_chars)} characters (most are shorter, so are shown
        whole), with a link to the original. Labels are set by code rules ({data.rules_version}); no language model
        read these posts.{countedAt(data.counted_at) && ` Counted at ${countedAt(data.counted_at)}.`}
      </p>
    </section>
  )
}

/** A source's flagged posts, flag by flag, as words (`flags` from GET /ai-watch). */
const flagWords = (flags) => Object.entries(flags || {}).sort((a, b) => b[1] - a[1])
  .map(([f, c]) => `${FLAG_LABEL[f] || f}: ${n(c)}`).join(' · ') || undefined

/** Every watched source on one platform, as a table folded under its heading. */
function SourceTable({ platform, rows, onOpen }) {
  // Saved, not yet labelled (#663): shown only when some are, so Found = Kept +
  // Filtered out + Waiting always reads true (#673 review, point 5).
  const waits = rows.some((r) => r.waiting > 0)
  // Not readable (iai-5): a picture or video with too few words to judge. Shown only
  // when some are, so Found = Kept + Filtered out + Waiting + Not readable.
  const unreads = rows.some((r) => r.unread > 0)
  const quiet = rows.filter((r) => r.listed && !r.found).length
  const gone = rows.filter((r) => !r.listed).length
  const kept = rows.reduce((s, r) => s + r.kept, 0)
  const byYield = [...rows].sort((a, b) => b.kept - a.kept || b.found - a.found
    || a.source.localeCompare(b.source))
  return (
    <details className="card iai-fold">
      <summary>
        <span>{plat(platform)}</span>
        <span className="dim iai-note">
          {n(rows.length - gone)} watched · {n(kept)} kept
          {quiet > 0 && ` · ${n(quiet)} nothing found yet`}
          {gone > 0 && ` · ${n(gone)} no longer listed`}
        </span>
      </summary>
      <div className="iai-table-wrap">
        <table className="iai-table">
          <thead>
            <tr>
              <th scope="col">Source</th>
              <th scope="col" className="tnum">Found</th>
              <th scope="col" className="tnum">Kept</th>
              <th scope="col" className="tnum">Filtered out</th>
              {waits && <th scope="col" className="tnum" title="Saved, not yet labelled: the next run or a relabel labels them">Waiting</th>}
              {unreads && <th scope="col" className="tnum" title="A picture or video with too few words to judge: not read, so not filtered out">Not readable</th>}
              <th scope="col" className="tnum" title="Kept posts carrying a flag for review (product support, short reply, heavy poster...): a busy source that is mostly flagged is the one to read first">Flagged</th>
              <th scope="col">Newest post</th>
            </tr>
          </thead>
          <tbody>
            {byYield.map((r) => (
              <tr key={`${r.key || r.account}-${r.source}`} className={r.found ? undefined : 'dim'}>
                <th scope="row">
                  {r.found > 0
                    ? <button type="button" className="iai-pick" onClick={() => onOpen(r)}>{r.source}</button>
                    : r.source}
                  {!r.listed && <span className="iai-tag">no longer listed</span>}
                </th>
                <td className="tnum">{n(r.found)}</td>
                <td className="tnum">{n(r.kept)}</td>
                <td className="tnum">{n(r.filtered)}</td>
                {waits && <td className="tnum">{n(r.waiting)}</td>}
                {unreads && <td className="tnum">{n(r.unread)}</td>}
                <td className="tnum" title={flagWords(r.flags)}>
                  {r.kept > 0 ? `${n(r.flagged)} (${Math.round((100 * r.flagged) / r.kept)}%)` : n(r.flagged)}
                </td>
                <td>{r.newest ? fmtDayUtc(r.newest) : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

export default function AIWatch() {
  useHead(PRIVATE.aiWatch)
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const showInfo = params.get('view') === 'info'
  const tab = TABS.includes(params.get('tab')) ? params.get('tab') : 'feed'
  const feedScope = params.get('scope') === 'kept' ? 'kept' : 'general'

  useEffect(() => {
    let alive = true
    aiWatch().then((d) => alive && setData(d)).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [])

  const update = (changes) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)))
    if (!('offset' in changes)) next.delete('offset')
    setParams(next)
  }
  /** A bar or a row picks a filter: apply it, then show the posts it picked. */
  const show = (changes) => { update(changes); jumpTo(POSTS_ID) }
  /** A new tab starts with no filters: each tab is its own list. */
  const pick = (t, extra = {}) => {
    const next = new URLSearchParams()
    if (t !== 'feed') next.set('tab', t)
    Object.entries(extra).forEach(([k, v]) => v && next.set(k, v))
    setParams(next)
  }
  const openSource = (r) => {
    pick('feed', { scope: 'kept', ...(r.account ? { account: r.account } : { source: r.key }) })
    jumpTo(POSTS_ID)
  }

  const byPlatform = useMemo(() => {
    const out = {}
    for (const s of data?.sources || []) (out[s.platform] = out[s.platform] || []).push(s)
    return out
  }, [data])
  const platforms = [...PLATFORM_ORDER.filter((p) => byPlatform[p]),
    ...Object.keys(byPlatform).filter((p) => !PLATFORM_ORDER.includes(p))]
  const counts = {
    // The General AI feed leaves out posts kept only on the no_ai_term flag (iai-21).
    feed: data ? data.general - (data.general_no_ai_term || 0) : undefined, sources: data?.sources?.filter((s) => s.listed).length,
    people: data?.people?.length, mentions: data?.mentions,
  }
  const last = data?.last_run

  return (
    <div className="shell section-tight stack stack-4">
      <header className="stack stack-1">
        <div className="iai-head-row">
          <div className="stack stack-1">
            <span className="eyebrow">Watched accounts and communities</span>
            <h1 className="iai-h1">AI Watch{showInfo && <span className="dim"> · Info</span>}</h1>
          </div>
          <div className="page-links">
            {/* No public page: AI Watch is signed in. */}
            <PageLinks links={[
              { to: ADMIN.section('ai-watch'), label: 'Admin', title: 'Admin → Board & content → AI Watch' },
              { to: ADMIN.scheduler('industry-ai'), label: 'Schedule', title: 'Admin → Scheduler → AI Watch' },
            ]} />
            <button type="button" className="btn btn-ghost iai-info-btn" aria-pressed={showInfo}
                    onClick={() => update({ view: showInfo ? '' : 'info' })}>
              {showInfo ? '← Counts' : 'ⓘ Info'}
            </button>
          </div>
        </div>
        <p className="dim iai-lede">
          What the people, communities and lists we watch are saying about AI: the newest posts of chosen X,
          Reddit, Bluesky, Hacker News and Instagram sources, read with no keyword. Most name no industry.
        </p>
        {data && !data.reason && (
          <p className="dim iai-note">
            AI Watch is {data.enabled === true ? 'on' : data.enabled === false ? 'off in the contract (runs started by hand only)' : 'not set'}.
            {last && <> Last run {fmtDayUtc(last.finished_at || last.started_at) || '–'} ({last.mode}, {last.status}).</>}
            {countedAt(data.counted_at) && <> Counted at {countedAt(data.counted_at)}; recounted on a visit after 10 minutes, and recounted when over an hour old.</>}
          </p>
        )}
      </header>

      {showInfo && <IndustryAIInfo />}

      {!showInfo && err && <p className="iai-error">Could not load: {err}</p>}
      {!showInfo && !data && !err && <p className="dim">Loading…</p>}
      {!showInfo && data?.reason && <p className="iai-error">{data.reason}</p>}

      {!showInfo && data && !data.reason && (
        <>
          <div className="iai-totals">
            {/* EACH FIGURE SAYS WHAT IT COUNTS (2026-12-17, Parvathi): a tooltip per figure,
                and "What these numbers mean" below. General AI is ONE number here and on
                the Feed tab: posts kept only on the no_ai_term flag are counted apart. */}
            <div title="Kept + filtered out + not readable + waiting to be labelled. Once filtered-out posts are deleted, only the stored ones.">
              <b className="tnum">{n(data.collected)}</b>
              <span>{data.filtered_storage?.since ? 'posts stored' : 'posts collected'}</span></div>
            <div title="Every post AI Watch kept, flagged ones included: a flag marks a post, it never hides it.">
              <b className="tnum">{n(data.kept)}</b><span>kept</span></div>
            <div title="Kept posts filed under no industry, as the General AI feed lists them.">
              <b className="tnum">{n(data.general - (data.general_no_ai_term || 0))}</b><span>General AI</span></div>
            {data.general_no_ai_term > 0 && (
              <div title="Kept only because they come from a watched subreddit or Instagram account; they name no AI term, so the General AI feed leaves them out.">
                <b className="tnum">{n(data.general_no_ai_term)}</b><span>kept, name no AI term</span></div>
            )}
            <div title="Kept posts filed under at least one industry, each post counted once (the Mentions tab counts per industry).">
              <b className="tnum">{n(data.mentions)}</b><span>mention an industry</span></div>
            <div title="Dropped by a rule, with its reason (What was not kept, below). Not listed.">
              <b className="tnum">{n(data.filtered)}</b><span>filtered out</span></div>
            <div title="Who wrote the kept posts: a person followed on several platforms counts once; anyone else once per platform account. A post with no author given is not counted.">
              <b className="tnum">{n(data.authors)}</b><span>authors</span></div>
            {data.jev?.deciding && data.jev.hidden > 0 && (
              <div title="Kept posts Jev, a decision model, read as selling and was sure enough of that (Admin lists them). They are counted in the totals and left out of the lists; the Jev says filter lists them.">
                <b className="tnum">{n(data.jev.hidden)}</b><span>hidden by Jev</span></div>
            )}
            {data.pending > 0 && <div title="Saved by a run that stopped before labelling; the next run labels them.">
              <b className="tnum">{n(data.pending)}</b><span>waiting to be labelled</span></div>}
            {data.unread > 0 && <div title="A picture or video with too few words to judge: nobody read it, so it is not counted as filtered out.">
              <b className="tnum">{n(data.unread)}</b><span>not readable (picture or video)</span></div>}
          </div>
          <details className="iai-more">
            <summary>What these numbers mean</summary>
            <ul className="iai-note">
              <li><b>Posts collected</b> = kept + filtered out + not readable + waiting to be labelled.</li>
              <li><b>Kept</b> = General AI + kept with no AI term + mention an industry. Kept includes flagged posts:
                a flag marks a post for review and never hides it.</li>
              <li><b>General AI</b> is what the General AI feed lists: kept posts filed under no industry. Posts kept only
                because they come from a watched subreddit or Instagram account, naming no AI term, are counted apart.</li>
              <li><b>Mention an industry</b> counts each post once; the Mentions tab counts it under every industry it
                is filed under, so its bars can add up to more.</li>
              {data.jev?.deciding && <li><b>Hidden by Jev</b>: kept posts Jev read as selling and was at least{' '}
                {Math.round((data.jev?.min_confidence || 0) * 100)}% sure of, out of {n(data.jev?.of)} kept posts it has
                read. They are counted in every total above and left out of the lists; the Jev says filter lists them and
                Admin shows each one. Jev is a model: it can be wrong, and a post that ends in a pitch (a paid community,
                &quot;comment X and I&apos;ll send you&quot;) counts as selling.</li>}
              <li><b>Authors</b>: a person followed on several platforms counts once; anyone else once per account.</li>
              <li>Every figure covers AI Watch posts only (found by a watch list), never the old keyword search&apos;s
                archive.</li>
            </ul>
          </details>
          {data.collected === 0 && <p className="dim">Nothing collected yet: no run has read the watch lists.</p>}
          <FilteredNotStored s={data.filtered_storage} />
          {/* WHAT WAS NOT KEPT, COUNTED AND NEVER LISTED (Parvathi, 2026-12-15): the
              signed-in page lists kept posts only; dropped and not-readable posts are
              counted here by reason, so an absence still has its count (rule 4). */}
          <details className="iai-more">
            <summary>What was not kept: {n(data.filtered)} filtered out, {n(data.unread)} not readable (counted, not listed)</summary>
            <h3 className="iai-sub">Filtered out, by reason</h3>
            <Bars counts={sorted(Object.fromEntries(data.dropped.map((r) => [r.reason, r.items])))} labels={REASON_LABEL} />
            {/* WHICH PATTERN DROPPED THEM (iai-20, #760 review point 2): counted, so a
                wrong pattern shows as a number; only drops labelled since iai-20 carry one. */}
            {(data.dropped_by_pattern || []).length > 0 && (
              <>
                <h3 className="iai-sub">Which pattern dropped them</h3>
                <p className="dim iai-note">Posts dropped on a contract pattern (spam, promo, hiring, sign-up ad), by the pattern that
                  matched. Only posts labelled since rules version iai-20 record it.</p>
                <div className="iai-table-wrap">
                  <table className="iai-table">
                    <thead><tr><th scope="col">Reason</th><th scope="col">Pattern</th><th scope="col" className="tnum">Posts</th></tr></thead>
                    <tbody>
                      {data.dropped_by_pattern.map((r) => (
                        <tr key={`${r.reason}-${r.pattern}`}>
                          <td>{REASON_LABEL[r.reason] || r.reason}</td>
                          <td><code>{r.pattern}</code></td>
                          <td className="tnum">{n(r.items)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            <h3 className="iai-sub">Not readable: a picture or a video with too few words</h3>
            <p className="dim iai-note">
              This page reads words only. These posts&apos; content is in a picture or a video, and their few words
              cannot say whether they are about AI, so they are not counted as filtered out: nobody read them.
            </p>
            {Object.keys(data.unread_by_media || {}).length > 0 && (
              <Bars counts={sorted(data.unread_by_media)} labels={MEDIA_LABEL} />
            )}
            {Object.keys(data.unread_pictures_by_read || {}).some((k) => k !== 'not_tried') && (
              <>
                <h3 className="iai-sub">The text in their pictures (shadow mode)</h3>
                <p className="dim iai-note">
                  The first picture of a not-readable picture post is read for its text, where the picture&apos;s host
                  allows it. That text decides nothing yet: it is counted, and checked by hand, before it can.{' '}
                  With their picture&apos;s text,{' '}
                  <span className="tnum">{data.unread_pictures_would_pass}</span> would have passed the AI and
                  industry word check.
                </p>
                <Bars counts={sorted(data.unread_pictures_by_read)} labels={PICTURE_READ_LABEL} />
              </>
            )}
          </details>

          <div className="iai-tabbar" role="tablist" aria-label="What to show">
            {TABS.map((t) => (
              <button type="button" role="tab" key={t} aria-selected={tab === t}
                      className={`iai-tabbtn${tab === t ? ' iai-tabbtn-on' : ''}`} onClick={() => pick(t)}>
                {TAB_LABEL[t]} {counts[t] != null && <span className="iai-tabn tnum">{n(counts[t])}</span>}
              </button>
            ))}
          </div>

          {tab === 'feed' && (
            <section className="stack stack-2" role="tabpanel">
              <div className="iai-tabbar iai-tabbar-sub" role="tablist" aria-label="Which posts">
                <button type="button" role="tab" aria-selected={feedScope === 'general'}
                        className={`iai-tabbtn${feedScope === 'general' ? ' iai-tabbtn-on' : ''}`}
                        onClick={() => update({ scope: '' })}>
                  General AI <span className="iai-tabn tnum">{n(data.general - (data.general_no_ai_term || 0))}</span>
                </button>
                <button type="button" role="tab" aria-selected={feedScope === 'kept'}
                        className={`iai-tabbtn${feedScope === 'kept' ? ' iai-tabbtn-on' : ''}`}
                        onClick={() => update({ scope: 'kept' })}>
                  Every kept post <span className="iai-tabn tnum">{n(data.kept)}</span>
                </button>
              </div>
              <p className="dim iai-note">
                {feedScope === 'general'
                  ? 'Watched posts that name an AI term but no industry: AI news, launches, tools, how-tos and opinion.'
                  : 'Every post the watch lists kept: General AI and the posts that mention an industry, with the ones that name no AI term.'}
              </p>
              {/* WHAT THE DEFAULT FEED LEAVES OUT, SAID (iai-21; #766, anooj's answer C):
                  posts kept only on the no_ai_term flag, old or new, so the General AI
                  count and this list's length never seem to disagree (rules 4, 7). */}
              {feedScope === 'general' && data.general_no_ai_term > 0 && (
                <p className="dim iai-note">
                  {n(data.general_no_ai_term)} posts kept only because they come from a watched subreddit or
                  Instagram account, though they name no AI term, are not in this feed: see{' '}
                  <button type="button" className="iai-pick" onClick={() => update({ scope: 'kept' })}>Every kept post</button>,
                  or <button type="button" className="iai-pick" onClick={() => update({ scope: 'kept', flag: 'no_ai_term' })}>
                    filter by the flag</button>.
                </p>
              )}
              <details className="iai-more">
                <summary>What kind of posts</summary>
                <Bars counts={sorted(feedScope === 'general' ? data.general_by_type : data.by_type)} labels={TYPE_LABEL}
                      onPick={(v) => show({ type: v })} />
                {feedScope === 'kept' && (
                  <>
                    <h3 className="iai-sub">From</h3>
                    <Bars counts={sorted(data.by_platform)} labels={PLATFORM_LABEL} onPick={(v) => show({ platform: v })} />
                  </>
                )}
              </details>
              <Posts scope={feedScope} params={params} update={update} />
            </section>
          )}

          {tab === 'sources' && (
            <section className="stack stack-2" role="tabpanel">
              <p className="dim iai-note">
                Every community, account and list AI Watch reads, from the contract, with what it found. Open a
                platform; click a source to read its posts. &quot;Found&quot; counts every post the source brought in,
                kept or not. &quot;Flagged&quot; is how many of its kept posts
                carry a flag for review, and their share of its kept posts; point at it to see which flags. A source that found
                nothing is greyed: quiet, or worth checking.
                {/* #720 review, point 5: the yields count deleted posts from the record each
                    deletion keeps (iai_dropped, judge/industry_ai/view.py), so they stay whole. */}
                {data.filtered_storage?.since && <> Since {fmtDayUtc(data.filtered_storage.since)} a filtered-out post is
                  not stored, but &quot;Found&quot; and &quot;Filtered out&quot; still count it, from the short record
                  each deletion keeps (its link, the search that found it and why it was filtered out, never its text).</>}
              </p>
              <div className="stack stack-2">
                {platforms.map((p) => <SourceTable key={p} platform={p} rows={byPlatform[p]} onOpen={openSource} />)}
              </div>
            </section>
          )}

          {tab === 'people' && (
            <section className="stack stack-2" role="tabpanel">
              <p className="dim iai-note">
                People watched on more than one platform, each counted as one author. Kept posts by platform; click a
                name to read them.
              </p>
              {data.people.length === 0
                ? <p className="dim">No one is mapped across platforms in the contract.</p>
                : (
                  <div className="iai-table-wrap card">
                    <table className="iai-table">
                      <thead>
                        <tr><th scope="col">Person</th><th scope="col">Handles</th><th scope="col" className="tnum">Kept</th><th scope="col">By platform</th></tr>
                      </thead>
                      <tbody>
                        {[...data.people].sort((a, b) => b.kept - a.kept || a.key.localeCompare(b.key)).map((p) => (
                          <tr key={p.key} className={p.kept ? undefined : 'dim'}>
                            <th scope="row">
                              {p.kept > 0
                                ? <button type="button" className="iai-pick" onClick={() => { pick('feed', { scope: 'kept', person: p.key }); jumpTo(POSTS_ID) }}>{personName(p.key)}</button>
                                : personName(p.key)}
                            </th>
                            <td>{Object.entries(p.handles).map(([pl, h]) => `${plat(pl)} ${pl === 'x' ? `@${h}` : h}`).join(' · ')}</td>
                            <td className="tnum">{n(p.kept)}</td>
                            <td>{Object.entries(p.by_platform).map(([pl, v]) => `${plat(pl)} ${n(v)}`).join(' · ') || '–'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
            </section>
          )}

          {tab === 'mentions' && (
            <section className="stack stack-2" role="tabpanel">
              <p className="dim iai-note">
                Kept posts filed under an industry by code: at least two of that industry&apos;s keywords, one of them
                near an AI term. A post is filed under every industry it names that way, so it can count under two,
                and the bars can add up to more than the {n(data.mentions)} posts that mention an industry. Click an
                industry to read its posts.
              </p>
              <section className="card iai-card">
                <Bars counts={Object.fromEntries(data.mentioned.map((m) => [m.key, m.items]))}
                      labels={Object.fromEntries(data.mentioned.map((m) => [m.key, m.name]))}
                      picked={params.get('domain') || undefined}
                      onPick={(v) => show({ domain: v })} />
              </section>
              <Posts scope="mentions" params={params} update={update} />
            </section>
          )}

        </>
      )}
    </div>
  )
}

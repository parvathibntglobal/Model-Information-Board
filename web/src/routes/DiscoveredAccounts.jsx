import { Fragment, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import PageLinks, { ADMIN } from '../components/PageLinks'
import DiscoveredAccountsInfo from '../components/DiscoveredAccountsInfo'
import { Badge, Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { adminAccountDiscoveryDecide, adminDiscoveredAccounts } from '../api'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import { when } from '../scheduleWords'
import { CATEGORY_WORDS, LABEL_WORDS, NOT_QUALIFIED_WORDS, ROUTE_WORDS } from '../industry-ai/discovery'
import '../styles/industry-ai.css'

/**
 * DISCOVERED ACCOUNTS (PROPOSED, feat/iai-account-discovery, Parvathi 2026-12-11).
 * Signed in. GENUINE ACCOUNTS WITH REAL POSTS the keyword searches found: only accounts
 * that QUALIFIED on their own recent posts are stored, plus the queue still to look up;
 * a person marks each one verified. Not connected to AI Watch. Admin -> Account
 * discovery keeps the runs, their logs, the stats and each query's yield.
 *
 *   industry   a chip per industry (the keyword lists' domains) with its count; an
 *              account in two industries is listed in both, with each one's score
 *   status     qualified / needs recheck / queued or cut off / decided, each counted
 *   filters    platform, label; SORT by rank (the default), weeks seen, kept posts in
 *              searches, newest
 *   rank       an account with at least `rank_min_parts` of the seven parts known is
 *              RANKED by its trust score, highest first; the rest follow, as too
 *              little known to rank (PROPOSED rule-3 exception, CLAUDE.md). Every
 *              part is shown by its full name with the counts it was read from; an
 *              unknown part is "unknown", never 0. Computed by the server when read.
 *   a row      compact: rank, account, score, counts, labels; opened, its parts,
 *              profile, posts, the quality judge's rating and the decision
 *
 * Accounts SET ASIDE by the checks are not listed (Parvathi, 2026-12-11: "we don't
 * need them"): one count here, the reasons in the run log and Admin.
 *
 * WIRED to GET /admin/discovered-accounts (judge/industry_ai/discovery_view.py
 * accounts_view) and POST /admin/account-discovery/decide; the Info view to
 * GET /admin/discovered-accounts/info.
 */

const n = (v) => (v ?? 0).toLocaleString('en-GB')
const PLATFORM = { x: 'X', bluesky: 'Bluesky', reddit: 'Reddit (community)', devto: 'dev.to' }
const STATUSES = [
  // A new account is Qualified with a "new account" label (no Emerging tab since
  // 2026-12-11); one that qualified before and failed its last recheck Needs recheck.
  { key: 'looked', label: 'Qualified', groups: ['unflagged', 'flagged'] },
  { key: 'went_quiet', label: 'Needs recheck', groups: ['went_quiet'] },
  { key: 'not_looked_up', label: 'Queued or cut off', groups: ['cut_off', 'not_looked_up'] },
  { key: 'decided', label: 'Decided', groups: ['decided'] },
]
const SORTS = [
  { key: 'rank', label: 'Rank (trust score)' },
  { key: 'rating', label: 'Quality rating' },
  { key: 'weeks', label: 'Weeks seen in searches' },
  { key: 'kept', label: 'Kept posts in searches' },
  { key: 'newest', label: 'Newest first seen' },
]
const STATUS_WORDS = { seen: 'queued', looked_up: 'qualified', approved: 'verified', rejected: 'rejected', retired: 'verification withdrawn' }
const ACTION_WORDS = { approve: 'verified', reject: 'rejected', retire: 'verification withdrawn', reconsider: 'reconsidered' }

/** One listed row: an account in one industry (`dom`), with that industry's score. */
function rowsFor(accounts, industry) {
  const out = []
  for (const a of accounts) {
    if (industry === 'all') {
      out.push({ a, dom: a.best_domain || a.domains[0] })
    } else if (a.domains.includes(industry)) {
      out.push({ a, dom: industry })
    }
  }
  return out
}

/** The quality judge's verdict in words: its rating, its category (and a second one). */
const judgeLine = (a) => {
  const j = a.judge
  if (!j || j.rating == null) return null
  const cats = [j.category, j.category_2].filter(Boolean).map((c) => CATEGORY_WORDS[c] || c.replace(/_/g, ' '))
  return `rated ${j.rating} of 5 · ${cats.join(' and ')}`
}
const scoreOf = (r) => r.a.by_domain?.[r.dom]?.score || null
const newest = (r) => new Date(r.a.first_seen_at || 0).getTime()

function rankKey(r) {
  const s = scoreOf(r)
  return [s?.ranked ? 0 : 1, -(s?.total ?? -1), -(s?.known ?? 0), -r.a.weeks_seen, -r.a.kept_in_searches]
}

function cmp(x, y) {
  for (let i = 0; i < x.length; i += 1) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1
  return 0
}

function sortRows(rows, sort) {
  const by = {
    rank: (r) => rankKey(r),
    weeks: (r) => [-r.a.weeks_seen, -r.a.kept_in_searches],
    kept: (r) => [-r.a.kept_in_searches, -r.a.weeks_seen],
    newest: (r) => [-newest(r)],
    rating: (r) => [-(r.a.judge?.rating ?? 0), ...rankKey(r)],
  }[sort]
  return [...rows].sort((p, q) => cmp(by(p), by(q)) || p.a.account_id.localeCompare(q.a.account_id))
}

function ScoreCell({ s, partsTotal }) {
  if (!s) return <span className="dim">no score yet</span>
  return (
    <span className="disc-score">
      <strong className="tnum">{s.total ?? '—'}</strong>
      {s.max_known != null && <span className="dim tnum"> / {n(s.max_known)}</span>}
      <span className={`disc-known${s.ranked ? '' : ' disc-known-low'}`}>{n(s.known)} of {n(partsTotal)} known</span>
    </span>
  )
}

function Parts({ s }) {
  return (
    <table className="disc-parts">
      <tbody>
        {s.parts.map((p) => (
          <tr key={p.key}>
            <th scope="row">{p.name}</th>
            <td className="tnum">{p.points == null ? <span className="dim">unknown</span> : `${p.points} of ${p.max}`}</td>
            <td className="dim">{p.basis}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Profile({ p }) {
  if (!p) return <span className="dim">No profile read yet (it is read at the next lookup).</span>
  const counts = [
    p.followers != null && `${n(p.followers)} followers`,
    p.following != null && `${n(p.following)} following`,
    p.posts_count != null && `${n(p.posts_count)} posts`,
    p.verified === true && 'verified',
  ].filter(Boolean)
  return (
    <div className="stack" style={{ gap: 2 }}>
      <span>{p.bio == null ? <span className="dim">bio not read</span> : (p.bio.trim() || <span className="dim">no bio</span>)}</span>
      {counts.length > 0 && <span className="dim">{counts.join(' · ')}</span>}
    </div>
  )
}

function Details({ r, names, onDecide, busy }) {
  const { a, dom } = r
  const [reason, setReason] = useState('')
  const s = scoreOf(r)
  const c = a.by_domain?.[dom]?.counts
  const acct = a.account
  const decided = ['approved', 'rejected', 'retired'].includes(a.status)
  const act = (action) => onDecide(a, action, reason)
  return (
    <div className="disc-detail">
      {/* AT A GLANCE: each part's points, the account's own posts. Everything that
          explains (how each part was read, the profile, the counts, the quality judge)
          stays collapsed for whoever wants to read it (Parvathi, 2026-12-11). */}
      <div className="disc-glance">
        {s ? s.parts.map((p) => (
          <span key={p.key} className="disc-part">
            {p.name} <strong className="tnum">{p.points == null ? 'unknown' : `${p.points}/${p.max}`}</strong>
          </span>
        )) : <span className="dim">Not looked up yet: no score.</span>}
      </div>
      {judgeLine(a) && <span>Quality judge: {judgeLine(a)}.{a.judge.reason ? ` ${a.judge.reason}` : ''}</span>}
      {a.judge?.quotes?.length > 0 && (
        <details className="iai-collapse">
          <summary className="label">What the judge quoted ({a.judge.quotes.length})</summary>
          <div className="iai-collapse-body">
            {a.judge.quotes.map((q) => <div key={q} className="dim">&ldquo;{q}&rdquo;</div>)}
          </div>
        </details>
      )}
      {a.qualified_by?.[dom] && (
        <span>Qualified in {names[dom] || dom} {ROUTE_WORDS[a.qualified_by[dom]] || a.qualified_by[dom]}.</span>
      )}
      {a.published_at && <span className="dim">Copied to the shared database {when(a.published_at)}.</span>}
      {a.recheck && (
        <span className="dim">
          Last recheck {when(a.recheck.at)}: {a.recheck.reasons.map((x) => NOT_QUALIFIED_WORDS[x] || x).join(', ')}.
        </span>
      )}
      {a.sample_links.length > 0 && (
        <span>
          Its posts:{' '}
          {a.sample_links.map((u, i) => (
            <Fragment key={u}>{i > 0 && ' · '}<a href={u} target="_blank" rel="noopener noreferrer">post {i + 1}</a></Fragment>
          ))}
        </span>
      )}
      {s && (
        <details className="iai-collapse">
          <summary className="label">Why this score in {names[dom] || dom}</summary>
          <div className="iai-collapse-body">
            <Parts s={s} />
            {a.domains.length > 1 && (
              <span className="dim">
                Also in: {a.domains.filter((d) => d !== dom).map((d) => {
                  const o = a.by_domain?.[d]?.score
                  return `${names[d] || d}${o ? ` (${o.total ?? '—'})` : ''}`
                }).join(', ')}
              </span>
            )}
          </div>
        </details>
      )}
      <details className="iai-collapse">
        <summary className="label">Profile</summary>
        <div className="iai-collapse-body"><Profile p={a.profile} /></div>
      </details>
      <details className="iai-collapse">
        <summary className="label">Counts</summary>
        <div className="iai-collapse-body">
          <span className="dim">
            {acct ? <>
              {n(acct.posts)} recent post(s){acct.truncated ? ' (the newest only)' : ''}, {n(acct.kept)} kept
              {c && <>; in {names[dom] || dom}: {n(c.on_topic)} on topic ({c.relevance == null ? 'share unknown' : `${Math.round(c.relevance * 1000) / 10}%`}), {n(c.priority)} priority{c.discussion != null && <>, {n(c.discussion)} discussion(s) in {n(c.discussion_weeks)} week(s)</>}{c.bio_ai_posts > 0 && <>, {n(c.bio_ai_posts)} more on topic through the bio</>}</>}
              {acct.brand && <>; {acct.brand.is ? 'reads as a brand' : 'reads as a person'} ({acct.brand.bio == null ? 'bio not read' : acct.brand.bio ? 'bio reads as a company' : 'bio does not read as a company'}, {n(acct.brand.we_only)} “we” post(s), {n(acct.brand.i_voice)} “I” post(s))</>}
              ; busiest day {n(acct.max_per_day)} original post(s)
              {acct.account_age_days != null && <>; account {n(acct.account_age_days)} days old</>}
            </> : 'Not looked up yet.'}
            {' '}Seen in {n(a.weeks_seen)} search week(s), {n(a.kept_in_searches)} kept post(s) in searches;
            first seen {when(a.first_seen_at)}, last {when(a.last_seen_at)}
            {a.looked_up_at && <>; looked up {when(a.looked_up_at)} ({a.lookup_status})</>}
            {a.account_created_at && <>; account created {when(a.account_created_at)}</>}.
          </span>
        </div>
      </details>
      <div className="row disc-decide">
        {a.last_decision && (
          <span className="dim">
            {ACTION_WORDS[a.last_decision.action] || a.last_decision.action} by {a.last_decision.by}, {when(a.last_decision.at)}
            {a.last_decision.reason ? ` — ${a.last_decision.reason}` : ''}
          </span>
        )}
        <input className="input" style={{ width: 220 }} placeholder="reason (optional)" maxLength={500}
               value={reason} onChange={(e) => setReason(e.target.value)} />
        {!decided && <button type="button" className="btn btn-primary" disabled={busy} onClick={() => act('approve')}>Mark verified</button>}
        {a.status !== 'rejected' && a.status !== 'retired' && <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => act('reject')}>Reject</button>}
        {a.status === 'approved' && <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => act('retire')}>Withdraw verification</button>}
        {['rejected', 'retired'].includes(a.status) && <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => act('reconsider')}>Reconsider</button>}
      </div>
    </div>
  )
}

function Rows({ rows, ranked, names, industry, partsTotal, onDecide, busy, open, toggle, startAt }) {
  return rows.map((r, i) => {
    const { a, dom } = r
    const key = `${a.platform}:${a.account_id}:${dom}`
    const isOpen = open === key
    return (
      <Fragment key={key}>
        <tr className={`disc-row${isOpen ? ' disc-row-open' : ''}`} onClick={() => toggle(key)}>
          <td className="tnum dim disc-rank">{ranked ? startAt + i + 1 : ''}</td>
          <td>
            <Badge tone="mute">{PLATFORM[a.platform] || a.platform}</Badge>{' '}
            <a href={a.url} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}>@{a.handle || a.account_id}</a>
            {industry === 'all' && <span className="dim"> · {names[dom] || dom}</span>}
            {a.status !== 'seen' && a.status !== 'looked_up' && <> <Badge tone="info">{STATUS_WORDS[a.status]}</Badge></>}
          </td>
          <td><ScoreCell s={scoreOf(r)} partsTotal={partsTotal} /></td>
          <td>
            {/* THE QUALITY JUDGE'S RATING (1-5) and its category; "not rated" until it has read the account. */}
            {a.judge?.rating != null
              ? <><strong className="tnum">{a.judge.rating}/5</strong>
                  <div className="dim" style={{ fontSize: 11 }}>{CATEGORY_WORDS[a.judge.category] || a.judge.category}</div></>
              : <><span className="dim">not rated yet</span>
                  <div className="dim" style={{ fontSize: 11 }}>its trust score is counts only</div></>}
          </td>
          <td className="tnum dim">{n(a.weeks_seen)} wk · {n(a.kept_in_searches)} kept</td>
          <td>
            {a.labels.length === 0 ? <span className="dim">—</span>
              : a.labels.map((l) => <Badge key={l} tone={l === 'emerging' ? 'info' : 'warn'}>{LABEL_WORDS[l] || l}</Badge>)}
          </td>
          <td>
            <button type="button" className="btn btn-ghost disc-open" aria-expanded={isOpen}
                    onClick={(e) => { e.stopPropagation(); toggle(key) }}>{isOpen ? 'Close' : 'Open'}</button>
          </td>
        </tr>
        {isOpen && (
          <tr className="disc-row-detail">
            <td colSpan={7}><Details r={r} names={names} onDecide={onDecide} busy={busy} /></td>
          </tr>
        )}
      </Fragment>
    )
  })
}

export default function DiscoveredAccounts() {
  useHead(PRIVATE.discoveredAccounts)
  const [params, setParams] = useSearchParams()
  const showInfo = params.get('view') === 'info'
  const industry = params.get('industry') || 'all'
  const status = params.get('status') || 'looked'
  const [platform, setPlatform] = useState('all')
  const [label, setLabel] = useState('any')
  const [category, setCategory] = useState('any')
  const [sort, setSort] = useState('rank')
  const [open, setOpen] = useState(null)
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)

  const load = () => adminDiscoveredAccounts().then(setData).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])

  const update = (patch) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v == null || v === '' || (k === 'industry' && v === 'all') || (k === 'status' && v === 'looked')) next.delete(k)
      else next.set(k, v)
    }
    setParams(next)
    setOpen(null)
  }

  const onDecide = async (a, action, reason) => {
    setBusy(true)
    setMsg(null)
    try {
      await adminAccountDiscoveryDecide(a.platform, a.account_id, action, reason)
      setMsg(`${ACTION_WORDS[action] || action}: @${a.handle || a.account_id}`)
      await load()
    } catch (e) {
      setMsg(`Not saved: ${e.message}`)
    } finally {
      setBusy(false)
    }
  }

  const names = useMemo(() => Object.fromEntries((data?.industries || []).map((d) => [d.key, d.name])), [data])
  const st = STATUSES.find((x) => x.key === status) || STATUSES[0]
  const inIndustry = useMemo(() => (data?.accounts ? rowsFor(data.accounts, industry) : []), [data, industry])
  const statusCount = (s) => inIndustry.filter((r) => s.groups.includes(r.a.group)).length
  const shown = useMemo(() => {
    const rows = inIndustry.filter((r) => st.groups.includes(r.a.group)
      && (platform === 'all' || r.a.platform === platform)
      && (label === 'any' || (label === 'none' ? r.a.labels.length === 0 : r.a.labels.includes(label)))
      && (category === 'any' || r.a.judge?.category === category || r.a.judge?.category_2 === category))
    return sortRows(rows, sort)
  }, [inIndustry, st, platform, label, category, sort])
  const scored = status === 'looked' || status === 'went_quiet'
  const byRank = scored && sort === 'rank'
  const ranked = byRank ? shown.filter((r) => scoreOf(r)?.ranked) : []
  const rest = byRank ? shown.filter((r) => !scoreOf(r)?.ranked) : shown
  const labelsHere = useMemo(() => [...new Set(inIndustry.flatMap((r) => r.a.labels))].sort(), [inIndustry])
  const allTotal = data?.groups?.reduce((t, g) => t + g.total, 0) ?? 0
  const notSent = (data?.groups || []).filter((g) => st.groups.includes(g.key)).reduce((t, g) => t + (g.total - g.sent), 0)
  const toggle = (k) => setOpen((o) => (o === k ? null : k))
  const rowProps = { names, industry, partsTotal: data?.parts_total, onDecide, busy, open, toggle }

  return (
    <div className="shell section-tight stack stack-4">
      <header className="stack stack-1">
        <div className="iai-head-row">
          <div className="stack stack-1">
            <span className="eyebrow">Account discovery · proposed</span>
            <h1 className="iai-h1">Discovered accounts{showInfo && <span className="dim"> · Info</span>}</h1>
          </div>
          <div className="page-links">
            <PageLinks links={[
              { to: ADMIN.section('account-discovery'), label: 'Runs & logs', title: 'Admin → Account discovery' },
            ]} />
            <button type="button" className="btn btn-ghost iai-info-btn" aria-pressed={showInfo}
                    onClick={() => setParams(showInfo ? {} : { view: 'info' })}>
              {showInfo ? '← Accounts' : 'ⓘ Info'}
            </button>
          </div>
        </div>
        <p className="dim iai-lede">
          Genuine accounts that post their own real work with AI in an industry. Keyword searches find them, code
          checks each one&apos;s own recent posts, and only those that qualify are kept here for a person to verify.
          No keyword post is saved.
        </p>
      </header>

      {showInfo && <DiscoveredAccountsInfo />}

      {!showInfo && (
        <>
          {err && <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>}
          {!data && !err && <div className="skel" style={{ height: 160 }} />}
          {data?.reason && <Notice icon={<IconAlert />}>{data.reason}</Notice>}
          {msg && <Notice>{msg}</Notice>}

          {data && !data.reason && (
            <>
              <div className="stack stack-1">
                <span className="label">Industry</span>
                <div className="disc-chips" role="tablist" aria-label="Industry">
                  <button type="button" role="tab" aria-selected={industry === 'all'}
                          className={`chip${industry === 'all' ? ' chip-on' : ''}`} onClick={() => update({ industry: 'all' })}>
                    All industries <span className="x">{n(allTotal)}</span>
                  </button>
                  {data.industries.map((d) => (
                    <button type="button" role="tab" key={d.key} aria-selected={industry === d.key}
                            className={`chip${industry === d.key ? ' chip-on' : ''}`} onClick={() => update({ industry: d.key })}>
                      {d.name} <span className="x">{n(d.total)}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="iai-tabbar" role="tablist" aria-label="Status">
                {STATUSES.map((s) => (
                  <button type="button" role="tab" key={s.key} aria-selected={status === s.key}
                          className={`iai-tabbtn${status === s.key ? ' iai-tabbtn-on' : ''}`} onClick={() => update({ status: s.key })}>
                    {s.label} <span className="iai-tabn tnum">{n(statusCount(s))}</span>
                  </button>
                ))}
              </div>

              <div className="row disc-filters">
                <label className="disc-filter">Platform
                  <select className="input" value={platform} onChange={(e) => setPlatform(e.target.value)}>
                    <option value="all">Both</option>
                    {Object.entries(PLATFORM).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </label>
                <label className="disc-filter">Label
                  <select className="input" value={label} onChange={(e) => setLabel(e.target.value)}>
                    <option value="any">Any</option>
                    <option value="none">No label</option>
                    {labelsHere.map((l) => <option key={l} value={l}>{LABEL_WORDS[l] || l}</option>)}
                  </select>
                </label>
                <label className="disc-filter">Category
                  <select className="input" value={category} onChange={(e) => setCategory(e.target.value)}>
                    <option value="any">Any</option>
                    {Object.entries(CATEGORY_WORDS).map(([k, w]) => <option key={k} value={k}>{w}</option>)}
                  </select>
                </label>
                <label className="disc-filter">Sort
                  <select className="input" value={sort} onChange={(e) => setSort(e.target.value)}>
                    {SORTS.filter((s) => scored || s.key !== 'rank').map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
                  </select>
                </label>
                <span className="dim disc-count">
                  {n(shown.length)} account(s){notSent > 0 && `; ${n(notSent)} more not sent to this page`}
                  {' · '}{n(data.set_aside_total)} set aside by the checks (not listed; reasons in Runs &amp; logs)
                </span>
              </div>

              {(scored || status === 'not_looked_up') && (
                <details className="iai-collapse">
                  <summary className="label">How this list is ordered</summary>
                  <div className="iai-collapse-body">
                    {scored ? (
                      <p className="dim iai-note">
                        <strong>The trust score</strong> (proposed): {data.rewards} Ranked when at least {n(data.rank_min_parts)} of
                        the {n(data.parts_total)} parts are known; open a row for every part and the counts it was read from.
                      </p>
                    ) : (
                      <p className="dim iai-note">
                        Their searched posts showed real work (a use case, tool, research or how-to, or their own experience),
                        or they kept posting on topic for several weeks. Not looked up yet, so no score: ordered by real-work posts,
                        then kept posts, then weeks seen. The next runs look them up in about that order; only those that
                        qualify stay.
                      </p>
                    )}
                  </div>
                </details>
              )}

              {shown.length === 0 ? <p className="dim">None here.</p> : (
                <div className="tablewrap"><table className="disc-table">
                  <thead><tr><th aria-label="Rank" /><th>Account</th><th>Trust score</th><th>Quality rating</th><th>In searches</th><th>Labels</th><th aria-label="Open" /></tr></thead>
                  <tbody>
                    {byRank ? (
                      <>
                        <Rows rows={ranked} ranked startAt={0} {...rowProps} />
                        {rest.length > 0 && (
                          <tr className="disc-sep"><td colSpan={7}>
                            Too little known to rank ({n(rest.length)}): fewer than {n(data.rank_min_parts)} of the {n(data.parts_total)} parts
                            known, listed by score
                          </td></tr>
                        )}
                        <Rows rows={rest} ranked={false} startAt={0} {...rowProps} />
                      </>
                    ) : <Rows rows={shown} ranked={false} startAt={0} {...rowProps} />}
                  </tbody>
                </table></div>
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}

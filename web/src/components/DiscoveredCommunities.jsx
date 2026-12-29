import { Fragment, useEffect, useMemo, useState } from 'react'
import { Badge, Notice } from './ui'
import { IconAlert } from './Icons'
import { adminDiscoveredCommunities, adminDiscoveredCommunityDecide } from '../api'
import { when } from '../scheduleWords'
import { COMMUNITY_LABEL_WORDS, COMMUNITY_REASON_WORDS, GRADE_WORDS, TIER_WORDS, gradeOf, words } from '../industry-ai/discovery'

/**
 * REDDIT COMMUNITIES (PROPOSED, feat/iai-account-discovery, comm-4; Parvathi,
 * 2026-12-22). The Discovered accounts page's third list: communities that discuss AI
 * applications in one industry. DISCOVERY ONLY: a community here is added to no list,
 * AI Watch's included.
 *
 * Reddit's community search finds them by AI + industry keywords (S1); code sets aside
 * private, adult, non-English, small and junk-named ones and gives the rest a read tier
 * (S2); tier 1 is read, with a share drawn from tier 2 (S3); its newest posts (S4) pass
 * the gates (S5) and get a grade (S6): A and B go to To review, C and D are set aside.
 *
 * A person verifies or rejects each community on To review (2026-12-23), and may file
 * it under another industry; a rejection needs its reason. People using AI on themselves
 * go under Personal & everyday life only (Parvathi, 2026-12-25; `file_only_industries`). Every figure is a count; a
 * community whose posts were not read shows its listing as "not read yet", never as 0.
 *
 * WIRED to GET /admin/discovered-communities (judge/industry_ai/discovery_view.py
 * communities_view) and POST /admin/discovered-communities/decide (decide_community).
 */

const n = (v) => (v ?? 0).toLocaleString('en-GB')
const pct = (v) => (v == null ? 'unknown' : `${Math.round(100 * v)}%`)
const TABS = [
  { key: 'to_review', label: 'To review' },
  { key: 'candidate', label: 'Not read yet' },
  { key: 'set_aside', label: 'Set aside' },
  { key: 'verified', label: 'Verified' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'audit', label: 'Audit' },
]
const PAGE = 100
const SORTS = {
  order: 'Reading order (tier, then size)',
  industry_posts: 'Most AI posts naming its industry',
  members: 'Most members',
  ai: 'Most AI posts (read ones)',
  name: 'Name',
  seen: 'Last found',
}

/** The industry a community is shown under: the one it was filed under, else the one
 *  its tier named. */
const industryOf = (c) => c.industry || c.tier_industry || null
/** Members as a size group, as the reading order uses it: 0 above the floor, 1 under
 *  it, 2 very large. */
const underFloor = (c) => c.reasons.includes('under_subscriber_floor') || c.labels.includes('under_subscriber_floor')
/** The member floor that set this community aside: tier 1 has its own (#854 review, 9). */
const floorOf = (c, data) => (c.tier === 1 ? data.tier1_subscriber_floor : data.subscriber_floor)
const reasonWords = (r, c, data) => (r === 'under_subscriber_floor' && floorOf(c, data) != null
  ? `under ${n(floorOf(c, data))} members` : COMMUNITY_REASON_WORDS[r] || words(r))
const sizeGroup = (c) => (c.labels.includes('very_large') ? 2 : underFloor(c) ? 1 : 0)

function readingOrder(a, b) {
  return (a.tier || 4) - (b.tier || 4)
    || sizeGroup(a) - sizeGroup(b)
    || (Object.keys(a.found_for).length || 99) - (Object.keys(b.found_for).length || 99)
    || (b.subscribers ?? -1) - (a.subscribers ?? -1)
    || a.name.localeCompare(b.name)
}
const SORT_FN = {
  order: readingOrder,
  members: (a, b) => (b.subscribers ?? -1) - (a.subscribers ?? -1) || a.name.localeCompare(b.name),
  ai: (a, b) => (b.listing?.ai_posts ?? -1) - (a.listing?.ai_posts ?? -1) || a.name.localeCompare(b.name),
  industry_posts: (a, b) => (b.evidence?.top_posts ?? -1) - (a.evidence?.top_posts ?? -1) || a.name.localeCompare(b.name),
  name: (a, b) => a.name.localeCompare(b.name),
  seen: (a, b) => (b.last_seen_at || '').localeCompare(a.last_seen_at || '') || a.name.localeCompare(b.name),
}

const DECIDABLE = ['to_review', 'verified', 'rejected']
/** The Audit tab holds the set-asides each run drew for a person to read (rule 8);
 *  every other tab is a status. */
const inTabOf = (c, key) => (key === 'audit' ? Boolean(c.audit) : c.status === key)
const AUDIT_SAID = { audit_keep: 'a genuine community', audit_agree: 'rightly set aside' }
const AUDIT_STEP = { s2: 'set aside at the free checks', listing: 'set aside after its posts were read' }

/** A person's reading of a set-aside on the audit list. It is recorded and counted;
 *  it moves no community. */
function AuditRead({ c, canDecide, busy, onDecide }) {
  const [note, setNote] = useState('')
  if (!c.audit) return null
  return (
    <div className="stack stack-1" onClick={(e) => e.stopPropagation()}>
      <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
        On the audit list: drawn at random by run {c.audit.run}, {AUDIT_STEP[c.audit.step] || c.audit.step}.
        {c.audit_said ? ` Read by ${c.audit_said.by} ${when(c.audit_said.at)}: ${AUDIT_SAID[c.audit_said.decision]}${c.audit_said.why ? ` (${c.audit_said.why})` : ''}.` : ' Not read yet.'}
      </span>
      {canDecide && (
        <div className="row disc-decide">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onDecide(c, 'audit_agree', note)}>Rightly set aside</button>
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onDecide(c, 'audit_keep', note)}>A genuine community</button>
          <input className="input" style={{ minWidth: 220 }} placeholder="Note (optional)" value={note}
                 onChange={(e) => setNote(e.target.value)} />
        </div>
      )}
    </div>
  )
}

function Decide({ c, industries, canDecide, busy, onDecide }) {
  const [industry, setIndustry] = useState(industryOf(c) || '')
  const [reason, setReason] = useState('')
  if (!DECIDABLE.includes(c.status)) return null
  if (!canDecide) {
    return (
      <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
        Verify and Reject need the community decision table on this database (migration 20261223T1200).
      </span>
    )
  }
  return (
    <div className="row disc-decide" onClick={(e) => e.stopPropagation()}>
      <label className="disc-filter">File under
        <select className="input" value={industry} onChange={(e) => setIndustry(e.target.value)}>
          {!industryOf(c) && <option value="">No industry</option>}
          {industries.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
        </select>
      </label>
      <button type="button" className="btn btn-primary"
              disabled={busy || (c.status === 'verified' && industry === (c.industry || ''))}
              onClick={() => onDecide(c, 'verify', reason, industry)}>
        {c.status === 'verified' ? 'Change industry' : 'Verify'}
      </button>
      <input className="input" style={{ minWidth: 220 }} placeholder="Reason (needed to reject)" value={reason}
             onChange={(e) => setReason(e.target.value)} />
      <button type="button" className="btn btn-ghost" disabled={busy || !reason.trim() || c.status === 'rejected'}
              onClick={() => onDecide(c, 'reject', reason)}>Reject</button>
    </div>
  )
}

function Detail({ c, names, decide }) {
  const nm = (d) => names[d] || words(d)
  const li = c.listing
  const ev = c.evidence
  return (
    <div className="disc-detail">
      {c.description ? <p className="iai-note">{c.description}</p> : <p className="dim">No description.</p>}
      <div className="stack stack-1">
        <span className="label">Found by these keywords</span>
        <span>{c.keywords.join(' · ') || <span className="dim">none recorded</span>}</span>
        <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
          For {Object.entries(c.found_for).map(([d, k]) => `${nm(d)} (${k === 'ai_pair' ? 'an AI pair' : 'an industry word'})`).join(', ') || 'no industry'}
        </span>
      </div>
      <div className="disc-glance">
        <span className="disc-part">Grade<strong>{gradeOf(c) ? `${gradeOf(c)} · ${GRADE_WORDS[gradeOf(c)]}` : 'not read yet'}</strong></span>
        <span className="disc-part">Tier<strong>{c.tier ? `${c.tier} · ${TIER_WORDS[c.tier]}` : 'unknown'}</strong></span>
        {c.previous_tier != null && c.previous_tier !== c.tier && (
          <span className="disc-part">Tier before the last re-check<strong>{c.previous_tier}</strong></span>
        )}
        <span className="disc-part">Members<strong>{c.subscribers == null ? 'unknown' : n(c.subscribers)}</strong></span>
      </div>
      {li ? (
        <>
          <div className="disc-glance">
            <span className="disc-part">Newest posts read<strong>{n(li.posts)}</strong></span>
            <span className="disc-part">Posts a week<strong>{li.posts_per_week == null ? 'unknown' : n(Math.round(li.posts_per_week))}</strong></span>
            <span className="disc-part">AI posts<strong>{n(li.ai_posts)} ({pct(li.ai_share)})</strong></span>
            <span className="disc-part">Junk<strong>{pct(li.junk_share)}</strong></span>
            <span className="disc-part">Top author&apos;s share<strong>{pct(li.one_voice_share)}</strong></span>
            <span className="disc-part">Questions<strong>{pct(li.question_share)}</strong></span>
            <span className="disc-part">Median post<strong>{li.median_score == null ? 'unknown' : `${n(li.median_score)} votes, ${n(li.median_comments)} replies`}</strong></span>
            <span className="disc-part">Different posters<strong>{li.distinct_authors == null ? 'unknown' : n(li.distinct_authors)}</strong></span>
            <span className="disc-part">Links out<strong>{li.link_share == null ? 'unknown' : `${pct(li.link_share)}${li.top_link_domain ? ` (mostly ${li.top_link_domain})` : ''}`}</strong></span>
            <span className="disc-part">Own-use posts<strong>{li.first_person_posts == null ? 'unknown' : `${n(li.first_person_posts)} (${pct(li.first_person_share)})`}</strong></span>
          </div>
          {ev && (
            <div className="disc-glance">
              <span className="disc-part">AI posts naming an industry<strong>{
                Object.entries(ev.by_industry).map(([d, k]) => `${nm(d)} ${n(k)}`).join(' · ') || 'none'}</strong></span>
              {ev.top_posts != null && (
                <span className="disc-part">Top industry&apos;s AI posts<strong>{n(ev.top_posts)} from {n(ev.top_authors)} people on {n(ev.top_days)} days</strong></span>
              )}
              <span className="disc-part">AI post authors<strong>{ev.ai_authors == null ? 'unknown' : n(ev.ai_authors)}</strong></span>
              {c.read_under === 'current' ? (
                <span className="disc-part">Any post naming an industry<strong>{ev.named_industry ? `${nm(ev.named_industry)} ${n(ev.named_posts)} from ${n(ev.named_authors)} people` : 'none'}</strong></span>
              ) : (
                <span className="disc-part">Industry posts<strong>{ev.industry_posts == null ? 'unknown' : n(ev.industry_posts)}</strong></span>
              )}
            </div>
          )}
          <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
            {c.read_under === 'current' ? 'Graded under the current rules.' : 'Read under older rules: its grade is from then, until it is read again.'}
            {c.picked && ` Picked ${c.picked === 'drawn' ? 'at random from a sampled tier' : 'in reading order'}.`}
          </span>
        </>
      ) : (
        <span className="dim">Its posts are not read yet{c.status === 'set_aside' ? ': set aside on its search details alone' : ''}.</span>
      )}
      {c.siblings?.length > 0 && (
        <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>Similar names: {c.siblings.map((s) => `r/${s}`).join(', ')}</span>
      )}
      <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
        First found {when(c.first_seen_at)} · last found {when(c.last_seen_at)}
        {c.checked_at && ` · posts read ${when(c.checked_at)}`}
        {c.step && ` · last step: ${c.step === 's2' || c.step === 'r2' ? 'the free checks' : c.step === 'listing' ? 'its posts' : 'the search'}`}
      </span>
      {c.decided && (
        <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
          {c.decided.decision} by {c.decided.by} {when(c.decided.at)}
          {c.decided.industry && ` under ${nm(c.decided.industry)}`}{c.decided.why && `: ${c.decided.why}`}
        </span>
      )}
      <Decide c={c} {...decide} />
      <AuditRead c={c} {...decide} />
    </div>
  )
}

export default function DiscoveredCommunities() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [tab, setTab] = useState('to_review')
  const [industry, setIndustry] = useState('all')
  const [list, setList] = useState('any')
  const [tier, setTier] = useState('any')
  const [grade, setGrade] = useState('any')
  const [label, setLabel] = useState('any')
  const [reason, setReason] = useState('any')
  const [size, setSize] = useState('any')
  const [readUnder, setReadUnder] = useState('any')
  const [picked, setPicked] = useState('any')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState('order')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState(null)
  const [more, setMore] = useState(false)
  const [allIndustries, setAllIndustries] = useState(false)

  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)

  const reload = () => adminDiscoveredCommunities().then(setData)
  useEffect(() => { reload().catch((e) => setErr(e.message)) }, [])

  const onDecide = async (c, action, why, toIndustry) => {
    setBusy(true)
    setMsg(null)
    let said = null
    try {
      await adminDiscoveredCommunityDecide(c.name, action, why, toIndustry)
      said = `${action === 'reject' ? 'Rejected' : action === 'verify' ? 'Verified' : `Recorded, ${AUDIT_SAID[action]}`}: r/${c.name}`
      setMsg(said)
      await reload()
    } catch (e) {
      // SAVED BUT NOT RELOADED keeps the list on screen and says so (#854 review, 15).
      setMsg(said ? `${said}. The list could not be refreshed (${e.message}); it shows the state `
        + 'before this decision.' : `Not saved: ${e.message}`)
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => { setLimit(PAGE); setOpen(null) }, [tab, industry, list, tier, grade, label, reason, size, readUnder, picked, q, sort])

  const all = data?.communities || []
  const names = useMemo(() => Object.fromEntries((data?.industries || []).map((d) => [d.key, d.name])), [data])
  const inTab = useMemo(() => all.filter((c) => inTabOf(c, tab)), [all, tab])
  // The audit list's measure, by step: drawn, read, and read as genuine.
  const auditBy = useMemo(() => {
    const out = {}
    for (const c of all.filter((x) => x.audit)) {
      const o = (out[c.audit.step] ||= { drawn: 0, read: 0, genuine: 0 })
      o.drawn += 1
      if (c.audit_said) o.read += 1
      if (c.audit_said?.decision === 'audit_keep') o.genuine += 1
    }
    return out
  }, [all])
  const labelsHere = useMemo(() => [...new Set(inTab.flatMap((c) => c.labels))].sort(), [inTab])
  const reasonsHere = useMemo(() => [...new Set(inTab.flatMap((c) => c.reasons))].sort(), [inTab])
  const hasList = ['to_review', 'verified', 'rejected'].includes(tab)
  const anyRead = inTab.some((c) => c.listing)
  const anyPicked = inTab.some((c) => c.picked)
  // The filters under "More filters", and how many are on.
  const moreOn = [tier, size, readUnder, picked, label].filter((v) => v !== 'any').length
  const anyOn = moreOn + [list, grade, reason, industry === 'all' ? 'any' : industry].filter((v) => v !== 'any').length + (q.trim() ? 1 : 0)
  const clearFilters = () => {
    setList('any'); setGrade('any'); setReason('any'); setTier('any'); setSize('any')
    setReadUnder('any'); setPicked('any'); setLabel('any'); setIndustry('all'); setQ('')
  }
  // Every filter but the industry, so the industry chips count what the others leave.
  const filtered = useMemo(() => {
    const words_ = q.trim().toLowerCase()
    return inTab.filter((c) => (list === 'any' || c.on_list === list)
      && (tier === 'any' || String(c.tier) === tier)
      && (grade === 'any' || gradeOf(c) === grade)
      && (label === 'any' || c.labels.includes(label))
      && (reason === 'any' || c.reasons.includes(reason))
      && (size === 'any' || (size === 'small' ? sizeGroup(c) === 1 : size === 'large' ? sizeGroup(c) === 2
        : size === 'mid' ? sizeGroup(c) === 0 && c.subscribers != null : c.subscribers == null))
      && (readUnder === 'any' || (c.read_under ?? 'unread') === readUnder)
      && (picked === 'any' || c.picked === picked)
      && (!words_ || [c.name, c.title, c.description, ...c.keywords].some((t) => (t || '').toLowerCase().includes(words_))))
  }, [inTab, list, tier, grade, label, reason, size, readUnder, picked, q])
  const shown = useMemo(() => filtered.filter((c) => industry === 'all' || industryOf(c) === industry)
    .sort(SORT_FN[sort]), [filtered, industry, sort])
  const chipCount = (key) => filtered.filter((c) => industryOf(c) === key).length

  if (err) return <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>
  if (!data) return <div className="skel" style={{ height: 160 }} />
  if (data.reason) return <Notice icon={<IconAlert />}>{data.reason}</Notice>

  return (
    <div className="stack stack-3">
      <details className="iai-collapse">
        <summary className="dim">
          Reddit communities that discuss AI applications in one industry, found by this pipeline&apos;s own keywords
          (pipeline {data.pipeline_version}). Discovery only. How this list is made
        </summary>
        <p className="dim iai-note iai-collapse-body">
          A community here is added to no list, AI Watch&apos;s included. Code sets aside private, adult, non-English,
          small and junk-named ones from the search details, reads tier 1 (AI and an industry named) and a share drawn
          from tier 2, and grades each read: A and B go to To review, C (an industry community with little AI) and D
          are set aside. A person verifies or rejects each community on To review. An industry is for people working
          in it: a community of people using AI on themselves (their own health, feelings, money or study) is filed
          under Personal &amp; everyday life, never under the industry its words name. The Audit tab holds set-asides each
          run drew at random for a person to read: what they say measures the checks and moves no community. Every
          bar is on the Info tab.
        </p>
      </details>

      <div className="iai-tabbar" role="tablist" aria-label="Status">
        {TABS.map((t) => (
          <button type="button" role="tab" key={t.key} aria-selected={tab === t.key}
                  className={`iai-tabbtn${tab === t.key ? ' iai-tabbtn-on' : ''}`}
                  onClick={() => { setTab(t.key); setLabel('any'); setReason('any'); setList('any'); setPicked('any'); setReadUnder('any') }}>
            {t.label} <span className="iai-tabn tnum">{n(all.filter((c) => inTabOf(c, t.key)).length)}</span>
          </button>
        ))}
      </div>

      {tab === 'audit' && (
        <p className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
          {Object.keys(auditBy).length === 0 ? 'No set-aside has been drawn for the audit yet.'
            : Object.entries(auditBy).map(([step, o]) => `${AUDIT_STEP[step] || step}: ${n(o.drawn)} drawn, ${n(o.read)} read, ${n(o.genuine)} of them a genuine community`).join(' · ')}
        </p>
      )}

      <div className="stack stack-1">
        <span className="label">Industry (filed under, or named by its tier)</span>
        <div className="disc-chips" role="tablist" aria-label="Industry">
          <button type="button" role="tab" aria-selected={industry === 'all'}
                  className={`chip${industry === 'all' ? ' chip-on' : ''}`} onClick={() => setIndustry('all')}>
            All <span className="x">{n(filtered.length)}</span>
          </button>
          {data.industries.filter((d) => allIndustries || industry === d.key || chipCount(d.key) > 0).map((d) => (
            <button type="button" role="tab" key={d.key} aria-selected={industry === d.key}
                    className={`chip${industry === d.key ? ' chip-on' : ''}`} onClick={() => setIndustry(d.key)}>
              {d.name} <span className="x">{n(chipCount(d.key))}</span>
            </button>
          ))}
          {data.industries.some((d) => industry !== d.key && chipCount(d.key) === 0) && (
            <button type="button" className="btn btn-ghost" onClick={() => setAllIndustries(!allIndustries)}>
              {allIndustries ? 'Hide industries with none' : `+ ${data.industries.filter((d) => chipCount(d.key) === 0).length} with none`}
            </button>
          )}
        </div>
      </div>

      <div className="row disc-filters">
        {hasList && (
          <label className="disc-filter">List
            <select className="input" value={list} onChange={(e) => setList(e.target.value)}>
              <option value="any">Both</option>
              <option value="industry">Industry list</option>
              <option value="likely">Likely, check by hand</option>
            </select>
          </label>
        )}
        <label className="disc-filter">Grade
          <select className="input" value={grade} onChange={(e) => setGrade(e.target.value)}>
            <option value="any">Any</option>
            {Object.keys(GRADE_WORDS).map((g) => <option key={g} value={g}>{g} · {GRADE_WORDS[g]}</option>)}
          </select>
        </label>
        {tab === 'set_aside' && (
          <label className="disc-filter">Reason
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value)}>
              <option value="any">Any</option>
              {reasonsHere.map((r) => <option key={r} value={r}>{COMMUNITY_REASON_WORDS[r] || words(r)}</option>)}
            </select>
          </label>
        )}
        <label className="disc-filter">Sort
          <select className="input" value={sort} onChange={(e) => setSort(e.target.value)}>
            {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="disc-filter">Search
          <input className="input" style={{ minWidth: 180 }} placeholder="name, title, keyword" value={q}
                 onChange={(e) => setQ(e.target.value)} />
        </label>
        <button type="button" className="btn btn-ghost" aria-expanded={more || moreOn > 0} onClick={() => setMore(!more)}>
          {more ? 'Fewer filters' : `More filters${moreOn ? ` (${moreOn} on)` : ''}`}
        </button>
        {anyOn > 0 && <button type="button" className="btn btn-ghost" onClick={clearFilters}>Clear filters</button>}
        <span className="dim disc-count">{n(shown.length)} communit{shown.length === 1 ? 'y' : 'ies'}</span>
      </div>

      {(more || moreOn > 0) && (
        <div className="row disc-filters">
          <label className="disc-filter">Tier
            <select className="input" value={tier} onChange={(e) => setTier(e.target.value)}>
              <option value="any">Any</option>
              {[1, 2, 3, 4].map((t) => <option key={t} value={String(t)}>{t} · {TIER_WORDS[t]}</option>)}
            </select>
          </label>
          <label className="disc-filter">Members
            <select className="input" value={size} onChange={(e) => setSize(e.target.value)}>
              <option value="any">Any</option>
              <option value="small">Under the member floor ({n(data.subscriber_floor)}; tier 1 {n(data.tier1_subscriber_floor)})</option>
              <option value="mid">{n(data.subscriber_floor)} to {n(data.very_large_at)}</option>
              <option value="large">{n(data.very_large_at)} or more</option>
              <option value="unknown">Unknown</option>
            </select>
          </label>
          {anyRead && (
            <label className="disc-filter" title="A grade is of the rules a community was last read under">Read under
              <select className="input" value={readUnder} onChange={(e) => setReadUnder(e.target.value)}>
                <option value="any">Any</option>
                <option value="current">Current rules</option>
                <option value="older">Older rules (read again to re-grade)</option>
                <option value="unread">Not read</option>
              </select>
            </label>
          )}
          {anyPicked && (
            <label className="disc-filter" title="How its last read was chosen: the draws measure a sampled tier">Picked
              <select className="input" value={picked} onChange={(e) => setPicked(e.target.value)}>
                <option value="any">Any</option>
                <option value="order">In reading order</option>
                <option value="drawn">Drawn at random</option>
              </select>
            </label>
          )}
          {labelsHere.length > 0 && (
            <label className="disc-filter">Label
              <select className="input" value={label} onChange={(e) => setLabel(e.target.value)}>
                <option value="any">Any</option>
                {labelsHere.map((l) => <option key={l} value={l}>{COMMUNITY_LABEL_WORDS[l] || words(l)}</option>)}
              </select>
            </label>
          )}
        </div>
      )}

      {msg && <p className="dim" role="status">{msg}</p>}
      {shown.length === 0 ? <p className="dim">None here.</p> : (
        <div className="tablewrap"><table className="disc-table">
          <thead><tr>
            <th>Community</th><th>Members</th><th>Tier</th><th title="Where its read put it: a category, not a score">Grade</th><th>Industry</th>
            <th>{tab === 'set_aside' ? 'Why set aside' : 'Labels'}</th><th>Newest posts</th><th aria-label="Open" />
          </tr></thead>
          <tbody>
            {shown.slice(0, limit).map((c) => {
              const isOpen = open === c.name
              const ind = industryOf(c)
              return (
                <Fragment key={c.name}>
                  <tr className={`disc-row${isOpen ? ' disc-row-open' : ''}`} onClick={() => setOpen(isOpen ? null : c.name)}>
                    <td>
                      <a href={c.url} target="_blank" rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}>r/{c.name}</a>
                      {c.title && <div className="dim" style={{ fontSize: 11 }}>{c.title}</div>}
                    </td>
                    <td className="tnum">{c.subscribers == null ? <span className="dim">unknown</span> : n(c.subscribers)}</td>
                    <td className="tnum" title={TIER_WORDS[c.tier]}>{c.tier ?? <span className="dim">?</span>}</td>
                    <td title={GRADE_WORDS[gradeOf(c)]}>{gradeOf(c) ?? <span className="dim">not read</span>}</td>
                    <td>
                      {ind ? `${names[ind] || words(ind)}${c.on_list === 'likely' ? ' (likely)' : ''}` : <span className="dim">none</span>}
                      {c.on_list === 'industry' && <div className="dim" style={{ fontSize: 11 }}>industry list</div>}
                    </td>
                    <td>
                      {c.reasons.map((r) => <Badge key={r}>{reasonWords(r, c, data)}</Badge>)}
                      {c.labels.map((l) => <Badge key={l}>{COMMUNITY_LABEL_WORDS[l] || words(l)}</Badge>)}
                    </td>
                    <td className="dim" style={{ fontSize: 12 }}>
                      {c.listing ? `${n(c.listing.ai_posts)} AI of ${n(c.listing.posts)}` : 'not read yet'}
                    </td>
                    <td className="disc-open dim">{isOpen ? 'Close' : 'Open'}</td>
                  </tr>
                  {isOpen && (
                    <tr className="disc-row-detail"><td colSpan={8}>
                      <Detail c={c} names={names} decide={{ industries: data.industries, canDecide: data.can_decide, busy, onDecide }} />
                    </td></tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table></div>
      )}
      {shown.length > limit && (
        <button type="button" className="btn btn-ghost" onClick={() => setLimit(limit + PAGE)}>
          Show {n(Math.min(PAGE, shown.length - limit))} more of {n(shown.length - limit)}
        </button>
      )}
    </div>
  )
}

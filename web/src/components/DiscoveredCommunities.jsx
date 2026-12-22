import { Fragment, useEffect, useMemo, useState } from 'react'
import { Badge, Notice } from './ui'
import { IconAlert } from './Icons'
import { adminDiscoveredCommunities } from '../api'
import { when } from '../scheduleWords'
import { COMMUNITY_LABEL_WORDS, COMMUNITY_REASON_WORDS, GRADE_WORDS, TIER_WORDS, gradeOf, words } from '../industry-ai/discovery'

/**
 * REDDIT COMMUNITIES (PROPOSED, feat/iai-account-discovery, comm-3; Parvathi,
 * 2026-12-21). The Discovered accounts page's third list. DISCOVERY ONLY: a community
 * here is added to no list, AI Watch's included.
 *
 * Reddit's community search finds them by this pipeline's own keywords; code sets
 * aside the private, adult, non-English and jobs/promo names (R2), orders the rest in
 * four tiers (R3), and reads the newest posts of the first ones in that order (R4),
 * which puts a community on To review or sets it aside with its reasons.
 *
 * READ ONLY for now: verifying or rejecting a community is not built. Every figure is
 * a count; a community whose posts were not read shows its listing as "not read yet",
 * never as 0.
 *
 * WIRED to GET /admin/discovered-communities (judge/industry_ai/discovery_view.py
 * communities_view).
 */

const n = (v) => (v ?? 0).toLocaleString('en-GB')
const pct = (v) => (v == null ? 'unknown' : `${Math.round(100 * v)}%`)
const TABS = [
  { key: 'to_review', label: 'To review' },
  { key: 'candidate', label: 'Not read yet' },
  { key: 'set_aside', label: 'Set aside' },
  { key: 'verified', label: 'Verified' },
  { key: 'rejected', label: 'Rejected' },
]
const PAGE = 100
const SORTS = {
  order: 'Reading order (tier, then size)',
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
  name: (a, b) => a.name.localeCompare(b.name),
  seen: (a, b) => (b.last_seen_at || '').localeCompare(a.last_seen_at || '') || a.name.localeCompare(b.name),
}

function Detail({ c, names }) {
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
              <span className="disc-part">Industry posts<strong>{ev.industry_posts == null ? 'unknown' : n(ev.industry_posts)}</strong></span>
              <span className="disc-part">AI post authors<strong>{ev.ai_authors == null ? 'unknown' : n(ev.ai_authors)}</strong></span>
            </div>
          )}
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
  const [q, setQ] = useState('')
  const [sort, setSort] = useState('order')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState(null)

  useEffect(() => { adminDiscoveredCommunities().then(setData).catch((e) => setErr(e.message)) }, [])
  useEffect(() => { setLimit(PAGE); setOpen(null) }, [tab, industry, list, tier, grade, label, reason, size, q, sort])

  const all = data?.communities || []
  const names = useMemo(() => Object.fromEntries((data?.industries || []).map((d) => [d.key, d.name])), [data])
  const inTab = useMemo(() => all.filter((c) => c.status === tab), [all, tab])
  const labelsHere = useMemo(() => [...new Set(inTab.flatMap((c) => c.labels))].sort(), [inTab])
  const reasonsHere = useMemo(() => [...new Set(inTab.flatMap((c) => c.reasons))].sort(), [inTab])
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
      && (!words_ || [c.name, c.title, c.description, ...c.keywords].some((t) => (t || '').toLowerCase().includes(words_))))
  }, [inTab, list, tier, grade, label, reason, size, q])
  const shown = useMemo(() => filtered.filter((c) => industry === 'all' || industryOf(c) === industry)
    .sort(SORT_FN[sort]), [filtered, industry, sort])
  const chipCount = (key) => filtered.filter((c) => industryOf(c) === key).length

  if (err) return <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>
  if (!data) return <div className="skel" style={{ height: 160 }} />
  if (data.reason) return <Notice icon={<IconAlert />}>{data.reason}</Notice>

  return (
    <div className="stack stack-3">
      <p className="dim iai-note">
        Reddit communities found by this pipeline&apos;s own keywords (pipeline {data.pipeline_version}). Discovery only:
        a community here is added to no list, AI Watch&apos;s included. Code sets aside private, adult, non-English and
        jobs or promotion names from the search details, orders the rest in four tiers, and reads the newest posts of
        the first ones in that order. Read only: verifying a community is not built yet.
      </p>

      <div className="iai-tabbar" role="tablist" aria-label="Status">
        {TABS.map((t) => (
          <button type="button" role="tab" key={t.key} aria-selected={tab === t.key}
                  className={`iai-tabbtn${tab === t.key ? ' iai-tabbtn-on' : ''}`}
                  onClick={() => { setTab(t.key); setLabel('any'); setReason('any') }}>
            {t.label} <span className="iai-tabn tnum">{n(all.filter((c) => c.status === t.key).length)}</span>
          </button>
        ))}
      </div>

      <div className="stack stack-1">
        <span className="label">Industry (filed under, or named by its tier)</span>
        <div className="disc-chips" role="tablist" aria-label="Industry">
          <button type="button" role="tab" aria-selected={industry === 'all'}
                  className={`chip${industry === 'all' ? ' chip-on' : ''}`} onClick={() => setIndustry('all')}>
            All <span className="x">{n(filtered.length)}</span>
          </button>
          {data.industries.map((d) => (
            <button type="button" role="tab" key={d.key} aria-selected={industry === d.key}
                    className={`chip${industry === d.key ? ' chip-on' : ''}`} onClick={() => setIndustry(d.key)}>
              {d.name} <span className="x">{n(chipCount(d.key))}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="row disc-filters">
        {['to_review', 'verified', 'rejected'].includes(tab) && (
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
        <label className="disc-filter">Tier
          <select className="input" value={tier} onChange={(e) => setTier(e.target.value)}>
            <option value="any">Any</option>
            {[1, 2, 3, 4].map((t) => <option key={t} value={String(t)}>{t} · {TIER_WORDS[t]}</option>)}
          </select>
        </label>
        <label className="disc-filter">Members
          <select className="input" value={size} onChange={(e) => setSize(e.target.value)}>
            <option value="any">Any</option>
            <option value="small">Under {n(data.subscriber_floor)}</option>
            <option value="mid">{n(data.subscriber_floor)} to {n(data.very_large_at)}</option>
            <option value="large">{n(data.very_large_at)} or more</option>
            <option value="unknown">Unknown</option>
          </select>
        </label>
        <label className="disc-filter">Label
          <select className="input" value={label} onChange={(e) => setLabel(e.target.value)}>
            <option value="any">Any</option>
            {labelsHere.map((l) => <option key={l} value={l}>{COMMUNITY_LABEL_WORDS[l] || words(l)}</option>)}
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
        <span className="dim disc-count">{n(shown.length)} communit{shown.length === 1 ? 'y' : 'ies'}</span>
      </div>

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
                      {c.reasons.map((r) => <Badge key={r}>{COMMUNITY_REASON_WORDS[r] || words(r)}</Badge>)}
                      {c.labels.map((l) => <Badge key={l}>{COMMUNITY_LABEL_WORDS[l] || words(l)}</Badge>)}
                    </td>
                    <td className="dim" style={{ fontSize: 12 }}>
                      {c.listing ? `${n(c.listing.ai_posts)} AI of ${n(c.listing.posts)}` : 'not read yet'}
                    </td>
                    <td className="disc-open dim">{isOpen ? 'Close' : 'Open'}</td>
                  </tr>
                  {isOpen && (
                    <tr className="disc-row-detail"><td colSpan={7}><Detail c={c} names={names} /></td></tr>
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

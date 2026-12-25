import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import PageLinks, { ADMIN } from '../components/PageLinks'
import DiscoveredAccountsInfo from '../components/DiscoveredAccountsInfo'
import DiscoveredCommunities from '../components/DiscoveredCommunities'
import { Badge, Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { adminAccountDiscoveryDecide, adminDiscoveredAccounts } from '../api'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import { when } from '../scheduleWords'
import { BREAK_WORDS, CATEGORY_WORDS, KIND_WORDS, LABEL_WORDS, PLATFORM_WORDS, STEP_WORDS, reasonWords, words } from '../industry-ai/discovery'
import '../styles/industry-ai.css'

/**
 * DISCOVERED ACCOUNTS (PROPOSED, feat/iai-account-discovery, Parvathi; rebuilt
 * 2026-12-16). Signed in. Accounts that share their OWN use of AI in an industry:
 * keyword searches find them, code removes junk and counts whether there is enough to
 * read, one model lists each account's substantive posts and code rates the account
 * from that list, and A PERSON VERIFIES EACH ONE HERE.
 *
 *   To review   at or over the bar code rates against, waiting for a person
 *   Verified    a person verified it (and may have filed it under another industry)
 *   Rejected    a person rejected it, with their reason; never looked up again
 *   Audit       a sample of each run's set-asides (rule 8): a person reads them so a
 *               wrong set-aside is seen. Marking one records a reading; it moves nothing.
 *
 * THERE IS NO SCORE ON THE PAGE (#854 review, rule 3). Code's rating orders the list and is
 * never sent; a row shows the counts it is worked out from (the posts the model listed,
 * by industry), beside
 * the model's reason and the openings
 * of the posts it listed (taken by code, each linked), its application posts counted
 * by industry, the industries its posts also mention, and counts over its own posts.
 * A count that could not be made shows as "unknown", never 0.
 *
 * Reddit communities (comm-3, 2026-12-21) are the third list, beside the industry
 * lists and AI experts: components/DiscoveredCommunities.jsx, where a person verifies
 * or rejects each community on To review (2026-12-23).
 *
 * WIRED to GET /admin/discovered-accounts (judge/industry_ai/discovery_view.py
 * accounts_view) and POST /admin/account-discovery/decide; the Info view to
 * GET /admin/discovered-accounts/info.
 */

const n = (v) => (v ?? 0).toLocaleString('en-GB')
const known = (v) => (v == null ? 'unknown' : n(v))
const TABS = [
  { key: 'to_review', label: 'To review' },
  { key: 'verified', label: 'Verified' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'rated', label: 'Rated, not kept' },
  { key: 'audit', label: 'Audit list' },
]
// Where the accounts came from: each source has its own tables, never mixed.
const SOURCE_WORDS = { search: 'Live keyword searches', kept_posts: 'Kept keyword posts' }
/** The counts code's unshown rating is worked out from (#854 review, rule 3): the
 *  substantive posts the model listed in the row's industry, of all it listed. */
function ListedCount({ a }) {
  const per = a.application_posts || {}
  const all = Object.values(per).reduce((t, v) => t + (v || 0), 0)
  if (!all) return <span className="dim">none listed</span>
  const main = per[industryOf(a)] || 0
  return <span className="tnum">{main} of {all} in its industry</span>
}

// The industry a row is listed under: the one filed, else the model's main industry.
const industryOf = (a) => a.industry || a.trace?.model_main || null
const SAID = { verify: 'Verified', reject: 'Rejected', audit_keep: 'Recorded: a genuine account', audit_agree: 'Recorded: the set-aside was right' }

function byIndustry(counts, names) {
  const rows = Object.entries(counts || {})
  if (!rows.length) return null
  return rows.map(([d, k]) => `${names[d] || words(d)} ${n(k)}`).join(' · ')
}

/** THE INDUSTRY TRACE (disc-6): the keyword that found it, what its own posts name
 *  (counted by code), and the model's main industry, with where they disagree. */
function Trace({ t, names }) {
  if (!t) return null
  const name = (d) => (d === 'general_ai' ? 'general AI' : names[d] || words(d))
  const code = t.code_main ? `${name(t.code_main)} (${n(t.code_counts?.[t.code_main])} AI posts)` : 'unknown'
  return (
    <div className="stack stack-1">
      <span className="label">Industry, step by step</span>
      <span>
        Found by a keyword about <strong>{t.found_by.map(name).join(', ') || 'no named industry'}</strong>
        {' → '}its posts name <strong>{code}</strong>
        {' → '}the model says <strong>{t.model_main ? name(t.model_main) : 'unknown'}</strong>
      </span>
      {t.breaks?.map((b) => <span key={b} className="dim" style={{ fontSize: 'var(--fs-xs)' }}>⚠ {BREAK_WORDS[b] || words(b)}</span>)}
      {t.reads_as_generated && <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>The model says its posts read as generated.</span>}
    </div>
  )
}

/** HOW AN AI EXPERT GOT HERE (2026-12-18): code met the list's bar on reach and AI
 *  posts; no model read it. */
function ExpertBar({ a, bar }) {
  const f = a.facts || {}
  const p = a.posts || {}
  if (!bar) return null
  const share = p.own_posts ? Math.round((100 * (p.valid_ai_posts || 0)) / p.own_posts) : null
  return (
    <div className="stack stack-1">
      <span className="label">Picked by code for the AI experts list, never read by a model</span>
      <span>
        Too few posts in any one industry for an industry list, and over the AI experts bar:{' '}
        followers {known(f.followers)} (at least {n(bar.followers_at_least)}) · median engagement{' '}
        {known(f.engagement_median)} (at least {n(bar.engagement_at_least)}) · AI posts {known(p.valid_ai_posts)}{' '}
        (at least {n(bar.ai_posts_at_least)}, {share == null ? 'unknown' : `${share}%`} of its own posts; at least{' '}
        {Math.round(100 * bar.ai_share_at_least)}%) · selling posts {known(f.selling_posts)} (at most{' '}
        {Math.round(100 * bar.selling_share_at_most)}% of its own posts).
      </span>
      <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
        Reach does not keep out engagement-bait, so read its posts before verifying.
      </span>
    </div>
  )
}

function Detail({ a, names, industries, onDecide, busy, readOnly, bar }) {
  const [industry, setIndustry] = useState(a.industry || '')
  const [reason, setReason] = useState('')
  const p = a.posts || {}
  const f = a.facts
  const expert = a.on_list === 'ai_experts'
  return (
    <div className="disc-detail">
      {a.profile?.bio && <p className="iai-note">{a.profile.bio}</p>}
      {a.profile?.bio_cleared && <p className="dim iai-note">Bio cleared after the retention period.</p>}
      {expert ? <ExpertBar a={a} bar={bar} /> : (
      <>
      <div>
        <span className="label">The model&apos;s reason</span>{' '}
        {a.rating_reason || <span className="dim">none recorded</span>}
        {a.rating_note && <span className="dim"> ({a.rating_note})</span>}
      </div>
      <div className="stack stack-1">
        <span className="label">Substantive AI posts it listed (openings taken by code)</span>
        {a.evidence.length === 0 ? <span className="dim">None listed.</span> : (
          <ul className="disc-evidence">
            {a.evidence.map((e, i) => (
              <li key={i}>
                {e.text_cleared ? <span className="dim">opening cleared after the retention period</span> : <>“{e.text}”</>} <span className="dim">· {e.industry === 'general_ai' ? 'general AI' : names[e.industry] || words(e.industry)}{e.kind && ` · ${KIND_WORDS[e.kind] || words(e.kind)}`}</span>
                {e.url && <> · <a href={e.url} target="_blank" rel="noreferrer noopener">post ↗</a></>}
              </li>
            ))}
          </ul>
        )}
      </div>
      <Trace t={a.trace} names={names} />
      </>
      )}
      <div className="disc-glance">
        <span className="disc-part">Listed posts by industry<strong>{byIndustry(a.application_posts, names) || 'none'}</strong></span>
        <span className="disc-part">Also mentions<strong>{byIndustry(a.also_mentions, names) || 'no other industry'}</strong></span>
      </div>
      <div className="disc-glance">
        <span className="disc-part">Own posts read<strong>{known(p.own_posts)}</strong></span>
        <span className="disc-part">Valid AI posts<strong>{known(p.valid_ai_posts)}</strong></span>
        <span className="disc-part">Naming an industry<strong>{known(p.industry_posts)}</strong></span>
        <span className="disc-part">First person<strong>{known(p.first_person)}</strong></span>
        <span className="disc-part">Weeks with a post<strong>{known(p.weeks)}</strong></span>
        <span className="disc-part">Replies<strong>{known(p.replies)}</strong></span>
        {f && (
          <>
            <span className="disc-part">Followers<strong>{known(f.followers)}</strong></span>
            <span className="disc-part">Median engagement<strong>{known(f.engagement_median)}</strong></span>
            <span className="disc-part">Posts linking to its own sites<strong>{known(f.to_own_sites)} of {known(f.own_posts_read)}</strong></span>
          </>
        )}
      </div>
      <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
        Found by a search about {a.guessed.map((d) => names[d] || words(d)).join(', ') || 'no named industry'}
        {a.first_person_search && ' (a first-person search)'}
        {a.looked_up_at && ` · its posts read ${when(a.looked_up_at)}`}
        {a.bio_roles?.length > 0 && ` · bio names ${a.bio_roles.map((d) => names[d] || words(d)).join(', ')}`}
      </span>
      {a.decided && (
        <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
          {a.decided.decision} by {a.decided.by} {when(a.decided.at)}{a.decided.why && `: ${a.decided.why}`}
        </span>
      )}
      {a.version && (
        <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>Rated under pipeline {a.version} (run {a.rating_run})</span>
      )}
      {readOnly ? (
        <span className="dim" style={{ fontSize: 'var(--fs-xs)' }}>
          {a.status === 'queued'
            ? 'Rated, and waiting to be read again: nothing to decide here until then.'
            : 'Set aside later by another check, so there is nothing to decide here.'}
        </span>
      ) : (
      <div className="row disc-decide">
        <label className="disc-filter">File under
          <select className="input" value={industry} onChange={(e) => setIndustry(e.target.value)}>
            {!a.industry && <option value="">No industry</option>}
            {industries.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
          </select>
        </label>
        <button type="button" className="btn btn-primary" disabled={busy || a.status === 'verified' && industry === (a.industry || '')}
                onClick={() => onDecide(a, 'verify', reason, industry)}>
          {a.status === 'verified' ? 'Change industry' : 'Verify'}
        </button>
        <input className="input" style={{ minWidth: 220 }} placeholder="Reason (needed to reject)" value={reason}
               onChange={(e) => setReason(e.target.value)} />
        <button type="button" className="btn btn-ghost" disabled={busy || !reason.trim() || a.status === 'rejected'}
                onClick={() => onDecide(a, 'reject', reason)}>Reject</button>
      </div>
      )}
    </div>
  )
}

function AuditList({ rows, onDecide, busy }) {
  if (!rows.length) return <p className="dim">No set-aside has been drawn for the audit yet.</p>
  return (
    <div className="tablewrap"><table className="disc-table">
      <thead><tr><th>Account</th><th>Set aside at</th><th>Why</th><th>When</th><th>Your reading</th></tr></thead>
      <tbody>
        {rows.map((s) => (
          <tr key={`${s.platform}:${s.account_id}`}>
            <td>
              <a href={s.url} target="_blank" rel="noreferrer noopener">@{s.handle || s.account_id}</a>
              <div className="dim" style={{ fontSize: 11 }}>{PLATFORM_WORDS[s.platform] || s.platform}</div>
            </td>
            <td>{STEP_WORDS[s.step] || s.step}</td>
            <td>
              {s.reasons.map(reasonWords).join(' · ')}
              {s.step === 'model' && s.step_counts?.reason && <div className="dim" style={{ fontSize: 11 }}>{s.step_counts.reason}</div>}
              {s.step === 'model' && s.step_counts?.model_main && (
                <div className="dim" style={{ fontSize: 11 }}>
                  found by {(s.step_counts.found_by || []).map(words).join(', ') || 'no named industry'} → posts name {words(s.step_counts.code_main) || 'none'} → model {s.step_counts.model_main === 'general_ai' ? 'general AI' : words(s.step_counts.model_main)}
                  {(s.step_counts.breaks || []).map((b) => ` · ⚠ ${BREAK_WORDS[b] || words(b)}`).join('')}
                </div>
              )}
              {s.reasons.includes('low_post_engagement') && s.step_counts?.post_engagement && (
                <div className="dim" style={{ fontSize: 11 }}>
                  best post {known(s.step_counts.post_engagement.best)} · {n(s.step_counts.post_engagement.low)} judged low
                </div>
              )}
            </td>
            <td className="dim" style={{ fontSize: 11 }}>
              {when(s.set_aside_at)}
              <div>{s.final ? 'for good' : `looked at again after ${when(s.recheck_after)}`}</div>
            </td>
            <td>
              {s.audited ? (
                <span className="dim" style={{ fontSize: 11 }}>
                  {s.audited.decision === 'audit_keep' ? 'a genuine account' : 'set aside rightly'} · {s.audited.by}
                </span>
              ) : (
                <div className="row" style={{ gap: 6 }}>
                  <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onDecide(s, 'audit_agree')}>Rightly set aside</button>
                  <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onDecide(s, 'audit_keep')}>A genuine account</button>
                </div>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table></div>
  )
}

export default function DiscoveredAccounts() {
  useHead(PRIVATE.discoveredAccounts)
  const [params, setParams] = useSearchParams()
  const showInfo = params.get('view') === 'info'
  const industry = params.get('industry') || 'all'
  // WHICH LIST (Parvathi, 2026-12-18): the industry lists, rated by code from the model's list, or the AI
  // experts list, picked by code with no model call - shown apart, never mixed.
  const list = ['ai_experts', 'communities'].includes(params.get('list')) ? params.get('list') : 'industry'
  const tab = params.get('status') || 'to_review'
  const source = params.get('source') || 'search'
  const [platform, setPlatform] = useState('all')
  const [category, setCategory] = useState('any')
  // The Rated list's own filter: the pipeline version
  // whose ratings are shown ('' = the current one, the default).
  const [version, setVersion] = useState('')
  const [open, setOpen] = useState(null)
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)

  // ONLY THE ANSWER FOR THE SOURCE ON SCREEN IS SHOWN (#854 review, 14): a slow answer
  // for the source switched away from is dropped, so Verify never acts on the other
  // source's rows. The ref holds the current source; the payload also says its own.
  const current = useRef(source)
  current.current = source
  const load = () => adminDiscoveredAccounts(source).then((d) => {
    if (current.current === source && (d?.source ?? source) === source) setData(d)
  }).catch((e) => { if (current.current === source) setErr(e.message) })
  useEffect(() => { setData(null); setErr(null); load() }, [source])

  const update = (patch) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v == null || v === '' || (k === 'industry' && v === 'all') || (k === 'status' && v === 'to_review')
          || (k === 'source' && v === 'search') || (k === 'list' && v === 'industry')) next.delete(k)
      else next.set(k, v)
    }
    setParams(next)
    setOpen(null)
  }

  const onDecide = async (a, action, reason, toIndustry) => {
    setBusy(true)
    setMsg(null)
    let said = null
    try {
      await adminAccountDiscoveryDecide(a.platform, a.account_id, action, reason, toIndustry, source)
      said = `${SAID[action] || action}: @${a.handle || a.account_id}`
      setMsg(said)
      await adminDiscoveredAccounts(source).then((d) => { if (current.current === source) setData(d) })
    } catch (e) {
      // SAVED BUT NOT RELOADED keeps the list on screen and says so (#854 review, 15).
      setMsg(said ? `${said}. The list could not be refreshed (${e.message}); it shows the state `
        + 'before this decision.' : `Not saved: ${e.message}`)
    } finally {
      setBusy(false)
    }
  }

  const names = useMemo(() => Object.fromEntries((data?.industries || []).map((d) => [d.key, d.name])), [data])
  // The AI experts chip lists that list; an industry chip, the accounts filed under it.
  const onList = useMemo(() => (data?.accounts || []).filter((a) => (a.on_list || 'industry') === list),
    [data, list])
  const inIndustry = useMemo(() => onList.filter((a) => list === 'ai_experts' || industry === 'all'
    || a.industry === industry), [onList, list, industry])
  const ver = version || data?.pipeline_version
  const versions = useMemo(() => [...new Set([data?.pipeline_version, ...(data?.rated || []).map((a) => a.version)].filter(Boolean))].sort().reverse(), [data])
  const ratedHere = useMemo(() => (data?.rated || []).filter((a) => (industry === 'all' || industryOf(a) === industry)
    && (ver === 'all' || a.version === ver)), [data, industry, ver])
  const shown = useMemo(() => (tab === 'rated' ? ratedHere : inIndustry).filter((a) => (tab === 'rated' || a.status === tab)
    && (platform === 'all' || a.platform === platform)
    && (category === 'any' || a.category === category)
), [inIndustry, ratedHere, tab, platform, category])
  const tabCount = (t) => (t.key === 'audit' ? (data?.audit || []).length
    : t.key === 'rated' ? ratedHere.length : inIndustry.filter((a) => a.status === t.key).length)
  // The industry chips count the list in front of the reader: on the Rated tab its
  // rows of the chosen version, elsewhere every listed account.
  const chipBase = useMemo(() => (tab === 'rated'
    ? (data?.rated || []).filter((a) => ver === 'all' || a.version === ver)
    : onList), [data, tab, ver, onList])
  const chipCount = (key) => chipBase.filter((a) => (tab === 'rated' ? industryOf(a) : a.industry) === key).length
  const expertCount = (data?.accounts || []).filter((a) => a.on_list === 'ai_experts').length
  const industryCount = (data?.accounts || []).length - expertCount
  // The experts list has no model rating and no audit draw of its own.
  const tabsHere = list === 'ai_experts' ? TABS.filter((t) => !['rated', 'audit'].includes(t.key)) : TABS
  const totals = data?.status_totals || {}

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
          Accounts that share their own use of AI in an industry. Keyword searches find them, code removes junk and
          counts whether there is enough to read, one model lists each account&apos;s substantive posts and code rates
          it from that list, and a person verifies each one here. An industry is for people working in it: an account
          or community of people using AI on themselves (their own health, feelings, money or study) is filed under
          Personal &amp; everyday life, never under the industry its words name. No post&apos;s full text is saved: only the openings
          of up to three posts the model listed, and the account&apos;s profile bio, each cleared by the
          first run after {data?.text_days != null ? `${data.text_days} days` : 'the retention period'}.
        </p>
      </header>

      {showInfo && <DiscoveredAccountsInfo />}

      {!showInfo && (
        <>
          {err && <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>}
          {list !== 'communities' && (
          <div className="row disc-filters">
            <label className="disc-filter">Found through
              <select className="input" value={source} onChange={(e) => update({ source: e.target.value })}>
                {Object.entries(SOURCE_WORDS).map(([k, v]) => (
                  <option key={k} value={k} disabled={data?.sources && !data.sources.includes(k)}>{v}</option>
                ))}
              </select>
            </label>
            <span className="dim disc-count">
              The two are kept apart: the kept keyword posts&apos; accounts have their own tables.
            </span>
          </div>
          )}
          {!data && !err && <div className="skel" style={{ height: 160 }} />}
          {data?.reason && <Notice icon={<IconAlert />}>{data.reason}</Notice>}
          {msg && <Notice>{msg}</Notice>}

          {data && !data.reason && (
            <>
              <div className="disc-chips" role="tablist" aria-label="List">
                <button type="button" role="tab" aria-selected={list === 'industry'}
                        className={`chip${list === 'industry' ? ' chip-on' : ''}`}
                        onClick={() => update({ list: 'industry', industry: 'all' })}>
                  Industry lists (rated by code) <span className="x">{n(industryCount)}</span>
                </button>
                <button type="button" role="tab" aria-selected={list === 'ai_experts'}
                        title="Too few posts in one industry, picked by code from reach and AI posts; no model read them"
                        className={`chip${list === 'ai_experts' ? ' chip-on' : ''}`}
                        onClick={() => update({ list: 'ai_experts', industry: 'all',
                                                status: ['rated', 'audit'].includes(tab) ? 'to_review' : tab })}>
                  AI experts (picked by code, no model call) <span className="x">{n(expertCount)}</span>
                </button>
                <button type="button" role="tab" aria-selected={list === 'communities'}
                        title="Reddit communities found by the community search; discovery only, added to no list"
                        className={`chip${list === 'communities' ? ' chip-on' : ''}`}
                        onClick={() => update({ list: 'communities', industry: 'all', status: null })}>
                  Reddit communities (discovery only)
                </button>
              </div>
              {list === 'communities' && <DiscoveredCommunities />}
              {list === 'industry' && (
              <div className="stack stack-1">
                <span className="label">Industry</span>
                <div className="disc-chips" role="tablist" aria-label="Industry">
                  <button type="button" role="tab" aria-selected={industry === 'all'}
                          className={`chip${industry === 'all' ? ' chip-on' : ''}`} onClick={() => update({ industry: 'all' })}>
                    All industries <span className="x">{n(chipBase.length)}</span>
                  </button>
                  {data.industries.map((d) => (
                    <button type="button" role="tab" key={d.key} aria-selected={industry === d.key}
                            className={`chip${industry === d.key ? ' chip-on' : ''}`} onClick={() => update({ industry: d.key })}>
                      {d.name} <span className="x">{n(chipCount(d.key))}</span>
                    </button>
                  ))}
                </div>
              </div>
              )}

              {list !== 'communities' && (<>
              <div className="iai-tabbar" role="tablist" aria-label="Status">
                {tabsHere.map((t) => (
                  <button type="button" role="tab" key={t.key} aria-selected={tab === t.key}
                          className={`iai-tabbtn${tab === t.key ? ' iai-tabbtn-on' : ''}`} onClick={() => update({ status: t.key })}>
                    {t.label} <span className="iai-tabn tnum">{n(tabCount(t))}</span>
                  </button>
                ))}
              </div>

              {tab === 'audit' ? (
                <>
                  <p className="dim iai-note">
                    A sample of each run&apos;s set-asides, drawn at random within a step, except that accounts set aside
                    for too few posts in one industry (the newest check) are drawn first. The checks that set
                    accounts aside are not measured yet, so these are here to be read: your reading is recorded and
                    counted, and moves no account. This list is all industries.
                  </p>
                  <AuditList rows={data.audit} onDecide={onDecide} busy={busy} />
                </>
              ) : (
                <>
                  <div className="row disc-filters">
                    <label className="disc-filter">Platform
                      <select className="input" value={platform} onChange={(e) => setPlatform(e.target.value)}>
                        <option value="all">Both</option>
                        {Object.entries(PLATFORM_WORDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </select>
                    </label>
                    <label className="disc-filter">Category
                      <select className="input" value={category} onChange={(e) => setCategory(e.target.value)}>
                        <option value="any">Any</option>
                        {data.categories.map((k) => <option key={k} value={k}>{CATEGORY_WORDS[k] || words(k)}</option>)}
                      </select>
                    </label>
                    {tab === 'rated' && (
                      <>
                        <label className="disc-filter">Pipeline
                          <select className="input" value={ver} onChange={(e) => setVersion(e.target.value)}>
                            {versions.map((v) => <option key={v} value={v}>{v}{v === data.pipeline_version ? ' (current)' : ''}</option>)}
                            <option value="all">Every version</option>
                          </select>
                        </label>
                      </>
                    )}
                    <span className="dim disc-count">
                      {n(shown.length)} account(s) · {n(totals.queued)} waiting for a lookup or the model ·{' '}
                      {n(data.set_aside_total)} set aside (by step and reason in Runs &amp; logs)
                    </span>
                  </div>
                  {tab === 'rated' ? (
                    <p className="dim iai-note">
                      Accounts the model read that are not on To review: under the bar, or set aside later by a newer
                      check, or waiting to be read again. Left out are only those it listed nothing for and filed as
                      other. Shown so you can see what the bar leaves out, and an account set aside here, even for good after a second read, can still be verified or rejected. Each is listed under the model&apos;s main industry. An account read under an older pipeline was
                      read under older rules, so the list opens on the current one.
                    </p>
                  ) : (
                    <p className="dim iai-note">
                      Ordered over the whole list by code&apos;s rating of what the model listed: more substantive AI posts
                      in the account&apos;s main industry come first; an account mostly about general AI, selling its own
                      sites, news curation, its own product or posts that read as generated comes lower. Between accounts
                      it rates alike, more posts listed in the main industry, then in all, come first. The count beside
                      each row is what that order is worked out from; read the model&apos;s reason and the posts too.
                      {' '}AI experts are the exception: accounts with too few posts in one industry that code put here from
                      their reach and AI posts, with no model call.
                    </p>
                  )}

                  {shown.length === 0 ? <p className="dim">None here.</p> : (
                    <div className="tablewrap"><table className="disc-table">
                      <thead><tr><th>Account</th><th>Industry</th><th>Posts the model listed</th><th>Category</th><th>Labels</th><th aria-label="Open" /></tr></thead>
                      <tbody>
                        {shown.map((a) => {
                          const k = `${a.platform}:${a.account_id}`
                          const isOpen = open === k
                          return (
                            <Fragment key={k}>
                              <tr className={`disc-row${isOpen ? ' disc-row-open' : ''}`} onClick={() => setOpen(isOpen ? null : k)}>
                                <td>
                                  <a href={a.url} target="_blank" rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}>@{a.handle || a.account_id}</a>
                                  <div className="dim" style={{ fontSize: 11 }}>{PLATFORM_WORDS[a.platform] || a.platform}</div>
                                </td>
                                <td>
                                  {industryOf(a) ? (industryOf(a) === 'general_ai' ? 'general AI' : names[industryOf(a)] || words(industryOf(a)))
                                    : a.on_list === 'ai_experts' ? 'AI expert'
                                      : <span className="dim">{tab === 'rated' ? 'not recorded (older pipeline)' : 'none'}</span>}
                                  {a.on_list === 'ai_experts' && <div className="dim" style={{ fontSize: 11 }}>no one industry · picked by code</div>}
                                  {a.industry_from === 'person' && <div className="dim" style={{ fontSize: 11 }}>filed by a person</div>}
                                  {!a.industry && industryOf(a) && <div className="dim" style={{ fontSize: 11 }}>the model&apos;s main industry</div>}
                                </td>
                                <td>{a.on_list === 'ai_experts'
                                  ? <span className="dim">not read by the model</span>
                                  : <ListedCount a={a} />}</td>
                                <td>{CATEGORY_WORDS[a.category] || words(a.category) || <span className="dim">unknown</span>}</td>
                                <td>{a.labels.map((l) => <Badge key={l}>{LABEL_WORDS[l] || words(l)}</Badge>)}</td>
                                <td className="disc-open dim">{isOpen ? 'Close' : 'Open'}</td>
                              </tr>
                              {isOpen && (
                                <tr className="disc-row-detail"><td colSpan={6}>
                                  <Detail a={a} names={names} industries={data.industries} onDecide={onDecide} busy={busy} readOnly={!a.can_decide}
                                          bar={data.ai_experts_bar?.[a.platform]} />
                                </td></tr>
                              )}
                            </Fragment>
                          )
                        })}
                      </tbody>
                    </table></div>
                  )}
                </>
              )}
              </>)}
            </>
          )}
        </>
      )}
    </div>
  )
}

import { useEffect, useState } from 'react'
import { Badge, Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { decideLaneItem, laneAccounts, withdrawLaneItem } from '../api'
import { laneConfigured } from './api'
import { BY_KEY, Record, SAID } from './Todo'
import '../styles/yt-admin.css'

/**
 * ADMIN -> BROWSER SOURCES -> <FEED> -> ACCOUNTS (2026-12-15, PROPOSED, feat/browser-sources-admin).
 *
 * Whom a feed follows, and the record of every account it has shown: how many of
 * its posts people judged useful, and how many Jev read as useful (shadow). The
 * trust rule's suggestion sits beside the counts and decides nothing
 * (collect/browser_feeds/trust.py). Follow and Unfollow are stored on the board;
 * the lane records them at its next copy and someone does each by hand in the
 * feed's signed-in browser, so an account reads "to do by hand" until the feed's
 * seed list agrees (judge/lane_admin_copy.py feed_accounts).
 *
 * On a platform the lane searches (contract account_search), the accounts its
 * keyword searches found are listed too, with the keywords and their posts'
 * links (collect/browser_feeds/account_search.py), and decided the same way.
 */

const NAMES = { x: 'X', reddit: 'Reddit', github: 'GitHub', dailydev: 'daily.dev', substack: 'Substack', medium: 'Medium' }
const SHOWS = [
  ['all', 'All'], ['followed', 'Followed'], ['not_followed', 'Not followed'], ['suggested', 'Suggested'],
  ['found', 'Found by search'], ['open', 'Decided, not done'],
]
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : '—')

export default function FeedAccounts({ platform }) {
  const [show, setShow] = useState('all')
  const [q, setQ] = useState('')
  const [tick, setTick] = useState(0)
  const [st, setSt] = useState({ data: null, err: null })
  const [by, setBy] = useState(() => localStorage.getItem(BY_KEY) || '')
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState(null)
  useEffect(() => { localStorage.setItem(BY_KEY, by) }, [by])
  useEffect(() => {
    let alive = true
    laneAccounts({ platform, show, q: q.trim() || undefined })
      .then((data) => alive && setSt({ data, err: null }))
      .catch((err) => alive && setSt({ data: null, err }))
    return () => { alive = false }
  }, [platform, show, q, tick])

  const name = NAMES[platform] || platform
  if (st.err) {
    const notCopied = st.err.status === 404
    return (
      <Notice icon={<IconAlert />}>
        <b>{notCopied ? `${name}’s accounts have not been copied yet.` : `Could not read ${name}’s accounts.`}</b>
        {' '}{notCopied ? 'They appear after the lane’s next copy (scripts/sync_lane_admin.py --write).' : st.err.message}
      </Notice>
    )
  }
  const d = st.data
  if (!d) return <div className="skel" style={{ height: 320 }} />

  const act = (row, decision) => {
    if (!by.trim()) return
    setBusy(row.account); setMsg(null)
    decideLaneItem('account', platform, row.account, decision, by.trim(), null)
      .then(() => setTick((t) => t + 1))
      .catch((e) => setMsg(`${row.account}: ${e.message}`))
      .finally(() => setBusy(''))
  }
  const takeBack = (row) => {
    setBusy(row.account); setMsg(null)
    withdrawLaneItem('account', platform, row.account)
      .then(() => setTick((t) => t + 1))
      .catch((e) => setMsg(`${row.account}: ${e.message}`))
      .finally(() => setBusy(''))
  }
  const r = d.rule
  const decides = !laneConfigured && !d.decides_reason
  const s = d.search
  const shows = SHOWS.filter(([k]) => k !== 'found' || s)
  const cols = s ? 9 : 8

  return (
    <div className="stack stack-3">
      <div className="bs-acc-top">
        <div className="bs-acc-head">
          <p className="bs-acc-lead">
            {d.followed == null
              ? <>The lane’s machine has no seed list for {name}, so whom it follows is not known here.</>
              : <>{name} follows <b className="tnum">{d.followed}</b> account{d.followed === 1 ? '' : 's'} (its seed list).</>}
            {' '}{d.counts?.all ?? 0} accounts are listed: the followed ones, every account with a post in a kept session
            {s ? ', and every account a keyword search found' : ''}.
          </p>
          {s && <SearchLine s={s} />}
          {d.quotes_recorded === false && (
            <p className="dim bs-acc-rule">Quoted posts aren’t recorded for {name}, so no account here shows who quoted it.</p>
          )}
          {r && (
            <p className="dim bs-acc-rule">
              The trust rule suggests following an account whose posts people judged useful more than {Math.round(r.promote_above * 100)}% of the time,
              {' '}and unfollowing a followed one under {Math.round(r.demote_below * 100)}%, once at least {r.min_evaluated} of its posts are judged.
              {' '}The same rule is asked of the feed’s own selection (selected of the posts the model judged) when people’s verdicts say nothing.
              {' '}Jev’s reading is shown beside the verdicts and suggests nothing.
              {r.suggest_at_selected != null && <> Below the rule’s bar, an account not followed with at least {r.suggest_at_selected} selected
                {' '}post{r.suggest_at_selected === 1 ? '' : 's'} is marked <b>worth a look</b>: a count, not a rate.</>}
            </p>
          )}
        </div>
        <label className="bs-by">
          <span>Your name</span>
          <input className="input" value={by} onChange={(e) => setBy(e.target.value)} placeholder="Recorded with each decision" />
        </label>
      </div>

      <div className="row bs-acc-tools">
        <div className="row adm-chiptabs" role="group" aria-label="Show">
          {shows.map(([k, l]) => (
            <button key={k} type="button" aria-pressed={show === k}
              className={`btn ${show === k ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setShow(k)}>
              {l}{d.counts ? <span className="tnum bs-acc-n">{d.counts[k]}</span> : null}
            </button>
          ))}
        </div>
        <input className="input bs-acc-q" type="search" placeholder="Find an account" value={q}
          onChange={(e) => setQ(e.target.value)} aria-label="Find an account" />
      </div>

      {d.decides_reason && <p className="yta-warn">{d.decides_reason}</p>}
      {laneConfigured && <p className="yta-warn">This page reads the lane directly here, so it decides nothing: decide in the deployed Admin.</p>}
      {msg && <p className="yta-warn" role="alert">{msg}</p>}

      <div className="tablewrap"><table className="bs-acc-table">
        <thead><tr>
          <th>Account</th><th>Followed</th><th className="r">Posts seen</th><th>People’s verdicts</th><th>Jev (shadow)</th><th>Selection</th>
          <th>Suggests</th>{s && <th>Found by search</th>}<th>Decision</th>
        </tr></thead>
        <tbody>
          {d.rows.length === 0 && <tr><td colSpan={cols} className="dim">No account matches.</td></tr>}
          {d.rows.map((row) => (
            <tr key={row.account}>
              <td className="bs-acc-name">{row.account}
                {row.quoted_by?.length > 0 && <span className="dim bs-acc-quoted"> quoted by {row.quoted_by.join(', ')}</span>}</td>
              <td>{row.followed ? 'yes' : <span className="dim">no</span>}</td>
              <td className="r tnum">{row.seen}</td>
              <td><Record pair={row.verdicts} what="judged" /></td>
              <td><Record pair={row.jev} what="read" /></td>
              <td><Selected pair={row.selection} /></td>
              <td>{row.suggests
                ? <Badge tone="warn">{row.suggests_from === 'look' ? 'worth a look' : `${row.suggests} (by ${row.suggests_from})`}</Badge>
                : <span className="dim">{row.tag_verdicts === 'too_few' ? 'too few judged' : 'nothing'}</span>}</td>
              {s && <td><Found f={row.found} /></td>}
              <td><DecisionCell row={row} busy={busy === row.account} can={decides && Boolean(by.trim())}
                onAct={act} onTakeBack={takeBack} /></td>
            </tr>
          ))}
        </tbody>
      </table></div>
      <p className="dim yta-note">Copied from the lane’s machine at {when(d.copy?.read_at)}. A decision is recorded there at the next copy.
        {!by.trim() && ' Type your name to decide.'}</p>
    </div>
  )
}

// Selected of the posts the model judged. A copy made before the lane read
// selection carries no pair, which is not "none judged".
function Selected({ pair }) {
  if (pair == null) return <span className="dim">not in this copy</span>
  const [u, n] = pair
  if (!n) return <span className="dim">none judged by the model</span>
  return <span className="tnum">{u} selected of {n}</span>
}

function SearchLine({ s }) {
  if (s.enabled === false) {
    return (
      <p className="dim bs-acc-rule">
        Keyword searches for accounts are switched off; suggestions come from the feed’s own posts.
        {s.searches > 0 && <> What <span className="tnum">{s.searches}</span> earlier search{s.searches === 1 ? '' : 'es'} found
          {' '}({s.keywords.join(', ')}; the last {when(s.last_at)}) stays listed{s.keep_days != null ? ` for ${s.keep_days} days from each search` : ''}.</>}
      </p>
    )
  }
  if (!s.searches) {
    return (
      <p className="dim bs-acc-rule">
        Not searched yet: <code>scripts/browser_feeds.py search-accounts</code> searches the lane’s keywords on this
        {' '}platform’s API{s.after_each_run ? ', and so does every run' : ', by hand only'}.
      </p>
    )
  }
  return (
    <p className="dim bs-acc-rule">
      Keyword searches{s.keep_days != null ? ` in the last ${s.keep_days} days` : ''}: <span className="tnum">{s.searches}</span> run for {s.keywords.length} keyword{s.keywords.length === 1 ? '' : 's'}
      {' '}({s.keywords.join(', ')}), the last {when(s.last_at)}, {s.after_each_run ? 'after every run' : 'by hand only'}.
      {s.failed > 0 && <> <span className="bs-acc-fail">{s.failed} failed</span>, the last with: {s.last_error}.</>}
      {s.truncated > 0 && <> <span className="bs-acc-fail">{s.truncated} cut short</span> by a failure partway.</>}
      {s.not_searched > 0 && <> {s.not_searched} left out by the run’s cap of calls.</>}
      {' '}A find is a post the search returned; following one is still your call.
    </p>
  )
}

function Found({ f }) {
  if (!f) return <span className="dim">—</span>
  return (
    <span className="bs-acc-found">
      <span><span className="tnum">{f.posts}</span> post{f.posts === 1 ? '' : 's'} for {f.keywords.join(', ')}</span>
      <span className="bs-acc-links">
        {f.links.map((u, i) => (
          <a key={u} href={u} target="_blank" rel="noreferrer">post {i + 1}</a>
        ))}
      </span>
    </span>
  )
}

function DecisionCell({ row, busy, can, onAct, onTakeBack }) {
  const d = row.decision
  if (row.state === 'decided') {
    return (
      <span className="bs-acc-dec">
        <Badge tone="info">{SAID[d.decision]}, waiting for the lane</Badge>
        <span className="dim"> {d.decided_by}</span>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onTakeBack(row)}>Take back</button>
      </span>
    )
  }
  const lane = row.lane_decision
  const word = row.followed ? 'unfollow' : 'follow'
  return (
    <span className="bs-acc-dec">
      {row.state === 'error' && <Badge tone="fail" title={d.apply_error}>{SAID[d.decision]}, not recorded</Badge>}
      {row.state === 'by_hand' && lane && <Badge tone="warn">to {lane.decision} by hand</Badge>}
      <button type="button" className={`btn ${row.suggests === word ? 'btn-primary' : 'btn-ghost'}`}
        disabled={busy || !can} onClick={() => onAct(row, word)}>
        {word === 'follow' ? 'Follow' : 'Unfollow'}
      </button>
    </span>
  )
}

import { useEffect, useState } from 'react'
import { Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { laneAccounts } from '../api'
import '../styles/yt-admin.css'

/**
 * ADMIN -> BROWSER SOURCES -> <FEED> -> KEYWORDS (2026-12-15, PROPOSED, feat/browser-sources-admin).
 *
 * The lane's keyword library, which every feed shares: selection's Round 1 matches
 * it (with the registry's model names) on every post, and on X, Reddit and GitHub
 * each keyword is also searched for new accounts (collect/browser_feeds/
 * account_search.py). Per keyword, over the contract's keep_days: how often it
 * was searched here, how many searches failed, were cut short or were left out by
 * the run's cap, and the distinct posts and accounts it found. Read from the
 * accounts copy (judge/lane_admin_copy.py feed_accounts), so no second route.
 */

const NAMES = { x: 'X', reddit: 'Reddit', github: 'GitHub', dailydev: 'daily.dev', substack: 'Substack', medium: 'Medium' }
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : '—')

export default function FeedKeywords({ platform }) {
  const [st, setSt] = useState({ data: null, err: null })
  useEffect(() => {
    let alive = true
    laneAccounts({ platform, show: 'found' })
      .then((data) => alive && setSt({ data, err: null }))
      .catch((err) => alive && setSt({ data: null, err }))
    return () => { alive = false }
  }, [platform])

  const name = NAMES[platform] || platform
  if (st.err) {
    const notCopied = st.err.status === 404
    return (
      <Notice icon={<IconAlert />}>
        <b>{notCopied ? `${name}’s keywords have not been copied yet.` : `Could not read ${name}’s keywords.`}</b>
        {' '}{notCopied ? 'They appear after the lane’s next copy (scripts/sync_lane_admin.py --write).' : st.err.message}
      </Notice>
    )
  }
  const d = st.data
  if (!d) return <div className="skel" style={{ height: 240 }} />

  const lib = d.keyword_library
  const s = d.search
  if (!lib) {
    return (
      <Notice icon={<IconAlert />}>
        <b>The lane’s machine has no keyword library file.</b> Selection on {name} is not run without it;
        {' '}<code>scripts/browser_feeds.py lane-inputs</code> reads it from the YouTube lane.
      </Notice>
    )
  }
  const per = new Map((s?.by_keyword || []).map((k) => [k.keyword, k]))
  // A keyword searched before and since taken off the library still shows, marked.
  const words = [...new Set([...lib.keywords, ...per.keys()])].sort()

  return (
    <div className="stack stack-3">
      <div className="bs-acc-head">
        <p className="bs-acc-lead">
          {name} shares the lane’s keyword library: <b className="tnum">{lib.keywords.length}</b> keyword{lib.keywords.length === 1 ? '' : 's'},
          {' '}read from the YouTube lane at {when(lib.read_at)}.
        </p>
        <p className="dim bs-acc-rule">
          Selection’s first round matches them, with the registry’s model names, in every {name} post.
          {s ? <> Each is also searched on {name}’s API for new accounts, {s.after_each_run ? 'after every run' : 'by hand only'} (<code>scripts/browser_feeds.py search-accounts {platform}</code>); the accounts found are on the Accounts tab.</>
            : <> {name} is not searched for new accounts: there is no API adapter for it here.</>}
          {' '}A keyword is added or dropped in the YouTube lane, where candidates are mined from collected titles by hand.
        </p>
      </div>

      <div className="tablewrap"><table className="bs-acc-table">
        <thead><tr>
          <th>Keyword</th>
          {s && <><th className="r">Searches</th><th className="r">Failed</th><th className="r">Cut short</th>
            <th className="r">Left out</th><th className="r">Posts found</th>
            <th className="r">Accounts found</th><th>Last searched</th></>}
        </tr></thead>
        <tbody>
          {words.map((w) => {
            const k = per.get(w)
            const gone = !lib.keywords.includes(w)
            return (
              <tr key={w}>
                <td className="bs-kw">{w}{gone && <span className="dim"> · no longer in the library</span>}</td>
                {s && (k
                  ? <>
                    <td className="r tnum">{k.searches}</td>
                    <td className="r tnum">{k.failed ? <span className="bs-acc-fail" title={k.last_error || ''}>{k.failed}</span> : 0}</td>
                    <td className="r tnum">{k.truncated ? <span className="bs-acc-fail">{k.truncated}</span> : 0}</td>
                    <td className="r tnum">{k.not_searched || 0}</td>
                    <td className="r tnum">{k.posts}</td>
                    <td className="r tnum">{k.accounts}</td>
                    <td className="dim">{when(k.last_at)}</td>
                  </>
                  : <td colSpan={7} className="dim">not searched yet</td>)}
              </tr>
            )
          })}
        </tbody>
      </table></div>
      {s?.failed > 0 && <p className="dim yta-note">The last failed search said: {s.last_error}</p>}
      {s && (
        <p className="dim yta-note">
          {s.keep_days != null
            ? <>Counts cover the last {s.keep_days} days of searches.</>
            : <>This copy does not say how many days of searches it keeps; the lane’s next copy will.</>}
          {' '}A failed search found nothing it could vouch for, so it
          {' '}is not counted as finding nobody; one cut short kept the posts it got before the failure; one left out
          {' '}was not asked because the run reached its cap of calls.
        </p>
      )}
      <p className="dim yta-note">Copied from the lane’s machine at {when(d.copy?.read_at)}.</p>
    </div>
  )
}

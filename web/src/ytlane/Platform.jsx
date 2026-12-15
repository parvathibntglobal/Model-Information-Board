import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Badge, Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { laneBrowser, laneFeedPosts } from './api'
import { LaneArticles, LaneChannels, LaneDashboard, LaneFeed, LaneVideos } from './LaneAdmin'
import FeedAccounts from './Accounts'
import FeedKeywords from './Keywords'
import '../styles/yt-admin.css'

/**
 * ADMIN -> BROWSER SOURCES -> ONE PLATFORM (2026-12-15, PROPOSED, feat/browser-sources-admin).
 *
 * Every platform has the same five stages, so none reads as the main one and a
 * gap shows as a gap: Collect (what the browser brought in), Select (what
 * selection made of it), Accounts (whom it follows and trusts), Keywords (what it
 * searches and mines), Output (what is written from it). A stage with no
 * mechanism yet says so in place, with what does the job today (rule 4: a missing
 * mechanism must not read as an empty one). The stage is in the URL (`t`), so a
 * link opens it.
 */

const STAGES = [
  ['collect', 'Collect'], ['select', 'Select'], ['accounts', 'Accounts'], ['keywords', 'Keywords'], ['output', 'Output'],
]
// The feeds whose accounts a keyword search can add (contract account_search,
// collect/browser_feeds/config.py SEARCHABLE).
const SEARCHED = ['x', 'reddit', 'github']
const NAMES = {
  youtube: 'YouTube', x: 'X', reddit: 'Reddit', github: 'GitHub', dailydev: 'daily.dev', substack: 'Substack', medium: 'Medium',
}

export default function PlatformPage({ platform, stage: fixed }) {
  const [params, setParams] = useSearchParams()
  const stage = fixed || (STAGES.some(([k]) => k === params.get('t')) ? params.get('t') : 'collect')
  const go = (t) => {
    const next = new URLSearchParams(params)
    if (t === 'collect') next.delete('t'); else next.set('t', t)
    setParams(next, { replace: true })
  }
  return (
    <div className="stack stack-3">
      <div className="row adm-chiptabs" role="tablist" aria-label={`${NAMES[platform]} stages`}>
        {STAGES.map(([k, l]) => (
          <button key={k} type="button" role="tab" aria-selected={stage === k}
            className={`btn ${stage === k ? 'btn-primary' : 'btn-ghost'}`} onClick={() => go(k)}
            disabled={Boolean(fixed) && fixed !== k}>{l}</button>
        ))}
      </div>
      <div role="tabpanel">
        {platform === 'youtube' ? <YouTubeStage stage={stage} /> : <FeedStage platform={platform} stage={stage} />}
      </div>
    </div>
  )
}

function YouTubeStage({ stage }) {
  if (stage === 'collect') return <LaneDashboard />
  if (stage === 'select') return <LaneVideos />
  if (stage === 'accounts') return <LaneChannels />
  if (stage === 'output') return <LaneArticles />
  return (
    <NotHere title="Keywords are not decided here yet.">
      YouTube searches the keywords in the lane’s <code>relevance_keywords</code>, and candidates are mined from
      {' '}collected titles by hand: <code>youtube_lane/port/keyword_mining_by_hand.py export</code>, then <code>ingest</code>
      {' '}and <code>status</code>. Two defects come first: a candidate accepted through the team’s admin route is stored with the
      {' '}priority <code>contextual</code>, which no search reads, and the weekly promote and demote job reads
      {' '}<code>matched_keywords</code>, which nothing writes, so it would demote every keyword.
    </NotHere>
  )
}

function FeedStage({ platform, stage }) {
  const name = NAMES[platform]
  if (stage === 'collect') return <FeedCollect platform={platform} />
  if (stage === 'select') return <LaneFeed platform={platform} />
  if (stage === 'accounts') {
    return (
      <div className="stack stack-3">
        <FeedAccounts platform={platform} />
        {!SEARCHED.includes(platform) && (
          <NotHere title="Not built: new accounts from keyword searches.">
            {name} lists only accounts it has already shown. X, Reddit and GitHub are searched through the APIs the board
            {' '}already uses; {name} has no such adapter here. Its search page was allowed by robots.txt when asked on
            {' '}15 Dec 2026, so reading it in the signed-in browser is the way to build it. Until then an account is added by
            {' '}following it by hand and naming it with <code>scripts/browser_feeds.py seed-add {platform} &lt;account&gt;</code>.
          </NotHere>
        )}
      </div>
    )
  }
  if (stage === 'keywords') {
    return (
      <div className="stack stack-3">
        <FeedKeywords platform={platform} />
        <NotHere title={`Not built: new keywords mined from ${name} posts.`}>
          YouTube’s keyword mining reads collected video titles by hand (<code>youtube_lane/port/keyword_mining_by_hand.py</code>);
          {' '}{name}’s posts are not offered to it yet, so every keyword here came from YouTube.
        </NotHere>
      </div>
    )
  }
  return (
    <NotHere title="Not built.">
      Nothing is written from {name} posts yet. People’s verdicts on selected posts (Browser sources → To do) measure whether
      {' '}selection keeps what an article could be built from; they change no status.
    </NotHere>
  )
}

function NotHere({ title, children }) {
  return (
    <div className="bs-nothere">
      <p className="bs-nothere-h">{title}</p>
      <p>{children}</p>
    </div>
  )
}

const OUTCOME_TONE = { ok: 'pass', left_feed: 'warn', sign_in_wall: 'fail', challenge: 'fail', error: 'fail' }
const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
}) : '—')

/** What the browser brought in for one feed: its state on the shared browser and
 *  each kept session, newest first, with how many posts each kept. */
function FeedCollect({ platform }) {
  const [st, setSt] = useState({ posts: null, browser: null, err: null })
  useEffect(() => {
    let alive = true
    Promise.all([laneFeedPosts({ platform, limit: 1, offset: 0 }), laneBrowser().catch(() => null)])
      .then(([posts, browser]) => alive && setSt({ posts, browser, err: null }))
      .catch((err) => alive && setSt({ posts: null, browser: null, err }))
    return () => { alive = false }
  }, [platform])
  if (st.err) return <Notice icon={<IconAlert />}><b>Could not read {NAMES[platform]}’s sessions.</b> {st.err.message}</Notice>
  if (!st.posts) return <div className="skel" style={{ height: 260 }} />
  const p = (st.browser?.platforms || []).find((x) => x.platform === platform)
  const sessions = (st.posts.sessions || []).slice().sort((a, b) => String(b.started_at).localeCompare(String(a.started_at)))
  return (
    <div className="stack stack-2">
      <p className="bs-state">
        {p == null ? <span className="dim">Its state on the shared browser was not copied.</span>
          : p.state === 'paused' ? <><Badge tone="warn">paused</Badge> <span className="dim">{p.paused?.reason}</span></>
            : p.state === 'switched_off' ? <Badge tone="fail">switched off</Badge>
              : <><Badge tone="pass">ready</Badge> <span className="dim">{p.sessions_7d} session{p.sessions_7d === 1 ? '' : 's'} in the last 7 days</span></>}
      </p>
      <div className="tablewrap"><table>
        <thead><tr><th>Session started</th><th>Ended as</th><th className="r">Posts kept</th></tr></thead>
        <tbody>
          {sessions.length === 0 && <tr><td colSpan={3} className="dim">No session kept: it has never run.</td></tr>}
          {sessions.map((s) => (
            <tr key={s.session_id}>
              <td className="tnum">{when(s.started_at)}</td>
              <td>{s.outcome ? <Badge tone={OUTCOME_TONE[s.outcome] || 'info'}>{String(s.outcome).replace(/_/g, ' ')}</Badge> : <span className="dim">not recorded</span>}</td>
              <td className="r tnum">{s.posts}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
      <p className="dim yta-note">Every run, refused ones included, is under Browser control.</p>
    </div>
  )
}

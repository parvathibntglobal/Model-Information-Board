import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminAccountDiscovery, adminAccountDiscoveryLog } from '../api'
import { Badge, Notice } from './ui'
import { IconAlert, IconSearch } from './Icons'
import { when } from '../scheduleWords'
import { LABEL_WORDS, NOT_QUALIFIED_WORDS, asideWords } from '../industry-ai/discovery'

/**
 * Admin -> Account discovery (PROPOSED, feat/iai-account-discovery, Parvathi 2026-12-10/11).
 * THE RUNS AND THE STATS ONLY (2026-12-11): the accounts themselves, their trust score
 * and the decisions are on the signed-in Discovered accounts page (/discovered-accounts).
 *
 *   runs   each run's requests, counts and its full log (logs/discovery-<run_id>.log,
 *          read from the machine that ran it, as the model fetch's log is)
 *   stats  accounts by group and by domain, labels, accounts set aside or not
 *          qualified by reason, authors only sighted, the quality judge's spend for this stage
 *   yield  each query's queued and qualified accounts over the last runs, so a query
 *          that finds no genuine account can be dropped (2026-12-11)
 *
 * WIRED to GET /admin/account-discovery and GET /admin/account-discovery/log
 * (judge/industry_ai/discovery_view.py runs_view).
 */

const n = (v) => (v ?? 0).toLocaleString('en-GB')

function RunLog({ runId, onClose }) {
  const [lines, setLines] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    adminAccountDiscoveryLog(runId).then((d) => setLines(d.lines)).catch((e) => setErr(e.message))
  }, [runId])
  return (
    <div className="stack stack-1">
      <div className="row" style={{ gap: 8 }}>
        <span className="label">Log of run <span className="mono">{runId}</span></span>
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      </div>
      {err && <Notice icon={<IconAlert />}>The log could not be read: {err}</Notice>}
      {!lines && !err && <div className="skel" style={{ height: 120 }} />}
      {lines && (
        <pre className="mono" style={{ fontSize: 11, maxHeight: 420, overflow: 'auto', whiteSpace: 'pre-wrap' }}>
          {lines.join('\n')}
        </pre>
      )}
    </div>
  )
}

function runAccounts(r) {
  const a = r.counts?.accounts
  if (!a) return '—'
  const c = r.counts
  if (c.queued == null) return `${n(a.candidates)} candidate(s), ${n(a.set_aside)} set aside, of ${n(a.authors)} author(s) returned`
  const j = c.judge_decided
  const sb = c.snowball
  const judge = (j ? `; quality judge: ${n(j.kept)} kept, ${n(j.set_aside)} set aside, ${n(j.awaiting_judge)} awaiting` : '')
    + (sb ? `; snowball: ${n(sb.referrals)} referral(s), ${n(sb.same_person)} same person` : '')
  return `${n(c.qualified)} qualified, ${n(c.queued)} queued, ${n(c.sighted)} only sighted, ${n(a.set_aside)} set aside, of ${n(a.authors)} author(s) returned${judge}`
}

const STAGE_WORDS = { search: 'search results', lookup: 'its own recent posts', qualify: 'did not qualify', profile: 'its profile', judge: 'rated under the bar' }

function QueryYield({ rows }) {
  if (!rows.length) return <span className="dim">No run has recorded a query&apos;s yield yet.</span>
  const none = rows.filter((q) => q.qualified === 0).length
  return (
    <details className="iai-collapse">
      <summary className="label">Each query&apos;s yield over the last runs ({n(none)} of {n(rows.length)} found no qualified account)</summary>
      <div className="iai-collapse-body">
        <div className="tablewrap"><table>
          <thead><tr><th>Query</th><th>Domain</th><th>Runs</th><th>Posts</th><th>Queued</th><th>Qualified</th></tr></thead>
          <tbody>
            {rows.map((q) => (
              <tr key={`${q.arm}:${q.domain}:${q.query}`}>
                <td className="mono" style={{ fontSize: 11 }}>{q.arm} · {q.query}</td>
                <td className="dim">{(q.domain || '').replace(/_/g, ' ')}</td>
                <td>{n(q.runs)}</td><td>{n(q.posts)}</td><td>{n(q.queued)}</td><td>{n(q.qualified)}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      </div>
    </details>
  )
}

export default function AccountDiscoveryPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [logRun, setLogRun] = useState(null)

  useEffect(() => { adminAccountDiscovery().then(setData).catch((e) => setErr(e.message)) }, [])
  const st = data?.stats

  return (
    <section className="card card-flush">
      <div className="card-head">
        <div className="row" style={{ gap: 8 }}>
          <IconSearch width={14} height={14} style={{ color: 'var(--text-3)' }} />
          <span className="label">Account discovery — runs and stats</span>
        </div>
        <span className="label">proposed</span>
      </div>
      <div className="card-intro">
        <p className="dim" style={{ fontSize: 'var(--fs-xs)', maxWidth: '78ch', margin: 0, lineHeight: 1.6 }}>
          Keyword searches find genuine accounts that post their own real AI work in an industry; only accounts that
          qualify on their own posts are kept, and no keyword post is saved. The accounts, their trust score and the
          verifications are on{' '}
          <Link to="/discovered-accounts">Discovered accounts →</Link>
        </p>
      </div>
      <div className="card-body stack stack-4">
        {err && <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>}
        {!data && !err && <div className="skel" style={{ height: 160 }} />}
        {data?.reason && <Notice icon={<IconAlert />}>{data.reason}</Notice>}

        {data && !data.reason && (
          <>
            <div className="stack stack-1">
              <span className="label">The last runs</span>
              <div className="tablewrap"><table>
                <thead><tr><th>Started</th><th>Result</th><th>Requests</th><th>Accounts</th><th>Log</th></tr></thead>
                <tbody>
                  {data.runs.length === 0 ? (
                    <tr><td colSpan={5} className="dim">No discovery run recorded yet.</td></tr>
                  ) : data.runs.map((r) => (
                    <tr key={r.id}>
                      <td>{when(r.started_at)}{r.finished_at && <div className="dim" style={{ fontSize: 11 }}>ended {when(r.finished_at)}</div>}</td>
                      <td>{r.status === 'finished' ? <span className="run-ok">✓ finished</span>
                        : <Badge tone={r.status === 'running' ? 'info' : 'fail'}>{r.status}</Badge>}</td>
                      <td className="dim" style={{ fontSize: 11 }}>
                        {Object.entries(r.requests || {}).filter(([, v]) => v).map(([k, v]) => `${k} ${n(v)}`).join(' · ') || '—'}
                      </td>
                      <td className="dim" style={{ fontSize: 11 }}>
                        {runAccounts(r)}{r.detail?.error ? ` · ${r.detail.error}` : ''}
                      </td>
                      <td><button type="button" className="btn btn-ghost" onClick={() => setLogRun(r.id)}>Log</button></td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
              <span className="dim" style={{ fontSize: 11 }}>
                X is metered (RapidAPI quota units); Bluesky search is free. The quality judge so far:{' '}
                {n(data.judge_spend.calls)} call(s), ${data.judge_spend.usd.toFixed(4)} as OpenRouter reported
                {data.judge_spend.unpriced ? ` (${n(data.judge_spend.unpriced)} unpriced, so a floor)` : ''}.
              </span>
            </div>
            {logRun && <RunLog runId={logRun} onClose={() => setLogRun(null)} />}

            <div className="stack stack-1">
              <span className="label">Accounts now ({n(st.candidates)} kept or queued, {n(st.set_aside)} set aside or not qualified, {n(st.sighted)} only sighted)</span>
              <div className="tablewrap"><table>
                <thead><tr><th>Group</th><th>Accounts</th></tr></thead>
                <tbody>
                  {st.groups.map((g) => <tr key={g.key}><td>{g.title}</td><td>{n(g.total)}</td></tr>)}
                </tbody>
              </table></div>
            </div>

            <div className="stack stack-1">
              <span className="label">Set aside or not qualified, by reason</span>
              {st.set_aside_by_reason.length === 0 ? <span className="dim">None.</span> : (
                <div className="tablewrap"><table>
                  <thead><tr><th>Reason</th><th>Decided from</th><th>Accounts</th></tr></thead>
                  <tbody>
                    {st.set_aside_by_reason.map((r) => (
                      <tr key={`${r.stage}:${r.reason}`}>
                        <td>{r.stage === 'qualify' ? (NOT_QUALIFIED_WORDS[r.reason] || r.reason) : asideWords(r.reason)}</td>
                        <td className="dim">{STAGE_WORDS[r.stage] || r.stage}</td>
                        <td>{n(r.accounts)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
            </div>

            <div className="stack stack-1">
              <span className="label">Accounts by domain</span>
              <div className="tablewrap"><table>
                <thead><tr><th>Domain</th><th>Kept or queued</th><th>Qualified</th></tr></thead>
                <tbody>
                  {st.by_domain.map((d) => (
                    <tr key={d.domain}><td>{d.domain.replace(/_/g, ' ')}</td><td>{n(d.candidates)}</td><td>{n(d.looked_up)}</td></tr>
                  ))}
                </tbody>
              </table></div>
            </div>

            <div className="stack stack-1">
              <span className="label">Labels on kept accounts (information, never a drop)</span>
              <span className="dim" style={{ fontSize: 11 }}>
                {st.labels.map((l) => `${LABEL_WORDS[l.label] || l.label} ${n(l.accounts)}`).join(' · ') || 'none'}
              </span>
            </div>

            <QueryYield rows={data.query_yield} />
          </>
        )}
      </div>
    </section>
  )
}

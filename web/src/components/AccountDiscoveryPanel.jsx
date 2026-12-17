import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminAccountDiscovery, adminAccountDiscoveryLog } from '../api'
import { Badge, Notice } from './ui'
import { IconAlert, IconSearch } from './Icons'
import { when } from '../scheduleWords'
import { STEP_WORDS, reasonWords } from '../industry-ai/discovery'

/**
 * Admin -> Account discovery (PROPOSED, feat/iai-account-discovery; rebuilt 2026-12-16).
 * THE RUNS AND THE COUNTS ONLY: the accounts and the decisions are on the signed-in
 * Discovered accounts page (/discovered-accounts).
 *
 *   runs       every run, dry runs and failed runs included, with the requests it
 *              made, its counts and its log (read from the machine that ran it)
 *   accounts   by status now
 *   set aside  by step and reason, and whether for good
 *   audit      of the set-asides a person read, how many they would have kept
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
  const c = r.run_counts || {}
  if (c.error) return c.error
  const a = c.accounts
  if (!a && c.named) return `${n(c.named.asked)} named account(s) re-run` + (c.model?.asked != null ? ` · ${n(c.model.kept)} to review · ${n(c.model.rated_low)} rated low` : '')
  if (!a) return '—'
  const parts = [`${n(a.authors)} author(s) found`, `${n(a.queued)} queued`, `${n(a.junk)} junk`]
  if (a.low_post_engagement != null) parts.push(`${n(a.low_post_engagement)} held back on post engagement`)
  if (c.lookup) parts.push(`${n(c.lookup.ok)} looked up`, `${n(c.lookup.to_the_model)} to the model`)
  if (c.model?.asked != null) parts.push(`${n(c.model.kept)} to review`, `${n(c.model.rated_low)} rated low`)
  return parts.join(' · ')
}

export default function AccountDiscoveryPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [logRun, setLogRun] = useState(null)
  // The live searches' runs, or the kept keyword posts' (their own tables, kept apart).
  const [source, setSource] = useState('search')

  useEffect(() => {
    setData(null)
    setErr(null)
    adminAccountDiscovery(source).then(setData).catch((e) => setErr(e.message))
  }, [source])
  const st = data?.status_totals

  return (
    <section className="card card-flush">
      <div className="card-head">
        <div className="row" style={{ gap: 8 }}>
          <IconSearch width={14} height={14} style={{ color: 'var(--text-3)' }} />
          <span className="label">Account discovery — runs and counts</span>
        </div>
        <span className="label">proposed</span>
      </div>
      <div className="card-intro">
        <p className="dim" style={{ fontSize: 'var(--fs-xs)', maxWidth: '78ch', margin: 0, lineHeight: 1.6 }}>
          Keyword searches find accounts that share their own use of AI in an industry; code removes junk, one
          model rates what is left and a person verifies each. No post is saved. The accounts are on{' '}
          <Link to="/discovered-accounts">Discovered accounts →</Link>
        </p>
        <label className="disc-filter" style={{ marginTop: 8 }}>Found through
          <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="search">Live keyword searches</option>
            <option value="kept_posts">Kept keyword posts</option>
          </select>
        </label>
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
                      <td>
                        {r.status === 'finished' ? <span className="run-ok">✓ finished</span>
                          : <Badge tone={r.status === 'running' ? 'info' : 'fail'}>{r.status}</Badge>}
                        <div className="dim" style={{ fontSize: 11 }}>
                          {r.mode === 'dry_run' ? 'dry run · ' : ''}{r.ran_here ? 'this machine' : 'another host'}
                        </div>
                      </td>
                      <td className="dim" style={{ fontSize: 11 }}>
                        {Object.entries(r.requests || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${n(v)}`).join(' · ') || 'none'}
                      </td>
                      <td className="dim" style={{ fontSize: 11 }}>{runAccounts(r)}</td>
                      <td>{r.ran_here
                        ? <button type="button" className="btn btn-ghost" onClick={() => setLogRun(r.id)}>Log</button>
                        : <span className="dim" style={{ fontSize: 11 }}>on its host</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
              <span className="dim" style={{ fontSize: 11 }}>
                X is metered (RapidAPI quota units); Bluesky is free. The account model so far:{' '}
                {n(data.model_spend.calls)} call(s), ${data.model_spend.usd.toFixed(4)} as OpenRouter reported
                {data.model_spend.unpriced ? ` (${n(data.model_spend.unpriced)} unpriced, so a floor)` : ''}.
              </span>
            </div>
            {logRun && <RunLog runId={logRun} onClose={() => setLogRun(null)} />}

            <div className="stack stack-1">
              <span className="label">Accounts now</span>
              <span className="dim" style={{ fontSize: 'var(--fs-sm)' }}>
                {n(st.queued)} queued · {n(st.to_review)} to review · {n(st.verified)} verified · {n(st.rejected)} rejected ·{' '}
                {n(st.set_aside)} set aside after a lookup
              </span>
            </div>

            <div className="stack stack-1">
              <span className="label">Set aside, by step and reason</span>
              {data.set_aside.length === 0 ? <span className="dim">None.</span> : (
                <div className="tablewrap"><table>
                  <thead><tr><th>Step</th><th>Reason</th><th>Accounts</th><th>For how long</th></tr></thead>
                  <tbody>
                    {data.set_aside.map((r) => (
                      <tr key={`${r.step}:${r.reason}:${r.final}`}>
                        <td className="dim">{STEP_WORDS[r.step] || r.step}</td>
                        <td>{reasonWords(r.reason)}</td>
                        <td>{n(r.accounts)}</td>
                        <td className="dim">{r.final ? 'for good' : 'looked at again later'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              )}
              <span className="dim" style={{ fontSize: 11 }}>
                An account with two reasons is counted under each. Audit so far: of{' '}
                {n(data.audit_read.keep + data.audit_read.agree)} set-aside(s) a person read, {n(data.audit_read.keep)} were
                marked a genuine account.
              </span>
            </div>
          </>
        )}
      </div>
    </section>
  )
}

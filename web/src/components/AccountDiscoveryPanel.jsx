import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { adminAccountDiscovery, adminAccountDiscoveryLog } from '../api'
import { Badge, Notice } from './ui'
import { IconAlert, IconSearch } from './Icons'
import { when } from '../scheduleWords'
import { COMMUNITY_REASON_WORDS, GRADE_WORDS, STEP_WORDS, TIER_WORDS, reasonWords, words } from '../industry-ai/discovery'

/**
 * Admin -> Account discovery (PROPOSED, feat/iai-account-discovery; rebuilt 2026-12-16).
 * THE RUNS AND THE COUNTS ONLY: the accounts and the decisions are on the signed-in
 * Discovered accounts page (/discovered-accounts).
 *
 * Laid out in three parts (2026-12-22):
 *   Now        accounts (X, Bluesky) by status, beside Reddit communities by status,
 *              grade and unread read tier
 *   Runs       every run, dry runs and failed runs included, filtered by platform,
 *              with the requests it made, what it found and its log (read from the
 *              machine that ran it)
 *   Set aside  accounts by step and reason (and whether for good, with the audit so
 *              far), beside communities by step and reason
 *
 * WIRED to GET /admin/account-discovery and GET /admin/account-discovery/log
 * (judge/industry_ai/discovery_view.py runs_view).
 */

const n = (v) => (v ?? 0).toLocaleString('en-GB')

// A log line the run wrote with its time ("10:09:03   ..."), and the rule line that
// opens the closing summary. A line with neither is a step's heading ("S1  Community
// search: ...", "2  Known and junk accounts"), as scripts/run_account_discovery.py and
// scripts/community_branch.py write them.
const TIMED = /^\d\d:\d\d:\d\d /
const RULE = /^(\d\d:\d\d:\d\d )?=+$/
// A step longer than this starts collapsed; the run summary always starts open.
const OPEN_UP_TO = 12

/** The log cut into its steps: [{title, lines, summary}]. */
function stepsOf(lines) {
  const steps = []
  let cur = { title: lines[0] ? lines[0].replace(TIMED, '') : 'Start', lines: [], summary: false }
  for (const l of lines.slice(1)) {
    if (RULE.test(l)) {
      if (!cur.summary) { steps.push(cur); cur = { title: 'Run summary', lines: [], summary: true } }
      continue
    }
    if (l.trim() && !TIMED.test(l) && !cur.summary) {
      steps.push(cur)
      cur = { title: l, lines: [], summary: false }
      continue
    }
    // Blank spacer lines ("10:09:03 ") carry nothing.
    if (l.replace(TIMED, '').trim()) cur.lines.push(l)
  }
  steps.push(cur)
  // A step with no lines under it is kept: its heading can carry the whole step
  // ("S3  Read queue: 34 communities to read ...").
  return steps
}

function RunLog({ runId, onClose }) {
  const [lines, setLines] = useState(null)
  const [err, setErr] = useState(null)
  const [q, setQ] = useState('')
  // 'auto': short steps and the summary open; 'all' / 'none' from the buttons.
  const [mode, setMode] = useState('auto')
  useEffect(() => {
    adminAccountDiscoveryLog(runId).then((d) => setLines(d.lines)).catch((e) => setErr(e.message))
  }, [runId])
  const steps = useMemo(() => (lines ? stepsOf(lines) : []), [lines])
  const find = q.trim().toLowerCase()
  const shown = find
    ? steps.map((s) => ({ ...s, lines: s.lines.filter((l) => l.toLowerCase().includes(find)) }))
      .filter((s) => s.lines.length || s.title.toLowerCase().includes(find))
    : steps
  const isOpen = (s) => (find || mode === 'all' ? true : mode === 'none' ? false : s.summary || s.lines.length <= OPEN_UP_TO)
  return (
    <div className="stack stack-2" style={{ padding: '8px 4px' }}>
      <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <span className="label">Log of run <span className="mono">{runId}</span></span>
        {lines && <span className="dim" style={small}>{n(lines.length)} lines in {steps.length} part(s)</span>}
        <input className="input" style={{ minWidth: 200 }} placeholder="Find in the log" value={q}
               onChange={(e) => setQ(e.target.value)} />
        <button type="button" className="btn btn-ghost" onClick={() => setMode('all')}>Open all</button>
        <button type="button" className="btn btn-ghost" onClick={() => setMode('none')}>Close all</button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close log</button>
      </div>
      {err && <Notice icon={<IconAlert />}>The log could not be read: {err}</Notice>}
      {!lines && !err && <div className="skel" style={{ height: 120 }} />}
      {lines && find && shown.length === 0 && <span className="dim">No line of this log has “{q.trim()}”.</span>}
      {shown.map((s, i) => (
        <details key={`${mode}:${find}:${i}`} open={isOpen(s)} className="iai-collapse">
          <summary>
            <span style={s.summary ? { fontWeight: 600 } : undefined}>{s.title}</span>
            {s.lines.length > 0 && <span className="dim" style={small}> · {n(s.lines.length)} line(s)</span>}
          </summary>
          {s.lines.length > 0 && (
            <pre className="mono" style={{ fontSize: 11, maxHeight: 420, overflow: 'auto', whiteSpace: 'pre-wrap', margin: '4px 0 0' }}>
              {s.lines.join('\n')}
            </pre>
          )}
        </details>
      ))}
    </div>
  )
}

const GRADES = ['A', 'B', 'C', 'D']

/** A run's Reddit community branch: what it searched, read and graded. */
function runCommunities(cm) {
  if (cm.error) return `communities failed: ${cm.error}`
  const s = cm.search || {}
  const l = cm.listings || {}
  const parts = []
  if (cm.failed) parts.push(`FAILED: ${cm.failed}`)
  // A zero is left out of the stored counts, so a run whose every search failed has
  // `failed` and no `ok` (#854 review, 10).
  if (s.ok != null || s.failed != null) {
    parts.push(`${n(s.ok)} search(es)${s.failed ? `, ${n(s.failed)} failed` : ''}`,
      `${n(s.distinct_communities)} communities (${n(s.new)} new)`)
  }
  if (l.picked != null) {
    parts.push(`${n(l.picked)} read${l.drawn ? ` (${n(l.drawn)} drawn)` : ''}`)
    if (l.grades) parts.push(GRADES.map((g) => `${g} ${n(l.grades[g])}`).join(' '))
    if (l.named_read) parts.push('named read: statuses unchanged')
  }
  return `Communities: ${parts.join(' · ') || '—'}`
}

function runAccounts(r) {
  const c = r.run_counts || {}
  if (c.communities) return runCommunities(c.communities)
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

const COMMUNITY_STEP = { s2: 'free check (S2)', read: 'after its posts were read (S5-S6)' }
const PLATFORM_WORDS = { x: 'X', bluesky: 'Bluesky', reddit: 'Reddit' }
const small = { fontSize: 11 }

/** A titled part of the panel. */
function Part({ title, note, children }) {
  return (
    <div className="stack stack-2">
      <div className="stack stack-1">
        <span className="label">{title}</span>
        {note && <span className="dim" style={small}>{note}</span>}
      </div>
      {children}
    </div>
  )
}

/** Counts as a row of figures, each with its words under it. */
function Figures({ items }) {
  return (
    <div className="row" style={{ gap: 28, flexWrap: 'wrap', alignItems: 'flex-start' }}>
      {items.map(([label, v]) => (
        <div key={label} className="stat">
          <span className="stat-n" style={{ fontSize: '1.35rem' }}>{n(v)}</span>
          <span className="stat-l">{label}</span>
        </div>
      ))}
    </div>
  )
}

function Box({ title, link, children }) {
  return (
    <div className="card stack stack-3" style={{ padding: 16 }}>
      <div className="row" style={{ justifyContent: 'space-between', gap: 8 }}>
        <span className="label">{title}</span>
        {link}
      </div>
      {children}
    </div>
  )
}

// A table longer than this shows its first rows and a button for the rest.
const ROWS_SHOWN = 8

function More({ total, all, setAll, what }) {
  if (total <= ROWS_SHOWN) return null
  return (
    <button type="button" className="btn btn-ghost" style={{ alignSelf: 'flex-start' }} onClick={() => setAll(!all)}>
      {all ? `Show the first ${ROWS_SHOWN}` : `Show all ${n(total)} ${what}`}
    </button>
  )
}

const twoColumns = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 16 }

/** Accounts on X and Bluesky, by status now. */
function AccountsNow({ st }) {
  return (
    <Box title="Accounts · X and Bluesky" link={<Link to="/discovered-accounts" style={small}>Open →</Link>}>
      <Figures items={[
        ['to review', st.to_review], ['verified', st.verified], ['rejected', st.rejected],
        ['queued', st.queued], ['set aside after a lookup', st.set_aside],
      ]} />
    </Box>
  )
}

/** The Reddit communities now (judge/industry_ai/discovery_view.py communities_totals). */
function CommunitiesNow({ cm }) {
  const st = cm.by_status
  return (
    <Box title="Communities · Reddit" link={<Link to="/discovered-accounts?list=communities" style={small}>Open →</Link>}>
      <Figures items={[
        ['to review', st.to_review], ['verified', st.verified], ['rejected', st.rejected],
        ['not read yet', st.candidate], ['set aside', st.set_aside],
      ]} />
      <div className="tablewrap"><table>
        <thead><tr><th>Grade</th><th>Means</th><th>Communities</th></tr></thead>
        <tbody>
          {GRADES.map((g) => (
            <tr key={g}><td><strong>{g}</strong></td><td className="dim">{GRADE_WORDS[g]}</td><td>{n(cm.by_grade[g])}</td></tr>
          ))}
        </tbody>
      </table></div>
      <span className="dim" style={small}>
        Not read yet, by read tier: {[1, 2, 3, 4].map((t) => `${t} ${TIER_WORDS[t]} ${n(cm.unread_by_tier[t])}`).join(' · ')}
      </span>
    </Box>
  )
}

function AccountsSetAside({ data }) {
  const [all, setAll] = useState(false)
  const rows = all ? data.set_aside : data.set_aside.slice(0, ROWS_SHOWN)
  return (
    <Box title="Accounts set aside, by step and reason">
      {data.set_aside.length === 0 ? <span className="dim">None.</span> : (
        <div className="tablewrap"><table>
          <thead><tr><th>Step</th><th>Reason</th><th>Accounts</th><th>For how long</th></tr></thead>
          <tbody>
            {rows.map((r) => (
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
      <More total={data.set_aside.length} all={all} setAll={setAll} what="reasons" />
      <span className="dim" style={small}>
        An account with two reasons is counted under each. Audit so far: of{' '}
        {n(data.audit_read.keep + data.audit_read.agree)} set-aside(s) a person read, {n(data.audit_read.keep)} were
        marked a genuine account.
      </span>
    </Box>
  )
}

function CommunitiesSetAside({ cm }) {
  const [all, setAll] = useState(false)
  const rows = all ? cm.set_aside : cm.set_aside.slice(0, ROWS_SHOWN)
  return (
    <Box title="Communities set aside, by step and reason">
      {cm.set_aside.length === 0 ? <span className="dim">None.</span> : (
        <div className="tablewrap"><table>
          <thead><tr><th>Step</th><th>Reason</th><th>Communities</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.step}:${r.reason}`}>
                <td className="dim">{COMMUNITY_STEP[r.step] || r.step}</td>
                <td>{COMMUNITY_REASON_WORDS[r.reason] || words(r.reason)}</td>
                <td>{n(r.communities)}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      <More total={cm.set_aside.length} all={all} setAll={setAll} what="reasons" />
      <span className="dim" style={small}>A community with two reasons is counted under each.</span>
    </Box>
  )
}

function Runs({ data, logRun, setLogRun }) {
  const [platform, setPlatform] = useState('all')
  const [all, setAll] = useState(false)
  const count = (p) => data.runs.filter((r) => (r.platforms || []).includes(p)).length
  const matching = platform === 'all' ? data.runs : data.runs.filter((r) => (r.platforms || []).includes(platform))
  // The open log's run stays in view even past the first rows.
  const shown = all ? matching : matching.filter((r, i) => i < ROWS_SHOWN || r.id === logRun)
  return (
    <Part title="The last runs" note="Every run, dry runs and failed ones included, with the requests it made and what it found.">
      <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
        {['all', 'x', 'bluesky', 'reddit'].map((p) => (
          <button key={p} type="button" className={`chip${platform === p ? ' chip-on' : ''}`}
                  onClick={() => { setPlatform(p); setAll(false) }}>
            {p === 'all' ? 'All' : PLATFORM_WORDS[p]} <span className="x">{p === 'all' ? data.runs.length : count(p)}</span>
          </button>
        ))}
      </div>
      <div className="tablewrap"><table>
        <thead><tr><th>Started</th><th>Platform</th><th>Result</th><th>Requests</th><th>What it found</th><th>Log</th></tr></thead>
        <tbody>
          {shown.length === 0 ? (
            <tr><td colSpan={6} className="dim">No run recorded{platform === 'all' ? ' yet' : ' for this platform'}.</td></tr>
          ) : shown.map((r) => (
            <Fragment key={r.id}>
            <tr style={logRun === r.id ? { background: 'var(--surface-2)' } : undefined}>
              <td>{when(r.started_at)}{r.finished_at && <div className="dim" style={small}>ended {when(r.finished_at)}</div>}</td>
              <td>{(r.platforms || []).map((p) => PLATFORM_WORDS[p] || p).join(' + ') || '—'}</td>
              <td>
                {r.status === 'finished' ? <span className="run-ok">✓ finished</span>
                  : <Badge tone={r.status === 'running' ? 'info' : 'fail'}>{r.status}</Badge>}
                <div className="dim" style={small}>
                  {r.mode === 'dry_run' ? 'dry run · ' : ''}{r.ran_here ? 'this machine' : 'another host'}
                </div>
              </td>
              <td className="dim" style={small}>
                {Object.entries(r.requests || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${n(v)}`).join(' · ') || 'none'}
              </td>
              <td className="dim" style={small}>{runAccounts(r)}</td>
              <td>{r.ran_here
                ? <button type="button" className="btn btn-ghost" onClick={() => setLogRun(logRun === r.id ? null : r.id)}>
                  {logRun === r.id ? 'Hide' : 'Log'}
                </button>
                : <span className="dim" style={small}>on its host</span>}</td>
            </tr>
            {logRun === r.id && (
              <tr><td colSpan={6} style={{ background: 'var(--surface-2)' }}>
                <RunLog runId={r.id} onClose={() => setLogRun(null)} />
              </td></tr>
            )}
            </Fragment>
          ))}
        </tbody>
      </table></div>
      <More total={matching.length} all={all} setAll={setAll} what="runs" />
      <span className="dim" style={small}>
        X and Reddit are metered (RapidAPI quota units); Bluesky is free. No model reads Reddit communities. The
        account model so far: {n(data.model_spend.calls)} call(s), ${data.model_spend.usd.toFixed(4)} as OpenRouter
        reported{data.model_spend.unpriced ? ` (${n(data.model_spend.unpriced)} unpriced, so a floor)` : ''}.
      </span>
    </Part>
  )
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
    setLogRun(null)
    // A slow answer for the source switched away from is dropped (#854 review, 14).
    let live = true
    adminAccountDiscovery(source)
      .then((d) => { if (live && (d?.source ?? source) === source) setData(d) })
      .catch((e) => { if (live) setErr(e.message) })
    return () => { live = false }
  }, [source])
  // Reddit communities have one table, found by live searches only: not shown under kept posts.
  const cm = source === 'search' ? data?.communities : null

  return (
    <section className="card card-flush">
      <div className="card-head">
        <div className="row" style={{ gap: 8 }}>
          <IconSearch width={14} height={14} style={{ color: 'var(--text-3)' }} />
          <span className="label">Account discovery — runs and counts</span>
        </div>
        <span className="label">proposed</span>
      </div>
      <div className="card-intro row" style={{ justifyContent: 'space-between', gap: 16, flexWrap: 'wrap', alignItems: 'flex-end' }}>
        <p className="dim" style={{ fontSize: 'var(--fs-xs)', maxWidth: '78ch', margin: 0, lineHeight: 1.6 }}>
          Keyword searches find X and Bluesky accounts, and Reddit communities, that share AI used in an industry.
          Code removes junk; one model lists each account&apos;s substantive posts and code rates the account from
          that list (no model reads communities); a person verifies each. No post&apos;s full text is saved. Each box below opens its list on the Discovered accounts page,
          where a person decides.
        </p>
        <label className="disc-filter">Found through
          <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="search">Live keyword searches</option>
            <option value="kept_posts">Kept keyword posts (Bluesky accounts)</option>
          </select>
        </label>
      </div>
      <div className="card-body stack stack-4">
        {err && <Notice icon={<IconAlert />}>This could not be read: {err}</Notice>}
        {!data && !err && <div className="skel" style={{ height: 160 }} />}
        {data?.reason && <Notice icon={<IconAlert />}>{data.reason}</Notice>}

        {data && !data.reason && (
          <>
            <Part title="Now">
              <div style={twoColumns}>
                <AccountsNow st={data.status_totals} />
                {cm && <CommunitiesNow cm={cm} />}
              </div>
            </Part>

            <Runs data={data} logRun={logRun} setLogRun={setLogRun} />

            <Part title="Set aside" note="What the checks left out, and why. Nothing here is deleted; the audit list samples it for a person.">
              <div style={twoColumns}>
                <AccountsSetAside data={data} />
                {cm && <CommunitiesSetAside cm={cm} />}
              </div>
            </Part>
          </>
        )}
      </div>
    </section>
  )
}

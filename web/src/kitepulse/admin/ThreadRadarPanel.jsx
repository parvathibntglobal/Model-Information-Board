import { useEffect, useMemo, useState } from 'react'
import { threadRadarLatest } from '../../api'
import '../../styles/blog-live.css'
import '../../styles/discussions.css'
import './admin.css'

/**
 * ADMIN -> KITE PULSE -> THREAD RADAR (2026-12-09): READ-ONLY.
 *
 * The LATEST threads each Thread Radar fetcher wrote, one tab per platform:
 *   Reddit        the newest run.py review.json holding Reddit threads
 *   X             the newest try_reach.py result.json (var/thread-radar-reach/)
 *   Hacker News   the newest try_hn.py result.json (stories + candidate comments)
 * Older runs are not shown. Nothing is stored, posted or decided here.
 *
 * Reddit keeps the run's own groups (engine.py GROUP_TITLES) and its
 * `how_ordered` sentence. The model's fit, problem and reason are shown
 * labelled as its SUGGESTION. The weak-fit group starts collapsed when other
 * groups exist: one click away, never hidden (CLAUDE.md rule 8).
 *
 * A count the platform did not give, or replies that were not read, are null
 * in the files and say so here; they never render as 0 (rule 6). A platform
 * with no run says "no run yet", not "no threads" (rule 4).
 */

const TABS = [['x', 'X'], ['reddit', 'Reddit'], ['hn', 'Hacker News']]
const RUN_COMMAND = {
  reddit: 'py -3.12 web/src/kitepulse/thread_radar/run.py --only reddit',
  x: 'py -3.12 web/src/kitepulse/thread_radar/try_reach.py',
  hn: 'py -3.12 web/src/kitepulse/thread_radar/try_hn.py',
}
const COLLAPSED = new Set(['Model says: weak fit (low)'])

const when = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : '')
function age(iso) {
  if (!iso) return 'date not given'
  const h = Math.floor((Date.now() - new Date(iso).getTime()) / 3600000)
  return h < 48 ? `${Math.max(h, 0)}h ago` : `${Math.floor(h / 24)}d ago`
}
const unique = (xs) => [...new Set(xs.filter(Boolean))].sort()
const has = (hay, q) => !q || (hay || '').toLowerCase().includes(q.toLowerCase())

function Text({ text, limit = 600 }) {
  if (!text) return <p className="dim qb-why">No text beyond the title.</p>
  if (text.length <= limit) return <p className="qb-why kp-body">{text}</p>
  return (
    <details className="kp-more-text">
      <summary className="qb-why kp-body">{text.slice(0, limit)}… <span className="kp-link">show all</span></summary>
      <p className="qb-why kp-body">{text.slice(limit)}</p>
    </details>
  )
}

// ── Reddit / X ──────────────────────────────────────────────────────────────

function Suggestion({ m }) {
  if (!m || m.state === 'not_sorted') {
    return <p className="dim qb-why">Not sorted by the model{m?.why ? ` (${m.why})` : ''}.</p>
  }
  return (
    <div className="qb-why kp-suggest">
      {m.state !== 'valid' && (
        <p className="dp-warn" style={{ margin: 0 }}>
          ⚠ The model&apos;s answer {m.state === 'failed' ? 'call failed' : 'failed its checks'}
          {m.check_failures ? `: ${[].concat(m.check_failures).join('; ')}` : ''}
        </p>
      )}
      <span className="dim">Model&apos;s suggestion:</span>{' '}
      fit <b>{m.fit ?? 'not given'}</b>
      {m.problem && <>, problem <b>{m.problem}</b></>}
      {m.kind && <>, {m.kind.replaceAll('_', ' ')}</>}
      {m.who && <>, {m.who}</>}
      {m.author_has_problem && <>, author has the problem: {m.author_has_problem}</>}
      {m.reason && <><br /><span className="dim">Why:</span> {m.reason}</>}
      {m.need && <><br /><span className="dim">Need:</span> {m.need}</>}
      {m.kite_pulse_angle && <><br /><span className="dim">Kite Pulse angle:</span> {m.kite_pulse_angle}</>}
      {m.evidence && <><br /><span className="dim">Quote:</span> “{m.evidence}”</>}
      {m.best_reply && <><br /><span className="dim">Best reply:</span> {m.best_reply}</>}
    </div>
  )
}

function Thread({ t }) {
  const reported = t.replies_reported == null ? 'reply count not given' : `${t.replies_reported} replies`
  const read = t.replies_read == null ? 'replies not read' : `${t.replies_read} read`
  return (
    <div className="qb-item">
      <div className="qb-meta">
        <span>#{t.order}</span>
        <span className="mono">{t.place}</span>
        <span title={when(t.posted)}>{age(t.posted)}</span>
        <span>{reported}, {read}</span>
        {t.counted_under && <span>counted under {t.counted_under}</span>}
      </div>
      <p className="qb-q">
        <a href={t.url} target="_blank" rel="noreferrer"><b>{t.title || '(no title)'}</b> ↗</a>
      </p>
      <Text text={t.snippet ? t.snippet + (t.snippet.length >= 500 ? '…' : '') : ''} />
      <div className="dp-checks" aria-label="Phrases the keyword check matched">
        {t.keyword_matches.length === 0
          ? <span className="dim">no phrase recorded</span>
          : t.keyword_matches.map((k, i) => <span key={i}>{k.topic}: “{k.phrase}”</span>)}
      </div>
      <Suggestion m={t.model} />
    </div>
  )
}

// The model's high/medium threads, as on the X tab. A run made with
// --no-model has no fit at all, so it opens on "All threads" rather than on
// an empty list that would read as "nothing found" (rule 4).
const redditPick = (t) => t.model?.fit === 'high' || t.model?.fit === 'medium'
const REDDIT_VIEWS = [['picks', 'High + medium'], ['all', 'All threads']]

function ThreadsTab({ data }) {
  const all = data.threads
  const picks = all.filter(redditPick).length
  const rated = all.filter((t) => t.model?.fit != null).length
  const [view, setView] = useState(picks > 0 ? 'picks' : 'all')
  const [problem, setProblem] = useState('')
  const [group, setGroup] = useState('')
  const [q, setQ] = useState('')
  const threads = useMemo(() => all.filter((t) =>
    (view === 'all' || redditPick(t))
    && (!problem || t.counted_under === problem) && (!group || t.group === group)
    && (has(t.title, q) || has(t.snippet, q) || has(t.place, q))), [all, view, problem, group, q])
  const groups = []
  for (const t of threads) {
    let g = groups.find((x) => x.title === t.group)
    if (!g) groups.push(g = { title: t.group, items: [] })
    g.items.push(t)
  }
  return (
    <div className="stack stack-3">
      <div className="qb-actions">
        {rated > 0 && (
          <div className="lv-seg" role="group" aria-label="Which threads">
            {REDDIT_VIEWS.map(([k, label]) => (
              <button key={k} type="button" className={view === k ? 'on' : ''} onClick={() => setView(k)}>
                {label} ({k === 'all' ? all.length : picks})
              </button>
            ))}
          </div>
        )}
        <select className="kp-pick" value={problem} onChange={(e) => setProblem(e.target.value)} aria-label="Problem">
          <option value="">Every problem</option>
          {unique(all.map((t) => t.counted_under)).map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select className="kp-pick" value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Model group">
          <option value="">Every group</option>
          {[...new Set(all.map((t) => t.group))].map((g) => <option key={g} value={g}>{g}</option>)}
        </select>
        <input className="lv-search kp-search" value={q} onChange={(e) => setQ(e.target.value)}
               placeholder="Search title, text or place" aria-label="Search" />
      </div>
      {data.how_ordered && <p className="dim qb-why">{data.how_ordered}</p>}
      {threads.length < all.length && (
        <p className="dim qb-why">
          Showing {threads.length} of {all.length}
          {view === 'picks'
            ? ': low-fit, failed and unrated threads are under All threads. The model only filters this view; nothing is dropped.'
            : ': a filter is on.'}
        </p>
      )}
      {threads.length === 0 ? <p className="lv-empty">No thread matches these filters.</p> : groups.map((g) => {
        const list = g.items.map((t) => <Thread key={t.order} t={t} />)
        return COLLAPSED.has(g.title) && groups.length > 1 ? (
          <details key={g.title} className="kp-group">
            <summary><b>{g.title}</b>: {g.items.length}</summary>
            <div className="stack stack-3" style={{ marginTop: 8 }}>{list}</div>
          </details>
        ) : (
          <section key={g.title} className="stack stack-3">
            <h3 className="kp-group-head">{g.title}: {g.items.length}</h3>
            {list}
          </section>
        )
      })}
    </div>
  )
}

// ── X (try_reach.py) ────────────────────────────────────────────────────────
// Every post the reach search found, in result.json's order (best fit first,
// then most replies, then most likes). The model reads the post (step 1) and,
// when asked, the post with its replies (step 2); `fit_from` says which answer
// set the fit. Both answers are shown labelled as the model's suggestion.

const FIT_GROUPS = [
  ['high', 'Model says: good fit (high)'],
  ['medium', 'Model says: maybe (medium)'],
  ['low', 'Model says: weak fit (low)'],
  [null, 'Not rated by the model'],
]
const X_VIEWS = [['picks', 'High + medium'], ['all', 'All posts']]
const num = (n, word) => (n == null ? `${word} not given` : `${n.toLocaleString('en-GB')} ${word}`)

function Check({ label, c }) {
  if (!c) return null
  return (
    <div>
      <span className="dim">{label}:</span>{' '}
      {c.state !== 'valid' && (
        <span className="dp-warn">
          ⚠ answer {c.state === 'failed' ? 'call failed' : 'failed its checks'}
          {c.check_failures.length > 0 && `: ${c.check_failures.join('; ')}`}.{' '}
        </span>
      )}
      {c.score != null && <>score <b>{c.score}</b></>}
      {c.problem && <>, problem <b>{c.problem}</b></>}
      {c.feature_area && <>, area {c.feature_area}</>}
      {c.who && <>, {c.who}</>}
      {c.who_has_it && <>, who has it: {c.who_has_it}</>}
      {c.reason && <><br /><span className="dim">Why:</span> {c.reason}</>}
      {c.need && <><br /><span className="dim">Need:</span> {c.need}</>}
      {c.kite_pulse_angle && <><br /><span className="dim">Kite Pulse angle:</span> {c.kite_pulse_angle}</>}
      {c.evidence && <><br /><span className="dim">Quote:</span> “{c.evidence}”</>}
      {c.developer_problems?.length > 0 && (
        <><br /><span className="dim">Problems in the replies:</span> {c.developer_problems.join('; ')}</>
      )}
    </div>
  )
}

function XPost({ p }) {
  return (
    <div className="qb-item">
      <div className="qb-meta">
        <span className="mono">{p.author}</span>
        <span title={when(p.created)}>{age(p.created)}</span>
        <span>{num(p.likes, 'likes')}</span>
        <span>{num(p.replies, 'replies')}</span>
        <span>{num(p.views, 'views')}</span>
      </div>
      <p className="qb-q">
        <a href={p.url} target="_blank" rel="noreferrer"><b>Open on X</b> ↗</a>
      </p>
      <Text text={p.text} />
      <div className="dp-checks" aria-label="The searches that found it">
        {p.found_by.length === 0
          ? <span className="dim">no search recorded</span>
          : p.found_by.map((f) => <span key={f}>{f}</span>)}
      </div>
      {p.fit == null ? (
        <p className="dim qb-why">
          Not rated by the model{p.drop_reason ? `: set aside by code (${p.drop_reason})` : ''}.
        </p>
      ) : (
        <div className="qb-why kp-suggest stack stack-2">
          <span>
            <span className="dim">Model&apos;s suggestion:</span> fit <b>{p.fit}</b>
            {p.fit_from && <span className="dim"> (from {p.fit_from}{p.note ? `; ${p.note}` : ''})</span>}
          </span>
          <Check label="Step 1, the post" c={p.post_check} />
          <Check label="Step 2, the post with its replies" c={p.conversation_check} />
        </div>
      )}
      {p.replies_read.length > 0 && (
        <details className="kp-more-text">
          <summary className="kp-link">show the {p.replies_read.length} replies read</summary>
          <ul className="qb-why kp-body">
            {p.replies_read.map((r, i) => <li key={i}>{r}</li>)}
          </ul>
        </details>
      )}
    </div>
  )
}

function XTab({ data }) {
  const [view, setView] = useState('picks')
  const [problem, setProblem] = useState('')
  const [area, setArea] = useState('')
  const [phrase, setPhrase] = useState('')
  const [q, setQ] = useState('')
  const all = data.posts
  const problemOf = (p) => p.post_check?.problem || p.conversation_check?.problem
  const posts = useMemo(() => all.filter((p) =>
    (view === 'all' || p.fit === 'high' || p.fit === 'medium')
    && (!problem || problemOf(p) === problem)
    && (!area || p.post_check?.feature_area === area)
    && (!phrase || p.found_by.includes(phrase))
    && (has(p.text, q) || has(p.author, q))), [all, view, problem, area, phrase, q])
  const picks = all.filter((p) => p.fit === 'high' || p.fit === 'medium').length
  const groups = FIT_GROUPS.map(([fit, title]) => ({ fit, title, items: posts.filter((p) => p.fit === fit) }))
    .filter((g) => g.items.length > 0)
  return (
    <div className="stack stack-3">
      <div className="qb-actions">
        <div className="lv-seg" role="group" aria-label="Which posts">
          {X_VIEWS.map(([k, label]) => (
            <button key={k} type="button" className={view === k ? 'on' : ''} onClick={() => setView(k)}>
              {label} ({k === 'all' ? all.length : picks})
            </button>
          ))}
        </div>
        <select className="kp-pick" value={problem} onChange={(e) => setProblem(e.target.value)} aria-label="Problem">
          <option value="">Every problem</option>
          {unique(all.map(problemOf)).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <select className="kp-pick" value={area} onChange={(e) => setArea(e.target.value)} aria-label="Feature area">
          <option value="">Every feature area</option>
          {unique(all.map((p) => p.post_check?.feature_area)).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <select className="kp-pick" value={phrase} onChange={(e) => setPhrase(e.target.value)} aria-label="Search phrase">
          <option value="">Every search phrase</option>
          {unique(all.flatMap((p) => p.found_by)).map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <input className="lv-search kp-search" value={q} onChange={(e) => setQ(e.target.value)}
               placeholder="Search text or @author" aria-label="Search" />
      </div>
      <p className="dim qb-why">
        Grouped by the model&apos;s fit; within a group, most replies first, then most likes, as the run wrote
        them. The model only orders the list. {view === 'picks' && 'Low-fit and unrated posts are under All posts.'}
      </p>
      {posts.length === 0 ? <p className="lv-empty">No post matches these filters.</p> : groups.map((g) => {
        const list = g.items.map((p) => <XPost key={p.url} p={p} />)
        return (g.fit === 'low' || g.fit === null) && groups.length > 1 ? (
          <details key={g.title} className="kp-group">
            <summary><b>{g.title}</b>: {g.items.length}</summary>
            <div className="stack stack-3" style={{ marginTop: 8 }}>{list}</div>
          </details>
        ) : (
          <section key={g.title} className="stack stack-3">
            <h3 className="kp-group-head">{g.title}: {g.items.length}</h3>
            {list}
          </section>
        )
      })}
    </div>
  )
}

// ── Hacker News ─────────────────────────────────────────────────────────────
// On HN the opening is a COMMENT (the story is usually a link), so each story
// is shown with the candidate comments the search or its tree read found.
// Since 2026-12-09 (hn_model.py) the model rates each comment: step 1 the
// comment, step 2 the comment with its replies when step 1 asked. The rating
// only orders the list; "High + medium" is a view, and every comment is one
// click away under "All comments".

const isPick = (c) => c.model?.fit === 'high' || c.model?.fit === 'medium'

function Comment({ c }) {
  const m = c.model
  return (
    <div className="kp-suggest stack stack-2">
      <div className="qb-meta">
        <a href={c.url} target="_blank" rel="noreferrer">comment ↗</a>
        {c.author && <span>by {c.author}</span>}
        <span title={when(c.created)}>{age(c.created)}</span>
        <span>{c.direct_replies == null ? 'replies not counted' : `${c.direct_replies} direct replies`}</span>
        <span className="dim">{c.found_by.join(' · ')}</span>
      </div>
      {c.parent_text && (
        <details className="kp-more-text">
          <summary className="dim qb-why kp-link">show the comment it replies to</summary>
          <p className="dim qb-why kp-body">{c.parent_text}</p>
        </details>
      )}
      <Text text={c.text} />
      {!m ? (
        <p className="dim qb-why">Not rated: this run had no model step.</p>
      ) : m.fit == null && !m.comment_check ? (
        <p className="dim qb-why">Not rated by the model{m.note ? `: ${m.note}` : ''}.</p>
      ) : (
        <div className="qb-why kp-suggest stack stack-2">
          <span>
            <span className="dim">Model&apos;s suggestion:</span> fit <b>{m.fit ?? 'none (no valid answer)'}</b>
            {m.fit_from && <span className="dim"> (from {m.fit_from}{m.note ? `; ${m.note}` : ''})</span>}
            {!m.fit_from && m.note && <span className="dim"> ({m.note})</span>}
          </span>
          <Check label="Step 1, the comment" c={m.comment_check} />
          <Check label="Step 2, the comment with its replies" c={m.replies_check} />
        </div>
      )}
    </div>
  )
}

function Story({ s }) {
  return (
    <div className="qb-item">
      <div className="qb-meta">
        <span title={when(s.created)}>{age(s.created)}</span>
        <span>{s.points == null ? 'points not given' : `${s.points} points`}</span>
        <span>{s.comments == null ? 'comment count not given' : `${s.comments} comments`}</span>
        <span>{s.tree_read ? 'whole thread read' : 'thread not read, search hits only'}</span>
        {s.link && <a href={s.link} target="_blank" rel="noreferrer">linked page ↗</a>}
      </div>
      <p className="qb-q">
        <a href={s.url} target="_blank" rel="noreferrer"><b>{s.title || '(no title)'}</b> ↗</a>
      </p>
      <p className="dim qb-why">{s.candidates.length} candidate comment{s.candidates.length === 1 ? '' : 's'}</p>
      <div className="stack stack-3">
        {s.candidates.map((c) => <Comment key={c.id} c={c} />)}
      </div>
    </div>
  )
}

function HnTab({ data }) {
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [view, setView] = useState('picks')
  const rated = !!data.model
  const showResearch = view === 'research'
  const all = showResearch ? (data.research || []) : (data.stories || [])
  const queries = unique([...(data.stories || []), ...(data.research || [])]
    .flatMap((s) => s.candidates.flatMap((c) => c.found_by)))
  const picksOnly = rated && view === 'picks'
  const stories = useMemo(() => all.map((s) => ({
    ...s,
    candidates: s.candidates.filter((c) => (!picksOnly || isPick(c))
      && (!query || c.found_by.includes(query))
      && (has(s.title, q) || has(c.text, q) || has(c.author, q))),
  })).filter((s) => s.candidates.length > 0), [all, picksOnly, query, q])
  const c = data.counts || {}
  const total = all.reduce((n, s) => n + s.candidates.length, 0)
  const shown = stories.reduce((n, s) => n + s.candidates.length, 0)
  const picks = (data.stories || []).reduce((n, s) => n + s.candidates.filter(isPick).length, 0)
  const views = [...(rated ? [['picks', `High + medium (${picks})`]] : []),
    ['all', `All comments (${c.candidate_comments ?? 0})`], ['research', 'Launches (research, not replies)']]
  const current = !rated && view === 'picks' ? 'all' : view
  return (
    <div className="stack stack-3">
      <div className="qb-actions">
        <div className="lv-seg" role="group" aria-label="Which comments">
          {views.map(([k, label]) => (
            <button key={k} type="button" className={current === k ? 'on' : ''} onClick={() => setView(k)}>{label}</button>
          ))}
        </div>
        <select className="kp-pick" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Found by">
          <option value="">Every search</option>
          {queries.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <input className="lv-search kp-search" value={q} onChange={(e) => setQ(e.target.value)}
               placeholder="Search title, comment or author" aria-label="Search" />
      </div>
      {data.how_ordered && <p className="dim qb-why">{data.how_ordered}</p>}
      {showResearch && (
        <p className="dim qb-why">Launch stories: read for research. Replies there are not the aim.</p>
      )}
      {shown < total && (
        <p className="dim qb-why">
          Showing {shown} of {total} comments{picksOnly ? ': the model rated the rest low or did not rate them; they are under All comments.' : ': a filter is on.'}
        </p>
      )}
      {stories.length === 0
        ? <p className="lv-empty">{total === 0 ? 'No stories here in this run.' : 'No comment matches these filters.'}</p>
        : stories.map((s) => <Story key={s.id} s={s} />)}
    </div>
  )
}

// ── Panel ───────────────────────────────────────────────────────────────────

export default function ThreadRadarPanel() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [tab, setTab] = useState('x')

  useEffect(() => {
    threadRadarLatest().then((d) => {
      setData(d)
      if (!d.x) setTab(TABS.find(([k]) => d[k])?.[0] || 'x')
    }).catch((e) => setErr(e.message))
  }, [])

  if (err) return <p className="dim">The Thread Radar runs could not be read: {err}</p>
  if (!data) return <div className="skel" style={{ height: 160 }} />

  const count = (k) => {
    const d = data[k]
    if (!d) return 'no run'
    if (k === 'hn') return d.counts?.candidate_comments ?? 0
    return k === 'x' ? d.posts.length : d.threads.length
  }
  const current = data[tab]
  return (
    <div className="stack stack-3">
      <div className="lv-seg" role="group" aria-label="Platform">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
            {label} ({count(k)})
          </button>
        ))}
      </div>
      {!current
        ? <p className="lv-empty">No run yet for this platform. Run <code>{RUN_COMMAND[tab]}</code>.</p>
        : tab === 'hn'
          ? <HnTab key="hn" data={current} />
          : tab === 'x'
            ? <XTab key="x" data={current} />
            : <ThreadsTab key={tab} data={current} />}
    </div>
  )
}

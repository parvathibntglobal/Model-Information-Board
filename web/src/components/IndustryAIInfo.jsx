import { useEffect, useMemo, useState } from 'react'
import { adminSchedules, industryAiInfo, industryAiKindRuns } from '../api'
// One set of platform labels for every AI in industries view (#668 review).
import { PLATFORM_LABEL } from '../industry-ai/parts'
import { FLAG_LABEL, JEV_KIND_LABEL } from '../industry-ai/posts'
import { scheduleWords, when } from '../scheduleWords'

/**
 * AI IN INDUSTRIES -> INFO (2026-11-24, Parvathi): what the page's two agents -
 * the old keyword search (its archive) and AI Watch (watch lists) -
 * search for and how they decide, read from contract/industry_ai.yaml as it
 * stands (judge/industry_ai/view.py industry_ai_info). Every domain's keywords,
 * ambiguous terms, exclusions and queries; the AI terms; the run and watch
 * settings; the filter patterns.
 *
 * NO NUMBER IS WRITTEN IN THIS FILE (rule 11): windows, caps and switches all
 * come from the payload, so the page cannot disagree with the contract. Every
 * figure here is a SETTING or a count of configured terms, never a count of
 * collected posts - those live on the counts view.
 *
 * ONE AGENT PER PAGE (2026-11-25): `agent="industry"` (AI in industries) shows the
 * keyword agent - its industries, keywords and caps; `agent="watch"` (AI Watch,
 * routes/AIWatch.jsx) shows AI Watch - its watch lists and people. The
 * rules both share (AI terms, filters, retention, patterns) are on both.
 */

const TYPE_LABEL = {
  use_case: 'Use case', how_to: 'How-to & tips', tool_or_product: 'Tool or product',
  research: 'Research', news: 'News', discussion: 'Discussion',
}
const PATTERN_LABEL = {
  spam_patterns: 'Spam and scams', ad_patterns: 'Sign-up ads', hiring_patterns: 'Hiring and job ads',
  promo_patterns: 'Sponsored or affiliate', teach_patterns: 'Teaching (how-to) phrasing',
}
const HN_LIST_LABEL = { show_hn: 'Show HN', ask_hn: 'Ask HN', front_page: 'Front page' }
// `run.match_strip` (contract, iai-7): what matching takes out of a post first.
const STRIP_LABEL = { links: 'links', handles: '@handles', hashtags: 'hashtags' }

const onOff = (v) => (v === true ? 'on' : v === false ? 'off' : 'not set')
const plat = (p) => PLATFORM_LABEL[p] || p
// `watch.people` keys are snake_case names (simon_willison -> Simon Willison).
const personName = (k) => k.split('_').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')
const handle = (p, h) => (p === 'x' ? `@${h}` : h)

/** A list folded under its heading, closed until clicked (Parvathi, 2026-11-24).
 *  `heading` keeps the look it had as a plain heading; `open` is true when the
 *  keyword search hits something inside, so a match is never hidden. */
/** A link to a section of this page; scrolls rather than changing the route. */
function JumpTo({ id, children }) {
  return (
    <a href={`#${id}`} className="iai-jump" onClick={(e) => {
      e.preventDefault()
      document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }}>{children}</a>
  )
}

function Collapse({ heading, open, className = 'iai-sub', children }) {
  return (
    <details className="iai-collapse" open={open || undefined}>
      <summary className={className}>{heading}</summary>
      <div className="iai-collapse-body">{children}</div>
    </details>
  )
}

const hits = (list, q) => Boolean(q) && (list || []).some((t) => String(t || '').toLowerCase().includes(q))

function Chips({ items, mono }) {
  if (!items?.length) return <p className="dim iai-none">None.</p>
  return (
    <ul className={`iai-chips${mono ? ' iai-chips-mono' : ''}`}>
      {items.map((t, i) => <li key={`${t}-${i}`} className="iai-chip">{t}</li>)}
    </ul>
  )
}

function Queries({ queries, q }) {
  const rows = Object.entries(queries || {}).flatMap(([p, q]) => [
    ...(q.subreddits?.length ? [[`${plat(p)} communities`, q.subreddits.map((s) => `r/${s}`)]] : []),
    ...(q.search?.length ? [[`${plat(p)} searches`, q.search]] : []),
  ])
  if (!rows.length) return <p className="dim iai-none">No queries listed.</p>
  return (
    <div className="iai-queries">
      {rows.map(([label, list]) => (
        <Collapse key={label} className="iai-q-label" open={hits(list, q)}
                  heading={<>{label} <span className="dim tnum">({list.length})</span></>}>
          <Chips items={list} mono />
        </Collapse>
      ))}
    </div>
  )
}

/** One domain's or group's terms: the same shape at both levels. */
function TermBlock({ b, q }) {
  return (
    <>
      <Collapse open={hits(b.terms, q)}
                heading={<>Keywords <span className="tnum">({b.terms.length})</span></>}>
        <Chips items={b.terms} />
      </Collapse>
      {b.ambiguous.length > 0 && (
        <Collapse open={hits(b.ambiguous.map((a) => a.term), q)}
                  heading={<>Ambiguous keywords <span className="tnum">({b.ambiguous.length})</span></>}>
          <p className="dim iai-def">Counted only when one of the context words appears nearby.</p>
          <ul className="iai-ambig">
            {b.ambiguous.map((a) => (
              <li key={a.term}><b>{a.term}</b> <span className="dim">needs</span> {a.context.join(', ')}</li>
            ))}
          </ul>
        </Collapse>
      )}
      {b.exclude_phrases.length > 0 && (
        <Collapse heading={<>Excluded phrases <span className="tnum">({b.exclude_phrases.length})</span></>}>
          <Chips items={b.exclude_phrases} mono />
        </Collapse>
      )}
      <h4 className="iai-sub">Queries</h4>
      <Queries queries={b.queries} q={q} />
    </>
  )
}

function Domain({ d, open, q }) {
  const total = d.terms.length + d.groups.reduce((s, g) => s + g.terms.length, 0)
  return (
    <details className="card iai-domain" open={open}>
      <summary>
        <span className="iai-domain-name">{d.name}</span>
        <span className={`iai-tag${d.active ? ' iai-tag-on' : ''}`}>{d.active ? 'active' : 'off'}</span>
        {d.kind && <span className="dim iai-kind">{d.kind}</span>}
        <span className="dim tnum iai-domain-n">{total} keyword{total === 1 ? '' : 's'}</span>
      </summary>
      <div className="iai-domain-body">
        {d.definition && <p className="dim iai-def">{d.definition}</p>}
        <TermBlock b={d} q={q} />
        {d.groups.map((g) => (
          <section key={g.key} className="iai-group">
            <h3 className="iai-group-name">{g.name}</h3>
            {g.definition && <p className="dim iai-def">{g.definition}</p>}
            <TermBlock b={g} q={q} />
          </section>
        ))}
      </div>
    </details>
  )
}

/** Does a domain (or one of its groups) mention `q` in a name, keyword or query? */
function matches(d, q) {
  if (!q) return true
  const hay = (b) => [b.name, ...(b.terms || []), ...(b.ambiguous || []).map((a) => a.term),
    ...Object.values(b.queries || {}).flatMap((x) => [...(x.search || []), ...(x.subreddits || [])])]
  return [d, ...d.groups].some((b) => hay(b).some((s) => String(s || '').toLowerCase().includes(q)))
}

/**
 * WHEN IT RUNS (2026-11-25, Parvathi): the harvest's schedule, switch, last and
 * next run, read from the workflow file and GitHub (GET /admin/schedules, the
 * `industry-ai` feed) - the same source as Admin -> Scheduler, so no time is
 * written here. A run list GitHub did not give is said, never "no run yet".
 */
// THE DAYS IT RUNS ON, IN WORDS (#753 review, point 1): from the guard's `run_days`
// (contract/nightly_guard.yaml) for "When it runs", and from the contract's
// `run.cadence` for "How it works" (tests/test_nightly_guard.py checks the two agree;
// a new cadence value goes in `cadenceDays` and in that test).
// No list, no days worded (rule 6).
const DAY_WORD = { mon: 'Mon', tue: 'Tue', wed: 'Wed', thu: 'Thu', fri: 'Fri', sat: 'Sat', sun: 'Sun' }
function daysWords(days, prep = 'on') {
  if (!Array.isArray(days) || !days.length) return null
  if (days.length === 7) return 'daily'
  const names = days.map((d) => DAY_WORD[d] || d)
  return names.length === 1 ? `${prep} ${names[0]}`
    : `${prep} ${names.slice(0, -1).join(', ')} and ${names.at(-1)}`
}
const ALL_DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
function cadenceDays(c) {
  if (c === 'mon_wed_fri') return ['mon', 'wed', 'fri']
  return c === 'daily' ? ALL_DAYS : null
}
const cap = (t) => t && t[0].toUpperCase() + t.slice(1)

function WhenItRuns({ watchOn, isWatch }) {
  const [state, setState] = useState({ data: null, err: null })
  useEffect(() => {
    let alive = true
    adminSchedules()
      .then((d) => alive && setState({ data: d, err: null }))
      .catch((e) => alive && setState({ data: null, err: e.message }))
    return () => { alive = false }
  }, [])
  const f = state.data?.feeds.find((x) => x.key === 'industry-ai')
  const s = f?.setup || {}
  const gh = f?.github || {}
  const last = (gh.runs || [])[0]
  const sw = f?.switch?.state
  return (
    <section className="card iai-card" id="iai-when">
      <h2>When it runs</h2>
      {state.err && <p className="dim">The schedule could not be read: {state.err}</p>}
      {!state.data && !state.err && <p className="dim">Reading the schedule…</p>}
      {state.data && !f && <p className="dim">This backend does not report the AI Watch schedule.</p>}
      {f && (
        <>
          <p className="iai-def">
            {s.unreadable ? <b>On a schedule that can’t be read here.</b> : (s.starts_after || []).length > 0 ? (
              <>
                {/* "FOR Mon, Wed and Fri" (#753 review, round 2): a chained run starts when
                    the agent fetch finishes, often after midnight UTC, and the guard counts
                    it for the day its window opened, so the run log shows the next day. */}
                <b>{daysWords(s.run_days, 'for') ? `${cap(daysWords(s.run_days, 'for'))}, when` : 'When'} {s.starts_after.join(' or ')} finishes</b>
                {s.waits_for && !s.starts_after.includes(s.waits_for) && <>, never while {s.waits_for} is still running</>}
                {(s.crons || []).length > 0 && <>; a backup run is due {scheduleWords(s.crons)}, for a day that one does not start it</>}.
                {(s.run_days || []).length > 0 && s.run_days.length < 7 && s.window_opens_utc && <> A run
                  counts for the day its window opened ({s.window_opens_utc} UTC), so a chained run can start
                  after midnight and show the next day&apos;s date.</>}
              </>
            ) : <b>{scheduleWords(s.crons)}.</b>}{' '}
            {isWatch
              ? <>Each run reads the watch lists. Keyword searches no longer save posts: the industry keywords
                only help find accounts to watch
                {watchOn === false && ' (AI Watch is off in the contract, so only a run started by hand reads the watch lists)'}.</>
              : <>The keyword search saves no posts since 14 Dec 2026: these pages show its archive, and its
                keywords now only help find accounts for AI Watch.</>}
            {' '}A scheduled run harvests only while its on/off switch is on; it can also be started by hand.
          </p>
          <dl className="iai-settings">
            <div><dt>On/off switch</dt><dd title={f.variable ? `Repository variable ${f.variable}` : undefined}>
              {sw === 'on' ? 'on' : sw === 'off' ? 'off' : 'can’t be read here'}
            </dd></div>
            <div><dt>Last run</dt><dd>
              {gh.unreadable ? 'can’t be read here'
                : last ? <>{when(last.started_at)}<span className="dim iai-dd-note">{' '}
                  {(last.conclusion || last.status).replace('_', ' ')}</span></> : 'no run yet'}
            </dd></div>
            <div><dt>Next due</dt><dd>
              {f.next_run ? when(f.next_run) : '–'}
              {sw === 'off' && <span className="dim iai-dd-note"> (does nothing while the switch is off)</span>}
            </dd></div>
          </dl>
          <p className="dim iai-note">GitHub often starts a scheduled job late, so &quot;next due&quot; is when a
            run is due, not when it finishes. Admin → Scheduler shows every run.</p>
        </>
      )}
    </section>
  )
}

const KIND_LABEL = JEV_KIND_LABEL
const KIND_STATE_LABEL = {
  answered: 'answered', refusal: 'refused', invalid: 'off-list or wrong model', failed: 'failed',
  over_cap: 'over the per-run cap', over_budget: 'over the daily budget',
  stopped: 'not asked (run stopped)',
}
const RUN_STATUS_LABEL = { ran: 'ran', off: 'off', no_table: 'table missing', error: 'failed' }
const dollars = (v) => (v == null ? '–' : `$${Number(v).toFixed(6)}`)
const tokensOf = (v) => (v == null ? 'not reported' : Number(v).toLocaleString())

/** STAGE 7 (iai-17, SHADOW): what kind of post, asked of a decision model. Its
 *  settings and THE PROMPT come from the Info payload (`kind_read`, built by the same
 *  function that makes each call); the run log and totals from /industry-ai/kind-runs.
 *  No number is written here (rule 11). */
function KindRead({ k, isWatch }) {
  const [state, setState] = useState({ data: null, err: null })
  useEffect(() => {
    let alive = true
    industryAiKindRuns()
      .then((d) => alive && setState({ data: d, err: null }))
      .catch((e) => alive && setState({ data: null, err: e.message }))
    return () => { alive = false }
  }, [])
  const d = state.data
  const q = k.request?.questions?.kind || {}
  if (k.error) {
    // A bad `kind_read` block in the contract: said here, and nothing else of stage 7.
    return (
      <section className="card iai-card" id="iai-kind">
        <h2>Kind of post (Jev)</h2>
        <p className="dim">The contract&apos;s kind_read block could not be read: {k.error}</p>
      </section>
    )
  }
  return (
    <section className="card iai-card" id="iai-kind">
      <div className="iai-agent-head">
        <h2>Kind of post: Jev, a decision model</h2>
        <span className={`iai-tag${k.enabled ? ' iai-tag-on' : ''}`}>{k.enabled ? 'on, in shadow' : 'off'}</span>
      </div>
      <p className="iai-def">
        The last step. Each post the code keeps{isWatch ? '' : ' on AI Watch (AI Watch’s posts only)'} is
        sent to <span className="mono">{k.model}</span> with one question: what kind of post is it? It picks one answer
        from a fixed list and writes no text. <b>Nothing depends on the answer yet:</b> no label, flag or list leaves a
        post out on it; AI Watch&apos;s &quot;Jev says&quot; filter only lists by it. It is stored and measured
        against hand labels first.
      </p>

      <h3 className="iai-sub">Jev&apos;s prompt</h3>
      <p className="dim iai-def">The same question goes with every post; only the post changes.</p>
      <div className="iai-prompt-block">
        <div className="iai-prompt-label">Instruction</div>
        <blockquote className="iai-prompt-text">{q.instructions}</blockquote>
        <div className="iai-prompt-label">Answers it may choose (one)</div>
        <table className="iai-table iai-prompt-kinds">
          <tbody>
            {Object.entries(q.criteria || {}).map(([key, meaning]) => (
              <tr key={key}><th className="mono">{key}</th><td>{meaning}</td></tr>
            ))}
          </tbody>
        </table>
        <div className="iai-prompt-label">The post</div>
        <p className="dim iai-def">{k.request?.state}, cut to <span className="tnum">{k.max_chars}</span> characters.
          Never the text read from a picture.</p>
      </div>
      <Collapse heading={<>The same prompt as the JSON request sent to <span className="mono">{k.endpoint}</span></>}>
        <pre className="iai-prompt">{JSON.stringify(k.request, null, 2)}</pre>
        <p className="dim iai-note">No prompt cache: the provider offers none for this model, so the question and its
          answers are paid for on every call.</p>
      </Collapse>

      <h3 className="iai-sub">Settings</h3>
      <dl className="iai-settings">
        <div><dt>Switch</dt><dd>{onOff(k.enabled)}</dd></div>
        <div><dt>Changes labels</dt><dd>{k.affects_labels ? 'yes' : 'no (shadow)'}</dd></div>
        <div><dt>Daily budget</dt><dd className="tnum">${k.daily_budget_usd}</dd></div>
        <div><dt>Posts asked per run, at most</dt><dd className="tnum">{k.max_per_run}</dd></div>
        <div><dt>Run stops asking after</dt><dd><span className="tnum">{k.stop_after_failures}</span> failed calls
          in a row, or <span className="tnum">{k.max_minutes}</span> minutes</dd></div>
        <div><dt>Unanswered posts asked again for</dt><dd><span className="tnum">{k.retry_days}</span> days</dd></div>
        {k.hide && (
          <div><dt>Hide rule (not in force)</dt><dd>{k.hide.kinds.map((x) => KIND_LABEL[x] || x).join(', ')}, when
            Jev is at least <span className="tnum">{Math.round(k.hide.min_confidence * 100)}%</span> sure</dd></div>)}
      </dl>
      {k.hide && (
        <p className="dim iai-note">
          The hide rule is written down for the shadow week and hides nothing yet. AI Watch&apos;s &quot;Jev says&quot;
          filter lists the posts it would hide, so the team can read them before it is switched on.
        </p>)}
      <p className="dim iai-note">
        Each run asks only about the AI Watch posts it collected itself, never older ones already stored, plus
        posts an earlier run got no answer for because a call failed, the run stopped or a limit was reached
        (while they are under the days above old). An answer counts only if the model asked for answered and the
        answer is on the list; anything else is stored with its reason. A post answered, refused or answered off
        the list is never asked again. Each
        call&apos;s cost is recorded as the provider reports it, and no call is made once the day&apos;s budget is
        spent or a call goes unpriced.
      </p>

      <h3 className="iai-sub">Run log</h3>
      {state.err && <p className="dim">The run log could not be read: {state.err}</p>}
      {!d && !state.err && <p className="dim">Reading the run log…</p>}
      {d?.reason && <p className="dim">{d.reason}</p>}
      {d && d.runs.length > 0 && (
        <div className="iai-table-wrap">
          <table className="iai-table">
            <thead><tr>
              <th>Run</th><th>Status</th><th className="tnum">To ask</th><th className="tnum">Calls</th>
              <th>Outcome</th><th className="tnum">Input tokens</th><th className="tnum">Cost</th><th>Stopped</th>
            </tr></thead>
            <tbody>
              {d.runs.map((r) => (
                <tr key={r.run_id} className={r.status === 'ran' ? undefined : 'dim'}>
                  <th>{when(r.started_at)}<span className="dim iai-dd-note"> {r.run_status}</span>
                    {r.for_run && <span className="dim iai-dd-note"> · asked again for an earlier run&apos;s posts</span>}</th>
                  <td>{RUN_STATUS_LABEL[r.status] || r.status}</td>
                  <td className="tnum">{r.candidates ?? '–'}
                    {r.retried > 0 && <span className="dim iai-dd-note"> ({r.retried} asked again)</span>}</td>
                  <td className="tnum">{r.calls ?? '–'}</td>
                  <td>{Object.entries(r.states || {}).map(([st, n]) => `${KIND_STATE_LABEL[st] || st} ${n}`).join(', ') || '–'}</td>
                  <td className="tnum">{r.status === 'ran' ? tokensOf(r.input_tokens) : '–'}</td>
                  <td className="tnum">{r.status === 'ran' ? dollars(r.usd) : '–'}
                    {r.unpriced_calls > 0 && <span className="dim iai-dd-note"> ({r.unpriced_calls} unpriced)</span>}</td>
                  <td>{r.stopped || r.error || '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d && d.answered > 0 && (
        <>
          <h3 className="iai-sub">Answers so far</h3>
          <p className="iai-def">
            <b className="tnum">{d.answered}</b> post(s) answered
            {Object.entries(d.by_state).filter(([st]) => st !== 'answered').length > 0 && (
              <span className="dim"> · also {Object.entries(d.by_state).filter(([st]) => st !== 'answered')
                .map(([st, n]) => `${KIND_STATE_LABEL[st] || st} ${n}`).join(', ')}</span>)}
            {d.same_as_code != null && (
              <>. Jev chose the same kind as the code&apos;s own type on <b className="tnum">{d.same_as_code}</b> of{' '}
                <span className="tnum">{d.answered}</span>.</>)}
            {d.would_hide != null && (
              <> The hide rule would hide <b className="tnum">{d.would_hide}</b> of the{' '}
                <span className="tnum">{d.kept_answered}</span> kept AI Watch posts answered.</>)}
          </p>
          <ul className="iai-chips">
            {Object.entries(d.by_kind).map(([kk, n]) => (
              <li key={kk} className="iai-chip">{KIND_LABEL[kk] || kk} <b className="tnum">{n}</b></li>
            ))}
          </ul>
        </>
      )}
      {d?.spend && (
        <p className="iai-def">
          <span className="dim">Spent so far, all calls:</span> <b className="tnum">{dollars(d.spend.usd)}</b> over{' '}
          <span className="tnum">{d.spend.calls}</span> call(s), <span className="tnum">{tokensOf(d.spend.input_tokens)}</span>{' '}
          input tokens{d.spend.unpriced_calls > 0 && <span className="dim"> ({d.spend.unpriced_calls} unpriced, so a floor)</span>}.
        </p>
      )}
      <p className="dim iai-note">The runs listed are the scheduled ones, from this server&apos;s database. A run
        on someone&apos;s own machine is in that machine&apos;s run log file. &quot;Spent so far&quot; counts every
        call recorded in the shared table, test calls included.</p>
    </section>
  )
}

/** The words for each reason a post is dropped, as the counts view names them
 *  (IndustryAI.jsx REASON_LABEL), with what each one means. Settings come from
 *  the payload, so no number is written here (rule 11). */
function FilterWords({ info, isWatch }) {
  const { run, watch } = info
  const all = [
    ['No AI term', 'It names none of the AI terms below.'],
    !isWatch && ['No industry term', <>It names none of the industry&apos;s keywords, or only an ambiguous keyword without
      one of its context words within <span className="tnum">{run.context_window_words ?? '–'}</span> words.</>],
    !isWatch && ['Older than the run window', <>Posted more than <span className="tnum">{run.window_days ?? '–'}</span> days
      before the run.</>],
    isWatch && ['Watched post older than the watch window', <>A post only watch lists found, posted more than{' '}
      <span className="tnum">{watch.max_age_days ?? '–'}</span> days before it was first seen.</>],
    ['Same article shared elsewhere', 'The same article linked from several posts: kept once, the copies counted as shares.'],
    ['Same author, same post again', 'One person posting the same thing twice.'],
    ['Same text from another account', 'Another account on the same platform posting exactly the same words (links and @handles aside): kept once, the copies counted as shares. A text that only starts the same is kept.'],
    ['Cross-posted on another platform', <>The same words posted on another platform within{' '}
      <span className="tnum">{watch.cross_post_hours ?? '–'}</span> hours, by anyone (and with the same link, when both
      carry one): kept once, the copy counted as a share.</>],
    ['Near-duplicate text', 'Almost the same words as a post already kept.'],
    ['Removed or deleted on Reddit', 'A Reddit post its moderators removed or its author deleted: only the title is left, and the community has already judged it.'],
    ['Too short', <>Fewer than <span className="tnum">{run.min_text_chars ?? '–'}</span> characters of text.</>],
    ['Bot account', 'Posted by an account on the bot list.'],
    ['Not English', 'Written in another language.'],
    ['Spam or scam', 'Matches a spam pattern: engagement bait, trading-signal groups, “guaranteed returns” and the like.'],
    ['Sponsored or affiliate', 'Labelled as sponsored, a paid partnership, or carrying an affiliate tag.'],
    ['Hiring or job ad', 'An employer advertising a job. A job seeker writing about one is kept.'],
    ['Sign-up ad', 'Mainly a call to register, enrol or use a promo code, unless it also teaches something: then it is kept as How-to & tips.'],
  ]
  const rows = all.filter(Boolean)
  return (
    <section className="card iai-card" id="iai-filters">
      <h2>What the filters and labels mean</h2>
      <p className="dim iai-def">
        The reasons a post is dropped, as the counts view names them, and how a kept post is labelled. The exact
        patterns are under &quot;Filter and labelling patterns&quot; below.
      </p>
      <Collapse heading={<>Why a post is dropped <span className="tnum">({rows.length})</span></>}>
        <dl className="iai-words">
          {rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
        </dl>
      </Collapse>
      <Collapse heading="How a kept post is labelled">
        <dl className="iai-words">
          {isWatch ? (
            <>
              <div><dt>General AI</dt><dd>A watched post that names an AI term but no industry: general AI news and
                opinion. Most of what AI Watch keeps.</dd></div>
              <div><dt>Mentions an industry</dt><dd>A watched post that names an industry well enough is filed under
                that industry and shown under Mentions: at least two of the industry&apos;s keywords, one of them near
                an AI term. Naming it more loosely, the post stays General AI.</dd></div>
            </>
          ) : (
            <div><dt>Industry</dt><dd>Every industry whose keywords the post names. A post found by one
              industry&apos;s search but naming none of its keywords is counted as <b>Domain unconfirmed</b>, apart
              from every industry.</dd></div>
          )}
          <div><dt>Content type</dt><dd>The first type whose pattern matches, in this order:{' '}
            {info.types.map((t) => TYPE_LABEL[t] || t).join(', ')}. A post that matches none is a Discussion.</dd></div>
          <div><dt>Use case</dt><dd>Someone describing what they or their team use AI for. It counts only when the
            sentence names an AI tool or term: &quot;I use it for my notes&quot; is not a use case, &quot;I used
            Claude to&quot; is.</dd></div>
          <div><dt>Use-case stage</dt><dd>For a use case only: deployed, pilot or first-hand, from the first stage
            pattern that matches; none when no pattern does.</dd></div>
          <div><dt>Low engagement</dt><dd>A post with engagement at or below{' '}
            <span className="tnum">{run.low_engagement_max ?? '–'}</span> is flagged, never dropped.</dd></div>
          <div><dt>Words that count</dt><dd>AI and industry words are matched with{' '}
            {(run.match_strip || []).length ? (run.match_strip || []).map((s) => STRIP_LABEL[s] || s).join(' and ')
              : 'nothing'} taken out first: a word inside a link or an @handle is not the author writing about it.
            Hashtags count{(run.match_strip || []).includes('hashtags') ? ' only when not listed here' : ''}: they are the
            author&apos;s own topic label.</dd></div>
        </dl>
      </Collapse>
      <Collapse heading="Flags for review (never a reason to drop)">
        <p className="dim iai-def">A flag marks a kept post that may not belong, so it can be counted and checked by
          hand. None of these removes a post; each becomes a reason to drop only after its hits have been checked.
          The patterns are under &quot;Filter and labelling patterns&quot; below.</p>
        <dl className="iai-words">
          <div><dt>{FLAG_LABEL.github_tracking}</dt><dd>A GitHub issue with a project&apos;s to-do markers: a
            checklist, [Bug], [Feature], EPIC, P0–P3, acceptance criteria, backlog.</dd></div>
          <div><dt>{FLAG_LABEL.ai_far_from_industry}</dt><dd>None of the industry words the post is filed by has an AI
            term within <span className="tnum">{run.ai_near_industry_words ?? '–'}</span> words, so the two may be
            about different things.</dd></div>
          <div><dt>{FLAG_LABEL.market_chatter}</dt><dd>Market talk: two or more stock tickers ($ABC), or a share
            price or market-cap phrase. Funding news for an AI start-up is not flagged.</dd></div>
          <div><dt>{FLAG_LABEL.reply_fragment}</dt><dd>An X reply with fewer than{' '}
            <span className="tnum">{run.reply_min_own_words ?? '–'}</span> words of its own: its context is the post
            it answers.</dd></div>
          <div><dt>{FLAG_LABEL.heavy_poster}</dt><dd>Every kept post of an account with at least{' '}
            <span className="tnum">{run.heavy_poster_min_posts ?? '–'}</span> kept posts. Prolific is not the same as
            promotional, so this is counted, not dropped. Watched accounts are never flagged.</dd></div>
          <div><dt>{FLAG_LABEL.heavy_poster_community}</dt><dd>The same count for posters in a watched subreddit
            or list, where anyone can post. Kept apart from {FLAG_LABEL.heavy_poster.toLowerCase()} so pages that hide
            heavy posters do not hide community regulars before a hand check shows they are mostly promotion.</dd></div>
          <div><dt>{FLAG_LABEL.for_sale}</dt><dd>A domain, brand or dataset offered for sale.</dd></div>
          <div><dt>{FLAG_LABEL.weak_ai_long_post}</dt><dd>A post of at least{' '}
            <span className="tnum">{run.long_post_words ?? '–'}</span> words whose only AI word is{' '}
            {(run.weak_ai_terms || []).map((t) => `“${t}”`).join(' or ') || '–'}: in a long thread that is often a
            passing mention.</dd></div>
          <div><dt>{FLAG_LABEL.generic_ai_only}</dt><dd>Every AI word the post names is a generic one (
            <span className="tnum">{(run.generic_ai_terms || []).length}</span> words, such as{' '}
            {(run.generic_ai_terms || []).slice(0, 4).map((t) => `“${t}”`).join(', ') || '–'}), and it names no
            industry near them. A generic word says AI is mentioned, not that anyone used it. In a hand check of
            149 kept posts on 4 Dec 2026 readers wanted a third of the flagged ones, against close to half of the
            rest: too weak to drop on, so the post is counted and flagged.</dd></div>
          <div><dt>{FLAG_LABEL.below_score_bar}</dt><dd>The post scored below the show bar. The bar gives each kept
            post points for what code can see in it, set from 446 kept posts a person labelled by hand: it rewards news,
            research, tools, how-tos and use cases, long posts, posts that carry figures, link posts and Hacker News
            posts, and counts against short posts, posts that open with a question, posts heavy with emoji, posts
            whose only AI words are generic, and posts from Bluesky, Instagram and GitHub. A Dev.to post is never
            counted as short, because we store only its title and description, not the article. A post below the bar is
            kept and counted; each industry page says how many such posts it does not list. The bar is checked so far only on the
            posts its points were set from, so community trends and the News page do not use it yet. No language model
            takes part.{isWatch && <> <b>It does not apply to AI Watch:</b> since iai-19 a post a watch list found
            never carries this flag, because it was built to sift keyword search results and AI Watch&apos;s sources
            are chosen by people. Only the old keyword search&apos;s archive carries it.</>}</dd></div>
          <div><dt>{FLAG_LABEL.support_chatter}</dt><dd>A Reddit post that opens on an AI tool&apos;s account rather
            than its use: usage or rate limits, quota resets, billing and refunds, a ban, an error message, an
            outage. Not flagged when the post also says what someone did with the tool (a workflow, a saving, a
            how-to). Still a post about AI tools, so it is counted, not dropped.</dd></div>
          <div><dt>{FLAG_LABEL.generated_looking}</dt><dd>The post uses stock phrases and shapes common in
            machine-written promotional posts, such as &ldquo;delve into&rdquo;, &ldquo;unlock the power of&rdquo;, a
            run of emoji bullets or a &ldquo;thread 👇&rdquo; opener. These are candidates nobody has checked against
            labelled posts yet, so the post is counted and flagged, not dropped. No language model takes part.</dd></div>
          <div><dt>{FLAG_LABEL.ai_only_in_hashtags}</dt><dd>The post&apos;s own words name AI only inside its
            hashtags, such as &ldquo;#AI&rdquo; tagged onto a post about something else. Counted and flagged, not
            dropped, until a hand check shows how many of these readers want.</dd></div>
          <div><dt>{FLAG_LABEL.link_only}</dt><dd>A post on{' '}
            {(run.link_only?.platforms || []).map((p) => PLATFORM_LABEL[p] || p).join(', ') || '–'} that links to an
            article (a picture or video the post carries does not count) and has at most <span className="tnum">{run.link_only?.max_words ?? '–'}</span> words of its own once links,
            @handles and #hashtags are out: a share with the author saying nothing. Reddit and Hacker News are left
            out, because a title plus a link is how a headline is shared there. Counted and flagged, not
            dropped.</dd></div>
          <div><dt>{FLAG_LABEL.busy_account_day}</dt><dd>A watched account&apos;s posts past the{' '}
            <span className="tnum">{run.busy_account_day_max ?? '–'}</span> it may have unflagged on one day (UTC).
            Watched accounts are never flagged as heavy posters, because they were chosen, which left one loud account
            free to fill AI Watch. Its posts over the show bar, then its earliest, stay unflagged. A busy day can be a
            real news day, so the posts are counted and flagged, not dropped.</dd></div>
          <div><dt>Promotion, by kind</dt><dd>{FLAG_LABEL.promo_maker_launch}, {FLAG_LABEL.promo_referral.toLowerCase()},{' '}
            {FLAG_LABEL.promo_course.toLowerCase()}, {FLAG_LABEL.promo_reseller.toLowerCase()},{' '}
            {FLAG_LABEL.promo_sponsored.toLowerCase()} and {FLAG_LABEL.promo_giveaway.toLowerCase()}: what kind of
            promotion a post is, read from its words. Ads, sponsored tags, affiliate links and promo codes are
            filtered out before this; these label what gets past. A maker explaining their new tool is often worth
            reading, so nothing here hides a post.</dd></div>
          <div><dt>{FLAG_LABEL.hiring_unconfirmed}</dt><dd>Job-advert wording the hiring filter does not drop
            (&ldquo;join our team&rdquo;, &ldquo;looking for a developer&rdquo;, #hiring, &ldquo;send your
            CV&rdquo;). The hiring filter drops &ldquo;we&apos;re hiring&rdquo;, &ldquo;apply now&rdquo; and
            job-board links; these phrases are not sure enough to drop, so they are flagged until a hand check
            says which belong in that filter.</dd></div>
          <div><dt>{FLAG_LABEL.list_post}, {FLAG_LABEL.prompt_share.toLowerCase()}</dt><dd>A post that opens as a list
            (&ldquo;13 repositories that&hellip;&rdquo;, a top 10, a roadmap), or one that is mostly a pasted image or
            video prompt.</dd></div>
          <div><dt>{FLAG_LABEL.question_post}</dt><dd>The post asks rather than reports: its title or first line
            ends with a question mark, or it opens with &ldquo;how do I&rdquo;, &ldquo;is there a&rdquo;, &ldquo;does
            anyone&rdquo;, &ldquo;any tips&rdquo;. Not on a post that also says what its author built, tested or
            measured.</dd></div>
          <div><dt>{FLAG_LABEL.solicitation}</dt><dd>The post recruits rather than shares: &ldquo;write for
            us&rdquo;, looking for a partner, co-founder, broker, intermediary, investor or a team to build with.</dd></div>
          <div><dt>{FLAG_LABEL.made_with_only}</dt><dd>The only AI the post names is the tool that made it
            (&ldquo;Made with ChatGPT&rdquo; under a picture): a picture or a story, not a post about AI.</dd></div>
          <div><dt>{FLAG_LABEL.voice_first_hand}, {FLAG_LABEL.voice_second_hand.toLowerCase()}</dt><dd>First-hand: the author did
            it or speaks from their own work (&ldquo;I&apos;ve been in graphic design for 36 years&rdquo;). Second-hand:
            someone else did it (&ldquo;my daughter used&hellip;&rdquo;, &ldquo;someone built&hellip;&rdquo;), or a
            post promoting someone else&apos;s tool. A post can be both. These describe a post; they are not counted
            as signs of noise, and are not the &ldquo;first-hand&rdquo; stage a use case can carry.</dd></div>
          <div><dt>{FLAG_LABEL.reply_parent_missing}, {FLAG_LABEL.undated.toLowerCase()}</dt><dd>A reply whose
            parent post is not stored here, so it may make no sense alone; and a post whose platform gave no date,
            which is kept and never treated as old or new.</dd></div>
          <div><dt>{FLAG_LABEL.cluster_lead}</dt><dd>When one account has several kept posts whose links lead to the
            same product, the earliest is marked as the first and the others point to it. Nothing is merged: the
            same maker can say different things in each post.</dd></div>
          <div><dt>Flaired as&hellip;</dt><dd>What a subreddit&apos;s own flair says a post is: a question, humour,
            promotion, a showcase or news. Read from the label the community put on the post; a flair we have not
            listed gives no label. Question, humour and promotion count as signs of noise for a source; showcase and
            news only describe the post.</dd></div>
        </dl>
      </Collapse>
    </section>
  )
}

/** The dropped stages that stay stored (contract `retention.keep_dropped_stages`), in words. */
const STAGE_KEPT_WORDS = {
  dedupe: 'copies of a kept post, which its reach is counted from',
  unread: 'posts too short to read, which nobody has judged',
  sieve: 'posts with no AI or industry word', filter: 'posts a filter caught', window: 'posts outside the window',
}
function stagesKept(stages) {
  const words = (stages || []).map((s) => STAGE_KEPT_WORDS[s] || s)
  return words.length ? `Still stored: ${words.join('; ')}.` : 'No filtered-out post is stored.'
}

/** TEXT RETENTION (contract `retention:`): when a post's words are emptied. */
function Retention({ info }) {
  const r = info.retention || {}
  if (r.clear_text_after_days == null) return null
  const name = (k) => info.domains.find((d) => d.key === k)?.name || k
  const kept = (r.kept_domains || []).map(name)
  // A "not readable" post is a dropped one, kept apart (#676): said either way.
  const dropped = r.dropped && (r.unread ? 'every dropped post, not readable ones included'
    : 'every dropped post except the not readable ones (a picture or video with too few words), which keep theirs for now')
  const which = [dropped, kept.length > 0 && `every kept post in ${kept.join(', ')}`]
    .filter(Boolean).join(' and ')
  return (
    <section className="card iai-card" id="iai-retention">
      <h2>How long a post&apos;s text is kept</h2>
      <p className="iai-def">
        <span className="tnum">{r.clear_text_after_days}</span> days after a post is first stored, its title and text
        are emptied for {which || 'no post (nothing is set to be cleared)'}. The row stays, with its dates, labels
        and reasons, so every count on the page is unchanged, and a cleared post is never labelled again.
      </p>
      {r.delete_dropped && (
        <p className="iai-def">
          A post our rules filter out is not stored: each run deletes it after labelling,
          and counts what it deleted, by reason, in the run&apos;s record. {stagesKept(r.keep_dropped_stages)} A kept
          post older than the window is filtered out by the next run and deleted the same way.
        </p>
      )}
      {kept.length > 0 && (
        <p className="dim iai-note">{kept.join(', ')} {kept.length === 1 ? 'holds' : 'hold'} posts about people&apos;s
          own lives, so even a kept one loses its words. Anything drafted from those posts has to quote them within
          that time.</p>
      )}
    </section>
  )
}

export default function IndustryAIInfo({ agent = 'industry' }) {
  const isWatch = agent === 'watch'
  const [info, setInfo] = useState(null)
  const [err, setErr] = useState(null)
  const [scope, setScope] = useState('active')
  const [q, setQ] = useState('')

  useEffect(() => {
    let alive = true
    industryAiInfo().then((d) => alive && setInfo(d)).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [])

  const needle = q.trim().toLowerCase()
  const shown = useMemo(() => (info?.domains || [])
    .filter((d) => scope === 'all' || d.active)
    .filter((d) => matches(d, needle)), [info, scope, needle])

  if (err) return <p className="iai-error">Could not load: {err}</p>
  if (!info) return <p className="dim">Loading…</p>

  const { run, watch } = info
  const active = info.domains.filter((d) => d.active)
  const caps = Object.entries(run.max_requests || {})
  const watchCaps = watch.max_requests || {}
  const src = watch.sources || {}
  const people = watch.people || []
  const hn = src.hackernews
    ? [...(src.hackernews.lists || []).map((l) => HN_LIST_LABEL[l] || l),
       ...(src.hackernews.authors || []).map((a) => `by ${a}`)]
    : []

  return (
    <div className="stack stack-4">
      <nav className="iai-toc" aria-label="On this page">
        <span className="dim">On this page:</span>
        {[
          ['iai-how', 'How it works'], ['iai-when', 'When it runs'],
          ['iai-sources', isWatch ? 'Watch lists' : 'Industries and keywords'], ['iai-terms', 'AI terms'],
          ['iai-filters', 'Filters and labels'], ...(info.kind_read ? [['iai-kind', 'Kind of post (Jev)']] : []),
          ['iai-retention', 'Text kept'], ['iai-patterns', 'Patterns'],
        ].map(([id, label]) => <JumpTo key={id} id={id}>{label}</JumpTo>)}
      </nav>

      <section className="card iai-card" id="iai-how">
        <h2>How it works</h2>
        <ul className="iai-glance">
          {isWatch
            ? <li><span className="dim">AI Watch</span><b>{onOff(watch.enabled)}</b></li>
            : <li><span className="dim">Harvests</span><b>{run.enabled === true ? 'allowed' : run.enabled === false ? 'refused' : 'not set'}</b></li>}
          <li><span className="dim">Runs</span><b>{daysWords(cadenceDays(run.cadence)) || run.cadence || '–'}</b></li>
          {isWatch
            ? <li><span className="dim">Collects posts up to</span><b className="tnum">{watch.max_age_days ?? '–'} days old</b></li>
            : <li><span className="dim">Collects posts from the last</span><b className="tnum">{run.window_days ?? '–'} days</b></li>}
          {info.kind_read && (
            <li><span className="dim">Kind of post (Jev)</span>
              <b>{info.kind_read.enabled ? 'on, in shadow' : 'off'}</b></li>)}
          <li><span className="dim">Rules version</span><b className="mono">{info.rules_version || '–'}</b></li>
        </ul>
        <p className="iai-def">
          <b>Code decides</b> what is kept, dropped, labelled and shown.
          {info.kind_read && <> At the end, a decision model gives each kept AI Watch post a kind, in shadow: nothing
            depends on its answer yet (&quot;Kind of post&quot; below).</>}{' '}
          {isWatch
            ? 'It has its own run (see "When it runs"). Every post a watch list found is an AI Watch post, whether or not the old keyword search found it too (iai-20).'
            : 'The keyword search saves no posts since 14 Dec 2026: what is here is its archive. AI Watch has its own run (see "When it runs").'}
        </p>
        <div className="iai-agents">
          {isWatch ? (
            <div className="iai-agent">
              <div className="iai-agent-head">
                <h3>AI Watch</h3>
                <span className={`iai-tag${watch.enabled ? ' iai-tag-on' : ''}`}>{watch.enabled ? 'on' : 'off'}</span>
              </div>
              <p className="dim iai-def">
                Finds posts <b>by who or where</b>, with no keyword: the newest posts of chosen communities, accounts
                and lists (&quot;Watch lists&quot; below). It catches new tools, workflows and opinions the keywords
                would not have guessed. A watched post needs an AI term; an industry keyword is optional.
              </p>
              <p className="dim iai-note">
                A watched post that names at least two of an industry&apos;s keywords, one near an AI term, is
                listed under Mentions; one that does not is General AI. Code files it; no model does. Each run reads
                back <span className="tnum">{watch.lookback_days ?? '–'}</span> days, with its own request caps, and a
                watched post is kept if it was under <span className="tnum">{watch.max_age_days ?? '–'}</span> days
                old when first seen.
              </p>
            </div>
          ) : (
            <div className="iai-agent">
              <div className="iai-agent-head">
                <h3>Keyword search (archive)</h3>
                <span className={`iai-tag${run.enabled ? ' iai-tag-on' : ''}`}>
                  {run.enabled === true ? 'harvests allowed' : run.enabled === false ? 'harvests refused' : 'not set'}
                </span>
              </div>
              <p className="dim iai-def">
                Finds posts <b>by keyword</b>. Each industry has its own keywords and its own searches on{' '}
                {Object.keys(run.max_requests || {}).map(plat).join(', ')}. A post is kept only if it names an AI term{' '}
                <i>and</i> one of the industry&apos;s keywords, and was posted within the last{' '}
                <span className="tnum">{run.window_days ?? '–'}</span> days.
              </p>
              <p className="dim iai-note">
                Searches <span className="tnum">{active.length}</span> of <span className="tnum">{info.domains.length}</span>{' '}
                industries and roles now: the active ones under &quot;Industries and keywords&quot; below.
              </p>
            </div>
          )}
        </div>

        <h3 className="iai-sub">What happens to every post</h3>
        <ol className="iai-steps">
          <li><b>Harvest</b>: the agent&apos;s queries, within each platform&apos;s request cap.</li>
          <li><b>Sieve</b>: the AI term, keyword and date tests above.</li>
          <li><b>Dedupe</b>: the same article shared on several platforms, the same author repeating a post, or
            near-identical text count once.</li>
          <li><b>Filter</b>: too short, bots, not English, spam, sponsored posts, hiring and sign-up ads are
            dropped, and counted by reason on the counts view.</li>
          <li><b>Label</b>: the industry or industries its keywords confirm, and a content type (
            {info.types.map((t) => TYPE_LABEL[t] || t).join(', ')}).</li>
          {info.kind_read && (
            <li><b>Kind of post</b> (in shadow, {onOff(info.kind_read.enabled)}{!isWatch && ', AI Watch posts only'}):
              Jev, a decision model, says what kind each kept post is; nothing depends on its answer yet.{' '}
              <JumpTo id="iai-kind">See its prompt</JumpTo>.</li>)}
          <li><b>Store</b>: the counts tabs show counts only (the Blogs tab also links each story&apos;s posts;
            see &quot;Writing blogs&quot; above). An industry&apos;s own page lists its posts, each
            with its text up to its first <span className="tnum">{info.excerpt_chars ?? '–'}</span> characters (most
            posts are shorter, so are shown whole) and a link to the original.</li>
        </ol>
        <dl className="iai-settings">
          <div><dt>Shortest post kept</dt><dd className="tnum">{run.min_text_chars ?? '–'} characters</dd></div>
          <div><dt>Context distance</dt><dd className="tnum">{run.context_window_words ?? '–'} words</dd></div>
          <div><dt>Rules version</dt><dd className="mono">{info.rules_version || '–'}</dd></div>
        </dl>
        {info.versions?.[info.rules_version] && (
          <Collapse heading={<>What changed in <span className="mono">{info.rules_version}</span></>}>
            <p className="iai-def iai-changelog">{info.versions[info.rules_version]}</p>
          </Collapse>
        )}
        {run.pages_per_query?.x_clubbed != null && run.x_clubbed_min_keywords != null && (
          <p className="dim iai-note">An X search that groups at least{' '}
            <span className="tnum">{run.x_clubbed_min_keywords}</span> keywords reads{' '}
            <span className="tnum">{run.pages_per_query.x_clubbed}</span> pages of results; any other search reads{' '}
            {Object.entries(run.pages_per_query).filter(([k]) => k !== 'x_clubbed')
              .map(([k, n]) => `${n} ${n === 1 ? 'page' : 'pages'} on ${plat(k)}`).join(' and ')}.</p>
        )}
        {!isWatch && caps.length > 0 && (
          <>
            <h3 className="iai-sub">Keyword search: request cap per platform, per run</h3>
            <ul className="iai-caps">
              {caps.map(([p, n]) => <li key={p}><span>{plat(p)}</span><b className="tnum">{n}</b></li>)}
            </ul>
            <p className="dim iai-note">Reddit and X requests are metered and share their monthly quota with
              the model fetches.</p>
          </>
        )}
      </section>

      <WhenItRuns watchOn={watch.enabled} isWatch={isWatch} />

      {!isWatch && (
        <section className="stack stack-2" id="iai-sources">
          <div className="iai-domains-head">
            <h2 className="iai-h2">Industries and keywords</h2>
            <div className="iai-domains-tools">
              <button type="button" className={`chip${scope === 'active' ? ' chip-on' : ''}`}
                      onClick={() => setScope('active')}>Active <span className="x">{active.length}</span></button>
              <button type="button" className={`chip${scope === 'all' ? ' chip-on' : ''}`}
                      onClick={() => setScope('all')}>All <span className="x">{info.domains.length}</span></button>
              <input className="iai-search" type="search" value={q} placeholder="Find a keyword or query…"
                     aria-label="Find a keyword or query" onChange={(e) => setQ(e.target.value)} />
            </div>
          </div>
          {shown.length === 0 && (
            <p className="dim">No {scope === 'active' ? 'active ' : ''}industry mentions &quot;{q}&quot;.
              {scope === 'active' && ' Try All.'}</p>
          )}
          {shown.map((d) => <Domain key={d.key} d={d} q={needle} open={Boolean(needle) || shown.length === 1} />)}
        </section>
      )}

      <section className="card iai-card" id="iai-terms">
        <h2>AI terms</h2>
        <p className="dim iai-def">
          A post must name at least one of these, whichever agent found it and in every industry. The word &quot;AI&quot; also counts on its
          own when written in capitals; lower-case &quot;ai&quot; and &quot;.ai&quot; do not. Names of models on
          the board are added at run time.
        </p>
        <Collapse heading={<>AI terms <span className="tnum">({info.ai_terms.length})</span></>}>
          <Chips items={info.ai_terms} />
        </Collapse>
        {info.global_exclude_phrases.length > 0 && (
          <Collapse heading={<>Removed before matching, in every industry{' '}
            <span className="tnum">({info.global_exclude_phrases.length})</span></>}>
            <Chips items={info.global_exclude_phrases} mono />
          </Collapse>
        )}
        {Object.keys(info.query_suffix || {}).length > 0 && (
          <Collapse heading="Added to every query">
            <ul className="iai-ambig">
              {Object.entries(info.query_suffix).map(([p, s]) => (
                <li key={p}><b>{plat(p)}</b> <code>{s}</code></li>
              ))}
            </ul>
          </Collapse>
        )}
      </section>

      {isWatch && (
        <section className="card iai-card" id="iai-sources">
          <h2>Watch lists</h2>
          <p className="dim iai-def">
            What AI Watch reads on each run: the newest posts of these communities, accounts and lists.
          </p>
          <dl className="iai-settings">
            <div><dt>Switch</dt><dd>{onOff(watch.enabled)}</dd></div>
            <div><dt>Looks back</dt><dd className="tnum">{watch.lookback_days ?? '–'} days</dd></div>
            <div><dt>Keeps posts up to</dt><dd className="tnum">{watch.max_age_days ?? '–'} days old when first seen</dd></div>
          </dl>
          {watch.x_club_max != null && (
            <p className="dim iai-note">X accounts are read up to <span className="tnum">{watch.x_club_max}</span> per
              search{watch.x_pages != null && <>, <span className="tnum">{watch.x_pages}</span> pages each</>}
              {watch.x_suffix && <>, with <code>{watch.x_suffix}</code> added</>}.</p>
          )}
          {src.reddit && (
            <Collapse heading={<>Reddit communities ({src.reddit.length}){watchCaps.reddit != null && ` · cap ${watchCaps.reddit}`}</>}>
              <Chips items={src.reddit.map((s) => `r/${s}`)} mono />
            </Collapse>)}
          {src.x && (
            <Collapse heading={<>X accounts ({src.x.length}){watchCaps.x != null && ` · cap ${watchCaps.x}`}</>}>
              <Chips items={src.x.map((s) => `@${s}`)} mono />
            </Collapse>)}
          {src.bluesky && (
            <Collapse heading={<>Bluesky accounts ({src.bluesky.length}){watchCaps.bluesky != null && ` · cap ${watchCaps.bluesky}`}</>}>
              <Chips items={src.bluesky} mono />
            </Collapse>)}
          {hn.length > 0 && (
            <Collapse heading={<>Hacker News ({hn.length}){watchCaps.hackernews != null && ` · cap ${watchCaps.hackernews}`}</>}>
              <Chips items={hn} mono />
            </Collapse>)}
          {src.instagram && (
            <Collapse heading={<>Instagram accounts ({src.instagram.length}){watchCaps.instagram != null && ` · cap ${watchCaps.instagram}`}</>}>
              <Chips items={src.instagram.map((s) => `@${s}`)} mono />
            </Collapse>)}
          {people.length > 0 && (
            <Collapse heading={<>People on several platforms ({people.length})</>}>
              <p className="dim iai-def">
                Each person is counted as one author, not one per platform. Their same post on two platforms
                {watch.cross_post_hours != null && <> within <span className="tnum">{watch.cross_post_hours}</span> hours</>}
                {' '}is counted once, as a share.
              </p>
              <ul className="iai-ambig">
                {people.map((p) => (
                  <li key={p.key}>
                    <b>{personName(p.key)}</b>{' '}
                    <span className="dim">{Object.entries(p.handles).map(([pl, h]) => `${plat(pl)} ${handle(pl, h)}`).join(' · ')}</span>
                  </li>
                ))}
              </ul>
            </Collapse>)}
        </section>
      )}

      <FilterWords info={info} isWatch={isWatch} />

      {info.kind_read && <KindRead k={info.kind_read} isWatch={isWatch} />}

      <Retention info={info} />

      <details className="card iai-card iai-patterns" id="iai-patterns">
        <summary><h2>Filter and labelling patterns</h2></summary>
        <p className="dim iai-def">The patterns the code matches, exactly as the contract writes them.</p>
        {Object.entries(info.patterns).map(([k, list]) => (
          <Collapse key={k} heading={<>{PATTERN_LABEL[k] || k} <span className="tnum">({list.length})</span></>}>
            <Chips items={list} mono />
          </Collapse>
        ))}
        {Object.entries(info.flag_patterns || {}).map(([k, f]) => (
          <Collapse key={k} heading={<>Flag: {FLAG_LABEL[k] || k}{' '}
            <span className="dim">({f.platforms ? f.platforms.map(plat).join(', ') : 'every platform'})</span>{' '}
            <span className="tnum">({f.patterns.length})</span></>}>
            <Chips items={f.patterns} mono />
            {f.unless?.length > 0 && (
              <>
                <p className="dim iai-def">Not flagged when the post also matches one of these:</p>
                <Chips items={f.unless} mono />
              </>
            )}
          </Collapse>
        ))}
        {Object.entries(info.type_patterns).map(([t, list]) => (
          <Collapse key={t} heading={<>Type: {TYPE_LABEL[t] || t} <span className="tnum">({list.length})</span></>}>
            <Chips items={list} mono />
          </Collapse>
        ))}
        {Object.entries(info.stage_patterns).map(([s, list]) => (
          <Collapse key={s} heading={<>Use-case stage: {s.replace('_', '-')} <span className="tnum">({list.length})</span></>}>
            <Chips items={list} mono />
          </Collapse>
        ))}
      </details>
    </div>
  )
}

import { useEffect, useState } from 'react'
import { adminDiscoveredAccountsInfo } from '../api'
import { Notice } from './ui'
import { IconAlert } from './Icons'
import { ASIDE_WORDS, CATEGORY_WORDS, LABEL_WORDS, NOT_QUALIFIED_WORDS } from '../industry-ai/discovery'

/**
 * DISCOVERED ACCOUNTS -> INFO (PROPOSED, feat/iai-account-discovery, Parvathi
 * 2026-12-11): the whole account discovery funnel, stage by stage - what passes, what is
 * set aside, the settings, the trust score and the exact request the quality judge is
 * sent - read from contract/account_discovery.yaml as it stands (GET /admin/discovered-accounts/info, judge/industry_ai/discovery_view.py
 * info). Laid out like the Industry AI Info view: an "On this page" bar, the funnel at
 * a glance, then one card per stage; long lists stay collapsed.
 *
 * NO SETTING IS WRITTEN IN THIS FILE (rule 11): windows, caps, shares, points and bands
 * all come from the payload, so the page cannot disagree with the contract.
 */

const pct = (v) => `${Math.round(v * 1000) / 10}%`
const words = (k) => k.replace(/_/g, ' ')
const PLATFORM = { x: 'X', bluesky: 'Bluesky', reddit: 'Reddit', devto: 'dev.to' }
/** The search arms, in the order a run asks them (judge/industry_ai/discovery_view.py SEARCH_ARMS). */
const ARMS = [['x', 'X'], ['x_explore', 'X explore'], ['x_voice', 'X first person'],
  ['bluesky', 'Bluesky'], ['bluesky_voice', 'Bluesky first person'], ['reddit', 'Reddit'], ['devto', 'dev.to']]
const ARM_WORDS = Object.fromEntries(ARMS)
const plat = (k) => PLATFORM[k] || words(k)

function JumpTo({ id, children }) {
  return (
    <a href={`#${id}`} className="iai-jump" onClick={(e) => {
      e.preventDefault()
      document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }}>{children}</a>
  )
}

function Card({ id, n, title, lead, children }) {
  return (
    <section className="card iai-card" id={id}>
      <div className="iai-card-head">
        <h2>{n != null && <span className="disc-step-n">{n}</span>}{title}</h2>
        {lead && <p className="dim iai-def">{lead}</p>}
      </div>
      {children}
    </section>
  )
}

function Collapse({ heading, children }) {
  return (
    <details className="iai-collapse">
      <summary className="dim">{heading}</summary>
      <div className="iai-collapse-body">{children}</div>
    </details>
  )
}

/** Settings as a grid of name / value pairs. */
function Settings({ items }) {
  return (
    <dl className="iai-settings">
      {items.filter(Boolean).map(([k, v]) => <div key={k}><dt>{k}</dt><dd className="tnum">{v}</dd></div>)}
    </dl>
  )
}

/** A short list of conditions, each one line. */
function Checks({ title, tone, items }) {
  return (
    <div className={`disc-checks disc-checks-${tone}`}>
      <span className="disc-checks-title">{title}</span>
      <ul>{items.filter(Boolean).map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  )
}

/** Reason | what it tests, as a table. */
function ReasonTable({ rows, head = ['Reason', 'What it tests'] }) {
  return (
    <div className="iai-table-wrap">
      <table className="iai-table">
        <thead><tr><th>{head[0]}</th><th>{head[1]}</th></tr></thead>
        <tbody>
          {rows.map(([k, label, test]) => (
            <tr key={k}><th><strong>{label}</strong></th><td className="dim">{test}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** What each set-aside reason tests, with its threshold from the contract. */
function asideTest(k, d) {
  const b = d.stage_b
  const c = d.stage_c
  return {
    selling: `over ${pct(b.selling_share)} of what the searches returned (or over ${pct(c.selling_above)} of its recent posts) is promotion, a sign-up ad, spam, a sales pitch or carries a promotion flag; read over at least ${b.min_posts} posts`,
    hiring: `over ${pct(b.hiring_share)} of what the searches returned is a job post; read over at least ${b.min_posts} posts`,
    bot_listed: 'the account is on the board\'s known-bot list',
    non_english: `over ${pct(c.non_english_above)} of its posts are not in English (read over at least ${b.min_posts} posts)`,
    link_only: `over ${pct(c.link_only_above)} of its kept posts are a bare link (read over at least ${b.min_posts} kept posts)`,
    filler: `over ${pct(c.filler_above)} of its kept posts look machine-generated (read over at least ${b.min_posts} kept posts)`,
    copying: `over ${pct(c.copying_above)} of its posts repeat or near-copy its own posts (read over at least ${b.min_posts} posts)`,
    automation: `more than ${c.automation_posts_per_day} original posts on one day; after a lookup, also on average over a span of at least a day (over at least ${c.automation_min_posts} dated posts)`,
    news_account: `over ${pct(c.news_above)} of its kept posts are news: passing news on is not its own work`,
    listicle: `over ${pct(c.bait_above)} of its kept posts are list posts or engagement bait (“10 AI tools you must try”, “bookmark this”, “RT if”); read over at least ${b.min_posts} kept posts`,
    follow_farm: `it follows at least ${d.account_signals.follow_farm_min_following} accounts while its followers are under ${pct(d.account_signals.follow_farm_max_ratio)} of that`,
    posts_flood: `over ${d.account_signals.flood_posts_per_day} posts a day over its whole life (its post count over its age)`,
    mostly_replies: `its own posts are under ${pct(c.min_own_share)} of what it posts, and too few to qualify: a conversation, not a source`,
  }[k] || ''
}

/** What each information label says, with its threshold. */
function labelTest(k, d) {
  const c = d.stage_c
  return {
    one_product: 'its kept posts keep leading back to one product (the board\'s author cluster); kept only with a post in its own voice',
    heavy_poster: 'it posts far more than most authors in the searches',
    emerging: `the account is under ${c.emerging_account_days} days old, or the posts read span under ${c.emerging_history_days} days`,
    lookup_failed: 'the lookup request failed; it is asked again next run',
    brand_account: `its bio reads as a company, or over ${d.brand.min_posts}+ original posts more than ${pct(d.brand.we_share_above)} of those speaking say “we/our” and never “I/my”; kept only with an on-topic post in a person’s voice`,
    promo_post: `selling read in the searches over fewer than ${d.stage_b.min_posts} posts: too few to set aside; queued last, and the lookup asks again`,
    hiring_post: `hiring read in the searches over fewer than ${d.stage_b.min_posts} posts: too few to set aside; queued last`,
    weeks_unread: `its lookup was cut off and its only shortfall was weeks it could not read: kept queued, asked again after ${d.lookup.recheck_days} days`,
    went_quiet: 'it qualified before and not at its last recheck; kept, with its earlier counts and the recheck beside them',
    selling_bio: 'its bio sells (a link page, “DM for”, a course or a call to book); many genuine consultants do too',
    faceless: `no bio and a handle with ${d.account_signals.faceless_min_digits}+ digits`,
    follow_farm: `it follows at least ${d.account_signals.follow_farm_min_following} accounts while its followers are under ${pct(d.account_signals.follow_farm_max_ratio)} of that; looked up last`,
    posts_flood: `over ${d.account_signals.flood_posts_per_day} posts a day over its whole life; looked up last`,
    judge_dip: `a kept account rated under ${d.judge.keep_min_rating} once at its recheck; it moves to Needs recheck only after ${d.judge.drop.fails_in_a_row} in a row, or a fall of ${d.judge.drop.points}+ points`,
    same_person: 'the same person as a kept account on another platform: never copied to the shared database',
  }[k] || ''
}

export default function DiscoveredAccountsInfo() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { adminDiscoveredAccountsInfo().then(setD).catch((e) => setErr(e.message)) }, [])
  if (err) return <Notice icon={<IconAlert />}>Info could not be read: {err}</Notice>
  if (!d) return <div className="skel" style={{ height: 200 }} />
  const s = d.search
  const sc = d.score
  const lk = d.lookup
  const q = d.qualify
  const jd = d.judge
  const ev = d.evidence
  const gate = sc.gate
  const partName = (k) => sc.parts.find((p) => p.key === k)?.name || k
  const platforms = Object.keys(lk.max_accounts)

  const stages = [
    ['disc-search', 'Search', `Keyword and first-person searches per industry on ${s.default_platforms.map(plat).join(', ')}, over the posts since the last run.`, 'Nothing is kept: posts are read in memory.'],
    ['disc-rules', 'Board rules', 'Each post needs an AI term and an industry term, and must not be spam, an ad or a job post.', 'Posts that fail are counted only.'],
    ['disc-queue', 'Evidence points', 'Strong posts, real work and kept posts add points, week after week; enough points earn a lookup.', 'Junk is set aside here, before any paid lookup.'],
    ['disc-lookup', 'Profile, then lookup', 'Its profile first, then its own recent posts; on X, a plain page and then a page of its AI posts.', 'Junk found in its own posts is set aside.'],
    ['disc-qualify', 'Qualify and score gate', q.judge_decides
      ? `Junk and too few own posts are dropped; the rest go to the judge, best first by the trust score.`
      : `It must show real work or discussions on its own posts, and pass the score gate (${gate.min_points}+ points over ${gate.min_known}+ known parts).`,
    q.judge_decides ? 'Dropped here: counted by reason, not kept.' : 'Not qualified: counted by reason, not kept.'],
    ['disc-judge', 'Quality judge', `One call per account: ${jd.model} rates it 1–5 and names its category, reading its best posts and a random sample.`, `Rated under ${jd.keep_min_rating}: set aside, not kept.`],
    ['disc-publish', 'People verify, publish, recheck', 'Only accounts the judge kept are copied to the shared database; a person marks each one verified; kept accounts are rechecked.', 'Decisions made there come back to the funnel.'],
  ]

  return (
    <div className="stack stack-4">
      <nav className="iai-toc" aria-label="On this page">
        <span className="dim">On this page:</span>
        {[['disc-how', 'The funnel'], ['disc-keywords', 'Search keywords'], ['disc-budget', 'Budget'],
          ...stages.map(([id, t]) => [id, t]), ['disc-snowball', 'Snowball'], ['disc-score', 'Trust score'],
          ['disc-labels', 'Labels'], ['disc-retention', 'Kept for']]
          .map(([id, label]) => <JumpTo key={id} id={id}>{label}</JumpTo>)}
      </nav>

      <Card id="disc-how" title="The funnel at a glance"
        lead={<>To find and keep <strong>genuine accounts and communities that post real AI work</strong> in an industry:
          what they built, used, measured or learned. Every stage only passes on what it is sure of; junk is removed by
          code before anything costs money where it can, and always before the quality judge.</>}>
        <ul className="iai-glance">
          <li><span className="dim">Platforms</span>{platforms.map(plat).join(', ')}</li>
          <li><span className="dim">Search window</span>since the last run (at most {s.window_days} days)</li>
          <li><span className="dim">Own posts read</span>{lk.lookback_days} days</li>
          <li><span className="dim">Judge budget</span>${jd.daily_budget_usd} a day</li>
          <li><span className="dim">Pipeline</span><span className="mono">{d.pipeline_version}</span></li>
        </ul>
        <ol className="disc-funnel">
          {stages.map(([id, title, passes, out], i) => (
            <li key={id}>
              <a href={`#${id}`} className="disc-funnel-step" onClick={(e) => {
                e.preventDefault()
                document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }}>
                <span className="disc-step-n">{i + 1}</span>
                <strong>{title}</strong>
                <span className="disc-funnel-pass">{passes}</span>
                <span className="disc-funnel-out">{out}</span>
              </a>
            </li>
          ))}
        </ol>
        <p className="dim iai-note">
          <strong>Never done:</strong> no post&apos;s text is saved (only counts, labels, the judge&apos;s rating with its short quotes, and a few links
          to an account&apos;s own posts); the stored backlog of collected posts is never read; no account is verified
          without a person. It is not connected to AI Watch: whether to collect a verified account&apos;s posts is decided later.
          Reddit communities are on hold: not searched unless a run asks for them.
        </p>
      </Card>

      <Card id="disc-search" n={1} title="Search"
        lead={<>Keyword searches, one industry at a time in turn so the caps cannot starve the industries listed last.
          Each week starts at a different search, so a cap smaller than the list still covers it all in turn. A search
          asks only for posts since the last run (with {s.window_overlap_hours} hours of overlap), at most {s.window_days} days back.</>}>
        <Settings items={[
          ['Window', `since the last run, at most ${s.window_days} days`],
          ['Platforms a run', s.default_platforms.map(plat).join(', ')],
          ['A search is retired after', `${s.retire_after_runs} runs that found no kept account`],
          ['X pages a query', s.x_pages],
          ...Object.entries(s.max_requests).map(([k, v]) => [`Requests: ${words(k)}`, v]),
          ['Stops after', `${s.stop_after_failures} failures in a row`],
        ]} />
        <ul className="dim disc-notes">
          <li><strong>X</strong>: the industry&apos;s phrases with the AI words <span className="mono">{s.x_ai_words}</span>. Retweets are left out, and a quoted post&apos;s words never count as the account&apos;s own.</li>
          <li><strong>Bluesky</strong>: the keyword searches AI in industries lists for the industry; free.</li>
          <li><strong>Bluesky, first person</strong> (the main arm): each phrase below with one of the industry&apos;s terms, asked one at a time (Bluesky search has no OR); free. It asks for people saying what they did, not only for the topic.</li>
          <li><strong>X, first person and tutorials</strong>: once per industry for each template below, with its shortest X query, so the searches ask for people using or teaching AI, not only for the topic.</li>
          <li><strong>Reddit</strong> (on hold): the board&apos;s own Reddit searches for the industry, newest first. It finds <em>communities</em> (subreddits) the board does not read yet; generic AI subreddits ({d.community.skip.length}) are never looked up.</li>
          <li><strong>dev.to</strong>: the board&apos;s own dev.to searches for the industry; free. It finds the <em>authors</em> of articles, the best source of written tutorials.</li>
          <li><strong>Bluesky starter packs</strong>: up to {s.starter_packs.max_packs} packs a run found by names for each industry, up to {s.starter_packs.max_members} members each; free. Members join the queue as referrals.</li>
        </ul>
        <Collapse heading={`The first-person and tutorial templates (${s.voice_templates.length} on X, ${s.bluesky_voice_phrases.length} on Bluesky)`}>
          {s.voice_templates.map((t) => <div key={t} className="mono dim" style={{ fontSize: 11 }}>{t}</div>)}
          {s.bluesky_voice_phrases.map((t) => <div key={t} className="mono dim" style={{ fontSize: 11 }}>Bluesky: {t}</div>)}
        </Collapse>
        <p className="dim iai-note">
          <strong>Searches learn from what they find:</strong> a search that found no account the judge kept in{' '}
          {s.retire_after_runs} runs in a row is retired and its place goes to the others.
        </p>
        <p className="dim iai-note">Every keyword, by industry and platform, is listed under <JumpTo id="disc-keywords">Search keywords</JumpTo>; what a run can spend under <JumpTo id="disc-budget">Budget</JumpTo>.</p>
      </Card>

      <Card id="disc-keywords" title="Search keywords"
        lead="Every search a run makes, by industry and platform, exactly as the run builds them from the contracts.">
        <Collapse heading={`All ${Object.values(d.search_plan).reduce((x, a) => x + ARMS.reduce((y, [k]) => y + a[k].length, 0), 0)} searches across ${Object.keys(d.search_plan).length} industries`}>
        <div className="iai-table-wrap">
          <table className="iai-table">
            <thead><tr><th>Industry</th>{ARMS.map(([k, label]) => <th key={k} className="tnum">{label}</th>)}</tr></thead>
            <tbody>
              {Object.entries(d.search_plan).map(([dom, arms]) => (
                <tr key={dom}><th>{words(dom)}</th>{ARMS.map(([k]) => <td key={k} className="tnum">{arms[k].length}</td>)}</tr>
              ))}
              <tr><th><strong>All industries</strong></th>{ARMS.map(([k]) => (
                <td key={k} className="tnum"><strong>{Object.values(d.search_plan).reduce((x, a) => x + a[k].length, 0)}</strong></td>
              ))}</tr>
            </tbody>
          </table>
        </div>
        {Object.entries(d.search_plan).map(([dom, arms]) => (
          <Collapse key={dom} heading={`${words(dom)} (${ARMS.reduce((x, [k]) => x + arms[k].length, 0)} searches)`}>
            {ARMS.filter(([k]) => arms[k].length > 0).map(([k, label]) => (
              <div key={k} className="disc-kw">
                <span className="disc-checks-title">{label}</span>
                {arms[k].map((q) => <div key={q} className="mono dim" style={{ fontSize: 11 }}>{q}</div>)}
              </div>
            ))}
          </Collapse>
        ))}
        <p className="dim iai-note">
          Bluesky starter packs are found by these names: {Object.entries(s.starter_packs.queries).map(([dom, qs]) => `${words(dom)} (${qs.join(', ')})`).join('; ')}.
        </p>
        </Collapse>
      </Card>

      <Card id="disc-budget" title="Budget: the most one run can spend"
        lead="Every cap is checked before each request, so a run cannot go past these; a query's own retries can add a few. X and Reddit spend RapidAPI quota units (a subscription, no per-request price); the quality judge spends OpenRouter dollars; Bluesky and dev.to are free.">
        <div className="iai-table-wrap">
          <table className="iai-table">
            <thead><tr><th>What</th><th className="tnum">Asked</th><th className="tnum">Requests needed</th><th className="tnum">Cap</th><th className="tnum">Most a run</th><th>Cost</th></tr></thead>
            <tbody>
              {d.budget.filter((b) => b.kind !== 'judge').map((b) => (
                <tr key={b.meter}>
                  <th>{b.kind === 'search' ? `${ARM_WORDS[b.meter] || words(b.meter)} searches` : `${plat(b.platform)} lookups`}</th>
                  <td className="tnum">{b.kind === 'search' ? `${b.searches} × ${b.pages} page(s)` : `${b.accounts} ${b.platform === 'reddit' ? 'communities' : 'accounts'} × ${b.pages} page(s)`}</td>
                  <td className="tnum">{b.kind === 'search' ? b.requests_needed : b.at_most}</td>
                  <td className="tnum">{b.cap}</td>
                  <td className="tnum"><strong>{b.at_most}</strong>{b.kind === 'search' && !b.all_run && <span className="dim"> (rotates weekly)</span>}</td>
                  <td>{b.metered ? 'quota units' : 'free'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Settings items={[
          ['X in all, a run', `at most ${d.budget.filter((b) => b.platform === 'x').reduce((x, b) => x + b.at_most, 0)} requests`],
          ['Reddit in all, a run', `at most ${d.budget.filter((b) => b.platform === 'reddit').reduce((x, b) => x + b.at_most, 0)} requests`],
          ...d.budget.filter((b) => b.kind === 'judge').map((b) => [
            `Quality judge (${b.model}, OpenRouter)`, `$${b.daily_budget_usd} a day, at most ${b.max_calls} calls, up to ${b.posts_per_call} posts a call`]),
        ]} />
      </Card>

      <Card id="disc-rules" n={2} title="Board rules, account by account"
        lead={<>Every post returned goes through the rules AI in industries uses. A post that passes is a
          <em> kept</em> post; the rest are counted, never kept.</>}>
        <Checks title="A post is kept when" tone="pass" items={[
          'it is inside the window',
          'it names an AI term and a term of the industry',
          'it is not spam, a sign-up ad, promotion, a job post, too short, or by a known bot',
          'it is not a copy of the same account’s own post (duplicates are checked per account, so two people sharing one article are both kept)',
        ]} />
      </Card>

      <Card id="disc-queue" n={3} title="Evidence points, and junk set aside before spending"
        lead="Who gets a lookup. Everything here is free: it reads only what the searches returned. An account earns points from distinct posts the searches return, week after week, and is looked up once it has enough.">
        <div className="disc-routes">
          <Checks title="Points a week" tone="pass" items={[
            `a strong post (its own voice, not a reply, no promotion, with figures or a how-to): ${ev.points.strong}`,
            `a kept post of real work (a use case, tool, research or how-to post, not a sales pitch): ${ev.points.real_work}`,
            `any other kept post: ${ev.points.kept}`,
            `found by more than one search: +${ev.points.multi_query}`,
            `pointed to by an account the judge kept: ${ev.points.referral}`,
            `at most ${ev.weekly_cap} a week, so one busy week cannot earn a lookup alone`,
            `earlier weeks carry over at ${ev.carry_factor} a week, for ${ev.carry_weeks} weeks`,
          ]} />
          <Checks title="Looked up at" tone="info" items={
            Object.entries(ev.lookup_threshold).map(([p, v]) => `${plat(p)}: ${v}+ points`)} />
          <Checks title="Skipped" tone="mute" items={[
            'already decided on, already watched, or a subreddit the board already reads',
            'set aside or not qualified before (one that did not qualify comes back only with real work again, after ' + lk.recheck_days + ' days)',
            'kept posts but too few points yet: its points carry to later weeks',
          ]} />
        </div>
        <p className="disc-subhead">Set aside from the search results, never looked up, never sent to the judge</p>
        <ReasonTable rows={d.set_aside.search.map((k) => [k, ASIDE_WORDS[k] || words(k), asideTest(k, d)])} />
      </Card>

      <Card id="disc-lookup" n={4} title="Profile, then lookup: its own recent posts"
        lead={<>Its public profile is read first. Then one read of its own posts (replies left out); on X, step by step: a
          plain page of its posts, then its profile is checked, then a page of only its posts naming an AI word. On Bluesky,
          its own feed, page by page back over the lookback (its reposts left out). For a Reddit
          community, a listing of its newest posts. {pct(lk.random_share)} of the places go to queued accounts picked at
          random; the rest to those with the most real work in searches.</>}>
        <Settings items={[
          ...Object.entries(lk.max_accounts).map(([k, v]) => [`${plat(k)} a run`, `${v} ${k === 'reddit' ? 'communities' : 'accounts'}`]),
          ['X pages', `${lk.x_pages} plain + ${lk.x_ai_pages} of its AI posts`],
          ['Bluesky pages', `up to ${lk.bluesky_pages}`],
          lk.reddit_pages != null && ['Reddit pages', lk.reddit_pages],
          lk.devto_pages != null && ['dev.to pages', lk.devto_pages],
          ['Posts read back', `${lk.lookback_days} days`],
          ['Looked up again after', `${lk.recheck_days} days`],
        ]} />
        <Checks title="Profile signals (labels until the hand check)" tone="mute" items={[
          ...['follow_farm', 'posts_flood', 'selling_bio', 'faceless'].map((k) => `${LABEL_WORDS[k] || words(k)}: ${labelTest(k, d)}`),
          d.set_aside.profile.length
            ? `set aside from the profile alone: ${d.set_aside.profile.map((k) => ASIDE_WORDS[k] || words(k)).join(', ')}`
            : 'none sets an account aside yet: a labelled account is looked up last',
        ]} />
        <p className="disc-subhead">Set aside after the lookup (removed, the judge not asked)</p>
        <ReasonTable rows={d.set_aside.lookup.map((k) => [k, ASIDE_WORDS[k] || words(k), asideTest(k, d)])} />
        <p className="dim iai-note">
          These checks are not yet measured. Every account set aside is counted by reason in the run log and in
          Admin → Account discovery, and kept with its reasons and counts so a wrong one can be checked.
        </p>
      </Card>

      <Card id="disc-qualify" n={5} title="Qualify: a genuine account with real posts"
        lead="Asked over its own original posts in each industry it was found in. One industry is enough; it is listed under the industries it qualifies in, with the route it took.">
        <div className="disc-routes">
          <Checks title="Route 1 · real work" tone="pass" items={[
            `at least ${q.min_on_topic} on-topic posts`,
            `in at least ${q.min_weeks} different weeks`,
            `at least ${q.min_real_work} of them real work (never a sales pitch)`,
          ]} />
          <Checks title="Route 2 · discussion" tone="pass" items={[
            `at least ${q.discussion.min_posts} discussion posts that make a point`,
            `in at least ${q.discussion.min_weeks} different weeks`,
            'no post read as selling',
          ]} />
          <Checks title="Both routes need" tone="info" items={[
            `at least ${q.min_originals} posts of its own read`,
            `on-topic posts at least ${pct(q.min_share)} of its own posts (a proposal until a hand check sets it)`,
            'a one-product account: a post in its own voice',
            'a brand account: an on-topic post in a person’s voice, and its own product posts are not real work',
          ]} />
        </div>
        <ul className="dim disc-notes">
          <li><strong>A discussion makes a point</strong> when it is not a pitch, a question or a reply, has at least {q.discussion.min_words} words, and argues (because, but, in practice…) or speaks in the first person.</li>
          {q.bio_ai_posts && <li><strong>Through the bio</strong>: when its bio names the industry, a post with an AI term but no industry term also counts as on topic, if it passes the board&apos;s own post checks: at most {q.bio_max_per_kept} for each kept on-topic post, newest first (shown apart; never as real work or a discussion).</li>}
          <li><strong>A Reddit community</strong> needs on-topic posts from at least {d.community.min_authors} different people in place of weeks, a median of at least {d.community.min_median_comments} comments a post, no one person writing over {pct(d.community.max_top_author_share)} of its on-topic posts, and at most {pct(d.community.max_removed_share)} of its posts removed by moderators. Its own &ldquo;showcase&rdquo; flair counts as real work. The questions about one person (bot list, posts a lot, one product, automation, brand) are not asked of it.</li>
          <li><strong>Concrete posts</strong> (figures, a reasoned case, a use told) count as discussions that make a point, and raise Verifiable evidence in the score.</li>
          {q.platform_overrides && Object.entries(q.platform_overrides).map(([p, o]) => (
            <li key={p}><strong>{plat(p)}</strong> posts less often, so its floors are lower: {Object.entries(o).map(([k, v]) => `${words(k)} ${v}`).join(', ')}.</li>
          ))}
          <li><strong>Kept, not set aside</strong>: a cut-off lookup whose only shortfall is weeks it could not read (asked again later), and an account that qualified before and no longer does (listed under Needs recheck).</li>
        </ul>
        {q.judge_decides && (
          <p className="dim iai-note">
            <strong>The judge decides (on):</strong> the floors above order the judge&apos;s queue and drop nobody. An
            account is sent to the judge with at least {q.judge_min_on_topic} on-topic posts in an industry and none of
            the account-level reasons (too few of its own posts, one product with no own voice, a brand with no
            person&apos;s voice). Its route says what it showed: real work, discussions, or AI posts only.
          </p>
        )}
        {q.account_ai_posts && (
          <p className="dim iai-note">
            <strong>On topic at account level (on):</strong> in a lookup, an own post naming an AI term but no industry
            term counts as on topic for the industry the account was found in, after every other board check. Searches
            still need both terms.
          </p>
        )}
        <Checks title={gate.drop ? 'Score gate, before the judge' : 'Score order, before the judge'} tone="info" items={[
          `the trust score over ${gate.parts.map(partName).join(', ')} only (bio, engagement and mentions are left out)`,
          gate.drop && `at least ${gate.min_known} of those ${gate.parts.length} parts known`,
          gate.drop
            ? `and at least ${gate.min_points} points from them; under it: not qualified, the judge is not asked`
            : `its total orders the judge's queue, best first, and drops nobody; at most ${jd.max_calls} are judged a run, the rest wait`,
        ]} />
        <p className="dim iai-note">
          Before the judge, one person on two platforms (the same handle name, or the same personal link in the bio) is
          found, so the judge is not asked twice about one person.
        </p>
        <Collapse heading={`Reasons an account did not qualify (${Object.keys(NOT_QUALIFIED_WORDS).length})`}>
          <ul className="dim" style={{ margin: 0 }}>
            {Object.entries(NOT_QUALIFIED_WORDS).map(([k, v]) => <li key={k}>{v}</li>)}
          </ul>
        </Collapse>
      </Card>

      <Card id="disc-judge" n={6} title="Quality judge"
        lead={<>Code removes the junk; only an account that passed every check above and the score gate reaches the
          judge ({jd.model}). One call per account: up to {jd.top_posts} of its best real-work posts and {jd.sample_posts}{' '}
          of its other own posts picked at random, each marked as which, so a few strong posts cannot overrate it. It
          reads only this run&apos;s posts, never stored ones; with fewer than {jd.min_posts} it is not asked. It answers
          with a rating, a category and short quotes; only the answer is saved, never the posts.{' '}
          {jd.enabled ? 'On' : 'Off'} in the contract.</>}>
        <div className="iai-table-wrap">
          <table className="iai-table">
            <thead><tr><th>Rating</th><th>What it means</th></tr></thead>
            <tbody>
              {Object.entries(jd.rating_scale).sort(([a], [b]) => b - a).map(([r, t]) => (
                <tr key={r}><th><strong>{r}</strong>{Number(r) >= jd.keep_min_rating && <span className="dim"> kept</span>}</th><td className="dim">{t}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <ReasonTable head={['Category', 'What it means']}
          rows={Object.entries(jd.categories).map(([k, t]) => [k, CATEGORY_WORDS[k] || words(k), t])} />
        <div className="disc-routes">
          <Checks title="Checked by code" tone="info" items={[
            'the posts go in a marked data block the instructions say never to obey; the answer is a forced structured call',
            'the model that answered must be the one asked for, or the answer is refused',
            `up to ${jd.max_quotes} quotes, each found word for word in the posts it read, or the answer is refused`,
            'temperature 0, so the same posts get the same answer',
            'it is told the account\u2019s facts, counted by code: followers, posts a day, engagement on its own posts, and how many of its posts link to its own sites',
            'an account that mostly promotes itself (its own links, offers, calls to action) is rated 2 at most; few followers alone never lower the rating',
          ]} />
          <Checks title="Decided by code from the rating" tone="pass" items={[
            `${jd.keep_min_rating} or more: kept, listed under its category (and a second one, if it gave one)`,
            `under ${jd.keep_min_rating}: set aside with the judge's reason`,
            `no answer (budget, time, failures): waits for the next run, at most ${jd.max_waits} times`,
            `a kept account rechecked: moved to Needs recheck only after ${jd.drop.fails_in_a_row} ratings under the bar in a row, or a fall of ${jd.drop.points}+ points; a verified account is never set aside by it`,
          ]} />
        </div>
        <Settings items={[
          ['Calls a run', `at most ${jd.max_calls}`],
          ['Budget', `$${jd.daily_budget_usd} a day`],
          ['Time limit', `${jd.max_minutes} minutes`],
          ['Posts an account', `${jd.top_posts} best + ${jd.sample_posts} sampled`],
        ]} />
        <Collapse heading="The exact request sent for one account">
          <p className="dim iai-note">The account&apos;s industries and posts go in the user message, inside the data block.</p>
          <pre className="iai-prompt">{JSON.stringify(jd.prompt, null, 2)}</pre>
        </Collapse>
      </Card>

      <Card id="disc-snowball" title="Snowball: accounts the kept ones point to"
        lead={<>Genuine practitioners talk to each other. After the judge keeps an account, whom its own posts mention or reply
          to (X, Bluesky), the subreddits a confirmed community names, and the members of curated lists a confirmed Bluesky
          account made become <em>referrals</em>. They join the queue ahead of keyword finds and pass every check like any
          other account.</>}>
        <Settings items={[
          ['Joins the queue when pointed to by', `${d.snowball.min_referrers}+ kept accounts (a pack or list member: one)`],
          ['New referred accounts a run', `at most ${d.snowball.max_new_per_run}`],
          ['Of them, only named by a pack or list', `at most ${d.snowball.max_curated_per_run}, looked up after the accounts searches found`],
        ]} />
        <p className="dim iai-note">
          One person on two platforms (the same handle name, or the same personal link in the bio) counts once: the
          account with more real work is kept, the other is labelled and never copied to the shared database.
        </p>
      </Card>

      <Card id="disc-publish" n={7} title="People verify, publish, recheck"
        lead="The whole funnel runs on a local database. Only the accounts that passed every gate reach the shared one.">
        <div className="disc-routes">
          <Checks title="A run started with --publish" tone="info" items={[
            'copies only accounts the quality judge kept, with their weeks and the judge’s rating, category and quotes',
            'reads back the decisions made there, so a rejected account is never looked up or copied again',
            'removes an account set aside since, unless a person decided on it',
          ]} />
          <Checks title="Your decision" tone="mute" items={[
            'Mark verified: a person read it and found it genuine',
            'Reject keeps it out; Withdraw verification undoes one',
            'Reconsider puts a rejected or withdrawn one back; every decision records who and why',
          ]} />
        </div>
        <p className="dim iai-note">
          <strong>Monthly recheck:</strong> a kept or verified account is looked up again after {lk.recheck_days} days
          and rated again; a verified account is never set aside by a recheck, only moved to Needs recheck for a person.
        </p>
      </Card>

      <Card id="disc-score" title="The trust score (proposed)"
        lead={<>{sc.rewards} It is the sum of the known parts, worked out when the page is read and saved nowhere; it orders
          accounts within an industry and decides nothing.</>}>
        <div className="iai-table-wrap">
          <table className="iai-table">
            <thead><tr><th>Part</th><th>What it reads</th><th className="tnum">Points</th></tr></thead>
            <tbody>
              {sc.parts.map((p) => (
                <tr key={p.key} className={p.built ? undefined : 'dim'}>
                  <th><strong>{p.name}</strong> <span className="dim">({p.key})</span></th>
                  <td className="dim">
                    {p.key === 'P' && <>Its real-work posts: {Object.entries(sc.type_points).map(([t, v]) => `${words(t)} (${v})`).join(', ')}, and any other post in its own voice ({sc.first_hand_points}): {sc.p_scale} × the average. Unknown under {sc.p_min_posts} such posts.</>}
                    {p.key === 'C' && <>Weeks it posted on the industry: {sc.c_bands.map(([w, v]) => `${w}+ weeks = ${v}`).join(', ')}. A cut-off lookup&apos;s weeks are a floor.</>}
                    {p.key === 'F' && <>Share of its kept posts in its own voice: {sc.f_bands.map(([w, v]) => `${pct(w)}+ = ${v}`).join(', ')}.</>}
                    {p.key === 'V' && <>Share of its on-topic posts that are concrete (figures, a reasoned case, a use told) or link a paper, code or data ({d.evidence_hosts.length} hosts): {sc.v_bands.map(([w, v]) => `${pct(w)}+ = ${v}`).join(', ')}.</>}
                    {p.key === 'B' && <>Its bio names an AI term ({sc.b_points.ai_term}) and an industry term ({sc.b_points.industry_term}). No profile read: unknown.</>}
                    {p.key === 'M' && <>Distinct confirmed accounts, starter packs and lists referring to it: {sc.m_bands.map(([w, v]) => `${w}+ = ${v}`).join(', ')}. None found yet: unknown.</>}
                    {p.key === 'E' && <>Median likes, replies, reposts and quotes on its own posts: {sc.e_bands.map(([w, v]) => `${w}+ = ${v}`).join(', ')}. Unknown under {sc.e_min_posts} posts. Followers are shown, not scored.</>}
                    {!p.built && <>Not built yet: always unknown.</>}
                  </td>
                  <td className="tnum">{p.built ? `0–${sc.maxima[p.key]}` : 'unknown'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="dim iai-note">
          An unknown part is never counted as 0. An account with at least {sc.rank_min_parts} of the {sc.parts.length} parts
          known is ranked by its score within an industry; one with fewer is listed after them as &ldquo;too little known to
          rank&rdquo;. A new account is listed with the others, labelled &ldquo;new account&rdquo;.
        </p>
        <Collapse heading="Hosts that count as a primary source">
          <span className="mono dim" style={{ fontSize: 11 }}>{d.evidence_hosts.join(', ')}</span>
        </Collapse>
      </Card>

      <Card id="disc-labels" title="Labels a kept account can carry"
        lead="Information for the person deciding, never a drop.">
        <ReasonTable head={['Label', 'What it means']}
          rows={d.info_labels.map((k) => [k, LABEL_WORDS[k] || words(k), labelTest(k, d)])} />
      </Card>

      <Card id="disc-retention" title="How long things are kept">
        <Settings items={[
          ['Search sightings', `${d.retention.sighting_weeks} weeks`],
          ['Undecided, set aside or not qualified', `${d.retention.candidate_days} days after last seen`],
          ['Verified accounts and decisions', 'kept'],
        ]} />
      </Card>
    </div>
  )
}

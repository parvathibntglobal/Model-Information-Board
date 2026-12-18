import { useEffect, useState } from 'react'
import { adminDiscoveredAccountsInfo } from '../api'
import { Notice } from './ui'
import { IconAlert } from './Icons'
import { CATEGORY_WORDS, words } from '../industry-ai/discovery'

/**
 * DISCOVERED ACCOUNTS -> INFO (PROPOSED, feat/iai-account-discovery; rebuilt
 * 2026-12-16): the eight steps of account discovery, what each sets aside and for how
 * long, the settings, and the exact instructions the account model is sent - read from
 * contract/account_discovery.yaml as it stands (GET /admin/discovered-accounts/info,
 * judge/industry_ai/discovery_view.py info).
 *
 * NO SETTING IS WRITTEN IN THIS FILE (rule 11): windows, caps and shares all come from
 * the payload, so the page cannot disagree with the contract.
 */

const pct = (v) => `${Math.round(v * 1000) / 10}%`

function Card({ n, title, lead, children }) {
  return (
    <section className="card iai-card">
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

function Settings({ items }) {
  return (
    <dl className="iai-settings">
      {items.filter(Boolean).map(([k, v]) => <div key={k}><dt>{k}</dt><dd className="tnum">{v}</dd></div>)}
    </dl>
  )
}

export default function DiscoveredAccountsInfo() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { adminDiscoveredAccountsInfo().then(setD).catch((e) => setErr(e.message)) }, [])
  if (err) return <Notice icon={<IconAlert />}>The settings could not be read: {err}</Notice>
  if (!d) return <div className="skel" style={{ height: 240 }} />
  const { search: s, junk: j, lookup: lk, enough: en, model: m } = d
  const caps = s.max_requests
  return (
    <div className="stack stack-4">
      <p className="dim iai-note">
        Pipeline <span className="mono">{d.pipeline_version}</span>. Code decides what is junk and whether there is
        enough to read; one model reads what is left and proposes a rating; a person verifies every account.
        There is no score.
      </p>

      <Card n={1} title="Search" lead="Keyword searches on X and Bluesky, by industry. A post's author becomes a candidate; the post itself is not saved.">
        <Settings items={[
          ['First run looks back', `${s.window_days} days`],
          ['Later runs start from a query’s last answer, less', `${s.window_overlap_hours} hours`],
          ['X first-person searches, most a run', caps.x_voice],
          ['X searches, most a run', caps.x],
          ['Bluesky first-person searches, most a run', caps.bluesky_voice],
          ['Bluesky searches, most a run', caps.bluesky],
          ['X requests a day, searches and lookups together', s.x_daily_requests],
          ['A platform stops after failures in a row', s.stop_after_failures],
          ['A found post counts once it is at least', `${s.post_engagement.min_age_hours} hours old`],
          ['…with likes, replies, reposts and quotes, at least (X / Bluesky)', `${s.post_engagement.at_least.x} / ${s.post_engagement.at_least.bluesky}`],
        ]} />
        <p className="dim iai-note">
          Only an engaged found post brings its author in. A younger post is judged on the next run, which looks back
          past this one; an author whose found posts all had too little engagement is set aside until a search finds an
          engaged one, and some of each run&apos;s go on the audit list.
        </p>
        <Collapse heading={`The ${s.domains.length} industries and their X search words`}>
          {s.domains.map((dom) => (
            <p key={dom.key} className="iai-note"><strong>{dom.name}</strong>: {[...dom.x, ...dom.x_explore].join(' · ') || 'none'}</p>
          ))}
        </Collapse>
      </Card>

      <Card n={2} title="Known and junk accounts" lead="An account already on an AI Watch list, already decided, or set aside before is skipped. An account whose searched posts show junk is dropped for good, before any lookup is paid for.">
        <Settings items={[
          ['Posts needed before a share is read', j.min_posts],
          ['Posts of that kind needed as well', j.min_flagged_posts],
          ['Selling, over', pct(j.selling_above)],
          ['Hiring, over', pct(j.hiring_above)],
          ['Copying itself, over', pct(j.copying_above)],
          ['Not English, over', pct(j.non_english_above)],
          ['Generated filler, over', pct(j.filler_above)],
          ['Links only, over', pct(j.link_only_above)],
          ['Lists and bait, over', pct(j.bait_above)],
          ['Posts in one day, over', j.max_posts_one_day],
        ]} />
        <p className="dim iai-note">An account on the bot list is dropped on one post.</p>
      </Card>

      <Card n={3} title="The lookup queue" lead="An order, never a filter: accounts found by a first-person search first, then by more than one search, then the newest. Part of each run is drawn at random from the whole queue, so the order can be checked against the draws.">
        <Settings items={[
          ['X accounts a run', lk.max_accounts.x],
          ['Bluesky accounts a run', lk.max_accounts.bluesky],
          ['Drawn at random', pct(lk.random_share)],
        ]} />
      </Card>

      <Card n={4} title="Lookup" lead="Each picked account's own recent posts are read by its permanent id. A failed read is a failure, never 'no posts'.">
        <Settings items={[
          ['Looks back', `${lk.lookback_days} days`],
          ['X timeline pages an account', lk.x_pages],
          ['Bluesky pages an account', lk.bluesky_pages],
          ['Failed lookups before it is set aside', lk.max_failures],
          ['Then looked at again after', `${lk.recheck_days} days`],
        ]} />
      </Card>

      <Card n={5} title="Account junk" lead="The step 2 checks again, over the account's own posts, plus: a posting flood, a brand account, one product with nothing first-hand. Dropped for good.">
        <Settings items={[
          ['Posts a day, over', j.max_posts_per_day],
          ['Posts needed to read a rate', j.rate_min_posts],
        ]} />
      </Card>

      <Card n={6} title="Enough to read" lead="Counts only: enough posts of its own, enough valid AI posts (its own post, inside the lookback, kept by every post rule), enough of them naming ONE industry in their own words (or a bio naming a job in it and fewer such posts), and an audience: an account is set aside when any one of these holds: few followers, few posts in all, or a median engagement (likes, replies, reposts and quotes over all its own posts read) at or under its platform's limit. No recheck is scheduled; a later search that finds it again looks at it fresh.">
        <Settings items={[
          ['Own posts, X', en.min_own_posts.x],
          ['Own posts, Bluesky', en.min_own_posts.bluesky],
          ['Valid AI posts', en.min_ai_posts],
          ['AI posts in its main industry, at least', en.min_industry_posts],
          ['…or with a job in that industry in its bio', en.role_industry_posts],
          ['Followers, at least (X / Bluesky)', `${en.audience.x.followers_under} / ${en.audience.bluesky.followers_under}`],
          ['Posts in all, at least (X / Bluesky)', `${en.audience.x.posts_under} / ${en.audience.bluesky.posts_under}`],
          ['Median engagement, over (X / Bluesky)', `${en.audience.x.engagement_at_most} / ${en.audience.bluesky.engagement_at_most}`],
          ['…for an account in one industry (X / Bluesky)', `${en.audience.x.industry_engagement_at_most} / ${en.audience.bluesky.industry_engagement_at_most}`],
          ['Skipped if found again within', `${lk.recheck_days} days`],
        ]} />
        <p className="dim iai-note">The industry check is not measured yet, so its set-asides go first on the audit list.
          A post names an industry only with two of its words, one near an AI word. A post about the AI business names
          none: one with a stock ticker ($ABC){en.ai_business.cashtags ? '' : ' (switched off)'}, or {en.ai_business.min_terms} or
          more of: {en.ai_business.terms.join(', ')}. An account with over {pct(en.ai_business.account_share)} such AI posts
          is labelled.</p>
        <p className="iai-note"><strong>The AI experts list</strong>{en.ai_experts.enabled ? '' : ' (switched off)'}: an account
          set aside here for one reason only, too few posts in one industry, goes to To review on the AI experts list (no
          industry) when it also clears this bar. Code decides it from reach and AI posts: no model reads it and it has no
          rating. A person verifies or rejects it as on the industry lists. Reach does not keep out engagement-bait, so read
          its posts first. The values were chosen on one kept-posts run per platform and are not measured yet.</p>
        <Settings items={[
          ['Followers, at least (X / Bluesky)', `${en.ai_experts.x.followers_at_least} / ${en.ai_experts.bluesky.followers_at_least}`],
          ['Median engagement, at least (X / Bluesky)', `${en.ai_experts.x.engagement_at_least} / ${en.ai_experts.bluesky.engagement_at_least}`],
          ['Valid AI posts, at least (X / Bluesky)', `${en.ai_experts.x.ai_posts_at_least} / ${en.ai_experts.bluesky.ai_posts_at_least}`],
          ['…and of its own posts, at least (X / Bluesky)', `${pct(en.ai_experts.x.ai_share_at_least)} / ${pct(en.ai_experts.bluesky.ai_share_at_least)}`],
          ['Selling posts, at most (X / Bluesky)', `${pct(en.ai_experts.x.selling_share_at_most)} / ${pct(en.ai_experts.bluesky.selling_share_at_most)}`],
          ['Unknown followers or engagement', 'meets nothing'],
        ]} />
      </Card>

      <Card n={7} title="The account model" lead={`${m.name} on OpenRouter${m.enabled ? '' : ' (switched off)'}. One call an account. It reads posts code chose and numbered, and answers with the numbers of its substantive AI posts (own use, experiments, tutorials, podcasts, analysis, research), each with its industry or general AI, the account's main industry, a category, whether its posts read as generated, and a reason. It copies no text and gives no rating: code rates the account from its answer.`}>
        <Settings items={[
          ['AI posts sent', m.ai_posts],
          ['Other posts sent, drawn at random', m.sample_posts],
          ['Reaches To review at', `${m.keep_min_rating} of 5`],
          ['Calls a run, most', m.max_calls],
          ['Spend a day, most', `$${m.daily_budget_usd}`],
          ['Provider asked first (its prompt cache is per provider)', m.provider.order.join(', ')],
          ['Providers never used', m.provider.ignore.join(', ') || 'none'],
          ['Asked again after an invalid answer, at most', `${m.max_asks} calls`],
          ['Rating held to 2 when it sells and its posts link to its own sites over', pct(m.self_promo_share)],
          [`Rating held to ${m.capped_max_rating} for the categories`, m.capped_categories.map((c) => CATEGORY_WORDS[c] || words(c)).join(', ')],
          [`Rating held to ${m.capped_max_rating} when its posts read as generated`, 'yes'],
          ['Main industry general AI: rated at most', `${m.general_max_rating} of 5`],
          ['Evidence kept', `${m.evidence_posts} openings, ${m.evidence_chars} characters each`],
          ['A low rating is looked at again once, after', `${lk.low_rating_recheck_days} days`],
        ]} />
        <div className="tablewrap"><table>
          <thead><tr><th>Rating</th><th>Listed posts in its main industry, at least</th><th>Of all it lists, at least</th></tr></thead>
          <tbody>
            {Object.entries(m.standards).sort((a, b) => b[0] - a[0]).map(([r, st]) => (
              <tr key={r}><td>{r}</td><td>{st.min_posts}</td><td>{st.min_share ? pct(st.min_share) : 'no share needed'}</td></tr>
            ))}
          </tbody>
        </table></div>
        <p className="dim iai-note">
          Code rates from the list: the highest rating whose row its listed posts in its main industry meet; none met
          is 2 (1 when nothing is listed and the category is other); then the caps above. An answer that breaks the
          answer's rules is stored as invalid, never corrected. Categories: {Object.keys(m.categories).map((c) => CATEGORY_WORDS[c] || words(c)).join(' · ')}.
        </p>
        <Collapse heading="What a substantive AI post is, as the model is told">
          <p className="iai-note" style={{ whiteSpace: 'pre-wrap' }}>{m.definition}</p>
        </Collapse>
        <Collapse heading="What each rating means">
          {Object.entries(m.rating_scale).sort((a, b) => b[0] - a[0]).map(([r, t]) => (
            <p key={r} className="iai-note"><strong>{r}</strong>: {t}</p>
          ))}
        </Collapse>
        <Collapse heading="The instructions sent with every account">
          <p className="iai-note" style={{ whiteSpace: 'pre-wrap' }}>{m.instructions}</p>
        </Collapse>
      </Card>

      <Card n={8} title="A person" lead="Every account on To review is verified or rejected by a person, who may file it under another industry. A rejected account is never looked up again.">
        <Settings items={[
          ['Audit list, set-asides drawn a run at each of junk, enough and model', d.audit.per_step],
          ['A queued account no search has seen is removed after', `${d.retention.candidate_days} days`],
          ['A set-aside keeps its counts for', `${d.retention.set_aside_days} days`],
        ]} />
      </Card>
    </div>
  )
}

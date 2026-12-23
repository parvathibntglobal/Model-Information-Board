import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { health, coveragePage, listModels, blogPosts, BoardUnreadable, recountNext } from '../api'
import { agoDays } from '../dates'
import { Badge, Notice, Reveal, Stat } from '../components/ui'
import UsagePanel from '../components/UsagePanel'
import BoardReview from '../components/BoardReview'
import DiscussedModels from '../components/DiscussedModels'
import HeldModelsPanel from '../components/HeldModelsPanel'
import KeywordsPanel from '../components/KeywordsPanel'
import PromptsPanel from '../components/PromptsPanel'
import SourcesPanel from '../components/SourcesPanel'
import StagesPanel from '../components/StagesPanel'
import RunsPanel from '../components/RunsPanel'
import DatabasePanel from '../components/DatabasePanel'
import SettingsPanel from '../components/SettingsPanel'
import FetchPanel from '../components/FetchPanel'
import ModelProposal from '../components/ModelProposal'
import SchedulerTabs from '../components/SchedulerTabs'
import { AiBenchmarksPanel, AiUpdatesPanel } from '../components/PublicSectionPanels'
import IndustryAiAdminPanel from '../components/IndustryAiAdminPanel'
import IndustryBlogsAdmin from '../components/IndustryBlogsAdmin'
import AccountDiscoveryPanel from '../components/AccountDiscoveryPanel'
import BlogsPanel from '../components/BlogsPanel'
import QuizPanel from '../components/QuizPanel'
import FeedSummaryPanel from '../components/FeedSummaryPanel'
import NewsEditionPanel from '../components/NewsEditionPanel'
import NewsReportsPanel from '../components/NewsReportsPanel'
import DiscussionsPanel from '../components/DiscussionsPanel'
import KitePulsePanel from '../kitepulse/admin/KitePulsePanel'
import OutreachPanel from '../kitepulse/admin/OutreachPanel'
import ThreadRadarPanel from '../kitepulse/admin/ThreadRadarPanel'
import { KITE_PULSE_OPEN } from '../kitepulse/shared/status'
import ReaderPanel from '../ytlane/ReaderPanel'
import { laneConfigured } from '../ytlane/api'
import { FEED_TABS, LaneBrowser } from '../ytlane/LaneAdmin'
import BrowserTodo from '../ytlane/Todo'
import FeedPicks from '../ytlane/FeedPicks'
import PlatformPage from '../ytlane/Platform'
import { IconAlert, IconArrow, IconClock, IconFilter, IconGauge, IconGrid, IconHeart, IconLayers, IconSearch } from '../components/Icons'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import { kindChips } from '../kinds'

/**
 * Operations. `/health` needs nothing; the database-backed surfaces are each
 * allowed to be unreadable on their own, so one missing page does not blank the
 * others.
 */
function useSurface(fn, deps = []) {
  // `done` and `status` so a reader can tell "still asking" and "not signed
  // in" (401/403) apart from "the database did not answer".
  const [state, setState] = useState({ data: null, err: null, unreadable: null, done: false, status: null })
  useEffect(() => {
    let alive = true
    fn()
      .then((d) => alive && setState({ data: d, err: null, unreadable: null, done: true, status: 200 }))
      .catch((e) => alive && setState({
        data: null,
        err: e instanceof BoardUnreadable ? null : e.message,
        unreadable: e instanceof BoardUnreadable ? e.message : null,
        done: true,
        status: e?.status ?? null,
      }))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return state
}

/**
 * Collect evidence — the tracked models, each with a Fetch button and its
 * fetch-log history. Sweeping a model runs its evidence pipeline on demand and
 * appends new rows; the per-model history is served from the stored run logs.
 */
/** "today", "1 day ago", "12 days ago" by UTC calendar day (web/src/dates.js) -
 * the full time is on hover. */
const agoShort = (iso) => agoDays(iso) || ''

/* The Type filter's chips come from `web/src/kinds.js`, as on the Models page:
 * built from the kinds present, so a new kind gets a chip (#612 review). */

function CollectEvidence() {
  const [models, setModels] = useState(null)
  const [err, setErr] = useState(null)
  const [kind, setKind] = useState('all')

  useEffect(() => {
    let alive = true
    listModels()
      .then((d) => alive && setModels(d.models || []))
      .catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [])

  // LAST FETCHED, PER ROW: `m.last_fetch.succeeded.at`, which the roster
  // carries from judge/fetch_history.py - the same rule and log as a model
  // page (2026-11-11). It used to be worked out here from the newest 300 runs,
  // so the two pages could disagree and an older last fetch showed no date.
  // No successful fetch, or a log that could not be read, shows no date
  // rather than "never" (rule 4).
  const lastOk = (m) => m.last_fetch?.succeeded?.at || null

  return (
    // A CARD LIKE EVERY OTHER SECTION. It was bare text on the page
    // background, the one section with no frame and no header strip.
    <section className="card card-flush">
      <div className="card-head">
        <div className="row" style={{ gap: 8 }}>
          <IconGrid width={14} height={14} style={{ color: 'var(--text-3)' }} />
          <span className="label">Collect evidence — sweep a model on demand</span>
        </div>
        {models && <span className="label">{models.length} tracked</span>}
      </div>
      <div className="card-intro">
        <p className="dim" style={{ fontSize: 'var(--fs-xs)', maxWidth: '78ch', margin: 0, lineHeight: 1.6 }}>
          Each fetch runs a fresh harvest through the evidence pipeline and appends new rows.
          The fetch log and every past run are kept per model.
        </p>
      </div>
      <div className="card-body stack stack-3">
      {err && <Notice icon={<IconAlert />}>{err}</Notice>}
      {!models && !err && <div className="skel" style={{ height: 120 }} />}

      {/* AT THE TOP, AS CHIPS, because these are what you come to this section
          to do that is not "run a fetch" - and below thirteen model folds they
          were somewhere you had to scroll to find. Each opens in place; neither
          add nor stop-tracking acts on one click. */}
      {models && (
        <div style={{ borderBottom: '1px solid var(--border-soft)',
                      paddingBottom: 'var(--s3)' }}>
          <ModelProposal models={models} />
        </div>
      )}
      {models && models.length === 0 && (
        <p className="dim" style={{ fontSize: 'var(--fs-sm)' }}>No models tracked yet.</p>
      )}
      {models && models.length > 0 && (() => {
        // COUNTS OVER THE WHOLE TRACKED LIST, so a chip says how many of that
        // kind are tracked, whichever chip is on.
        const counts = {}
        for (const m of models) counts[m.tracked_kind] = (counts[m.tracked_kind] || 0) + 1
        return (
          <div className="row" role="group" aria-label="Filter by type" style={{ gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <span className="label">Type</span>
            <button type="button" className={`chip${kind === 'all' ? ' chip-on' : ''}`}
                    aria-pressed={kind === 'all'} onClick={() => setKind('all')}>
              All {models.length}
            </button>
            {kindChips(counts).map(([k, label]) => (
              <button key={k} type="button" className={`chip${kind === k ? ' chip-on' : ''}`}
                      aria-pressed={kind === k} onClick={() => setKind(k)}>
                {label} {counts[k]}
              </button>
            ))}
          </div>
        )
      })()}
      {/* ONE FOLD PER MODEL. Each row carries a whole FetchPanel - the button,
          the live stage list and the run history - so with more than a couple
          of models the page becomes a column of panels and the one you came to
          run is somewhere in it. Folded, the list is a list again.

          NOT folded into a single "Models" panel: the thing a reader is
          choosing between IS the models, so each needs to stay individually
          visible and individually clickable.

          Native <details>, same as the FAQ and the other folds: the panels
          stay in the DOM whether or not they are open. */}
      {models && models.filter((m) => kind === 'all' || m.tracked_kind === kind).map((m) => (
        <details key={m.model_version_id} className="disc disc-row">
          <summary>
            {/* ⚠ THE PROVIDER'S ID ON THE LINE, NOT OURS. This printed
                `mv_b3508133423993d7` beside every name - an internal database
                key, shown to a reader who cannot look it up, check it against
                the provider, or use it anywhere. The compare page already
                carries this rule and a test enforces it there; the admin list
                was the surface still doing it.

                `canonical_id` is the same model in the form the provider
                writes it, and the roster has returned it all along. */}
            {m.display_name || m.canonical_id || m.model_version_id}
            {m.canonical_id && <span className="n">{m.canonical_id}</span>}
            {/* The provider tag is gone: the name already starts with it
                ("Anthropic: Claude Fable 5.1"), so it said the same thing twice. */}
            {lastOk(m) && (
              <span className="disc-when" title={lastOk(m)}>
                fetched {agoShort(lastOk(m))}
              </span>
            )}
          </summary>
          <div className="disc-body stack stack-2">
            {/* ⚠ KEPT, AND MOVED INSIDE THE FOLD. Somebody debugging a run
                does need the internal key - it is what `board_entry` and
                `claim` are joined on. What it does not need is a place on the
                scan line, where it competes with the name for the eye and
                cannot be acted on. Open the row and it is here. */}
            <span className="dim mono" style={{ fontSize: 10 }}>
              {m.model_version_id}
            </span>
            <FetchPanel modelVersionId={m.model_version_id} />
          </div>
        </details>
      ))}
      </div>
    </section>
  )
}

/**
 * THE SECTIONS, AND THE NAV IS BUILT FROM THIS RATHER THAN BESIDE IT.
 *
 * One list, so a section cannot appear in the nav and not render, or render
 * with a heading that disagrees with the one you clicked. Adding a fifth panel
 * is one entry here.
 *
 * `id` GOES IN THE URL and is therefore permanent: `?s=board` is a link
 * somebody can send. Renaming one silently breaks saved links, which is why
 * these are short slugs and not the titles.
 */
// ONE ICON PER GROUP, the same ones the section headers use.
const GROUP_ICONS = {
  Health: IconHeart, Evidence: IconFilter, 'Board & content': IconGrid, Operations: IconClock,
  SEO: IconSearch, Outreach: IconArrow, Articles: IconGrid,
  'Waiting on you': IconClock, Platforms: IconLayers, Shared: IconGauge,
}

const SECTIONS = [
  // THE ORDER IS THE ONE ASKED FOR, top to bottom, ruled 2026-10-05 by
  // @parvathibntglobal. `group` labels the run of sections that starts there;
  // `wired: false` marks a section that is layout only. None is, since Blogs
  // and Scheduler were wired on 2026-10-06.
  {
    id: 'service',
    group: 'Health',
    title: 'Service',
    blurb: 'Is the board up, and can it read the database',
    render: (ctx) => <ServicePanel hp={ctx.hp} cov={ctx.cov} />,
  },
  {
    id: 'usage',
    title: 'API usage — our cap',
    blurb: 'What we are spending, against the limits we set',
    render: () => <UsagePanel />,
  },
  {
    id: 'sources',
    group: 'Evidence',
    title: 'Sources',
    blurb: 'Where evidence comes from, and how each is reached',
    render: () => <SourcesPanel />,
  },
  {
    id: 'keywords',
    title: 'Keywords',
    blurb: 'What each platform is actually sent, per model',
    render: () => <KeywordsPanel />,
  },
  {
    id: 'pipeline',
    title: 'Evidence stages',
    blurb: 'What each stage of a fetch actually does',
    render: () => <StagesPanel />,
  },
  {
    id: 'models',
    group: 'Board & content',
    title: 'Models',
    blurb: 'Sweep a model on demand, add one, or stop tracking one',
    render: () => (
      <div className="stack stack-4">
        <CollectEvidence />
        {/* ⚠ BELOW THE TRACKED LIST, AND THE ORDER IS THE POINT. (Two cards
            now, so the rule that separated them went.) This
            section is "the models we watch"; the panel underneath is
            everything the board learned about models we did not. A reader
            who has just scrolled thirteen folds is exactly the reader who
            should see that 66 more have evidence. */}
        <DiscussedModels />
        {/* #602: claims about models with no registry row, held by name. */}
        <HeldModelsPanel />
      </div>
    ),
  },
  {
    id: 'board',
    title: 'Board sections',
    blurb: 'Discovered by the classifier, and already live',
    render: () => (
      <div className="stack stack-4">
        <BoardReview />
        {/* ⚠ `DiscussedModels` WAS MOUNTED HERE TOO AND IS NOT ANY MORE.
            The argument for both was that the question belongs to neither
            section — the review shows which AXES the board discovered, that
            panel shows which MODELS it discovered them about.

            What that argument left out is that they are the SAME LIST under
            two headings, one screen apart, with the same counts. A reader who
            meets `64 of 78 models with evidence` twice does not think "two
            views of one fact"; they think one of the two is stale, and then
            they check. Saying it once in the section that owns the models is
            the cheaper answer, and the review still links out to it. */}
      </div>
    ),
  },
  // ⚠ THERE IS NO 'Capability candidates' SECTION, AND ITS ABSENCE IS A
  //   DECISION RATHER THAN THE OVERSIGHT IT LOOKS LIKE. `capability_key` is
  //   the CLOSED twelve from the first plan, where discovering capabilities
  //   was its own surface. The board replaced that: discovery now happens in
  //   `board_entries`, whose vocabulary is open and needs no ruling, and
  //   `schema.py` itself calls the closed path "an older scoring path and is
  //   NOT what the board displays".
  //
  //   So capabilities get no privilege the other two sections lack. Board
  //   sections above is the whole review surface. Ruled 2026-09-24 by
  //   @parvathibntglobal, after measuring that 24 of the 53 keys e5.5
  //   proposed ALREADY EXIST as a board slug — one observation, written
  //   into two vocabularies, only one of which anybody reads.
  //
  //   What still writes to `capability_candidate` is upstream of this file:
  //   the `proposed_capabilities` prompt field and the endpoint behind it.
  //   Both are shared code mid-batch, so they are raised on #434 rather
  //   than deleted from this side.
  // THE TWO PUBLIC SECTIONS (2026-11-02): what each public page holds now.
  // Scores are edited on the Benchmarks page and headlines in Manage; these
  // only say where things stand and link there.
  {
    id: 'ai-benchmarks',
    title: 'AI benchmarks',
    blurb: 'The public benchmarks page: what it shows, and what is held back',
    render: () => <AiBenchmarksPanel />,
  },
  {
    id: 'ai-updates',
    title: 'AI updates',
    blurb: 'The public updates page: decisions, the home page and the timing',
    render: () => <AiUpdatesPanel />,
  },
  // AI WATCH (2026-11-25): the AI Watch pipeline's own section, as its page is its own.
  {
    id: 'ai-watch',
    title: 'AI Watch',
    blurb: 'The AI Watch pipeline’s data: its switch, runs and requests against its caps, posts waiting',
    render: () => <IndustryAiAdminPanel />,
  },
  // ACCOUNT DISCOVERY (PROPOSED, 2026-12-10, feat/iai-account-discovery): keyword
  // searches find genuine accounts with real posts; a person verifies each (2026-12-11).
  {
    id: 'account-discovery',
    title: 'Account discovery',
    blurb: 'Discovery runs, their logs and what was set aside by step and reason; the accounts are verified on Discovered accounts (proposed)',
    render: () => <AccountDiscoveryPanel />,
  },
  {
    id: 'blogs',
    title: 'Blogs',
    blurb: 'Drafts from the evidence, waiting for approval',
    render: () => <BlogsPanel />,
  },
  {
    // 2026-12-01 (PROPOSED, feat/industry-blogs): stories for Blogs -> AI in
    // industries, written by hand for now, approved here one by one.
    id: 'industry-blogs',
    title: 'AI in industries blogs',
    blurb: 'Stories on AI in one industry each, for Blogs → AI in industries: approve them, see each industry\'s stories and how they are written',
    render: () => <IndustryBlogsAdmin />,
  },
  {
    id: 'quiz',
    title: 'Quiz',
    blurb: 'General questions for the daily quiz, drafted by a model and approved here',
    render: () => <QuizPanel />,
  },
  {
    id: 'feed-summaries',
    title: 'Feed summaries',
    blurb: 'Each model’s evidence summary, drafted by a model and approved here (proposed)',
    render: () => <FeedSummaryPanel />,
  },
  {
    id: 'news-edition',
    title: 'News edition',
    blurb: 'The editor’s daily edition of the public News page, checked by code and approved here item by item (proposed)',
    render: () => <NewsEditionPanel />,
  },
  {
    id: 'news-reports',
    title: 'News analysis',
    blurb: 'Analysis for the News page’s first column, written from the board’s data with its pictures, checked by code and approved here one by one (proposed)',
    render: () => <NewsReportsPanel />,
  },
  {
    // A PAGE, NOT A PANEL (2026-11-17): eleven platforms with six tabs each
    // need the width a panel does not have, as Blogs' logs did. Its rows are
    // cw_* tables in the board's database (judge/content_workspace/).
    id: 'content-workspace',
    title: 'Content workspace',
    blurb: 'Write and check posts for each social platform',
    href: '/admin/content',
  },
  {
    id: 'discussions',
    title: 'Discussions',
    blurb: 'Readers’ posts from the Discussions page, held for review',
    render: () => <DiscussionsPanel />,
  },
  {
    id: 'prompts',
    title: 'Prompts',
    blurb: 'Every prompt we send a model, composed not copied',
    render: () => <PromptsPanel />,
  },
  {
    id: 'scheduler',
    group: 'Operations',
    title: 'Scheduler',
    blurb: 'Scheduled jobs: model fetches, benchmarks and the AI updates feeds',
    // ONE TAB PER JOB (2026-11-02): the nightly fetches as before, then
    // AI benchmarks' own run and the registry poll that feeds AI updates.
    render: () => <SchedulerTabs />,
  },
  {
    id: 'runs',
    title: 'Runs',
    blurb: 'Every fetch, across machines — and whether it finished',
    render: () => <RunsPanel />,
  },
  {
    id: 'database',
    title: 'Database',
    blurb: 'Which database, what is in it, and whether the schema matches',
    render: () => <DatabasePanel />,
  },
  {
    id: 'settings',
    title: 'Settings',
    blurb: 'Account, stack, running commit and every operational cap',
    render: () => <SettingsPanel />,
  },
]

// KITE PULSE'S OWN ADMIN: another product's website, sharing none of the
// evidence pipeline. SEO only today; its next section is one entry here.
const KITE_SECTIONS = [
  {
    id: 'kite-pulse',
    group: 'SEO',
    title: 'Kite SEO',
    blurb: 'Pages, keywords and AI-answer tracking',
    render: () => <KitePulsePanel />,
  },
  {
    // A PAGE, NOT A PANEL: `href` opens the site at /kite-pulse in this window,
    // as the header link it replaced did. A new browser tab would ask for
    // sign-in again.
    id: 'kite-site',
    title: 'Site preview',
    blurb: 'Open the Kite Pulse website',
    href: '/kite-pulse',
  },
  {
    // Threads the outreach Finders saved, from outreach's own database
    // (web/src/kitepulse/outreach/). Skip, or answer by hand and record it.
    id: 'kite-outreach',
    group: 'Outreach',
    title: 'Outreach',
    blurb: 'Threads to answer by hand, with disclosure',
    render: () => <OutreachPanel />,
  },
  {
    // Read-only: the review.json each thread_radar/run.py run wrote under
    // var/thread-radar/. No database; nothing is stored or posted.
    id: 'kite-thread-radar',
    group: 'Outreach',
    title: 'Thread Radar',
    blurb: 'Threads a Thread Radar run kept, by run',
    render: () => <ThreadRadarPanel />,
  },
]

// THE YOUTUBE LANE (youtube_lane/, its own API and database): articles written
// from long-form YouTube videos. Read from the lane's API through the dev
// server's /yt-lane proxy (web/vite.config.js), or on the deployed board from the
// board's copy (/admin/lane/*); nothing here writes.
//
// BROWSER SOURCES (renamed from "YouTube lane", anooj 2026-12-15): opens on To do,
// everything that waits on a person (ytlane/Todo.jsx); then one entry a platform,
// each with the same five stages (ytlane/Platform.jsx), so no platform reads as
// the main one; then what the platforms share.
//
// OLD LINKS KEEP WORKING: the section ids are the old ones (`yt-dashboard` is
// YouTube, `yt-feed-x` is X), and `yt-videos`, `yt-channels` and `yt-articles` are
// `hidden` sections that open YouTube at the stage they became, with YouTube
// lit in the nav (`parent`).
const PLATFORM_BLURB = 'Collect, select, accounts, keywords, output'
const YT_SECTIONS = [
  {
    id: 'bs-todo',
    group: 'Waiting on you',
    title: 'To do',
    blurb: 'Every item that waits on a person, the platforms taking turns: read it, decide it',
    render: () => <BrowserTodo />,
  },
  {
    // THE LATEST DISCUSSIONS (2026-12-21, PROPOSED, feat/public-discussions):
    // pick the feeds' posts that go on /ai-discussions, strike or withdraw them.
    id: 'bs-feed-picks',
    group: 'Waiting on you',
    title: 'Feed picks',
    blurb: 'Pick up to the day\'s limit of the feeds\' selected posts for What\'s being discussed',
    render: () => <FeedPicks />,
  },
  {
    id: 'yt-dashboard',
    group: 'Platforms',
    title: 'YouTube',
    blurb: PLATFORM_BLURB,
    render: () => <PlatformPage platform="youtube" />,
  },
  ...FEED_TABS.map(([platform, title]) => ({
    id: `yt-feed-${platform}`,
    title,
    blurb: platform === 'medium' ? `${PLATFORM_BLURB} · paused since 10 Dec` : PLATFORM_BLURB,
    render: () => <PlatformPage platform={platform} />,
  })),
  {
    id: 'yt-browser',
    group: 'Shared',
    title: 'Browser control',
    blurb: 'One browser for every platform: who holds it, which platform is paused, every run',
    render: () => <LaneBrowser />,
  },
  // The Reader reads the lane's readers' API itself, so it exists only where the
  // lane does; on the deployed board approved articles are on Blogs -> Videos.
  ...(laneConfigured ? [{
    id: 'yt-reader',
    title: 'Reader',
    blurb: 'Approved YouTube articles as readers see them',
    render: () => <ReaderPanel />,
  }] : []),
  ...[['yt-videos', 'select'], ['yt-channels', 'accounts'], ['yt-articles', 'output']].map(([id, stage]) => ({
    id,
    hidden: true,
    parent: 'yt-dashboard',
    title: 'YouTube',
    blurb: PLATFORM_BLURB,
    render: () => <PlatformPage platform="youtube" stage={stage} />,
  })),
]

/**
 * PROJECTS (2026-10-23): the admin runs separate products, and opening it shows
 * them. Each has its own sections; `?p=` names the project in the URL, `?s=`
 * the section within it.
 *
 * SECTION IDS STAY UNIQUE ACROSS PROJECTS, and that is what keeps old links
 * working: `?s=board`, `?s=blogs` or `?s=kite-pulse` with no `?p=` opens the
 * project that section belongs to (`projectOf`), so a link somebody sent
 * before projects existed still lands where it pointed.
 */
const PROJECTS = [
  {
    id: 'mib',
    name: 'Model Information Board',
    blurb: 'Evidence, the board and its content, operations and settings',
    sections: SECTIONS,
  },
  {
    id: 'kite-pulse',
    name: 'Kite Pulse',
    blurb: 'Kite Pulse SEO and outreach: pages, keywords, AI-answer tracking and threads to answer',
    sections: KITE_SECTIONS,
    // LOCKED while its team works inside it (kitepulse/shared/status.js): the card
    // shows and cannot be opened, and no URL reaches its sections.
    locked: !KITE_PULSE_OPEN,
  },
  // THE SHARED SPACE FOR YOUTUBE AND THE BROWSER FEEDS. Where the lane runs (the
  // dev server, YT_LANE_URL set) its sections read the lane's own API; on the
  // deployed board, which never reaches the lane (CLAUDE.md, sixth exception),
  // they read the board's copy that scripts/sync_lane_admin.py writes on the
  // lane's machine (2026-12-14, PROPOSED; judge/lane_admin_copy.py), and each says
  // when that copy was read. Named "Browser sources" since 2026-12-15 (anooj);
  // `?p=youtube-lane`, the old id, still opens it (`aliases`).
  {
    id: 'browser-sources',
    aliases: ['youtube-lane'],
    name: 'Browser sources',
    blurb: 'YouTube, X, Reddit, GitHub, daily.dev and Substack: what waits on you, then each platform from collection to output',
    sections: YT_SECTIONS,
  },
]

const OPENABLE = PROJECTS.filter((pr) => !pr.locked)
const projectOf = (sectionId) => OPENABLE.find((pr) => pr.sections.some((x) => x.id === sectionId))

/** `/health` plus whether the database answered. Needs no database itself. */
function ServicePanel({ hp, cov }) {
  return (
    <section className="card">
      <div className="row-between" style={{ marginBottom: 'var(--s3)' }}>
        <div className="row" style={{ gap: 8 }}>
          <IconHeart width={14} height={14} style={{ color: 'var(--text-3)' }} />
          <span className="label">Service</span>
        </div>
        {hp.data
          ? <Badge tone="pass">{hp.data.status}</Badge>
          : <Badge tone="fail">unreachable</Badge>}
      </div>
      {hp.err && <Notice icon={<IconAlert />}>{hp.err}</Notice>}
      {hp.data && (
        <div className="grid g2">
          {/* `capabilities_loaded` REMOVED — and the comment lives INSIDE
              the div because `{cond && ( ... )}` takes ONE child, so a
              comment beside the element is a second one and the build
              refuses it.

              It counted the ratified twelve: the closed vocabulary feeding
              the legacy cell score, not the board's sections, which are
              discovered from the evidence and unbounded. On a health panel
              it read as "the board tracks 12 things", which is the one
              thing it does not mean. `/health` still returns the figure;
              nothing renders it as health. */}
          <Stat n={hp.data.environment} l="environment" />
          {/* ⚠ "no" ONLY WHEN THE DATABASE FAILED. A 401 is the sign-in
              expiring, and it read as "database readable: no" while the
              database answered fine (seen 2026-10-05). Loading is not "no"
              either. */}
          <Stat
            n={cov.data ? 'yes' : !cov.done ? '…' : (cov.status === 401 || cov.status === 403) ? 'not checked' : 'no'}
            l={cov.done && (cov.status === 401 || cov.status === 403)
              ? 'database — sign in again to check'
              : 'database readable'}
          />
        </div>
      )}
    </section>
  )
}

export default function Admin() {
  useHead(PRIVATE.admin)
  const hp = useSurface(health)
  const cov = useSurface(coveragePage)

  // THE SELECTION LIVES IN THE URL, not in useState. An operations page is
  // something people link each other to — "the board review is showing 40
  // unruled" is worth sending — and a refresh mid-incident should not drop you
  // back to the first tab. An unknown or absent `s` falls back to the first
  // section rather than rendering nothing.
  const [params, setParams] = useSearchParams()
  const [recounts, setRecounts] = useState(0)
  const wanted = params.get('s')
  // No project named and no section that belongs to one: the project list.
  const project = OPENABLE.find((pr) => pr.id === params.get('p') || pr.aliases?.includes(params.get('p')))
    || (wanted && projectOf(wanted)) || null
  const sections = project ? project.sections : []
  // A section with `href` is a link out and has nothing to render here.
  const active = project ? (sections.find((x) => x.id === wanted && !x.href) || sections[0]) : null
  const navigate = useNavigate()

  // A LINK TO A LOW SECTION OPENS WITH ITS NAV ITEM IN VIEW. The nav scrolls
  // inside its own pane, so `?s=settings` would otherwise select an item the
  // reader cannot see. `nearest` moves nothing when it is already visible.
  const nav = useRef(null)
  useEffect(() => {
    nav.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [active?.id])

  // BLOG DRAFTS WAITING FOR A DECISION, counted beside "Blogs" in the nav so
  // they do not sit unnoticed. Stored drafts still pending review, plus draft
  // files on that machine not yet stored. Re-read whenever the section changes,
  // so approving in Admin -> Blogs and moving on updates the count. Unknown
  // (null) when the store cannot be read - shown as nothing, never as 0.
  // Also re-read the moment Admin -> Blogs saves a decision or stores drafts
  // (it fires `admin:blogs-changed`), so the count never lags the list.
  const [blogWaiting, setBlogWaiting] = useState(null)
  useEffect(() => {
    let alive = true
    const read = () => blogPosts('all')
      .then((d) => {
        if (!alive || d?.reason) return
        const pending = (d?.posts || []).filter((p) => p.review === 'pending').length
        setBlogWaiting({ pending, unstored: (d?.unstored || []).length })
      })
      .catch(() => {})
    read()
    window.addEventListener('admin:blogs-changed', read)
    return () => { alive = false; window.removeEventListener('admin:blogs-changed', read) }
  }, [active?.id])

  if (!project) {
    return (
      <div className="shell section-tight stack stack-4 adm-page">
        <div className="stack stack-1">
          <span className="eyebrow">Operations</span>
          <h1 style={{ fontSize: 'var(--fs-display)' }}>Projects</h1>
          <p className="muted">Each project has its own admin. Pick one.</p>
        </div>
        <div className="adm-projects">
          {PROJECTS.map((pr) => pr.locked ? (
            <div key={pr.id} className="card adm-project adm-project-locked" aria-disabled="true">
              <span className="adm-project-name">{pr.name}</span>
              <span className="muted">{pr.blurb}</span>
              <span className="adm-project-meta">In progress: not open yet</span>
            </div>
          ) : (
            // PUSH, NOT REPLACE: from a project, Back returns to this list.
            <button key={pr.id} type="button" className="card adm-project"
                    onClick={() => setParams({ p: pr.id })}>
              <span className="adm-project-name">{pr.name}</span>
              <span className="muted">{pr.blurb}</span>
              <span className="adm-project-meta">
                {(() => {
                  const shown = pr.sections.filter((sec) => !sec.hidden).length
                  return `${shown} ${shown === 1 ? 'section' : 'sections'}`
                })()}
                <IconArrow width={14} height={14} />
              </span>
            </button>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="shell section-tight stack stack-4 adm-page">
      <div className="stack stack-1">
        <nav className="tc-trail label" aria-label="Breadcrumb">
          <Link to="/admin">Projects</Link> <span aria-hidden="true">/</span> {project.name}
        </nav>
        <h1 style={{ fontSize: 'var(--fs-display)' }}>{project.name}</h1>
        <p className="muted">
          {/* The board's claim, not every project's: Kite Pulse reads its keyword sheet. */}
          {project.id === 'mib' && 'Read straight off the backend. Nothing on this page is synthesised.'}
        </p>
      </div>

      <div className="adm">
        {/* A real <nav> with real <button>s: each is tabbable and reachable by
            a screen reader, and `aria-current` is what announces which one you
            are on. A div with an onClick would look identical and be none of
            those things. */}
        <nav className="adm-nav" aria-label="Operations sections" ref={nav}>
          {/* EACH GROUP IS ONE BLOCK: a labelled header with its icon, and its
              sections under it on a guide line, so what belongs to what is
              visible. A group label opens each run of SECTIONS - it only names
              the order there, it never moves a section. */}
          {/* A `hidden` section is an old link's target: reachable by its id, not listed. */}
          {sections.filter((sec) => !sec.hidden).reduce((runs, sec) => {
            if (sec.group || !runs.length) runs.push({ group: sec.group, items: [] })
            runs[runs.length - 1].items.push(sec)
            return runs
          }, []).map(({ group, items }) => {
            const Icon = GROUP_ICONS[group]
            return (
              <div key={group} className="adm-nav-g" role="group" aria-label={group}>
                <span className="adm-nav-group" aria-hidden="true">
                  {Icon && <Icon width={13} height={13} />}
                  {group}
                  <span className="n">{items.length}</span>
                </span>
                {items.map((sec) => (
                <button
                  key={sec.id}
                  type="button"
                  aria-current={sec.id === active.id || sec.id === active.parent ? 'page' : undefined}
                  onClick={() => sec.href ? navigate(sec.href) : setParams(
                    sec.id === sections[0].id ? { p: project.id } : { p: project.id, s: sec.id },
                    // REPLACE, NOT PUSH. Switching panels is not navigation a
                    // reader wants to walk back through — Back should leave the
                    // admin page, not step through four tabs they clicked.
                    { replace: true },
                  )}
                >
                  <span className="t">
                    {sec.title}
                    {sec.wired === false && <span className="adm-nav-tag">not wired</span>}
                    {sec.id === 'blogs' && blogWaiting && blogWaiting.pending + blogWaiting.unstored > 0 && (
                      <span className="adm-nav-count"
                            title={`${blogWaiting.pending} stored draft(s) pending review, ${blogWaiting.unstored} draft file(s) not yet stored`}>
                        {blogWaiting.pending + blogWaiting.unstored} to review
                      </span>
                    )}
                  </span>
                  <span className="d">{sec.blurb}</span>
                </button>
                ))}
              </div>
            )
          })}
        </nav>

        {/* ONE SECTION MOUNTED AT A TIME, which is the point and also the cost.
            Each panel polls or fetches on mount, so switching away and back
            re-fetches — that is correct for an ops page (a stale reading is
            worse than a spinner) and it is why `UsagePanel`'s 15s poll no
            longer runs while you are reading the board review.

            `key` on the wrapper so React remounts rather than reconciling two
            different panels into one another's state. */}
        <div className="adm-body" key={`${active.id}:${recounts}`}>
          {/* KEPT FOR A SHORT WHILE (2026-11-25, judge/admin_cache.py): the
              backend keeps each section's answer briefly, so switching back is
              instant. Any change made here clears it; Refresh works the open
              section out afresh. */}
          <div className="adm-kept">
            <span className="dim">Sections open from a copy kept for a short while. Anything changed here shows at
              once; a run or fetch shows within a few minutes, or on Refresh.</span>
            <button type="button" className="btn btn-ghost adm-kept-btn"
                    onClick={() => { recountNext(); setRecounts((n) => n + 1) }}>
              ↻ Refresh this section
            </button>
          </div>
          <Reveal>{active.render({ hp, cov })}</Reveal>
        </div>
      </div>
    </div>
  )
}

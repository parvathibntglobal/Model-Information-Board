import { Routes, Route, Navigate, useLocation, useParams } from 'react-router-dom'
import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import Landing from './routes/Landing'
import { getSession, signOut } from './auth'
import NotFound from './components/NotFound'
import { isDesignPage } from './design/pages'

/**
 * ROUTE-LEVEL CODE SPLITTING (SEO item 10, 2026-10-09). The whole app was one
 * 544.6 kB script (159.3 kB gzipped) that every visitor downloaded before the
 * first paint - the admin console included, which a reader never opens. The
 * front door stays in the first download: the shell and Landing. Every
 * other page is its own chunk, fetched when it is first visited.
 *
 * A DEPLOY REPLACES THE CHUNKS. A tab opened before it still names the old
 * files, so the import fails; this reloads ONCE to pick up the new build
 * instead of rendering nothing. The flag stops a loop: if the reload does not
 * fix it, the error is thrown and shows (rule 12), never swallowed.
 */
/** An address that moved: forwards to the new one, keeping its query, so a
 *  shared search (`?model=...`) still opens as it was sent. */
function MovedTo({ path }) {
  const { search } = useLocation()
  return <Navigate to={path + search} replace />
}

/** /ai-in-industries/<key> -> that industry on AI Watch's Mentions tab (the old
 *  domain pages were removed on 2026-12-15; #763 review, point 5). */
function IndustryMoved() {
  const { key } = useParams()
  return <Navigate to={`/ai-watch?tab=mentions&domain=${encodeURIComponent(key || '')}`} replace />
}

/** /catalog, /catalog/new, /catalog/model/<id> -> /ai-models, /ai-models/latest, /ai-models/<id>. */
function CatalogMoved() {
  const rest = (useParams()['*'] || '').replace(/^model\//, '').replace(/^new$/, 'latest')
  return <MovedTo path={rest ? `/ai-models/${rest}` : '/ai-models'} />
}

function page(load) {
  return lazy(() => load().catch((err) => {
    let reloaded = false
    try { reloaded = sessionStorage.getItem('chunk-reload') === '1' } catch { /* storage blocked */ }
    if (!reloaded) {
      try { sessionStorage.setItem('chunk-reload', '1') } catch { /* storage blocked */ }
      window.location.reload()
      return new Promise(() => {})
    }
    throw err
  }).then((mod) => {
    try { sessionStorage.removeItem('chunk-reload') } catch { /* storage blocked */ }
    return mod
  }))
}

// LOGIN LEFT THE FIRST DOWNLOAD (2026-10-21): every public visitor fetched the
// sign-in page and its two animations (AuraField, OrbitHub) and none of them
// uses it. A team member waits one small request on /login instead.
const Login = page(() => import('./routes/Login'))
const Board = page(() => import('./routes/Board'))
const Blogs = page(() => import('./routes/Blogs'))
const Glossary = page(() => import('./routes/Glossary'))
const Methodology = page(() => import('./routes/Methodology'))
const ModelPicker = page(() => import('./routes/ModelPicker'))
const ReviewsMoved = page(() => import('./routes/ReviewsMoved'))
const Assistants = page(() => import('./routes/Assistants'))
const Catalog = page(() => import('./routes/Catalog'))
const Evidence = page(() => import('./routes/Evidence'))
const Discussions = page(() => import('./routes/Discussions'))
const Benchmarks = page(() => import('./routes/Benchmarks'))
const ModelDetail = page(() => import('./routes/ModelDetail'))
const Models = page(() => import('./routes/Models'))
const Compare = page(() => import('./routes/Compare'))
const TokenCounter = page(() => import('./routes/TokenCounter'))
const VramCalculator = page(() => import('./routes/VramCalculator'))
const BenchmarkCharts = page(() => import('./routes/BenchmarkCharts'))
const ModelFinder = page(() => import('./routes/ModelFinder'))
const Admin = page(() => import('./routes/Admin'))
const BlogLogs = page(() => import('./routes/BlogLogs'))
const ContentWorkspace = page(() => import('./routes/ContentWorkspace'))
const Keywords = page(() => import('./routes/Keywords'))
const PriceChanges = page(() => import('./routes/PriceChanges'))
const AIWatch = page(() => import('./routes/AIWatch'))
const DiscoveredAccounts = page(() => import('./routes/DiscoveredAccounts'))
const News = page(() => import('./routes/News'))
const NewsStory = page(() => import('./routes/NewsStory'))
const Updates = page(() => import('./routes/Updates'))
const AiUpdates = page(() => import('./routes/AiUpdates'))
const NewsHub = page(() => import('./routes/NewsHub'))
const NewsStoryGroup = page(() => import('./routes/NewsStoryGroup'))
const NewsReport = page(() => import('./routes/NewsReport'))
const ModelsHub = page(() => import('./routes/ModelsHub'))
const CommunityTrends = page(() => import('./routes/CommunityTrends'))
const FeedDiscussions = page(() => import('./routes/FeedDiscussions'))
const KitePulse = page(() => import('./kitepulse/site-preview/KitePulseSite'))
const ClaudeCodeForTeams = page(() => import('./routes/ClaudeCodeForTeams'))
const CodexForTeams = page(() => import('./routes/CodexForTeams'))
// THE DESIGN LIBRARY'S FRAME (2026-12-11): masthead, footer and the library's
// CSS. Since 2026-12-14 (anooj) every page wears its masthead and footer; the
// pages design/pages.js names wear the library inside as well (`design`).
const DesignShell = page(() => import('./design/Shell'))

/**
 * The page's frame. `chrome` off (sign-in, Kite Pulse): the board's own <main>
 * and nothing around it. Otherwise the library's masthead and footer, around a
 * library page (`design`) or a page in the board's own look.
 */
function Frame({ chrome, design, footer, session, onSignOut, children }) {
  if (!chrome) return <main>{children}</main>
  return (
    <Suspense fallback={<main>{PAGE_LOADING}</main>}>
      <DesignShell session={session} onSignOut={onSignOut} bare={!design} footer={footer}>{children}</DesignShell>
    </Suspense>
  )
}

/** What a page shows while its chunk downloads: the skeleton the pages use for data. */
const PAGE_LOADING = (
  <div className="shell section-tight">
    <div className="skel" style={{ height: 220 }} />
  </div>
)

function ScrollToTop() {
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  return null
}

/**
 * Route guard - FOR THE SIGNED-IN SURFACES ONLY (2026-10-15, Parvathi): the
 * Board, the old model pages (/models), Admin and SEO keywords. Every published page - home,
 * Blogs, Tools and the three tools, the Models pages, Compare, Discussions,
 * FAQ - opens without signing in, and reads the backend's public endpoints
 * (judge/gate.py: PUBLIC_READ_PATHS). A visitor who opens a guarded page is
 * sent to /login and returned there once signed in.
 *
 * This is a demo gate — see src/auth.js. A guard in the client protects the
 * *view*, never the data; the backend must reject unauthenticated requests on
 * its own.
 */
function Require({ session, children }) {
  const loc = useLocation()
  if (!session) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  return children
}

export default function App() {
  const [session, setSession] = useState(getSession)
  const loc = useLocation()

  const handleSignOut = useCallback(() => {
    signOut()
    setSession(null)
  }, [])

  const onLogin = loc.pathname === '/login'
  // THE FOOTER IS ON EVERY PAGE (2026-10-29, anooj). It was the landing page's
  // alone, so a visitor who arrived on a blog, a review or a tool from search
  // reached the end of the page with no site map. Three places go without it:
  //  - /login, which hides the nav too and fills the screen on its own;
  //  - /admin and its sub-pages: /admin fills the viewport and scrolls inside
  //    its own panes (`.adm-page`), and a footer under that layout would put
  //    the page back into the scroll it left, taking the side nav up with it;
  //  - Kite Pulse, below, which brings its own footer.
  const onAdmin = loc.pathname === '/admin' || loc.pathname.startsWith('/admin/')
  // KITE PULSE IS ANOTHER PRODUCT'S SITE (kitepulse/site-preview/KitePulseSite.jsx): it brings its
  // own header and footer, and the board's nav above it would make it read as
  // a board page.
  const onKitePulse = loc.pathname === '/kite-pulse' || loc.pathname.startsWith('/kite-pulse/')
  // THE DESIGN PAGES (design/pages.js) wear the library inside the frame too.
  // Every other page keeps its own look between the library's masthead and
  // footer (anooj, 2026-12-14); components/Nav.jsx and Footer.jsx are kept.
  const onDesign = isDesignPage(loc.pathname)

  return (
    <>
      <ScrollToTop />

      <Frame chrome={!onLogin && !onKitePulse} design={onDesign} footer={!onAdmin}
             session={session} onSignOut={handleSignOut}>
        <Suspense fallback={PAGE_LOADING}>
        <Routes>
          {/* signing in returns you to the guarded page you asked for, or the
              Models list - the first of the signed-in surfaces */}
          <Route
            path="/login"
            element={session ? <Navigate to={loc.state?.from || '/models'} replace /> : <Login onSignedIn={setSession} />}
          />

          <Route path="/"        element={<Landing />} />
          <Route path="/board/*" element={<Require session={session}><Board /></Require>} />
          <Route path="/blogs/*" element={<Blogs />} />
          <Route path="/glossary/*" element={<Glossary />} />
          {/* 2026-11-30: the Tools page folded into the Models hub; the address
              forwards to the hub's tools section, never a 404. */}
          <Route path="/tools"       element={<MovedTo path="/ai-models#tools" />} />
          <Route path="/methodology" element={<Methodology />} />
          <Route path="/best-ai-model" element={<ModelPicker />} />
          <Route path="/best-ai-model/:job" element={<ModelPicker />} />
          {/* 2026-12-01: one capability is a page too, as it was under /reviews. */}
          <Route path="/best-ai-model/capability/:capability" element={<ModelPicker />} />
          <Route path="/alternatives/:model" element={<ModelPicker />} />
          {/* the tool was briefly "AI model finder" here; an old link still opens it */}
          <Route path="/ai-model-finder" element={<MovedTo path="/best-ai-model" />} />
          {/* AI MODEL REVIEWS, REMOVED 2026-12-01 (anooj): its data is on the
              picker, each model's page and the evidence feed. Every old address,
              and /reports before it, forwards there (routes/ReviewsMoved.jsx). */}
          <Route path="/reviews/*"   element={<ReviewsMoved />} />
          {/* THE ADDRESSES THAT SAY WHAT PEOPLE SEARCH (2026-10-21): these pages
              were /reports, /model-picker and /model-finder; an old link still
              opens and moves to the same page. */}
          <Route path="/reports/*"   element={<ReviewsMoved />} />
          <Route path="/model-picker" element={<MovedTo path="/best-ai-model" />} />
          <Route path="/model-finder" element={<MovedTo path="/ai-model-pricing" />} />
          {/* 2026-11-30: /ai-models itself is the Models hub (Models, Tools and
              Insights in one page); a type, a provider and a model stay Catalog's. */}
          <Route path="/ai-models" element={<ModelsHub />} />
          <Route path="/ai-models/*" element={<Catalog />} />
          {/* The Models pages were /catalog until 2026-10-21; an old link moves to the same page. */}
          <Route path="/catalog/*"   element={<CatalogMoved />} />
          {/* THE EVIDENCE FEED (2026-10-21, PROPOSED): public, like Reports - the
              reports behind every count, paraphrased, each with its source. */}
          <Route path="/evidence/*"  element={<Evidence />} />
          <Route path="/discussions" element={<Discussions />} />
          {/* COMMUNITY TRENDS (2026-12-01, PROPOSED): public, counts of what the
              AI communities we watch name; a term has its own address. */}
          <Route path="/ai-community" element={<CommunityTrends />} />
          <Route path="/ai-community/:key" element={<CommunityTrends />} />
          {/* THE LATEST DISCUSSIONS (2026-12-21, PROPOSED): public, posts a person
              picked from the browser feeds' selection, embeds or official titles only. */}
          <Route path="/ai-discussions" element={<FeedDiscussions />} />
          <Route path="/models"     element={<Require session={session}><Models /></Require>} />
          {/* BEFORE `/models/*`, and outside it. The comparison is entered from
              the models list. A model id contains a slash
              (`anthropic/claude-fable-5-1`), so the path names each model by
              the part after the provider instead - see the route below. */}
          <Route path="/compare"    element={<Compare />} />
          {/* THE AI ASSISTANTS PAGE (2026-11-12, PROPOSED): public, counts only.
              Top-level like /compare, because a canonical id contains a slash and
              the rest of the address is that id. Quotes stay on /models/<id>. */}
          <Route path="/ai-assistants/*" element={<Assistants />} />
          {/* THE READABLE ADDRESS (2026-10-20): /compare/grok-4.6-vs-gpt-6-sol,
              each model named by its own name, which is unique in the catalogue
              (compare/path.js). `?ids=` still opens and moves here. */}
          <Route path="/compare/:pair" element={<Compare />} />
          {/* Entered from the models list, beside Compare; top-level paths for the
              same reason as /compare - `/models/*` is a model id. */}
          <Route path="/token-counter" element={<TokenCounter />} />
          <Route path="/local-llm-vram-calculator" element={<VramCalculator />} />
          {/* ONE PAGE PER AI CODING TOOL KITE PULSE READS (writing handover item
              23; anooj, 2026-12-22): public, on the board's own frame - not
              under /kite-pulse/*, which is the signed-in product preview. */}
          <Route path="/claude-code-for-teams" element={<ClaudeCodeForTeams />} />
          <Route path="/codex-for-teams" element={<CodexForTeams />} />
          {/* Public: the Benchmarks table's values, one model at a time; the
              model's id is the rest of the address (2026-10-30). */}
          <Route path="/ai-benchmarks/*" element={<BenchmarkCharts />} />
          <Route path="/ai-model-pricing"  element={<ModelFinder />} />
          <Route path="/models/*"   element={<Require session={session}><ModelDetail /></Require>} />
          <Route path="/admin"   element={<Require session={session}><Admin /></Require>} />
          <Route path="/benchmarks" element={<Require session={session}><Benchmarks /></Require>} />
          <Route path="/seo-keywords" element={<Require session={session}><Keywords /></Require>} />
          <Route path="/price-changes" element={<Require session={session}><PriceChanges /></Require>} />
          <Route path="/ai-watch" element={<Require session={session}><AIWatch /></Require>} />
          {/* THE OLD AI IN INDUSTRIES PAGES (removed 2026-12-15): a bookmark lands on
              AI Watch's Mentions tab, the industry picked where one was named. */}
          <Route path="/ai-in-industries" element={<Navigate to="/ai-watch?tab=mentions" replace />} />
          <Route path="/ai-in-industries/:key" element={<IndustryMoved />} />
          {/* PROPOSED (feat/iai-account-discovery, 2026-12-11): accounts the keyword searches found for AI Watch, approved one by one. */}
          <Route path="/discovered-accounts" element={<Require session={session}><DiscoveredAccounts /></Require>} />
          {/* 2026-11-24 (Parvathi): the news list is public as the "General AI news"
              tab of AI updates; /news stays signed in, the same list plus what is
              for the team - each source's last read and its error text. A story's
              own page is public. */}
          <Route path="/news" element={<Require session={session}><News /></Require>} />
          <Route path="/news/:id" element={<NewsStory />} />
          <Route path="/updates" element={<Require session={session}><Updates /></Require>} />
          {/* Public: the updates a person approved on /updates (2026-10-30). */}
          <Route path="/ai-news-headlines" element={<AiUpdates />} />
          {/* 2026-11-29: the public News page, headlines grouped by event. */}
          <Route path="/ai-news" element={<NewsHub />} />
          <Route path="/ai-news/:key" element={<NewsStoryGroup />} />
          <Route path="/ai-news/reports/:slug" element={<NewsReport />} />
          <Route path="/keywords" element={<MovedTo path="/seo-keywords" />} />
          <Route path="/admin/blog-logs"  element={<Require session={session}><BlogLogs /></Require>} />
          <Route path="/admin/content" element={<Require session={session}><ContentWorkspace /></Require>} />
          {/* Signed in only: an internal preview of another product's site. */}
          <Route path="/kite-pulse/*" element={<Require session={session}><KitePulse /></Require>} />

          {/* NOT A REDIRECT (SEO item 7): an unknown address says so, at that address. */}
          <Route path="*" element={<NotFound />} />
        </Routes>
        </Suspense>
      </Frame>

      {/* HOVER PREVIEWS OFF (2026-10-19, anooj): components/HoverPreview.jsx
          is kept; mounting it here again turns them back on. */}
    </>
  )
}

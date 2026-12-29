// THE PAGES THAT WEAR THE DESIGN LIBRARY (anooj, from 2026-12-11): the ones
// `isDesignPage` below says yes to. That function is the list; notes elsewhere
// point here rather than naming pages, so they cannot fall behind it. Every
// other page keeps the board's own look between the library's masthead and
// footer, which frame every page (Shell.jsx). Kept apart from Shell.jsx so the
// first download can ask the question without fetching the library's CSS.
//
// To add a page: add its path here. App.jsx then renders it inside
// design/Shell.jsx, and the library's styles reach it (web/design-scope.js).

import { MODEL_TYPES } from '../catalog/types'

// The glossary joined with the Blogs section (anooj, 2026-12-14). The best AI
// model picker (routes/ModelPicker.jsx, T04): its own page, a job's or a
// capability's page under it, and a model's or a provider's alternatives.
// Benchmarks (routes/BenchmarkCharts.jsx, T02): every board, and one model's
// view at /ai-benchmarks/<model>. The evidence feed (routes/Evidence.jsx, T07;
// anooj, 2026-12-15): the newest reports at /evidence, and one model's feed.
// Trending in AI communities (routes/CommunityTrends.jsx, T17; anooj,
// 2026-12-15): the terms at /ai-community, and a term's panel at
// /ai-community/<key>.
const PREFIXES = ['/compare', '/blogs', '/ai-news', '/glossary', '/best-ai-model', '/alternatives', '/ai-benchmarks', '/evidence', '/ai-community']

// The tool pages on T02 (handover batch 05), added as each is ported. Each
// exactly, with or without a closing slash, never as a prefix.
const TOOLS = ['/ai-model-pricing', '/token-counter', '/local-llm-vram-calculator']

export function isDesignPage(pathname) {
  if (TOOLS.some((t) => pathname === t || pathname === `${t}/`)) return true
  // The home (anooj, 2026-12-14): `/` only, never as a prefix.
  if (pathname === '/') return true
  // The Models hub (anooj, 2026-12-14): `/ai-models` exactly, never as a prefix.
  if (pathname === '/ai-models' || pathname === '/ai-models/') return true
  // Latest releases (models/LatestReleases.jsx, T02; anooj, 2026-12-15).
  if (pathname === '/ai-models/latest' || pathname === '/ai-models/latest/') return true
  // AI model updates (routes/AiUpdates.jsx, T16; anooj, 2026-12-15), exactly:
  // `/ai-news` above is a prefix only with a slash after it.
  if (pathname === '/ai-news-headlines' || pathname === '/ai-news-headlines/') return true
  // Discussions (routes/Discussions.jsx, T20; anooj, 2026-12-15): one page.
  if (pathname === '/discussions' || pathname === '/discussions/') return true
  // How we count reports (routes/Methodology.jsx, T21; anooj, 2026-12-15).
  if (pathname === '/methodology' || pathname === '/methodology/') return true
  // One page per AI coding tool Kite Pulse reads (routes/ToolForTeams.jsx, on
  // T21's masthead and sections; writing handover item 23, 2026-12-22).
  if (['/claude-code-for-teams', '/codex-for-teams'].some((t) => pathname === t || pathname === `${t}/`)) return true
  // The signed-in pages, each as it is ported (anooj, 2026-12-15): the price
  // changelog (routes/PriceChanges.jsx, P26) and Benchmarks (routes/Benchmarks.jsx).
  if (pathname === '/price-changes' || pathname === '/price-changes/') return true
  if (pathname === '/benchmarks' || pathname === '/benchmarks/') return true
  // AI assistants (routes/Assistants.jsx; anooj, 2026-12-15): the hub (T02) and
  // each assistant's own page, /ai-assistants/<provider>/<name> (T08).
  if (pathname === '/ai-assistants' || pathname.startsWith('/ai-assistants/')) return true
  // One type of model (models/TypeListing.jsx): /ai-models/<type>, a key of
  // catalog/types.js.
  if (/^\/ai-models\/[^/]+\/?$/.test(pathname) && MODEL_TYPES.some((t) => pathname.replace(/\/$/, '') === `/ai-models/${t.key}`)) return true
  if (PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`))) return true
  // A news story (routes/NewsStory.jsx). `/news` itself is the team's feed.
  if (/^\/news\/[^/]+\/?$/.test(pathname)) return true
  // A model's profile: /ai-models/<provider>/<model>. routes/Catalog.jsx reads
  // a path with a slash in it as one model, and so does this.
  return /^\/ai-models\/[^/]+\/./.test(pathname)
}

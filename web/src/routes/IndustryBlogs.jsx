import NotFound from '../components/NotFound'
import IndustryHub from '../blogs/IndustryHub'
import IndustryPage from '../blogs/IndustryPage'
import IndustryStory from '../blogs/IndustryStory'

/**
 * BLOGS -> AI IN INDUSTRIES (2026-12-01, PROPOSED with feat/industry-blogs).
 *
 *   /blogs/ai-in-industries                   every industry, with its stories' count
 *   /blogs/ai-in-industries/:industry         one industry's stories
 *   /blogs/ai-in-industries/:industry/:slug   one story
 *
 * The industries are contract/industry_ai.yaml's domains; the stories come from
 * GET /industry-blogs (judge/industry_blogs.py), approved ones only. Admin's
 * preview adds `?preview=1`, which reads the story in any state with the
 * sign-in token.
 *
 * ALL THREE WEAR THE TEAM'S LIBRARY (anooj, 2026-12-14; local draft): the hub
 * (blogs/IndustryHub.jsx), an industry (blogs/IndustryPage.jsx, keeping the
 * demo magazine's order of stories) and a story (blogs/IndustryStory.jsx, in
 * the T09 article frame). They replaced the demo design Parvathi asked for on
 * 2026-12-01 (styles/industry-blogs.css, now read by nothing).
 */
export default function IndustryBlogs({ rest }) {
  const [, domain, slug, extra] = rest.split('/')
  if (extra !== undefined) return <NotFound />
  if (slug) return <IndustryStory domain={domain} slug={slug} />
  if (domain) return <IndustryPage domainKey={domain} />
  return <IndustryHub />
}

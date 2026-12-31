// Runs web/src/news/edition.js `oneSourceFill` on fixed stories and prints the
// keys it picks, for tests/test_news_stories.py. No DOM, no network.
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'

const { oneSourceFill } = await import(pathToFileURL(resolve('web/src/news/edition.js')).href)

const story = (key, sources, reports, first_at) => ({
  key, sources, first_at,
  engineers: reports === null ? { state: 'no_tracked_model' }
    : { state: 'counted', positive: reports, negative: 0, neutral: 0 },
})
const stories = [
  story('wide', 3, 500, '2026-12-30T00:00:00Z'),
  story('no-model', 1, null, '2026-12-31T00:00:00Z'),
  story('no-reports', 1, 0, '2026-12-31T00:00:00Z'),
  story('tie-old', 1, 4, '2026-12-28T00:00:00Z'),
  story('tie-new', 1, 4, '2026-12-29T00:00:00Z'),
  story('many', 1, 90, '2026-12-27T00:00:00Z'),
]
const keys = (min) => oneSourceFill(stories, min).map((s) => s.key)
console.log(JSON.stringify({ quiet: keys(3), roomy: keys(10), busy: keys(1), old_backend: keys(undefined) }))

// Runs web/src/catalog/modelHome.js on a fixed set of old /reviews addresses and
// prints where each goes, as JSON, for tests/test_reviews_forward.py.
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'

const mh = await import(pathToFileURL(resolve('web/src/catalog/modelHome.js')).href)

const catalog = { models: [{ id: 'openai/gpt-6-sol' }] }
const assistants = { groups: [{ assistants: [{ canonical_id: 'anthropic/claude-code' }] }] }
const home = mh.modelHomeResolver(catalog, assistants)
const nothing = mh.modelHomeResolver(null, null)

const go = (rest, search = '') => mh.reviewsTarget(rest, search, home)
process.stdout.write(JSON.stringify({
  hub: go(''),
  models: go('models'),
  listed: go('models/openai/gpt-6-sol'),
  assistant: go('models/anthropic/claude-code'),
  unlisted: go('models/qwen/qwen3.8-max'),
  unreadCatalogue: mh.reviewsTarget('models/openai/gpt-6-sol', '', nothing),
  jobs: go('jobs'),
  job: go('jobs/coding-agent'),
  capabilities: go('capabilities'),
  capability: go('capabilities/tool-use'),
  metrics: go('metrics'),
  metric: go('metrics/swe-bench'),
  oldTab: go('', '?tab=jobs&item=code-review&min=3'),
  unknown: go('nope/x'),
}))

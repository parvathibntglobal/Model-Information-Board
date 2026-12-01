// Runs web/src/compare/facts.js on fixed models and prints the results as JSON,
// for tests/test_compare_facts.py. No DOM, no network.
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'

const f = await import(pathToFileURL(resolve('web/src/compare/facts.js')).href)

const cats = (scores) => ['coding', 'agents'].map((k, i) => ({
  key: k, name: k === 'coding' ? 'Coding and software' : 'Agents and tool use',
  state: scores[i] == null ? 'too_few' : 'scored', score: scores[i], reports: 20 + i, positive: 10, negative: 5, neutral: 2, both: 0,
}))
const A = { model_version_id: 'mv_a', canonical_id: 'acme/alpha', display_name: 'Acme: Alpha', provider: 'acme',
  advertised: { price_in: 5, price_out: 25, context: 1000000, max_output_tokens: 128000 },
  reported: { polarity: { entries: 10, documents: 8, positive: 6, negative: 3, neutral: 1 }, categories: cats([58, 48]) } }
const B = { model_version_id: 'mv_b', canonical_id: 'beta/beta', display_name: 'Beta: Beta', provider: 'beta',
  advertised: { price_in: 10, price_out: 50, context: 400000, max_output_tokens: null },
  reported: { polarity: { entries: 0 }, categories: cats([71, null]) } }
// A model whose prices are NOT published: it must never read as cheapest or as free.
const C = { ...B, model_version_id: 'mv_c', canonical_id: 'gamma/gamma', display_name: 'Gamma: Gamma',
  advertised: { price_in: null, price_out: null, context: null, max_output_tokens: null } }
const LA = { provider_name: 'Acme', voices: 40, inputs: ['text', 'image', 'audio'], lifecycle: { released: '2026-07-24' } }
const LB = { provider_name: 'Beta', voices: 12, inputs: ['text', 'image'], lifecycle: { released: '2026-09-04' } }
const LC = { provider_name: 'Gamma', voices: 0, inputs: null, lifecycle: {} }

const series = (label, vals) => ({ label, series: [{ label, values: vals }] })
const bench = [
  series('Alpha', [
    { key: 'gpqa', benchmark: 'gpqa', label: 'GPQA', source_label: 'Board One', display: '93.7', section_label: 'Knowledge', order: 0, better: 'higher' },
    { key: 'hle', benchmark: 'hle', label: 'HLE', source_label: 'Board One', display: '54.8', section_label: 'Knowledge', order: 1, better: 'higher' },
    { key: 'hle', benchmark: 'hle', label: 'HLE', source_label: 'Board Two', display: '50.1', section_label: 'Knowledge', order: 1, better: 'higher' },
    { key: 'gpqa', benchmark: 'gpqa', label: 'GPQA', source_label: 'Board One', metric: 'rank', display: '1' },
  ]),
  { label: 'Beta', series: [
    { label: 'Beta', values: [{ key: 'hle', benchmark: 'hle', label: 'HLE', source_label: 'Board One', display: '54.6', section_label: 'Knowledge', order: 1 }] },
    { label: 'Beta (max)', values: [{ key: 'gpqa', benchmark: 'gpqa', label: 'GPQA', source_label: 'Board One', display: '96.2', section_label: 'Knowledge', order: 0 }] },
  ] },
]

const catalogue = [
  { id: 'acme/alpha', name: 'Alpha', provider: 'acme', types: ['text'], in_registry: true, voices: 40, listed_at: '2026-07-24', price_in: 5 },
  { id: 'acme/alpha-mini', name: 'Alpha Mini', provider: 'acme', types: ['text'], in_registry: true, voices: 30, listed_at: '2026-10-01', price_in: 0.2 },
  { id: 'beta/beta', name: 'Beta', provider: 'beta', types: ['text'], in_registry: true, voices: 12, listed_at: '2026-09-04', price_in: 10 },
  { id: 'zed/z', name: 'Zed', provider: 'zed', types: ['text'], in_registry: true, voices: 9, listed_at: '2026-11-20', price_in: 0.1 },
  { id: 'img/one', name: 'Pix', provider: 'img', types: ['image'], in_registry: true, voices: 50, listed_at: '2026-11-25', price_in: 1 },
  { id: 'off/x', name: 'Untracked', provider: 'off', types: ['text'], in_registry: false, voices: 99, listed_at: '2026-11-29', price_in: 0.01 },
]

const shared = f.sharedBenchmarks(bench)
process.stdout.write(JSON.stringify({
  apartAB: f.apart([A, B], [LA, LB]),
  apartAC: f.apart([A, C], [LA, LC]),
  lede: f.lede([A, B], [LA, LB]),
  ledeC: f.lede([A, C], [LA, LC]),
  faq: f.faq([A, B], [LA, LB], shared),
  faqNoBench: f.faq([A, C], [LA, LC], null),
  shared,
  pairs: f.popularPairs(catalogue),
  related: f.relatedTo('acme/alpha', catalogue, ['acme/alpha', 'beta/beta'], 6).map((m) => m.id),
  usd: [f.usd(null), f.usd(0), f.usd(5), f.usd(0.25), f.usd(0.007)],
  tokens: [f.tokens(null), f.tokens(1000000), f.tokens(1048576), f.tokens(400000)],
}))

// Render posts through the real `vPost`, for tests/test_kp_closing_link.py:
// one that ends on a Kite Pulse section (default layout), the same as a
// versus question card, and one with no Kite Pulse section. No DOM, no network.
import { DB } from '../../web/src/board/db.js'
import { vPost } from '../../web/src/board/views.js'

const base = {
  tags: [], decisions: [], lead: 'Short answer.', meta: [], provenance: {}, sources: [], cite: {},
}
const body = (kp) => [
  ['h2', { text: 'What the logs showed', num: '01', id: 'logs' }],
  ['p', 'The session ran out of quota in the afternoon.'],
  ...(kp ? [
    ['h2', { text: 'Kite Pulse shows plan headroom before the limit arrives', num: '02', id: 'kp' }],
    ['p', 'Kite Pulse is made by the company behind this board.'],
  ] : []),
]

DB.posts = [
  { ...base, slug: 'kp', title: 'Quota runs out in the afternoon', kicker: 'Field report', kite_pulse: true, body: body(true) },
  { ...base, slug: 'kp-versus', title: 'Claude Code vs Codex: quota', kicker: 'Head to head', layout: 'versus',
    kite_pulse: true, body: body(true) },
  { ...base, slug: 'plain', title: 'Quota runs out in the afternoon', kicker: 'Field report', body: body(false) },
]

process.stdout.write(JSON.stringify(Object.fromEntries(DB.posts.map((p) => [p.slug, vPost(p.slug)]))))

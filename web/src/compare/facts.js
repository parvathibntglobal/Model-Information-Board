/**
 * THE COMPARISON'S WORDS, ASSEMBLED BY CODE FROM WHAT IT CAN SHOW (feat/models-pages,
 * 2026-12-01, anooj: rebuild Compare the way llm-stats.com lays a comparison out).
 *
 * The reference page opens with "Which is better?", an overall score, "2.7x
 * cheaper" and a "Best" badge on the leading cell. This board's rules refuse
 * each of those (CLAUDE.md rule 3: no synthesised number, no overall winner;
 * tests/test_category_scores.py: no cell marked the winner), so the same places
 * on the page say what DIFFERS, in measured or counted facts with both values
 * shown, and never which model to choose:
 *
 *   - a price is stated as both list prices, never as a ratio of them;
 *   - "larger context window" names both figures;
 *   - an engineer-report fact is a count with its denominator (rule 7);
 *   - a figure a provider does not publish is said as not published, and makes
 *     no difference at all (rule 6) - absent is never "smaller" or "free".
 *
 * Plain ESM, no JSX: tests/js/compare_facts.mjs runs it in node.
 */

const DAY = 864e5

/** "$5.00", "$0.40", "free". A null price is not free (rule 6): the caller says "not published". */
export function usd(v) {
  if (v == null) return null
  if (v === 0) return 'free'
  return `$${v >= 100 ? v.toFixed(0) : v >= 1 ? v.toFixed(2) : v.toFixed(v >= 0.1 ? 2 : 3)}`
}

/** 1000000 -> "1M", 400000 -> "400K", 131072 -> "131K". */
export function tokens(n) {
  if (n == null) return null
  if (n >= 1e6) return `${+(n / 1e6).toFixed(n % 1e6 ? 2 : 0)}M`
  if (n >= 1e3) return `${Math.round(n / 1e3)}K`
  return String(n)
}

/** "24 Jul 2026" from an ISO date; null stays null. */
export function day(iso) {
  if (!iso) return null
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

/** "3 weeks ago" / "5 months ago" from an ISO date and today's date (passed in, so tests are fixed). */
export function ago(iso, now) {
  if (!iso) return null
  const days = Math.floor((now - Date.parse(`${String(iso).slice(0, 10)}T00:00:00Z`)) / DAY)
  if (!(days >= 0)) return null
  if (days < 14) return days <= 1 ? 'this week' : `${days} days ago`
  if (days < 60) return `${Math.round(days / 7)} weeks ago`
  if (days < 365 * 2) return `${Math.round(days / 30)} months ago`
  return `${Math.round(days / 365)} years ago`
}

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** The listing date a reader means by "released": the registry's release date, else when it was first listed. */
export const releasedOn = (l) => l?.lifecycle?.released || l?.registry?.release_date || l?.listed_at || null

/** What a model takes in, in words, from the catalogue's input list. */
const INPUT_WORDS = { text: 'text', image: 'images', file: 'files', audio: 'audio', video: 'video' }

/**
 * WHAT SETS EACH MODEL APART: for each model, the facts on which it differs
 * from every other one in the comparison - each stated with both sides' values.
 * `m` is the /compare model (advertised, reported); `l` its catalogue entry.
 * Returns [{ id, name, points: [string] }] in the models' own order.
 *
 * A difference is only drawn between two PUBLISHED figures. Equal figures are
 * no difference. No point says "better", "best", "choose" or "cheaper per
 * token by N x" - those are the verdicts the board does not make.
 */
export function apart(models, listings) {
  const rows = models.map((m, i) => ({ m, l: listings[i] || null, name: short(m.display_name) }))
  return rows.map((me, i) => {
    const others = rows.filter((_, j) => j !== i)
    const pts = []
    const a = me.m.advertised || {}
    const lowerThanAll = (read) => {
      const mine = read(me)
      if (mine == null) return null
      const theirs = others.map(read)
      if (theirs.some((v) => v == null)) return null
      return theirs.every((v) => mine < v) ? theirs : null
    }
    const higherThanAll = (read) => {
      const mine = read(me)
      if (mine == null) return null
      const theirs = others.map(read)
      if (theirs.some((v) => v == null)) return null
      return theirs.every((v) => mine > v) ? theirs : null
    }
    const pin = (r) => r.m.advertised?.price_in ?? null
    const pout = (r) => r.m.advertised?.price_out ?? null
    let t = lowerThanAll(pin)
    if (t) pts.push(`Lower list price for input: ${usd(a.price_in)} per 1M tokens, against ${t.map(usd).join(' and ')}`)
    t = lowerThanAll(pout)
    if (t) pts.push(`Lower list price for output: ${usd(a.price_out)} per 1M tokens, against ${t.map(usd).join(' and ')}`)
    t = higherThanAll((r) => r.m.advertised?.context ?? null)
    if (t) pts.push(`Larger context window: ${tokens(a.context)} tokens, against ${t.map(tokens).join(' and ')}`)
    t = higherThanAll((r) => r.m.advertised?.max_output_tokens ?? null)
    if (t) pts.push(`Longer maximum output: ${tokens(a.max_output_tokens)} tokens, against ${t.map(tokens).join(' and ')}`)
    // NEWER: by release date, both published.
    const rel = (r) => { const d = releasedOn(r.l); return d ? Date.parse(`${d.slice(0, 10)}T00:00:00Z`) : null }
    t = higherThanAll(rel)
    if (t) pts.push(`Newer: released ${day(releasedOn(me.l))}, against ${others.map((o) => day(releasedOn(o.l))).join(' and ')}`)
    // INPUTS only it accepts, from the catalogue's listing (never inferred).
    if (me.l?.inputs && others.every((o) => o.l?.inputs)) {
      const only = me.l.inputs.filter((x) => INPUT_WORDS[x] && others.every((o) => !o.l.inputs.includes(x)))
      if (only.length) pts.push(`Accepts ${only.map((x) => INPUT_WORDS[x]).join(' and ')} as input, which ${others.length === 1 ? others[0].name + ' does' : 'the others do'} not list`)
    }
    // MORE WRITTEN ABOUT: people, with the other side's count. A count, not a verdict:
    // "a bigger number is more writing, not a better model" (the page says so).
    t = higherThanAll((r) => r.l?.voices ?? null)
    if (t && (me.l?.voices || 0) > 0) {
      pts.push(`More engineers have written about it on this board: ${plural(me.l.voices, 'person', 'people')}, against ${t.join(' and ')} - more writing, not a better model`)
    }
    return { id: me.m.canonical_id || me.m.model_version_id, name: me.name, points: pts }
  })
}

/**
 * THE OPENING LINE: who makes each and the two facts most readers came for -
 * list price and context - as figures, each model's own. Never a ratio.
 */
export function lede(models, listings = []) {
  const names = models.map((m) => short(m.display_name))
  const makers = models.map((m, i) => listings[i]?.provider_name || m.provider_name || m.provider)
  const priced = models.map((m, i) => {
    const a = m.advertised || {}
    const p = a.price_in != null && a.price_out != null ? `${usd(a.price_in)} in and ${usd(a.price_out)} out per 1M tokens` : 'no published per-token price'
    const c = a.context != null ? `${tokens(a.context)} tokens of context` : 'no published context window'
    return `${names[i]}${makers[i] ? ` (${makers[i]})` : ''} lists ${p}, with ${c}`
  })
  return `${priced.join('; ')}. Below: what engineers reported about each, their published benchmark scores, and every listed spec.`
}

/**
 * THE FAQ, templated from the same facts (the reference page has one; the
 * questions are what people search). "Which is better" is answered honestly:
 * the board does not pick one, and here is what it does show.
 */
export function faq(models, listings, shared) {
  const names = models.map((m) => short(m.display_name))
  const both = names.join(' or ')
  const out = []
  const cats = (models[0]?.reported?.categories || []).map((c) => c.key)
  const scoredAll = cats.filter((k) => models.every((m) => (m.reported?.categories || []).find((c) => c.key === k)?.state === 'scored'))
  const catName = (k) => (models[0].reported.categories.find((c) => c.key === k) || {}).name
  out.push({
    q: `Which is better, ${both}?`,
    a: `This board does not pick an overall winner: no single figure can weigh a model's price, limits and reports against each other for every job. `
      + (scoredAll.length
        ? `What it shows is a score per category from what engineers reported, with the counts beside it. ${models.length === 2 ? 'Both are' : 'All are'} scored in ${plural(scoredAll.length, 'category', 'categories')}${scoredAll.length > 4 ? ', among them' : ''}: `
          + scoredAll.slice(0, 4).map((k) => `${catName(k)} (${models.map((m, i) => {
            const c = m.reported.categories.find((x) => x.key === k)
            return `${names[i]} ${c.score} from ${plural(c.reports, 'report')}`
          }).join(', ')})`).join('; ') + '. Compare within a category; scores in different categories are not comparable.'
        : 'Too few engineers have reported on both for a category score on each, so the comparison below is their published specs and benchmark scores.'),
  })
  const priced = models.every((m) => m.advertised?.price_in != null && m.advertised?.price_out != null)
  out.push({
    q: `Is ${names[0]} cheaper than ${names[1]}?`,
    a: priced
      ? `${models.map((m, i) => `${names[i]} lists ${usd(m.advertised.price_in)} per 1M input tokens and ${usd(m.advertised.price_out)} per 1M output tokens`).join('; ')}. These are list prices from the provider's listing; what you pay depends on how many tokens your work sends and gets back - the cost calculator works that out for your own text.`
      : `Not every model here has a published per-token price: ${models.map((m, i) => `${names[i]} ${m.advertised?.price_in == null ? 'publishes none' : `lists ${usd(m.advertised.price_in)} in and ${usd(m.advertised.price_out)} out per 1M tokens`}`).join('; ')}.`,
  })
  out.push({
    q: `What are the context window sizes of ${names.join(' and ')}?`,
    a: models.map((m, i) => {
      const a = m.advertised || {}
      return `${names[i]}: ${a.context != null ? `${tokens(a.context)} tokens of context` : 'context window not published'}${a.max_output_tokens != null ? `, up to ${tokens(a.max_output_tokens)} tokens out` : ''}`
    }).join('; ') + '.',
  })
  out.push({
    q: `How do ${names.join(' and ')} compare on benchmarks?`,
    a: shared && shared.rows.length
      ? (() => {
        const labels = [...new Set(shared.rows.map((r) => r.label))]
        return `${models.length === 2 ? 'Both' : 'All of them'} have published scores on ${plural(labels.length, 'benchmark')} from the same leaderboard, including ${labels.slice(0, 3).join(', ')}. The table above shows each score as its leaderboard prints it, with the source. On the leaderboards this board reads, ${shared.counts.map((c, i) => `${names[i]} has ${plural(c, 'published benchmark')}`).join(' and ')}.`
      })()
      : `This board has no benchmark that both have a published score on from the same leaderboard${shared ? `; ${shared.counts.map((c, i) => `${names[i]} has ${plural(c, 'published score')}`).join(', ')}` : ''}.`,
  })
  out.push({
    q: `What do engineers report about ${names.join(' and ')}?`,
    a: models.map((m, i) => {
      const p = m.reported?.polarity || {}
      return p.entries
        ? `${names[i]}: ${plural(listings[i]?.voices || 0, 'engineer')} in ${plural(p.documents ?? p.entries, 'post')}, phrased ${p.positive || 0} positive, ${p.negative || 0} negative and ${p.neutral || 0} neutral`
        : `${names[i]}: nobody has written about it here yet`
    }).join('; ') + '. In the engineer reports section above, each count opens the reports behind it.',
  })
  out.push({
    q: `Who makes ${names.join(' and ')}?`,
    a: models.map((m, i) => `${names[i]} is made by ${m.provider_name || listings[i]?.provider_name || m.provider}${releasedOn(listings[i]) ? `, released ${day(releasedOn(listings[i]))}` : ''}`).join('; ') + '.',
  })
  return out
}

/**
 * THE BENCHMARKS BOTH HAVE, from each model's /ai-benchmarks series: one row
 * per (benchmark, leaderboard) that every model has a value for, each value as
 * its leaderboard prints it (`display`) - never a rank of ours, never a winner.
 * A value from a named setting (`Claude Opus 5 (max)`) carries that setting, so
 * a high-effort score is never read as the default's (rule 7).
 */
export function sharedBenchmarks(benchModels) {
  const per = benchModels.map((bm) => {
    const map = new Map()
    for (const s of bm?.series || []) {
      for (const v of s.values || []) {
        if (v.metric === 'rank' || v.display == null) continue
        const k = `${v.key}|${v.source_label}`
        if (!map.has(k)) map.set(k, { ...v, setting: s.label && bm.label && s.label !== bm.label ? s.label.replace(bm.label, '').trim() : null })
      }
    }
    return map
  })
  const counts = per.map((m) => new Set([...m.values()].map((v) => v.benchmark)).size)
  if (per.length < 2) return { rows: [], counts }
  const keys = [...per[0].keys()].filter((k) => per.every((m) => m.has(k)))
  const rows = keys.map((k) => {
    const first = per[0].get(k)
    return { key: k, label: first.label, section: first.section_label, source: first.source_label, url: first.url,
      better: first.better, order: first.order, values: per.map((m) => m.get(k)) }
  }).sort((x, y) => (x.section || '').localeCompare(y.section || '') || (x.order ?? 0) - (y.order ?? 0) || x.label.localeCompare(y.label))
  return { rows, counts }
}

/** "Anthropic: Claude Opus 5" -> "Claude Opus 5". */
export function short(name) {
  const n = String(name || '')
  return n.includes(': ') ? n.split(': ').slice(1).join(': ') : n
}

/**
 * POPULAR PAIRS for the landing page, each chosen by a stated rule over the
 * catalogue - never an editor's "flagship" or "best value" claim. `models` is
 * /model-catalog's list. Returns [{ kind, note, ids: [a, b], names, line }].
 */
export function popularPairs(models) {
  const text = models.filter((m) => (m.types || []).includes('text') && m.in_registry)
  const voiced = text.filter((m) => m.voices > 0).sort((a, b) => b.voices - a.voices || a.name.localeCompare(b.name))
  const out = []
  const seen = new Set()
  const add = (kind, note, a, b, line) => {
    if (!a || !b || a.id === b.id) return
    const key = [a.id, b.id].sort().join('|')
    if (seen.has(key)) return
    seen.add(key)
    out.push({ kind, note, ids: [a.id, b.id], names: [a.name, b.name], line })
  }
  const voices = (a, b) => `${plural(a.voices, 'engineer')} and ${plural(b.voices, 'engineer')} reporting`
  add('Most reported', 'the two models engineers wrote about most', voiced[0], voiced[1], voices(voiced[0] || {}, voiced[1] || {}))
  // Across providers: the most-reported model of each of the two most-reported providers.
  const byProv = new Map()
  for (const m of voiced) if (!byProv.has(m.provider)) byProv.set(m.provider, m)
  const tops = [...byProv.values()]
  add('Across providers', 'each provider’s most-reported model', tops[0], tops[1], voices(tops[0] || {}, tops[1] || {}))
  add('Across providers', 'each provider’s most-reported model', tops[1], tops[2], voices(tops[1] || {}, tops[2] || {}))
  // One provider's two most-reported models.
  const sameProv = voiced.find((m, i) => voiced.slice(i + 1).some((x) => x.provider === m.provider))
  if (sameProv) {
    const twin = voiced.find((x) => x.provider === sameProv.provider && x.id !== sameProv.id)
    add('Same provider', `${sameProv.provider_name || sameProv.provider}’s two most-reported models`, sameProv, twin, voices(sameProv, twin))
  }
  // Newest: the two most recently listed models with 5+ engineers reporting
  // (with any one, the pair was two models almost nobody searches).
  const fresh = [...voiced].filter((m) => m.listed_at && m.voices >= 5).sort((a, b) => b.listed_at.localeCompare(a.listed_at))
  add('Newest', 'the two newest listings with 5+ engineers reporting', fresh[0], fresh[1],
    fresh[0] && fresh[1] ? `listed ${day(fresh[0].listed_at)} and ${day(fresh[1].listed_at)}` : '')
  // Lowest list price for input among models with 5+ voices.
  const cheap = voiced.filter((m) => m.voices >= 5 && m.price_in > 0).sort((a, b) => a.price_in - b.price_in)
  add('Lowest input price', 'the two lowest input list prices among models with 5+ engineers reporting', cheap[0], cheap[1],
    cheap[0] && cheap[1] ? `${usd(cheap[0].price_in)} and ${usd(cheap[1].price_in)} per 1M input tokens` : '')
  return out
}

/**
 * MORE COMPARISONS WITH ONE MODEL: the most-reported other models of the same
 * type, `n` of them - so every comparison links on to the next a reader would
 * search. Excludes the models already on the page.
 */
export function relatedTo(id, models, exclude, n = 6) {
  const me = models.find((m) => m.id === id)
  const type = (me?.types || ['text'])[0]
  return models
    // Tracked models only: a comparison of an untracked one is an empty column.
    .filter((m) => m.id !== id && !exclude.includes(m.id) && m.in_registry && (m.types || []).includes(type) && m.voices > 0)
    .sort((a, b) => b.voices - a.voices || a.name.localeCompare(b.name))
    .slice(0, n)
}

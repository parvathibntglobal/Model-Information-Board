/**
 * THE APPROVED EDITION, APPLIED (2026-11-30, PROPOSED with the editor; see
 * judge/news_edition.py and CLAUDE.md rule 2's News editor entry).
 *
 * The code-built stories (judge/news_stories.py) are the page. An approved
 * edition only changes them where a person approved an item: the editor's
 * order for Most discussed, a paragraph per story, two groups joined as one
 * event, community posts attached or taken off, and pairs of opposite views.
 * An item the edition does not carry leaves the code-built story exactly as it
 * was, and a key that is not in this window is ignored - the edition was
 * written for its own two days, and the page says which edition it shows.
 */

/** One post's identity, whatever kind of pointer it is. */
export const postId = (p) => (p.kind === 'embed' ? `${p.platform}:${p.post_id || p.status_id}` : `link:${p.url}`)

function mergeInto(target, folded) {
  const headlines = [...target.headlines]
  const seenH = new Set(headlines.map((h) => h.id))
  const shown = [...(target.community?.shown || [])]
  const seenP = new Set(shown.map(postId))
  const models = [...target.models]
  const seenM = new Set(models.map((m) => m.id))
  for (const s of folded) {
    for (const h of s.headlines) if (!seenH.has(h.id)) { seenH.add(h.id); headlines.push(h) }
    for (const p of s.community?.shown || []) if (!seenP.has(postId(p))) { seenP.add(postId(p)); shown.push(p) }
    for (const m of s.models) if (!seenM.has(m.id)) { seenM.add(m.id); models.push(m) }
  }
  // Sources and coverage recounted from the joined headlines, one per outlet,
  // as judge/news_stories.py counts them.
  const kindOf = new Map(headlines.map((h) => [h.source_key, h.kind || 'other']))
  const coverage = {}
  for (const k of kindOf.values()) coverage[k] = (coverage[k] || 0) + 1
  return {
    ...target,
    headlines,
    models,
    sources: kindOf.size,
    coverage,
    community: { ...(target.community || {}), shown },
    joined: folded.map((s) => s.key),
    image: target.image || folded.map((s) => s.image).find(Boolean) || null,
  }
}

/** One story with the edition's paragraph and post changes applied. */
export function editStory(story, ed) {
  if (!ed || !story) return story
  let s = story
  const para = ed.paragraphs?.[s.key]
  if (para) s = { ...s, paragraph: para.text }
  const off = new Set((ed.detach?.[s.key] || []).map(postId))
  const on = ed.attach?.[s.key] || []
  if (off.size || on.length) {
    const kept = (s.community?.shown || []).filter((p) => !off.has(postId(p)))
    const have = new Set(kept.map(postId))
    const added = on.filter((p) => !have.has(postId(p)))
    s = { ...s, community: { ...(s.community || {}), shown: [...added, ...kept] }, edited_posts: true }
  }
  return s
}

/** The window's stories with the edition applied: merges, then paragraphs and
 *  posts, then the editor's order (stories it does not name keep code order,
 *  after the ones it does). */
export function applyEdition(stories, ed) {
  if (!ed) return { stories, ordered: false }
  const byKey = new Map(stories.map((s) => [s.key, s]))
  const gone = new Set()
  const merged = new Map()
  for (const [key, keys] of Object.entries(ed.merges || {})) {
    const target = byKey.get(key)
    const folded = keys.map((k) => byKey.get(k)).filter(Boolean)
    if (!target || !folded.length) continue
    merged.set(key, mergeInto(target, folded))
    folded.forEach((f) => gone.add(f.key))
  }
  let out = stories.filter((s) => !gone.has(s.key)).map((s) => editStory(merged.get(s.key) || s, ed))
  const order = ed.order || []
  const rank = new Map(order.map((k, i) => [k, i]))
  const ordered = out.some((s) => rank.has(s.key))
  if (ordered) {
    out = out
      .map((s, i) => [s, i])
      .sort(([a, i], [b, j]) => (rank.get(a.key) ?? order.length + i) - (rank.get(b.key) ?? order.length + j))
      .map(([s]) => s)
  }
  return { stories: out, ordered }
}

export function editionDate(ed) {
  return ed?.edition_date
    ? new Date(`${ed.edition_date}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })
    : ''
}

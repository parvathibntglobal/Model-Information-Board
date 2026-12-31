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
  return {
    ...target,
    headlines,
    models,
    ...recount(headlines),
    community: { ...(target.community || {}), shown },
    joined: folded.map((s) => s.key),
    image: target.image || folded.map((s) => s.image).find(Boolean) || null,
  }
}

/** Sources and coverage counted from headlines, one per outlet, as
 *  judge/news_stories.py counts them - never a figure the edition supplies. */
function recount(headlines) {
  const kindOf = new Map(headlines.map((h) => [h.source_key, h.kind || 'other']))
  const coverage = {}
  for (const k of kindOf.values()) coverage[k] = (coverage[k] || 0) + 1
  return { sources: kindOf.size, coverage }
}

/** A story with the edition's split headlines taken out (Parvathi, #701: a
 *  wrongly grouped headline could not be fixed on the page). Counts are
 *  recounted over what is left, the removed headlines' briefs leave the
 *  story's paragraph, and each removed headline returns as a story of its own
 *  so it is still listed. The lead never moves (the check refuses it). */
function splitOut(story, ids) {
  const off = new Set(ids || [])
  const kept = story.headlines.filter((h) => !off.has(h.id))
  if (!off.size || !kept.length || kept.length === story.headlines.length) return [story, []]
  const gone = story.headlines.filter((h) => off.has(h.id))
  const goneUrls = new Set(gone.map((h) => h.url))
  const loose = gone.map((h) => ({
    key: `${story.key}~${h.id}`, title: h.title, headlines: [h], ...recount([h]),
    models: [], community: { shown: [] }, engineers: { state: 'no_tracked_model' },
    image: h.image_url ? { url: h.image_url } : null, first_at: h.at, lead_undated: h.undated,
    excerpt: h.summary, lead_url: h.url, lead_source: h.source_label, brief: [], grouped_on: [],
  }))
  return [{
    ...story, headlines: kept, ...recount(kept), regrouped: true,
    brief: (story.brief || []).filter((p) => !goneUrls.has(p.url)),
  }, loose]
}

/** One story with the edition's split, paragraph and post changes applied
 *  (a story page: the split-out headlines simply leave it). */
export function editStory(story, ed) {
  if (!ed || !story) return story
  let s = splitOut(story, ed.splits?.[story.key])[0]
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
  // Splits first: a headline taken out of a group is its own story before any
  // merge or order applies.
  const loose = []
  stories = stories.map((s) => {
    const [kept, out] = splitOut(s, ed.splits?.[s.key])
    loose.push(...out)
    return kept
  }).concat(loose)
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

/** How many reports engineers filed on a story's models since it broke: the
 *  figure its Engineers line shows. 0 when it names no tracked model. */
const reportCount = (s) => (s.engineers?.state === 'counted'
  ? s.engineers.positive + s.engineers.negative + s.engineers.neutral : 0)

/** A QUIET WINDOW (2026-12-31). In the last week of December one story in 7 days
 *  had two or more sources, so Most discussed looked empty while 129 headlines
 *  sat beside it. With fewer than `min` such stories (`discussed_min`, set in
 *  contract/news_sources.yaml) the column goes on with one-source stories, in a
 *  group of their own that says so, most engineer reports first - the count each
 *  row shows (rule 3). A story with no reports is never used to fill. An answer
 *  from an older backend carries no `min`, and then nothing is filled. */
export function oneSourceFill(stories, min) {
  if (!Number.isInteger(min)) return []
  const room = min - stories.filter((s) => s.sources > 1).length
  if (room <= 0) return []
  return stories.filter((s) => s.sources === 1 && reportCount(s) > 0)
    .sort((a, b) => reportCount(b) - reportCount(a) || (b.first_at || '').localeCompare(a.first_at || ''))
    .slice(0, room)
}

export function editionDate(ed) {
  return ed?.edition_date
    ? new Date(`${ed.edition_date}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })
    : ''
}

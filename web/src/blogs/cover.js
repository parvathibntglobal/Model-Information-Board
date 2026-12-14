/**
 * A POST'S PICTURE, OR NOTHING (the rule vBlogs carried, board/views.js
 * `pictureSrc`). An AI picture is an inline JPEG/PNG/WebP; a figure drawn for
 * the post is an inline SVG, shown through <img> so it runs no script. Any
 * other src gives null - the caller draws nothing in its place.
 */
export function coverSrc(p) {
  const c = p?.cover
  const src = String(c?.src || '')
  const ok = c?.kind === 'figure'
    ? /^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/.test(src)
    : /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(src)
  return ok ? { src, alt: c.alt || '', drawn: c.kind === 'figure' } : null
}

/** "14 Dec 2026", in UTC so a pre-rendered page and the app agree. */
export function dayLabel(iso) {
  const d = new Date(iso)
  if (!iso || Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

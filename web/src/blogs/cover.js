/**
 * THE ONE CHECK ON A POST'S PICTURE, for every page that shows one
 * (board/views.js, components/BlogShowcase.jsx and the lists here). Three kinds:
 *   illustration  an AI picture, an inline JPEG/PNG/WebP;
 *   figure        drawn for the post, an inline SVG, shown through <img> so it
 *                 runs no script;
 *   photo         a real photograph (2026-12-31), loaded from Unsplash's own
 *                 address as its terms ask, and only with its credit.
 * Any other src gives '' - the caller draws nothing in its place.
 */
export function pictureSrc(v) {
  const src = String(v?.src || '')
  if (v?.kind === 'photo') return UNSPLASH_IMAGE.test(src) && photoCredit(v) ? src : ''
  const ok = v?.kind === 'figure'
    ? /^data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+$/.test(src)
    : /^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(src)
  return ok ? src : ''
}

const UNSPLASH_IMAGE = /^https:\/\/images\.unsplash\.com\/[^\s"'<>]+$/
const UNSPLASH_PAGE = /^https:\/\/unsplash\.com\/[^\s"'<>]*$/

/** { name, by, provider } to credit a photo with, or null when any part is missing. */
export function photoCredit(v) {
  const c = v?.credit
  return v?.kind === 'photo' && c?.photographer && UNSPLASH_PAGE.test(c.photographer_url || '')
    && UNSPLASH_PAGE.test(c.provider_url || '')
    ? { name: c.photographer, by: c.photographer_url, provider: c.provider_url }
    : null
}

/** The credit as plain text, for a card that is itself one link. '' unless a photo. */
export function creditLine(v) {
  const c = photoCredit(v)
  return c ? `Photo by ${c.name} on Unsplash` : ''
}

export function coverSrc(p) {
  const c = p?.cover
  const src = pictureSrc(c)
  return src ? { src, alt: c.alt || '', drawn: c.kind === 'figure', credit: creditLine(c) } : null
}

/** "14 Dec 2026", in UTC so a pre-rendered page and the app agree. */
export function dayLabel(iso) {
  const d = new Date(iso)
  if (!iso || Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

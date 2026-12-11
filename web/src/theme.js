// The site's edition: Day (light) or Night (dark) (2026-10-28; the design
// library's Day / Night / Auto since 2026-12-11).
//
// index.html sets <html data-theme> before the first paint, from the visitor's
// saved choice, else their device's setting, else the Day edition (the
// library's default: a device that states no preference gets paper). The
// colours are the design library's tokens (src/design/css/tokens.css). This
// module reads and changes it. Until the visitor chooses ("Auto edition"), the
// page follows the device, including a change made while the page is open.

const KEY = 'mb-theme'
// The browser chrome colour per edition: the library's page paper and navy.
const META = { light: '#FAF3E7', dark: '#0E1020' }

export const THEME_EVENT = 'mb-theme'

export function currentTheme() {
  if (typeof document === 'undefined') return 'light' // no page (a build step): the default edition
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light'
}

function chosen() {
  try {
    const t = localStorage.getItem(KEY)
    return t === 'light' || t === 'dark' ? t : null
  } catch {
    return null // storage blocked: the device decides
  }
}

/** The device's edition: Night only when the device asks for dark. */
function deviceTheme() {
  return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches ? 'dark' : 'light'
}

function apply(theme) {
  document.documentElement.setAttribute('data-theme', theme)
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', META[theme])
  window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: theme }))
}

/** The visitor chose: apply it and remember it. */
export function setTheme(theme) {
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    /* storage blocked: this visit only */
  }
  apply(theme)
}

/** 'light' or 'dark' when the visitor chose one, 'system' while the device
 *  decides ("Auto edition"). */
export function themeChoice() {
  return chosen() || 'system'
}

/** Back to the device's setting: forget the choice and apply the device's. */
export function clearTheme() {
  try {
    localStorage.removeItem(KEY)
  } catch {
    /* storage blocked: nothing was kept */
  }
  apply(deviceTheme())
}

/** Follow the device's setting while the visitor has not chosen. Returns the
 * function that stops following. */
export function followDevice() {
  const media = window.matchMedia?.('(prefers-color-scheme: dark)')
  if (!media) return () => {}
  const onChange = (e) => {
    if (!chosen()) apply(e.matches ? 'dark' : 'light')
  }
  media.addEventListener('change', onChange)
  return () => media.removeEventListener('change', onChange)
}

// The site's light / dark theme (2026-10-28).
//
// index.html sets <html data-theme> before the first paint, from the visitor's
// saved choice or their device's setting; the colours are tokens.css. This
// module reads and changes it. Until the visitor chooses, the page follows the
// device, including a change made while the page is open.

const KEY = 'mb-theme'
const META = { light: '#F7F7F8', dark: '#0C0C0E' }

export const THEME_EVENT = 'mb-theme'

export function currentTheme() {
  if (typeof document === 'undefined') return 'dark' // no page (a build step): the original look
  return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark'
}

function chosen() {
  try {
    const t = localStorage.getItem(KEY)
    return t === 'light' || t === 'dark' ? t : null
  } catch {
    return null // storage blocked: the device decides
  }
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

/** The device's theme, read as index.html reads it: light only when the
 *  device asks for light. */
function deviceTheme() {
  return window.matchMedia?.('(prefers-color-scheme: light)')?.matches ? 'light' : 'dark'
}

/** 'light' or 'dark' when the visitor chose one, 'system' while the device
 *  decides. The design pages' edition switch shows it as Day / Night / Auto
 *  (design/chrome/EditionSwitch.jsx, 2026-12-11). */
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
  const media = window.matchMedia?.('(prefers-color-scheme: light)')
  if (!media) return () => {}
  const onChange = (e) => {
    if (!chosen()) apply(e.matches ? 'light' : 'dark')
  }
  media.addEventListener('change', onChange)
  return () => media.removeEventListener('change', onChange)
}

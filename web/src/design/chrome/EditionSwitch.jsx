import { useEffect, useState } from 'react'

import { THEME_EVENT, clearTheme, followDevice, setTheme, themeChoice } from '../../theme'

// THE EDITION SWITCH (2026-12-11, design library component 5; the light / dark
// switch of 2026-10-28 before it). One button that steps Auto -> Day -> Night:
// Auto follows the device, Day and Night are the visitor's choice and are
// remembered. It shows the edition in force, by icon and (on wide screens) by
// name, and its accessible name starts with that name (VAL-84, WCAG 2.5.3).
const ORDER = ['system', 'light', 'dark']
// Plain names since 2026-12-23 (slop audit, phase 3): "Day edition" and
// "Night edition" were a newspaper conceit; the switch picks a colour theme.
const EDITION = { system: 'Auto theme', light: 'Light theme', dark: 'Dark theme' }

export default function ThemeToggle() {
  const [mode, setMode] = useState(themeChoice)

  useEffect(() => {
    const onTheme = () => setMode(themeChoice())
    window.addEventListener(THEME_EVENT, onTheme)
    const stop = followDevice()
    return () => {
      window.removeEventListener(THEME_EVENT, onTheme)
      stop()
    }
  }, [])

  const step = () => {
    const next = ORDER[(ORDER.indexOf(mode) + 1) % ORDER.length]
    if (next === 'system') clearTheme()
    else setTheme(next)
    setMode(next)
  }
  const label = `${EDITION[mode]}. Change theme`

  return (
    <button type="button" data-mode={mode} onClick={step} aria-label={label} title={label}
            className="mib-btn mib-btn--quiet mib-btn--icon mib-theme-toggle mib-theme-toggle--labelled">
      <svg className="mib-ico mib-ico--system" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
           strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M9 3.5 12.5 8 9 14 5.5 8Z" /><path d="M9 3.5V14" />
        <path d="M9 3.5 12.5 8 9 14Z" fill="currentColor" stroke="none" />
      </svg>
      <svg className="mib-ico mib-ico--light" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
           strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M9 3.5 12.5 8 9 14 5.5 8Z" /><path d="M9 3.5V14M5.5 8h7" />
        <circle cx="14.5" cy="3.5" r="1.6" /><path d="M14.5 .6v.6M17.4 3.5h-.6" />
      </svg>
      <svg className="mib-ico mib-ico--dark" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
           strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M9 3.5 12.5 8 9 14 5.5 8Z" /><path d="M9 3.5V14M5.5 8h7" />
        <path d="M15.8 4.6a2.2 2.2 0 1 1-2.4-2.9 1.8 1.8 0 0 0 2.4 2.9Z" />
      </svg>
      <span className="mib-theme-toggle__label mib-theme-toggle__label--system">Auto theme</span>
      <span className="mib-theme-toggle__label mib-theme-toggle__label--light">Light theme</span>
      <span className="mib-theme-toggle__label mib-theme-toggle__label--dark">Dark theme</span>
    </button>
  )
}

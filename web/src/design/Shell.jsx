/**
 * THE FRAME OF A DESIGN PAGE (2026-12-11): the library's masthead, the page,
 * the library's colophon footer, inside the `.mib-scope` wrapper that every
 * library rule is confined to (web/design-scope.js).
 *
 * EVERY PAGE WEARS THE MASTHEAD AND THE FOOTER (anooj, 2026-12-14). A page
 * design/pages.js names sits inside the scope with them. Any other page
 * (`bare`) keeps the board's own look: only the masthead and the footer get a
 * scope each, and the page between them stays outside, so no library rule
 * reaches it. Those two wrappers are `display: contents`, so the sticky
 * masthead sticks against the whole page, not against its wrapper.
 *
 * App.jsx loads this lazily: the library's CSS arrives with the first page,
 * scoped, so it restyles nothing outside a `.mib-scope`.
 */
import './index.css'
import './css/theme-v2.css'
import './board.css'
import './alias.css'
import Masthead from './chrome/Masthead'
import Colophon from './chrome/Colophon'
import { SvgDefs } from './kit/Art'

const CONTENTS = { display: 'contents' }
// HOLD A SCREEN FOR THE PAGE (slop audit, 2026-12-23): while a page's code or
// data loads, its skeleton is short, so the footer showed first and was then
// pushed down. The page area is at least one window tall, so the footer starts
// below the fold until there is content above it.
const MAIN = { minHeight: '100vh' }

export default function Shell({ session, onSignOut, bare = false, footer = true, children }) {
  if (bare) {
    return (
      <>
        <div className="mib-scope" style={CONTENTS}>
          <a className="tpl-skip" href="#main">Skip to the content</a>
          <Masthead session={session} onSignOut={onSignOut} />
        </div>
        <main id="main" tabIndex={-1} style={MAIN}>{children}</main>
        {footer && <div className="mib-scope" style={CONTENTS}><Colophon /></div>}
      </>
    )
  }
  return (
    <div className="mib-scope">
      <div className="tpl-page">
        <a className="tpl-skip" href="#main">Skip to the content</a>
        <SvgDefs />
        <Masthead session={session} onSignOut={onSignOut} />
        <main id="main" tabIndex={-1} style={MAIN}>{children}</main>
        <Colophon />
      </div>
    </div>
  )
}

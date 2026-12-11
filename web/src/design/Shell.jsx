/**
 * THE FRAME OF A DESIGN PAGE (2026-12-11): the library's masthead, the page,
 * the library's colophon footer, inside the `.mib-scope` wrapper that every
 * library rule is confined to (web/design-scope.js).
 *
 * App.jsx renders this for the pages design/pages.js names, and loads it
 * lazily: the library's CSS arrives with the first design page a reader
 * opens, never with the rest of the site.
 */
import './index.css'
import './css/theme-v2.css'
import './board.css'
import './alias.css'
import Masthead from './chrome/Masthead'
import Colophon from './chrome/Colophon'
import { SvgDefs } from './kit/Art'

export default function Shell({ session, onSignOut, children }) {
  return (
    <div className="mib-scope">
      <div className="tpl-page">
        <a className="tpl-skip" href="#main">Skip to the content</a>
        <SvgDefs />
        <Masthead session={session} onSignOut={onSignOut} />
        <main id="main" tabIndex={-1}>{children}</main>
        <Colophon />
      </div>
    </div>
  )
}

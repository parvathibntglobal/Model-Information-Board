/**
 * THE ROUTE TO KITE PULSE FROM THE BOARD'S PAGES (writing handover, 2026-12-22,
 * sections 6G and 6I). Kite Pulse is made by the company behind this board.
 * There is no public Kite Pulse site, so every route ends at the home page's
 * Kite Pulse section (home/KiteBand.jsx, id "kite-pulse"); Home.jsx scrolls
 * to it on arrival.
 *
 * EVERY CLAIM FROM THE PRODUCT'S OWN OVERVIEW
 * (web/src/kitepulse/docs/Kite Pulse — Complete Product Overview.md): the
 * full description lives on the home page (home/kitepulse.js, KiteBand.jsx),
 * and each line on a board page names one thing the overview says - ten
 * tools in one timeline (§5.1), estimated cost by person, project, tool and
 * model (§2). Change the overview first. Kite Pulse is platform management
 * for teams, never a coding tool.
 */

export const KP_HOME = '/#kite-pulse'

export const KP_MAKER = 'Model Information Board is made by the company behind Kite Pulse, which shows teams how they use AI coding tools.'

/** One line on a board page that points to Kite Pulse: the page's own
 *  sentence, then the link. A plain anchor, because the section is on the
 *  home page and the browser's own navigation carries the hash. */
export default function KitePulseRoute({ children, className = '' }) {
  return (
    <p className={`mib-note mib-note--left mb-kp-route ${className}`.trim()}>
      <span className="mib-note__label">For teams</span>
      {children}{' '}<a href={KP_HOME}>Kite Pulse, on our home page</a>
    </p>
  )
}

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

import { KP_HOME } from '../kitePulseNote'

export { KP_HOME }

export const KP_MAKER = 'Model Information Board is made by the company behind Kite Pulse, which shows teams how they use AI coding tools.'

/** One line on a board page that points to Kite Pulse: the page's own
 *  sentence, then the link. A plain anchor, because the section is on the
 *  home page and the browser's own navigation carries the hash.
 *
 *  NO ARROW UNLESS IT POINTS AT SOMETHING (Parvathi, #830 review; #831): the
 *  note's left arrow is drawn 60px left of the note, so a line at the page's
 *  left margin (AI assistants, token counter) drew it into the window edge,
 *  pointing at nothing and cut off. Only a line with content to its left,
 *  the picker's beside its filters, passes `pointsLeft`. */
export default function KitePulseRoute({ children, className = '', pointsLeft = false }) {
  const arrow = pointsLeft ? 'mib-note--left' : ''
  return (
    <p className={`mib-note ${arrow} mb-kp-route ${className}`.replace(/\s+/g, ' ').trim()}>
      <span className="mib-note__label">For teams</span>
      {children}{' '}<a href={KP_HOME}>Kite Pulse, on our home page</a>
    </p>
  )
}

import { KP_TAG, kpNote } from '../kitePulseNote'

/** On a card or list row leading to a piece that ends on Kite Pulse (web/src/kitePulseNote.js). */
export function KitePulseTag({ piece }) {
  return piece?.kite_pulse ? <span className="kp-tag">{KP_TAG}</span> : null
}

/** Under the title of a piece that ends on Kite Pulse. */
export function KitePulseNote({ piece, kind }) {
  return piece?.kite_pulse ? <p className="kp-note">{kpNote(kind)}</p> : null
}

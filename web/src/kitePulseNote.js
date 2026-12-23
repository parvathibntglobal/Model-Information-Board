/*
 * THE KITE PULSE NOTE (#752, Parvathi's review points 1 and 2, 2026-12-14).
 *
 * contract/kite_pulse_mix.yaml: 1-2 of every 5 pieces in each content section end
 * on Kite Pulse, the product of the company that runs this board. A reader should
 * know that BEFORE reading, so every surface that shows such a piece says so: the
 * piece's own page carries the note, and every card or list row leading to it
 * carries the tag. The payloads carry `kite_pulse` (judge/kite_pulse_mix.py
 * `is_piece`, the same test the mix counts with).
 *
 * One wording for every surface, here. tests/test_kite_pulse_mix.py checks that
 * every surface rendering these pieces uses it.
 */

export const KP_TAG = 'Ends on our product, Kite Pulse'

/** Where every link to Kite Pulse goes: the home page's Kite Pulse section.
 *  There is no Kite Pulse site (components/KitePulseRoute.jsx re-exports it). */
export const KP_HOME = '/#kite-pulse'

/** THE LINK UNDER A KITE PULSE CLOSING SECTION (slop audit, 2026-12-23: "the
 *  Kite Pulse section in the Codex essay has no link, so an interested reader
 *  has nowhere to click"). Rendered by board/views.js for posts and guides;
 *  the words are the tool pages' (routes/ToolForTeams.jsx). */
export const KP_LINK_TEXT = 'See Kite Pulse on our home page'

/** The note under a piece's title. `kind` is the reader's word for it. */
export const kpNote = (kind) =>
  `This ${kind} ends with a section on Kite Pulse, the product of the company that runs ` +
  "this board. Its product facts come from Kite Pulse's own overview."

const esc = (s) => String(s).replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

/** The same two, as HTML, for the pages rendered as strings (board/views.js). */
export const kpTagHtml = (piece) =>
  piece && piece.kite_pulse ? `<span class="kp-tag">${esc(KP_TAG)}</span>` : ''
export const kpNoteHtml = (piece, kind) =>
  piece && piece.kite_pulse ? `<p class="kp-note">${esc(kpNote(kind))}</p>` : ''
export const kpLinkHtml = () =>
  `<p class="es-kp-link"><a href="${KP_HOME}">${esc(KP_LINK_TEXT)}</a></p>`

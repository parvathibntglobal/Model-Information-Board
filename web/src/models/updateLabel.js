/*
 * THE LABEL AN UPDATE SHOWS TODAY (writing handover, 2026-12-22).
 *
 * Each update kind has one label in the contract, and the retirement kind's is
 * "Retiring" whatever its date, so models retired eleven days earlier were
 * listed as still retiring. `upcoming` is the server's own "the date is after
 * today" (judge/updates.py), so a retirement that is not upcoming has happened.
 * Used by every public page that stamps an update.
 */
export const labelNow = (u) => (u.kind === 'retiring' && !u.upcoming && u.date ? 'Retired' : u.label)

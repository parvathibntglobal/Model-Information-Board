/**
 * The library's section eyebrow ("§n LABEL · count" above a section's h2).
 *
 * Draws nothing since 2026-12-23 (slop audit, phase 3): the heading under it
 * already says what the section is, and the "§n" number was decoration. Kept
 * as a component so its 51 callers need no edit (counted 2026-12-23).
 */
export function Eyebrow() {
  return null
}

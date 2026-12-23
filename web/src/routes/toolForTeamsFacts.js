// What Kite Pulse reads, and never reads, for every tool it supports: the
// lines the tool pages (routes/ToolForTeams.jsx) share. Each restates the
// product overview (web/src/kitepulse/docs/Kite Pulse — Complete Product
// Overview.md) at the section in the comment beside it. Change the overview
// first.

/** The one line on what setting it up takes. */
export const EFFORT = 'Install one desktop program on each developer’s Windows or Mac computer. Sessions start to appear once each person confirms which projects to sync.' // §1, §10

/** What it reads, given the tool's name. */
export const readsFor = (name) => [
  `${name}’s own session history on each developer’s computer, plus folder names and repository addresses, so it can tell projects apart.`, // §3
  'Only the projects each developer confirmed. Unless an admin has switched approval off, an approver signs off too.', // §3
  'New activity only, so nothing is counted twice.', // §3
]

/** What it never reads. */
export const NOT_READ = [
  'Source files, keystrokes, screenshots or the websites people visit.', // §3
  'The email address of a tool account. Only a scrambled account identifier, the email domain and the plan name are sent.', // §5.15
  'Anything for a vendor’s cloud. Session data goes only to the Kite Pulse server your team runs, on your own computer, network or cloud account.', // §12
  'Anything for an AI provider, unless an admin turns on one of the optional AI features.', // §5.15
  'Conversations at all, for a tool an admin sets to counts-only mode: then only token counts are collected.', // §5.1
]

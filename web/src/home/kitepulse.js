/**
 * KITE PULSE, AS THE HOME DESCRIBES IT (2026-12-14). Kite Pulse is the
 * company's product: AI coding analytics for teams. It reads the session
 * history that AI coding tools already keep on each developer's computer,
 * masks secrets, and shows on the team's own server who is working on what,
 * what AI costs, how close people are to their Claude plan limits and where
 * work gets stuck. It is platform management, never a coding tool.
 *
 * Every line here is taken from the product's own overview
 * (kitepulse/docs/Kite Pulse — Complete Product Overview.md, 28 Oct 2026):
 * the ten tools are its §5.1, the audiences its §4, the week its §7 (whose
 * names it calls illustrations), and "what it is not" its §9. Change them
 * there first.
 */

// WHERE A KITE PULSE LINK GOES: the home page's own Kite Pulse section
// (KiteBand.jsx, id "kite-pulse"). There is no public Kite Pulse site: the
// web address these links used does not exist (anooj, 2026-12-22), and the
// signed-in /kite-pulse preview is not for readers (anooj, 2026-12-14).
// Every user of this is on the home page, so a plain in-page anchor.
export const KP_SECTION = '#kite-pulse'
export const isInPage = (href) => typeof href === 'string' && href.startsWith('#')

// §5.1: the ten AI coding tools the desktop program captures.
export const KP_TOOLS = [
  'Claude Code', 'Codex', 'Gemini CLI', 'Cursor', 'GitHub Copilot Chat',
  'Cline', 'Roo Code', 'Kilo Code', 'OpenCode', 'Aider',
]

// The tools with a page of their own (routes/ToolForTeams.jsx; writing handover
// item 23, 2026-12-22): their chip links to it. Added to as each page is written.
export const KP_TOOL_PAGES = {
  'Claude Code': '/claude-code-for-teams',
  Codex: '/codex-for-teams',
}

// §4: who it is for, the question each asks, and what Kite Pulse gives them.
export const KP_AUDIENCES = [
  {
    key: 'dev', label: 'Developers',
    q: 'How do I actually spend my time with AI, and am I getting better?',
    a: 'A private view of your own sessions, work patterns and working style, with suggestions to try and your own Claude plan usage.',
    see: ['My sessions', 'My scorecard', 'Plan usage'],
  },
  {
    key: 'lead', label: 'Team leads',
    q: 'What is my team working on, where are they stuck, and who needs support?',
    a: 'Live team activity, project health, plan-limit pressure and repeated failures, for your own reporting line.',
    see: ['The Office', 'Work problems', 'Plan headroom'],
  },
  {
    key: 'finance', label: 'Finance',
    q: 'What are we spending on AI, and on what?',
    a: 'Token use and estimated cost per tool, seat prices, shared accounts, and monthly budgets per team or project with alerts.',
    see: ['AI usage', 'Tool accounts', 'Budgets'],
  },
  {
    key: 'it', label: 'IT and admins',
    q: 'Is the system healthy, who has access, and what is being collected?',
    a: 'Accounts and roles, project approvals, tool switches, machine status and an audit log, on a server you run yourself.',
    see: ['Approvals', 'Tools', 'Audit log'],
  },
]

// §7: one scene a day from the product's week. Its names are illustrations, not customer results.
export const KP_WEEK = [
  { day: 'Mon', who: 'Priya, team lead', sees: 'Two people working on the same service, and one with a failing upload.', does: 'Pairs the two who overlap, and asks the third to check their connection.' },
  { day: 'Tue', who: 'Priya, team lead', sees: 'In The Office, one agent hit the same problem five times in 15 minutes.', does: 'Opens what the agent did, sees the same failing command, and sits down with the developer before the morning is lost.' },
  { day: 'Wed', who: 'Priya, team lead', sees: 'Plan headroom: two of five developers are past 85% of their weekly Claude limit.', does: 'Moves a large migration to Monday and gives smaller tickets to the others. No one loses a day to the limit.' },
  { day: 'Thu', who: 'Finance', sees: 'One Cursor account shared by two people, and a team at 80% of its monthly AI budget.', does: 'Buys the missing seat and talks to the team before the budget runs out.' },
  { day: 'Fri', who: 'Leadership', sees: 'A scheduled report: active time, sessions and project health against last week.', does: 'Reads it without asking anyone to compile it.' },
]

// §9: what it is not.
export const KP_NOT = 'Not a keystroke logger, a screen recorder, a website tracker or a code-quality scanner. It reads only the AI tools’ own session records, asks for consent first, and masks secrets twice.'

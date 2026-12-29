import { claudeCodeForTeamsPage } from '../seo/pages'
import ToolForTeams from './ToolForTeams'
import { EFFORT, NOT_READ, readsFor } from './toolForTeamsFacts'

// `/claude-code-for-teams` (writing handover item 23, 2026-12-22). Every line
// restates the product overview at the section in the comment beside it; see
// routes/ToolForTeams.jsx.
const TOOL = {
  name: 'Claude Code',
  canonical: 'anthropic/claude-code',
  promise: 'See where your team’s Claude Code tokens go, and who is close to a plan limit',
  effort: EFFORT,
  shows: [
    'Token use per developer, model, project and day, for any period.', // §5.6
    'Who is close to a Claude plan limit, worst first: the 5-hour window, the weekly window and each model’s weekly window. “Near” means 80% or more.', // §5.7
    'A notice to the person and their manager when a plan window is used up, saying when it resets.', // §5.7
    'Estimated cost at the vendor’s list price, labelled “not billed spend”.', // §5.6
    'Which Claude Code agent features sessions used, such as sub-agents, background commands, plan mode and MCP tools.', // §5.6
    'Accounts used by more than one person, and the plan tier and email domain of each, which reveals personal accounts used for work.', // §5.6
    'Which developers run a Claude Code older than the current stable release, each with a notice until they update.', // §5.7
  ],
  showsNote: ['Plan limits', 'The plan limits Kite Pulse tracks are Claude’s, read from Claude Code.'], // §12
  reads: [
    ...readsFor('Claude Code'),
    // §5.1, §5.7, §12
    'Off until an admin turns them on: a project’s current branch name, its frameworks, its notes (such as CLAUDE.md, README and decision records), the Claude Code skills and MCP servers on a machine, and a background refresh of plan usage that uses no tokens.',
  ],
  notRead: NOT_READ,
  limits: [
    'Cost is an estimate at list prices, shown as a guide for decisions. It does not replace Anthropic’s invoice.', // §12
    'Plan figures are as fresh as the last time Claude Code saved them, unless an admin turns on the background refresh.', // §5.7
  ],
}

export default function ClaudeCodeForTeams() {
  return <ToolForTeams tool={TOOL} head={claudeCodeForTeamsPage()} />
}

import { codexForTeamsPage } from '../seo/pages'
import ToolForTeams from './ToolForTeams'
import { EFFORT, NOT_READ, readsFor } from './toolForTeamsFacts'

// `/codex-for-teams` (writing handover item 23, 2026-12-22). Every line
// restates the product overview at the section in the comment beside it; see
// routes/ToolForTeams.jsx. The board files Codex as "OpenAI Codex"
// (contract/assistant_groups.yaml), and its counts are read under that id.
const TOOL = {
  name: 'Codex',
  canonical: 'openai/openai-codex',
  promise: 'See how your team uses Codex, by person, project and model',
  effort: EFFORT,
  shows: [
    'Token use per developer, model, project and day, for any period.', // §5.6
    'Codex in one timeline with the other nine tools Kite Pulse reads, so a developer who switches tools appears once, under the right project.', // §5.1
    'How many separate accounts Codex is used under, which are shared by more than one person, and the plan tier and email domain of each, which reveals personal accounts used for work.', // §5.6
    'The seat prices an admin records, shown beside usage.', // §5.6
  ],
  showsNote: ['Shared accounts', 'Accounts are counted this way for Codex, Claude Code, Cursor, OpenCode and GitHub Copilot.'], // §5.6
  reads: [
    ...readsFor('Codex'),
    // §5.1, §12
    'Off until an admin turns them on: a project’s current branch name, its frameworks, its notes (such as AGENTS.md, README and decision records) and the AI tool versions installed on a machine.',
  ],
  notRead: NOT_READ,
  limits: [
    'Kite Pulse prices Claude and Gemini models only, so Codex shows token use and no cost estimate. An admin can record seat prices to sit beside it.', // §5.6
    'The plan limits Kite Pulse tracks are Claude’s, so there is no plan headroom for Codex.', // §12
  ],
}

export default function CodexForTeams() {
  return <ToolForTeams tool={TOOL} head={codexForTeamsPage()} />
}

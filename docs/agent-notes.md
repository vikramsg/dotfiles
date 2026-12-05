# Agent notes

Changes to agent instructions made because the user corrected an agent, one row per correction. Agent instructions are the `AGENTS.md` files, the skills in `skills/` and `.agents/skills/`, `REVIEW.md`, `.opencode/rules.md`, the commands in `opencode/commands/`, and the docs they send agents to, such as `docs/writing.md` and `docs/anti-patterns.md`. The PR that makes the change adds the row.

| Date | Pushback | Context files changed | Change | PR |
| --- | --- | --- | --- | --- |
| 2026-12-05 | Implementation notes need Orbio's Measures and Failed tool calls requirements, with Over-defensive as a third scoring column | `opencode/AGENTS.md`, `AGENTS.md`, `.agents/skills/handoff/SKILL.md` | Keep one global note format; require three independent scores and reasons, user-only retention of 4–5 measures, coordinator diff/table adjudication before push, and separate worker/coordinator failure reports | [PR](https://github.com/vikramsg/dotfiles/pull/530) |
| 2026-12-05 | A skill gave paths into another skill's files; agents had no writing recipes for skills, docs or comments | `AGENTS.md`, `.agents/skills/writing/`, `.agents/skills/deploy/SKILL.md`, `docs/writing.md` | Add the `writing` skill, whose skills recipe names another skill instead of giving paths into it; drop the handoff path and command from deploy's cleanup row | [#519](https://github.com/vikramsg/dotfiles/pull/519) |
| 2026-12-05 | A deploy left the handoff worker's worktree, branch, pane and session behind | `.agents/skills/deploy/SKILL.md`, `.agents/skills/handoff/SKILL.md` | Deploy's cleanup removes what a skill created for the merged PR; handoff no longer waits for the user to ask before removing a worker | [#518](https://github.com/vikramsg/dotfiles/pull/518) |

## Appendix

Details for a row that need more than one line, under a heading with the row's date and topic.

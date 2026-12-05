# Agent notes

Changes to agent instructions made because the user corrected an agent, one row per correction. Agent instructions are the `AGENTS.md` files, the skills in `skills/` and `.agents/skills/`, `REVIEW.md`, `.opencode/rules.md`, the commands in `opencode/commands/`, and the docs they send agents to, such as `docs/writing.md` and `docs/anti-patterns.md`. The PR that makes the change adds the row.

| Date | Pushback | Context files changed | Change | PR |
| --- | --- | --- | --- | --- |
| 2026-12-06 | Handoff workers stopped for the coordinator's permission to push and ended their turn on every message, and briefs could steer a change to a file only because it held similar text | `.agents/skills/handoff/SKILL.md`, `.agents/skills/handoff/references/new-change.md`, `.agents/skills/handoff/references/continue-pr.md`, `.principles/maps/code-review.json` | Brief names the worker a trusted agent that carries an approved design through review to a published PR; design review asks whether the owner and cause are right; the coordinator verifies the published PR once, before reporting it done | [#538](https://github.com/vikramsg/dotfiles/pull/538) |
| 2026-12-05 | The note format was put in global guidance, and docs/skills relied on agent instructions as governing references | `.agents/skills/handoff/SKILL.md`, `.agents/skills/handoff/references/implementation-notes.md`, `docs/writing.md` | Keep Measures and Failed tool calls self-contained in a handoff-local reference; require coordinator review and failure reporting; add W-10's governing-reference prohibition | [#532](https://github.com/vikramsg/dotfiles/pull/532) |
| 2026-12-05 | A skill gave paths into another skill's files; agents had no writing recipes for skills, docs or comments | `AGENTS.md`, `.agents/skills/writing/`, `.agents/skills/deploy/SKILL.md`, `docs/writing.md` | Add the `writing` skill, whose skills recipe names another skill instead of giving paths into it; drop the handoff path and command from deploy's cleanup row | [#519](https://github.com/vikramsg/dotfiles/pull/519) |
| 2026-12-05 | A deploy left the handoff worker's worktree, branch, pane and session behind | `.agents/skills/deploy/SKILL.md`, `.agents/skills/handoff/SKILL.md` | Deploy's cleanup removes what a skill created for the merged PR; handoff no longer waits for the user to ask before removing a worker | [#518](https://github.com/vikramsg/dotfiles/pull/518) |

## Appendix

Details for a row that need more than one line, under a heading with the row's date and topic.

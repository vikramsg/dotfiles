## OpenCode hygiene

NEVER switch to a different worktree unless asked.
I am launching you from a workspace because I want to follow code changes.
By changing to a worktree in a different location you are making it harder to work.
- In replies, link every PR, issue, commit or other web page by its full URL, never only by its number, ID or title.

## Plans

If the user asks for a plan as a file, always put in `.agents/plans/`.

## Implementation notes

Maintain implementation notes in a markdown file and at the end add a section for what I should look for in a review.
- Put the notes in .agents/implementation-notes/ 
- Write every decision you took that we did not already agree on
    - Separate out each decision as a separate list item with sublist on decision, why and where in code you took it
- Write every single decision that requires a review. 
- Also write every change made because of reviewer guidance or because I asked for it during implementation and it is not in the agreed plan
- Tag every decision with its source:
    - `agent`: you decided it on your own
    - `reviewer`: you accepted a suggestion from the reviewer agent
    - `user`: I asked for it during implementation
- At the end of the notes write what should be specifically reviewed by me, and list the reviewer-driven changes separately

Use this template:

```markdown
## Decisions

- <Short title of the decision>
    - Decision: <what was done>
    - Why: <reason>
    - Where: <file:line or module>
    - Source: agent | reviewer | user
    - Origin: <only for reviewer/user: one line on what was suggested or asked>
<newline>
- <Next decision>
```

### Measures

Include `## Measures` with one table row for every guard, check, refusal, retry, timeout, fallback, flag, option, layer, file or abstraction the change adds, in code or instructions. A measure is a design or guard mechanism, not a performance benchmark.

| What | Where | Why | Over-engineering | Anti-pattern | Over-defensive |
| --- | --- | --- | --- | --- | --- |
| The measure | File and function, or doc section | Requirement or observed failure it serves | Score and reason | Score and reason | Score and reason |

Score the three axes independently, with a score and reason in every score cell:

- Over-engineering: unnecessary complexity.
- Anti-pattern: harmful design practices.
- Over-defensive: unnecessary defensive handling unsupported by a requirement or observed failure.

A justified safety control is not a concern merely because it is a safeguard.

All three axes use 1 = no concern, 2 = minor, 4 = significant, 5 = severe; never 3. Remove a measure scoring 4–5 in any column unless the user explicitly keeps it. Only the user can retain a high-scored measure, not the author, coordinator or reviewer. Keep its row and say whether it was removed or kept.

### Failed tool calls

Include `## Failed tool calls` with one table row for every failed tool call during the work, including commands run inside skill scripts or steps.

| Call | Where | Error | What happened next |
| --- | --- | --- | --- |
| Tool and command or arguments | Step, or skill and step | Short quoted error | Retry, workaround, or unresolved disposition |

Consolidate identical failures into one row with a count. When no tool calls failed, state “None” explicitly.

The Measures and Failed tool calls tables are for the user and never belong in PR descriptions.

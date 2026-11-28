# Research an issue or question

The worker investigates GitHub issue `<n>` or a question about the repository and reports what it found. It changes nothing.

## Branch

Pick a short kebab-case name, such as `research-<topic>`, for a new branch from origin's default branch. The branch only gives the worktree a checkout: nothing is committed to it.

## Brief

The brief adds:

- that the work is read-only: no edits to tracked files, no commits, pushes, PRs or GitHub comments, and no fix or solution unless the user asked for one
- that its notes stay uncommitted in `.agents/research/<topic>.md` in its worktree
- what to read: the issue and its comments (`gh issue view <n> --comments`) for an issue, then the code, config, tests and docs the question touches
- what the answer must cover, taken from the task
- that the answer comes first, then the evidence, citing `file:line` for every claim about the code, and that it keeps what it observed, what it suspects and what it proposes apart: a cause it has not confirmed is stated as a suspicion, with what would confirm it
- that if answering needs a code change, or a step its brief forbids such as reading the live install's state by changing it, it stops and reports instead

## Verify

Before reporting the answer to the user:

- Open the cited lines behind the main conclusion and confirm they say what the worker claims.
- Rerun a command the conclusion rests on when it is read-only and quick.
- When the worker proposes a change, ask the user whether to implement it.

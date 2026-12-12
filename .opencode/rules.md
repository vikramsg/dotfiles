# Review

Prefer getting your changes reviewed after implementing and verifying your changes.
Launch the `reviewer` subagent ([agents/reviewer.md](agents/reviewer.md)) in the background with two things:

- The scope: a commit range, or for a `gh stack` the PRs, each with its range, and whether it reviews each PR, the whole stack, or both.
- The verifications already run, as commands with results, so it does not run them again.

A range is `<merge base>..<tip>`, two commit IDs, never a branch such as `main..<branch>`. Commit first; the tip is `git rev-parse HEAD`. The merge base:

- In a handoff, the merge base your brief gives.
- Otherwise, or after a rebase or a change of the PR's base: fetch the PR's base branch, or origin's default branch when there is no PR, then use `git merge-base origin/<base> HEAD`. For a stacked PR the base is the parent PR's branch.

For the whole stack, pass `<bottom PR's merge base>..<top PR's tip>`. A commit range the user names is passed as given.

The reviewer judges the code, so the prompt carries no reasons for the design, no findings from earlier reviews and no claims that the behaviour is correct.
    - DO NOT provide plan or implementation note files to the reviewer.

The prompt holds only those two things: no summary of what the change does, no paths to sources or docs to read, and nothing that answers a finding in advance. This overrides the subagent tool's advice to include all relevant context. Fill in:

```
Review `<range>` in <worktree> (run git there).

Verifications already run (do not repeat):
- `<command>` → <what it printed>
```

Fix or decline each finding. Decline over-defensive and over-engineered findings. Report every declined finding to the user with a one-line reason; a later review gets no list of them.

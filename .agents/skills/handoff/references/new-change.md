# New change

The worker implements a change that has no PR yet, from scratch or from an issue, on a new branch started from origin's default branch. It ends with an open PR whose checks pass and that has no merge conflicts.

## Brief

The brief adds:

- the issue, if there is one
- an earlier commit or PR to follow as a pattern, if there is one
- the design checkpoint, unless the change is trivial or mechanical: before editing, write the design to `.agents/plans/<b>.md`, send a summary with the path, and wait for the reply. The design names the files to add or change and where each sits, such as in the [custom tool layout](../../../../README.md#custom-tools), the functions and their data flow, each test and the behaviour it checks, how it will be verified without changing the live install, and what the change leaves out. A UI, mod or interactive workflow change opens its design with a [UX contract](#ux-contract), before the code structure.
- the commit message
- to publish by opening the PR in this repository against the default branch with `gh pr create`, never in another repository, titled `type(scope): summary` or `type: summary`

## UX contract

The UX contract is the first part of the design for a UI, mod or interactive workflow change, under about 20 lines, in this order:

1. Known gaps: anything the design does not settle, and every real-key or pointer path that cannot be verified before merge. They go here, never only in the implementation notes.
2. Interactions: a compact table of what keys, scrolling, focus and resize do in each state or zone.
3. Collisions: the other active mods or panes that touch the same layout, keys or focus, and how the change keeps working beside them.

Once the design is approved, the contract's interactions are agreed UX invariants: implementation keeps them or stops and asks, and never ships a workaround that breaks one.

## Review the design

Read the design file, not only the summary. Reply with what must change, or approve it; the worker edits only after approval. Once you approve it, or the change skips the checkpoint, run `track <b> --stage implementing`.

## Review the diff

When the worker reports the PR, run `track <b> --pr <n> --stage in-review`. Then read the PR's commits:

```sh
git -C <worktree> fetch origin <default branch>
git -C <worktree> log --oneline origin/<default branch>..HEAD
git -C <worktree> diff origin/<default branch>...HEAD
```

Read every line of the diff, tests included. Before reporting the PR ready, send back defects, tests that only check trivial or standard-library behaviour or repeat another test, and anything outside the design or brief that the worker has not explained.

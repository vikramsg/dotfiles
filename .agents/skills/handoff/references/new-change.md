# New change

The worker implements its part of a new change and publishes one or more PRs with passing checks and no merge conflicts.

## Brief

The brief adds:

- the issue and any earlier commit or PR to follow as a pattern
- the expected PRs and any dependencies, including base branches from other workers
- the design checkpoint, unless the change is trivial or mechanical: before editing, write the design to `.agents/plans/<b>.md`, send a summary with the path, and wait for the reply. The design follows the `coding` skill and names the files to add or change (such as in the [custom tool layout](../../../../README.md#custom-tools)), the models, actions and effects, each test and the behaviour it checks, how it will be verified without changing the live install, and what the change leaves out. For changes you interact with on screen (keys, focus, panels, or sidebars), start the plan by describing how it behaves for the user ([UX contract](#ux-contract)) before describing the code.
- the commit message
- to publish in the worktree's repository using its PR template, or the [dotfiles PR template](../../../../.github/pull_request_template.md) if it has none.

## UX contract

The UX contract is the first part of the design for a UI, mod or interactive workflow change, under about 20 lines, in this order:

1. Known gaps: anything the design does not settle, and every real-key or pointer path that cannot be verified before merge. They go here, never only in the implementation notes.
2. Interactions: a compact table of what keys, scrolling, focus and resize do in each state or zone.
3. Collisions: the other active mods or panes that touch the same layout, keys or focus, and how the change keeps working beside them.

Once the design is approved, the contract's interactions are agreed UX invariants: implementation keeps them or stops and asks, and never ships a workaround that breaks one.

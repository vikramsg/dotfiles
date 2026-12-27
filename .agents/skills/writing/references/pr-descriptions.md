# Writing PR descriptions

Fill the [PR template](../../../../.github/pull_request_template.md) in its section order, replacing each hint comment with content. Skip preambles and keep prose brief while preserving the constraints, scope, numbers and failure conditions a reviewer needs. Follow the shared rules in [docs/writing.md](../../../../docs/writing.md). Keep the implementation notes' `## Failed tool calls` table out of the PR body.

## Summary

Open with one sentence on why the change exists. State what it does and what it leaves out. Pick the smallest visual that makes the key point clear:

- Pseudocode for logic or algorithms.
- A call tree for runtime control flow.
- A component tree for UI structure.
- A shallow file tree for file responsibilities or a broad refactor.
- Mermaid for component interactions, control flow or data flow.
- A `diff` for changes to an existing structure. Match its shape to the topic, such as a component tree for a UI change.
- A full code block when most of the block is new.

Place each visual beside the text it supports. Include only the calls, files, props, states or boundaries the reviewer needs to understand the point.

## Decisions + Assumptions

List each choice a reviewer might make differently. Skip choices the code or issue already forces. Use one bullet per choice: `<decision> — assumes <assumption>; if wrong, <consequence or rollback>`.

## Verification

Write or update this section after the final checks for the pushed head finish. Give concrete evidence that the change works: report exact commands and their observed results, with counts from that run where applicable. Show before and after where relevant.

- For visual changes, prefer screenshots or other visual evidence when available.
- For a bug fix or new behaviour, prefer execution evidence that shows the test failing before and passing after.
- For a refactor, cite the existing tests that exercise the changed code and state what they cover.

Never add a test just to fill this section.

For Markdown or HTML evidence that does not fit in the PR body, run `gh pr-artifact publish <n> <file>`. See `gh pr-artifact --help` for usage.

# Glossary

Terms used across `evals/`. Each names one thing; the code's data models use the same names.

| Term | Meaning |
| --- | --- |
| Fixture | The task's starting filesystem: a repository with one commit and, when the task needs it, an uncommitted change. |
| Context | The part of the fixture an experiment changes, such as an `AGENTS.md` paragraph or a `REVIEW.md` bullet. The baseline runs the starting context; the candidate runs it with one change applied. |
| Harness | The agent program held fixed across variants: OpenCode, its agent and its settings. |
| Agent model | The model the harness's agent runs on, including its reasoning effort. |
| Sandbox environment | What exists for one session: a fresh workspace, home and state directory, and the runtime that starts OpenCode. |
| Sandbox policy | What a session may do: which paths it may read and write, and which hosts it may reach. |
| Judge model | The model that scores one outcome against the rubric, in a fresh session that never sees the variant. |
| Metric | A number computed from judgments, such as a variant's pass rate. |
| Trial | One fresh session of one variant, from fixture to outcome. |
| Optimization | A search for a context change: an optimizer proposes changes to the editable context files and each proposal runs on fresh, blindly judged search trials. Search pass rates only select a change; the selected change is then compared with the starting context in a fresh experiment. |
| Proposal | One context change an optimization generated and ran on search trials. The starting context is the reference, never a proposal. |

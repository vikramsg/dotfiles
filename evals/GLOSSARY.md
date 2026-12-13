# Glossary

Terms used across `evals/`. Each names one thing; the code's data models use the same names.

| Term | Meaning |
| --- | --- |
| Task | One prompt, context change, rubric and target in an experiment definition, keyed by its ID. Each task has its own experiment. |
| Environment | What every session of a run shares: the runtime, the one model and its relay, and the sandbox. |
| Execution | Running one trial: building its fixture, running the session and capturing the outcome. |
| Judgment | Scoring one outcome blind against the rubric. A judgment passes when every required check passes. |
| Experiment | Scheduling a task's trials and judgments, comparing the variants' pass rates and deciding whether the candidate is accepted. |
| Fixture | The task's starting filesystem: a repository with one commit and, when the task needs it, an uncommitted change. |
| Upstream repository | A Git repository pinned to named commits, such as the project a change updates. Each task session reads a fresh copy beside its workspace; judges get none. |
| Context | The part of the fixture an experiment changes, such as an `AGENTS.md` paragraph or a `REVIEW.md` bullet. The baseline runs the starting context; the candidate runs it with one change applied. |
| Stop condition | When a task session ends: when the agent finishes, or as soon as a named fixture file exists. What the judge sees is still the outcome the task names. |
| Harness | The agent program held fixed across variants: OpenCode, its agent and its permissions. Execution and judgment each have one. |
| Agent model | The model every task and judge session runs on, including its reasoning effort and settings. |
| Sandbox environment | What exists for one session: a fresh workspace, home and state directory, a task session's upstream repositories, and the runtime that starts OpenCode. |
| Sandbox policy | What a session may do: which paths it may read and write, and which hosts it may reach. |
| Judge model | The model that scores one outcome against the rubric, in a fresh session that never sees the variant. |
| Metric | A number computed from judgments, such as a variant's pass rate. |
| Trial | One fresh session of one variant, from fixture to outcome. |
| Optimization | A search for a context change: an optimizer proposes changes to the editable context files and each proposal runs on fresh, blindly judged search trials. Search pass rates only select a change; the selected change is then compared with the starting context in a fresh experiment. |
| Proposal | One context change an optimization generated and ran on search trials. The starting context is the reference, never a proposal. |

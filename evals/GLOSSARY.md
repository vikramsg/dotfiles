# Glossary

Terms used across `evals/`. Each names one thing; the code's data models use the same names.

| Term | Meaning |
| --- | --- |
| Task | One prompt, context change, rubric and target in an experiment definition, keyed by its ID. Each task has its own experiment. |
| Environment | What every session of a run shares: the runtime, the models and their relay, and the sandbox. |
| Execution | Running one trial: building its fixture, running the session and capturing the outcome. |
| Judgment | Scoring one outcome blind against the rubric. A judgment passes when every required check passes. |
| Experiment | Scheduling a task's trials and judgments, comparing each candidate's pass rate with the baseline's and deciding whether each is accepted. |
| Candidate | One context change a task's experiment compares with the baseline, by name, such as `manual` or `gepa`. A task with one change names it `candidate`. |
| Fixture | The task's starting filesystem: a repository with one commit and, when the task needs it, an uncommitted change. |
| Upstream repository | A Git repository pinned to named commits, such as the project a change updates, that task sessions can read. |
| Context | The part of the fixture an experiment changes, such as an `AGENTS.md` paragraph or a `REVIEW.md` bullet. The baseline runs the starting context; each candidate runs it with its change applied. |
| Replay | An earlier conversation a task session continues, in place of its prompt, on a Claude Agent session model. |
| Scenario | Data a task's tool stand-ins read, kept out of the workspace and out of `run.json`. |
| Stop condition | When a task session ends: when the agent finishes, as soon as a named fixture file exists, or as soon as the agent raises a question form. What the judge sees is still the outcome the task names. |
| Harness | The agent program held fixed across variants: OpenCode, its agent and its permissions. Only task sessions run one. |
| Agent model | The model every task session runs on, including its reasoning effort and settings: the session model when the definition sets one, else the model judge calls run on. |
| Sandbox environment | What exists for one session: a fresh workspace, home and state directory, and the runtime that starts OpenCode. |
| Sandbox policy | What a session may do: which paths it may read and write, and which hosts it may reach. |
| Judge model | The model that scores one outcome against the rubric, in a fresh model call that never sees the variant. |
| Metric | A number computed from judgments, such as a variant's pass rate. |
| Trial | One fresh session of one variant, from fixture to outcome. |
| Optimization | A search for a context change: an optimizer proposes changes to the editable context files and each proposal runs on fresh, blindly judged search trials. Search pass rates only select a change; the selected change is then compared with the starting context in a fresh experiment. |
| Proposal | One context change an optimization generated and ran on search trials. The starting context is the reference, never a proposal. |

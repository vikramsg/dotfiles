# Experiments

Each experiment has one directory here: a definition you can run again, and a record of every run that counts.

```
experiments/<experiment-name>/experiment.ts
experiments/<experiment-name>/runs/<run-id>/manifest.json
experiments/<experiment-name>/runs/<run-id>/results.json
experiments/<experiment-name>/runs/<run-id>/REPORT.md
```

| File | Holds |
| --- | --- |
| `experiment.ts` | The definition: the shared environment, execution and judgment, and each task's prompt, context change or optimization, rubric and target. Its default export is what `src/cli.ts` runs. |
| `manifest.json` | The run's exact configuration and versions, in the sections of the raw `run.json`: a commit where the definition can be read as it ran, runtime and package versions, model and settings, harnesses and sandbox, and each task's inputs and refs. It must identify the inputs even after `experiment.ts` changes. |
| `results.json` | Per-trial outcomes, judgments, metrics and costs, by task, with the run's total time and cost. For a searched task, also each searched context's trials, the selected change, and search and final costs kept apart. |
| `REPORT.md` | Findings, decision, limits and cost, with links to `results.json` and `manifest.json`. |

A run record is never edited after it is added; a new run gets a new `<run-id>`, the UTC start time such as `2026-12-12T170544Z`.

## Record a run

The CLI writes raw output to a scratch `--out` directory outside the repository; see [Run an experiment](../README.md#run-an-experiment). `run.json` does not record which code ran, so before a run that counts:

- Commit and push the definition and runner, and start the run from that commit with a clean checkout.
- Note the commit, the definition path, `node --version` and the package versions in `pnpm-lock.yaml`.

Recording the run afterwards is manual:

1. Create `runs/<run-id>/` from `run.id` in the raw `run.json`.
2. Write `results.json` from each task's `result.json`, `assignment.json`, `judgments.json` and `outcome-<trial>.json`, plus `run` and `totals` in `run.json`; for a searched task, also from its `optimization.json` and each `search/` directory. Keep every trial, and leave out local paths, session IDs and credentials.
3. Write `manifest.json` from `run.json` without `totals`, and add what the CLI does not record:
   - in `run.definition`, the commit and its URL;
   - in `environment.runtime`, the pnpm version and the package versions from `pnpm-lock.yaml`;
   - `environment.sandbox`: the sandbox runtime and what a session can read, write and reach, from [What a session can reach](../README.md#what-a-session-can-reach), and that judges have every tool denied;
   - in `execution.fixture`, the repository and the ref the commits come from.
4. Write `REPORT.md`.

[`rex-split-and-fork-docs`](rex-split-and-fork-docs/experiment.ts) is the first experiment; its [run report](rex-split-and-fork-docs/runs/2026-12-12T170544Z/REPORT.md) shows a recorded run. [`rex-review-context-search`](rex-review-context-search/experiment.ts) searches for a change to its review task's `REVIEW.md`; its [run](rex-review-context-search/runs/2026-12-12T181702Z/REPORT.md) was recorded with an earlier runner, before the definition took this shape. [`handoff-brief-scope`](handoff-brief-scope/experiment.ts) stops each session at the first brief a coordinator sends and judges that brief; its [run](handoff-brief-scope/runs/2026-12-12T204635Z/REPORT.md) records the manifest and results in the current format.

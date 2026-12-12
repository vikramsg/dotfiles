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
| `experiment.ts` | The definition: fixture, prompt, rubric and acceptance target, and either the context change or the optimization that searches for one. Its default export is what `src/cli.ts` runs. |
| `manifest.json` | The run's exact configuration and versions: a commit where the definition can be read as it ran, runtime and package versions, model and settings, harness and sandbox, and each task's inputs and refs. It must identify the inputs even after `experiment.ts` changes. |
| `results.json` | Per-trial outcomes, judgments, metrics and costs, by task, with the run's total time and cost. For an optimization, also each searched context's trials, the selected change, and search and final costs kept apart. |
| `REPORT.md` | Findings, decision, limits and cost, with links to `results.json` and `manifest.json`. |

A run record is never edited after it is added; a new run gets a new `<run-id>`, the UTC start time such as `2026-12-12T170544Z`.

## Record a run

The CLI writes raw output to a scratch `--out` directory outside the repository; see [Run an experiment](../README.md#run-an-experiment). `run.json` does not record which code ran, so before a run that counts:

- Commit and push the definition and runner, and start the run from that commit with a clean checkout.
- Note the commit, the definition path, `node --version` and the package versions in `pnpm-lock.yaml`.

Recording the run afterwards is manual:

1. Create `runs/<run-id>/` from `started` in the raw `run.json`.
2. Write `results.json` from each experiment's `result.json`, `assignment.json`, `judgments.json` and `outcome-<trial>.json`, plus the totals in `run.json`; for an optimization, also from `optimization.json` and each `search/` directory. Keep every trial, and leave out local paths, session IDs and credentials.
3. Write `manifest.json` from `run.json` and the notes above.
4. Write `REPORT.md`.

[`rex-split-and-fork-docs`](rex-split-and-fork-docs/experiment.ts) is the first experiment; its [run report](rex-split-and-fork-docs/runs/2026-12-12T170544Z/REPORT.md) shows a recorded run. [`rex-review-context-search`](rex-review-context-search/experiment.ts) searches for a change to its review task's `REVIEW.md`.

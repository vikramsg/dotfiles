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
| `experiment.ts` | The definition: the shared environment, execution and judgment, and each task's prompt, context change or optimization, rubric and target. The `evals run` command loads its default export. |
| `manifest.json` | The run's exact configuration and versions, in the sections of the raw `run.json`: a commit where the definition can be read as it ran, runtime and package versions, model and settings, harnesses and sandbox, and each task's inputs and refs. It must identify the inputs even after `experiment.ts` changes. |
| `results.json` | Per-trial outcomes, judgments, metrics and costs, by task, with the run's total time and cost. For a searched task, also each searched context's trials, the selected change, and search and final costs kept apart. |
| `REPORT.md` | Problem statement, findings, selected candidate diff (even when rejected), decision, limits and cost, with links to `results.json` and `manifest.json`. |

A run record is never edited after it is added; a new run gets a new `<run-id>`, the UTC start time such as `2026-12-12T170544Z`.

## Run an experiment

From the repository root, install the consumer package and run a definition with a path relative to `.agents/evals/`:

```sh
pnpm --dir .agents/evals install
pnpm --dir .agents/evals exec evals run experiments/question-asking/experiment.ts --budget-usd 15
```

See the upstream [credential setup](https://github.com/vikramsg/evals#credentials) and [run options](https://github.com/vikramsg/evals#run-an-experiment) for model costs and the raw output location.

## Record a run

`run.json` does not identify the commit that supplied the definition, so before a run that counts:

- Commit and push the definition and consumer lockfile, and start the run from that commit with a clean checkout.
- Note the commit, the definition path, the Node version and the package versions in `pnpm-lock.yaml`.

Recording the run afterwards is manual:

1. Create `runs/<run-id>/` from `run.id` in the raw `run.json`.
2. Write `results.json` from each task's `result.json`, `assignment.json`, `judgments.json` and `outcome-<trial>.json`, plus `run` and `totals` in `run.json`; for a searched task, also from its `optimization.json` and each `search/` directory. Keep every trial, and leave out local paths, session IDs and credentials.
3. Write `manifest.json` from `run.json` without `totals`, and add what the CLI does not record:
   - in `run.definition`, the commit and its URL;
   - in `environment.runtime`, the pnpm version and the package versions from `pnpm-lock.yaml`;
   - `environment.sandbox`: the sandbox runtime and what a session can read, write and reach, from [What a session can reach](https://github.com/vikramsg/evals#what-a-session-can-reach);
   - in `execution.fixture`, the repository and the ref the commits come from.
4. Write `REPORT.md`.

[`runs/README.md`](runs/README.md) indexes every experiment and its recorded runs.

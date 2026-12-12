# Evals

Tests whether changing only an agent's context, such as one `AGENTS.md` paragraph, makes fresh OpenCode sessions pass a task more often. Each experiment runs both variants in fresh sandboxes, has a blind judge score every outcome and compares pass rates. The [evaluation contract](docs/EVALS_CONTRACT.md) defines the method and the [glossary](GLOSSARY.md) its terms.

Runs on macOS only: the sandbox is [Anthropic's sandbox runtime](https://github.com/anthropics/sandbox-runtime) (SRT), which uses `sandbox-exec` there.

## Set up

Install the dependencies from this directory. pnpm comes from the repository's [`mise/config.toml`](../mise/config.toml), which `just mise` links as the global mise config; pnpm then installs the Node version pinned in `package.json` into `node_modules`:

```sh
mise exec pnpm -- pnpm install
```

## Test

```sh
mise exec pnpm -- pnpm typecheck
mise exec pnpm -- pnpm lint        # Oxlint with Cloudflare's preset, type-aware
mise exec pnpm -- pnpm test        # fast, in-process fakes
mise exec pnpm -- pnpm test:real   # real SRT and embedded OpenCode against a fake model; no paid calls
```

`test:real` and the Rex experiment build fixtures from commits of https://github.com/vikramsg/dotfiles/pull/614 that are not on `main`. In a fresh clone, fetch them first:

```sh
git fetch origin refs/pull/614/head
```

## Run an experiment

Each experiment lives in [`experiments/`](experiments/README.md), which also says how to record a run. Its `experiment.ts` default export returns the parts every task shares and the tasks by ID:

| Section | Holds |
| --- | --- |
| `environment` | The model every session runs on, and its endpoint and settings |
| `execution` | The task sessions' agent and permissions, and the fixture source: base and change commits, excluded paths and base edits |
| `judgment` | The judge's agent and, when there is one, a judge-only reference such as the accepted commit |
| `tasks.<id>.execution` | The prompt, the context change, the withheld paths and the outcome to capture |
| `tasks.<id>.judgment` | The rubric: the task as the judge sees it, its materials, its checks and an example |
| `tasks.<id>.experiment` | Trials per variant and the target pass rate |

Running it calls the paid model for every trial and every judgment.

```sh
mkdir -p ~/evals-runs
EVALS_AZURE_API_KEY=… mise exec pnpm -- pnpm exec node src/cli.ts experiments/rex-split-and-fork-docs/experiment.ts --out ~/evals-runs/rex-1 --budget-usd 15
```

`--out` must name a directory that does not exist yet, in a parent that does, outside the repository: it holds raw output, not a recorded run.

- `--only <task id>` runs one of the definition's tasks, such as `rex-review`; `--trials <n>` overrides the trials per variant, for a pilot.
- Sessions stop starting once the recorded cost passes `--budget-usd`; the comparison is then incomplete. Recorded cost covers sessions that wrote a report and judgments that parsed; a failed session's usage is not counted, so the per-session limits below bound it.
- Each session is stopped after 30 minutes, each judgment after 15, and each session's model requests are capped at 200.

The output directory gets one directory per task:

| File | Holds |
| --- | --- |
| `outcome-<trial>.json` | The outcome: the files or response the task is about, and the session's models, reads, cost and tokens |
| `judgments.json` | Every judgment by blind ID, written before any is matched to a variant |
| `assignment.json` | The order trials started in, and which trial each blind ID belongs to |
| `result.json` | Pass counts and rates per variant and the decision |

`run.json` at the top holds the resolved run configuration and the run's totals:

- `run`: the run ID, start and finish times and the definition's path.
- `environment`, `execution` and `judgment`: the definition's sections with the limits the run applied, the Node version and platform, and judgments per outcome.
- `experiment`: concurrency, trial order, budget and the acceptance rule.
- `tasks`: the tasks that ran, after `--only` and `--trials`, with their check IDs but not the judge's materials or example, which the definition rebuilds from its commits.
- `totals`: the recorded cost, whether it passed the budget and whether the run was stopped.

## What a session can reach

- **Reads:** its own fresh directories, the package-local Node, `node_modules`, and the two source files the session runner imports. The rest of `/Users`, `/Volumes` and the temporary directories is denied. System paths such as `/usr`, `/etc` and `/Applications` stay readable, because SRT's reads are deny-list based.
- **Writes:** its own home and state directories, and its workspace unless it is a judge.
- **Network:** only the host's model relay, through SRT's proxy. The relay accepts the session's synthetic token, forwards only the configured model to the configured endpoint, and adds the real key there.
- **Starting state:** no OpenCode config, sessions or credentials from the host. A task session gets the fixture's own `AGENTS.md`, skills and `.opencode/` config. A judge gets an empty workspace and no tools.

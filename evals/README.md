# Evals

Tests whether changing only an agent's context, such as one `AGENTS.md` paragraph, makes fresh OpenCode sessions pass a task more often. Each experiment runs both variants in fresh sandboxes, has a blind judge score every outcome and compares pass rates. The [evaluation contract](docs/EVALS_CONTRACT.md) defines the method and the [glossary](GLOSSARY.md) its terms.

Runs on macOS only: the sandbox is [Anthropic's sandbox runtime](https://github.com/anthropics/sandbox-runtime) (SRT), which uses `sandbox-exec` there.

## Set up

Install the dependencies from this directory. pnpm comes from the repository's [`mise/config.toml`](../mise/config.toml), which `just mise` links as the global mise config; pnpm then installs the Node version pinned in `package.json` into `node_modules`:

```sh
mise exec pnpm -- pnpm install
```

In a fresh clone, fetch the commits needed to run the experiments:

```sh
git fetch origin refs/pull/614/head
git fetch origin refs/pull/637/head
git fetch origin refs/pull/643/head
```

`test:real` and some experiments run uv scripts inside the sandbox. Install `uv` and Python 3.12 or newer in `/usr/local/bin` or `/opt/homebrew/bin`, for example with Homebrew. Installs under your home directory, such as with mise, do not work in the sandbox.

## Test

```sh
mise exec pnpm -- pnpm typecheck
mise exec pnpm -- pnpm lint        # Oxlint with Cloudflare's preset, type-aware
mise exec pnpm -- pnpm test        # fast, in-process fakes
mise exec pnpm -- pnpm test:real   # real SRT and embedded OpenCode against a fake model; no paid calls
```

## Run an experiment

Each experiment lives in [`experiments/`](experiments/README.md), which also says how to record a run. Its `experiment.ts` default export returns the parts every task shares and the tasks by ID:

| Section | Holds |
| --- | --- |
| `environment` | The model every session runs on, and its endpoint and settings |
| `execution` | The task sessions' agent and permissions, and the fixture source: base and change commits, excluded paths, base edits and, optionally, upstream repositories |
| `judgment` | The judge's agent and, when there is one, a judge-only reference such as the accepted commit |
| `tasks.<id>.execution` | The prompt, the withheld paths, the outcome to capture, optionally a `stopCondition`, and either the context change or an `optimization` that searches for one |
| `tasks.<id>.judgment` | The rubric: the task as the judge sees it, its materials, its checks and an example |
| `tasks.<id>.experiment` | Trials per variant and the target pass rate |

Running it calls the paid model for every trial, every judgment and every optimizer model call.

```sh
mkdir -p ~/evals-runs
EVALS_AZURE_API_KEY=… mise exec pnpm -- pnpm exec node src/cli.ts experiments/rex-split-and-fork-docs/experiment.ts --out ~/evals-runs/rex-1 --budget-usd 15
```

`--out` must name a directory that does not exist yet, in a parent that does, outside the repository: it holds raw output, not a recorded run.

- `--only <task id>` runs one of the definition's tasks, such as `rex-review`; `--trials <n>` overrides the trials per variant, for a pilot.
- `--budget-usd` is an admission threshold, not a cap: once the recorded cost passes it, no new session or optimizer model call starts, and work already running finishes. The comparison is then incomplete. Recorded cost covers sessions that wrote a report, judgments that parsed and optimizer model calls; a failed session's usage is not counted, so the per-session limits below bound it.
- Each session is stopped after 30 minutes, each judgment after 15, and each session's model requests are capped at 200.
- A task session runs until the agent finishes, unless the task's `stopCondition` is `{"kind": "file-created", "path": …}`. Then the runner checks for that fixture file about every quarter second and, once it is a regular file, interrupts the session; the outcome is captured after the session has stopped.
  - Nothing may exist at the path when the session starts.
  - The stop lags the file by up to a quarter second plus the interrupt, and the outcome is read afterwards, not at the moment the file appeared. A file written in several steps, or changed during that lag, can be captured part-written or changed. Have whatever writes the file publish it complete and only once, for example by writing a temporary file and hard-linking it into place.
  - A session that ends by itself, without the file or with it, is captured as usual. One that ended by itself without succeeding is an error, never a stop.

The output directory gets one directory per task:

| File | Holds |
| --- | --- |
| `outcome-<trial>.json` | The outcome: the files or response the task is about, and the session's models, reads, cost, tokens and how it ended: `finished` by itself, or `stopped` by its stop condition |
| `judgments.json` | Every judgment by blind ID, written before any is matched to a variant |
| `assignment.json` | The order trials started in, and which trial each blind ID belongs to |
| `result.json` | Pass counts and rates per variant and the decision |

`run.json` at the top holds the resolved run configuration and the run's totals:

- `run`: the run ID, start and finish times and the definition's path.
- `environment`, `execution` and `judgment`: the definition's sections with the limits the run applied, the Node version and platform, and judgments per outcome.
- `experiment`: concurrency, trial order, budget and the acceptance rule.
- `tasks`: the tasks that ran, after `--only` and `--trials`, with their check IDs but not the judge's materials or example, which the definition rebuilds from its commits.
- `totals`: the recorded cost, whether it passed the budget and whether the run was stopped, and for each searched task its search cost and whether a change was selected.

### Give task sessions an upstream repository

A review of a change that updates a tool may need the tool's own history. The fixture source's `upstreamRepositories` names each such repository with its URL and pinned refs:

```ts
upstreamRepositories: {
  leaf: { url: "https://github.com/DeepanshuMishraa/leaf.git", refs: { "v0.20.2": "9dfeb0a…", "v0.21.2": "7c7d1ff…" } },
},
```

- Before any session, the CLI fetches each repository's pinned commits once, by commit ID, over public HTTPS with no user git config or credentials. Other URL schemes, such as SSH, and URLs with credentials are refused. A ref moved or pushed upstream later cannot change what a session sees.
- Every task session gets a fresh bare copy at `../upstream/<name>` from its workspace: a tag per ref, the history of those commits and nothing else, `HEAD` detached at the last ref listed, and no remote. Git commands such as `git -C ../upstream/leaf log v0.20.2..v0.21.2` work in it, and OpenCode's tools read it without a permission prompt. The task's prompt says where it is.
- Judges never get a copy.
- The pins are part of `execution.fixture` in `run.json`.

### Search for a context change

A task's `execution` can hold an `optimization` instead of a context change: the context files a change may edit, the optimizer's token price, and a search budget of proposals and trials per proposal. The editable files cannot be the task's outcome files or files it withholds, so a proposal cannot write the answer. The optimizer uses the definition's one model, and the search judges with the task's rubric and the definition's judge. [`rex-review-context-search`](experiments/rex-review-context-search/experiment.ts) is one. Running the task:

1. Runs the starting context's search trials, then lets [Ax](https://github.com/ax-llm/ax)'s GEPA optimizer propose new text for the editable files from each search trial's full response, whether it passed and the blind judge's reasons for the required checks it failed; the frozen judgments keep every check's reason. Each proposal runs on fresh search trials, judged blind like an experiment's. A proposal that names a file of the task's change, or that is the file wrapped as a JSON string, is refused before it runs.
2. Selects the proposal with the highest search pass rate, the first generated on ties, even when the starting context scored higher.
3. Writes `optimization.json` with every search score and the selected change, then runs the task's experiment with the selected change against the starting context. Only that experiment's result says whether the change helps.

The search stops, and the task fails without a selected change, at the first search trial without an outcome or judgment, failed optimizer model call or spent budget. A searched task's directory also holds:

| File | Holds |
| --- | --- |
| `search/<proposal>-<slots>/` | One searched context's outcomes, frozen judgments and blind assignment; `starting` is the starting context |
| `optimization.json` | Each searched context's pass rate and judge feedback, refused proposals, the selected change and the search cost |

## What a session can reach

- **Reads:** its own fresh directories, the package-local Node, `node_modules`, and the two source files the session runner imports. The rest of `/Users`, `/Volumes` and the temporary directories is denied. System paths such as `/usr`, `/etc` and `/Applications` stay readable, because SRT's reads are deny-list based.
- **Writes:** its own home and state directories, and its workspace unless it is a judge. A task session's upstream repositories are read-only.
- **Network:** only the host's model relay, through SRT's proxy. The relay accepts the session's synthetic token, forwards only the configured model to the configured endpoint, and adds the real key there.
- **System services:** the Mach services SRT allows, plus `com.apple.SystemConfiguration.configd`, so uv can read the system proxy settings when it starts; without it, uv-backed scripts in a fixture cannot run.
- **Starting state:** no OpenCode config, sessions or credentials from the host. A task session gets the fixture's own `AGENTS.md`, skills and `.opencode/` config. A judge gets an empty workspace and no tools.

## Notes

- Optimizations depend strongly on whether the judge is judging the right thing.
- Reports should trace how agents behaved during trials so that we can figure out if the optimization is real
- Tuning is also required to see which files should be included in edit scope 
- Generalizability is an issue since it maybe overconstraining the instruction to solve that one problem. So we need to start gathering more data before accepting a change
- Reviewer may not do well if we are changing code and doing an experiment in the same PR. So let's separate out the 2.


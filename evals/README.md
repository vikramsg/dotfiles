# Evals

Tests whether changing only an agent's context, such as one `AGENTS.md` paragraph, makes fresh OpenCode sessions pass a task more often. Each experiment runs both variants in fresh sandboxes, has a blind judge score every outcome and compares pass rates. The [evaluation contract](docs/EVALS_CONTRACT.md) defines the method and the [glossary](GLOSSARY.md) its terms.

Runs on macOS only: the sandbox is [Anthropic's sandbox runtime](https://github.com/anthropics/sandbox-runtime) (SRT), which uses `sandbox-exec` there.

## Set up

Install the dependencies from this directory. pnpm comes from the repository's [`mise/config.toml`](../mise/config.toml), which `just mise` links as the global mise config; pnpm then installs the Node version pinned in `package.json` into `node_modules`:

```sh
mise exec pnpm -- pnpm install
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
| `environment` | The model every session, judge call and optimizer call runs on, its endpoint and settings, and the token price judge and optimizer calls are billed at |
| `execution` | The task sessions' agent and permissions, and the fixture source: base and change commits, excluded paths, base edits and, optionally, upstream repositories |
| `judgment` | When there is one, a judge-only reference such as the accepted commit |
| `search`, `holdout` | Optional: one search across several tasks and the tasks whose pooled result decides acceptance; see [`DefinitionSearch` and `Holdout`](src/models.ts) |
| `tasks.<id>.execution` | The prompt, the withheld paths, the outcome to capture, optionally a `stopCondition`, the task's own `fixture` and a `bin` directory, and the context change, an `optimization` that searches for one, or neither when the task runs the definition's `search` |
| `tasks.<id>.judgment` | The rubric: the task as the judge sees it, its materials, its checks and an example |
| `tasks.<id>.experiment` | Trials per variant and the target pass rate |

Running it calls the paid model for every trial, every judgment and every optimizer model call.

```sh
EVALS_AZURE_API_KEY=… mise exec pnpm -- pnpm exec node src/cli.ts experiments/rex-split-and-fork-docs/experiment.ts --budget-usd 15
```

The run writes raw output, not a recorded run, to `.agents/evals/<run id>/` at the repository root, which git ignores.

- `--only <task id>` runs one of the definition's tasks, such as `rex-review`; `--trials <n>` overrides the trials per variant, for a pilot.
- `--budget-usd` is an admission threshold, not a cap: once the recorded cost passes it, no new session, judgment or optimizer model call starts, and work already running finishes. The comparison is then incomplete, even when every outcome was captured but some are unjudged. Recorded cost covers sessions that wrote a report, judge calls that answered, including replies that were not a valid verdict, and optimizer model calls; a failed session's or failed judge call's usage is not counted, so the limits below bound it.
- Each session is stopped after 30 minutes, each judgment after 15, and each session's model requests are capped at 200.
- A task's `stopCondition` ([`src/models.ts`](src/models.ts)) says when its session ends. A session that ends by itself is captured as usual either way, and one that ended by itself without succeeding is an error, never a stop.
  - `{"kind": "completion"}`, the default: when the agent finishes.
  - `{"kind": "file-created", "path": …}`: once that fixture file exists as a regular file. Nothing may exist at the path when the session starts. The outcome is read after the session has stopped, so a file written in several steps, or changed meanwhile, can be captured part-written or changed: have whatever writes it publish it complete and only once, for example by writing a temporary file and hard-linking it into place.
  - `{"kind": "question"}`: once the agent raises a form with OpenCode's `question` tool. The first form's questions and options are recorded, and a `response` outcome shows them to the judge beside the final response. The harness must not deny `question`, or the session can only run to completion.
- An outcome of `{"kind": "response", "paths": […]}` gives the judge the final response and those files' final content.
- `bin` names a fixture directory the agent's PATH starts with, for stand-ins of the tools a task calls. A base edit that adds a file there needs `"executable": true`.

The output directory gets one directory per task:

| File | Holds |
| --- | --- |
| `outcome-<trial>.json` | The outcome: the files or response the task is about, and the session's models, reads, cost, tokens and how it ended: `finished` by itself, `stopped` by its stop file, or `asked`, with the question form that stopped it |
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

When a task needs another project's history, such as the tool a change updates, add the repository with its pinned refs to the fixture source's `upstreamRepositories`, and say in the task's prompt where it is. [`UpstreamRepository`](src/models.ts) describes what each session gets.

### Search for a context change

A task's `execution` can hold an `optimization` instead of a context change: the context files a change may edit and a search budget of proposals and trials per proposal. The editable files cannot be the task's outcome files or files it withholds, so a proposal cannot write the answer. The optimizer uses the definition's one model, and the search judges with the task's rubric. [`rex-review-context-search`](experiments/rex-review-context-search/experiment.ts) is one. Running the task:

1. Runs the starting context's search trials, then lets [Ax](https://github.com/ax-llm/ax)'s GEPA optimizer propose new text for the editable files from each search trial's full response, whether it passed and the blind judge's reasons for the required checks it failed; the frozen judgments keep every check's reason. Each proposal runs on fresh search trials, judged blind like an experiment's. A proposal that names a file of the task's change is refused before it runs.
2. Selects, among the proposals whose search pass rate is higher than the starting context's, the one with the highest, the first generated on ties.
3. Writes `optimization.json` with every search score and the selected change, then runs the task's experiment with the selected change against the starting context. Only that experiment's result says whether the change helps. When no proposal beats the starting context, no experiment runs and the result is `not-accepted`.

The search ends early, with no further proposals, once the starting context or a proposal passes every search trial. It stops, and the task fails without a selected change, at the first search trial without an outcome or judgment, failed optimizer model call or spent budget. A searched task's directory also holds:

| File | Holds |
| --- | --- |
| `search/<proposal>-<task>-<slots>/` | One searched context's outcomes, frozen judgments and blind assignment for one task; `starting` is the starting context |
| `optimization.json` | Each searched context's pass rate and judge feedback, refused proposals, the selected change and the search cost |

A definition's `search` writes the same files to `shared-search/` at the top, and its `holdout` decision goes to `holdout.json`.

## What a session can reach

- **Reads:** its own fresh directories, the package-local Node, `node_modules`, and the two source files the session runner imports. The rest of `/Users`, `/Volumes` and the temporary directories is denied. System paths such as `/usr`, `/etc` and `/Applications` stay readable, because SRT's reads are deny-list based.
- **Writes:** its own home and state directories, and its workspace. A task session's upstream repositories are read-only.
- **Network:** only the host's model relay, through SRT's proxy. The relay accepts the session's synthetic token, forwards only the configured model to the configured endpoint, and adds the real key there.
- **System services:** the Mach services SRT allows, plus `com.apple.SystemConfiguration.configd`, so uv can read the system proxy settings when it starts; without it, uv-backed scripts in a fixture cannot run.
- **Starting state:** no OpenCode config, sessions or credentials from the host. A task session gets the fixture's own `AGENTS.md`, skills and `.opencode/` config.

## Notes

- Optimizations depend strongly on whether the judge is judging the right thing.
- Reports should trace how agents behaved during trials so that we can figure out if the optimization is real
- Tuning is also required to see which files should be included in edit scope 
- Generalizability is an issue since it maybe overconstraining the instruction to solve that one problem. So we need to start gathering more data before accepting a change
- Reviewer may not do well if we are changing code and doing an experiment in the same PR. So let's separate out the 2.
- Running evals often tells us what is left ambiguous. Its a glimpse into what words mean to agents


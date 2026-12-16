# Evals

Tests whether changing only an agent's context, such as one `AGENTS.md` paragraph, makes fresh OpenCode sessions pass a task more often. Each experiment runs the starting context and one or more candidate contexts in fresh sandboxes, has a blind judge score every outcome and compares each candidate's pass rate with the starting context's. The [evaluation contract](docs/EVALS_CONTRACT.md) defines the method and the [glossary](GLOSSARY.md) its terms.

Runs on macOS only: the sandbox is [Anthropic's sandbox runtime](https://github.com/anthropics/sandbox-runtime) (SRT), which uses `sandbox-exec` there.

## Set up

Install the dependencies from this directory. pnpm comes from the repository's [`mise/config.toml`](../mise/config.toml), which `just mise` links as the global mise config; pnpm then installs the Node version pinned in `package.json` into `node_modules`:

```sh
mise exec pnpm -- pnpm install
```

`test:real` and some experiments run uv scripts inside the sandbox. Install `uv` and Python 3.12 or newer in `/usr/local/bin` or `/opt/homebrew/bin`, for example with Homebrew. Installs under your home directory, such as with mise, do not work in the sandbox.

Task sessions on a Claude subscription run the Claude Code binary that `pnpm install` puts in `node_modules`, and sign in with a long-lived subscription token. Create one with Claude Code's `claude setup-token` and pass it as `EVALS_CLAUDE_CODE_OAUTH_TOKEN` when you run such an experiment.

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
| `environment` | `model`: the Azure model every judge and optimizer call runs on, its endpoint and settings, and the token price those calls are billed at. `sessionModel`, optional: the model task sessions run on instead of `model`, such as `{ "providerID": "claude-agent", "id": "opus", "variant": "medium" }` for Claude Opus on a Claude subscription |
| `execution` | The task sessions' agent and permissions, and the fixture source: base and change commits, excluded paths, base edits and, optionally, upstream repositories |
| `judgment` | When there is one, a judge-only reference such as the accepted commit |
| `search`, `holdout` | Optional: one search across several tasks and the tasks whose pooled result decides acceptance; see [`DefinitionSearch` and `Holdout`](src/models.ts) |
| `tasks.<id>.execution` | The prompt, the withheld paths, the outcome to capture and the `candidates`; optionally a `stopCondition`, the task's own `fixture`, a `seed`, a `bin` directory and `simulationErrorPaths`, described below |
| `tasks.<id>.execution.candidates` | The candidate contexts by name, such as `manual` and `gepa`. Each is a `contextChange`, an `optimization` that searches for one, or `{ "search": "definition" }` to run the change the definition's `search` selects |
| `tasks.<id>.judgment` | The rubric: the task as the judge sees it, its materials, its checks and an example |
| `tasks.<id>.experiment` | Trials per variant and the target pass rate |

Every candidate of a task is compared with the same baseline trials, and each gets its own decision.

Running it calls the paid model for every Azure trial, every judgment and every optimizer model call. Sessions on `claude-agent` run on the Claude subscription and report no cost; judging still calls Azure.

```sh
EVALS_AZURE_API_KEY=… mise exec pnpm -- pnpm exec node src/cli.ts experiments/rex-split-and-fork-docs/experiment.ts --budget-usd 15
```

Add `EVALS_CLAUDE_CODE_OAUTH_TOKEN=…` when the definition's `sessionModel` is on `claude-agent`.

The run writes raw output, not a recorded run, to `.agents/evals/<run id>/` at the repository root, which git ignores.

- `--only <task id>` runs one of the definition's tasks, such as `rex-review`; `--trials <n>` overrides the trials per variant, for a pilot.
- `--candidate <name>`, repeatable, compares only the named candidates with the baseline; every selected task must have at least one of them. `--baseline-only` runs no candidate, to measure the baseline's pass rate before writing or searching for a change. Neither runs a search that no remaining candidate needs.
- `--concurrency <n>` sets how many sessions and judgments run at once: by default 2 for `claude-agent` sessions, which share one subscription's rate limits, and 3 otherwise.
- `--budget-usd` is an admission threshold, not a cap: once the recorded cost passes it, no new session, judgment or optimizer model call starts, and work already running finishes. The comparison is then incomplete, even when every outcome was captured but some are unjudged. Recorded cost covers sessions that wrote a report, judge calls that answered, including replies that were not a valid verdict, and optimizer model calls; a failed session's or failed judge call's usage is not counted, so the limits below bound it.
- Each session is stopped after 30 minutes and each judgment after 15. The harness agent takes at most 200 model steps per prompt.

### Stop a session early

A task session runs until the agent finishes, unless the task's `stopCondition` says otherwise. The runner checks for the condition about every quarter second, interrupts the session once it holds, and captures the outcome after the session has stopped.

- `{"kind": "file-created", "path": …}` stops the session once that fixture file is a regular file.
  - Nothing may exist at the path when the session starts.
  - The stop lags the file by up to a quarter second plus the interrupt, and the outcome is read afterwards, not at the moment the file appeared. A file written in several steps, or changed during that lag, can be captured part-written or changed. Have whatever writes the file publish it complete and only once, for example by writing a temporary file and hard-linking it into place.
- `{"kind": "question"}` stops the session at the first question the agent raises to the user with OpenCode's question tool. The outcome records that question's text, options and whether several or a custom answer are allowed, and the judge sees it under "Question raised to the user". The harness must not deny the `question` permission.

A session that ends by itself, with or without its stop condition met, is captured as usual. One that ended by itself without succeeding is an error, never a stop.

### Continue a conversation

A task's `seed` holds earlier turns, `{"role": "user" | "assistant", "text": …}`, alternating and starting with a user turn and ending with an assistant turn. The session starts as that conversation, on the session's model, and `prompt` is the next user turn. The turns are text only; for a longer real conversation, write each tool call into its turn as text.

### Simulate commands

A task's `bin` names a fixture directory, such as `stand-ins`, that is put first on the session's `PATH`, so a stand-in script there runs in place of a real command. Add a stand-in with a base edit `{"kind": "add", "path": …, "content": …, "executable": true}`.

A stand-in can log each call to a fixture file, and a response outcome can capture that file with `{"kind": "response", "paths": […]}`, so the judge sees what the agent ran beside what it said. When a stand-in meets a call it does not simulate, it writes one of the task's `simulationErrorPaths`; a trial after which such a file exists has no outcome, because the agent worked in a world other than the one the task describes, though its cost still counts toward the budget. The comparison is then incomplete, rather than the agent failing.

The output directory gets one directory per task:

| File | Holds |
| --- | --- |
| `outcome-<trial>.json` | The outcome: the files or response the task is about, and the session's models, reads, cost, tokens and how it ended: `finished` by itself, `stopped` for its stop file, or `asked` with the question it stopped at |
| `judgments.json` | Every judgment by blind ID, written before any is matched to a variant |
| `assignment.json` | The order trials started in, and which trial each blind ID belongs to |
| `result.json` | The baseline's pass count and rate, and each candidate's with its decision |

`run.json` at the top holds the resolved run configuration and the run's totals:

- `run`: the run ID, start and finish times and the definition's path.
- `environment`, `execution` and `judgment`: the definition's sections with the limits the run applied, the session model, the Node version and platform, and judgments per outcome. No credential is recorded.
- `experiment`: concurrency, trial order, budget and the acceptance rule.
- `tasks`: the tasks that ran, after `--only`, `--trials`, `--candidate` and `--baseline-only`, with their check IDs but not the judge's materials or example, which the definition rebuilds from its commits.
- `totals`: the recorded cost, whether it passed the budget and whether the run was stopped, and for each searched task its search cost and whether a change was selected.

### Give task sessions an upstream repository

When a task needs another project's history, such as the tool a change updates, add the repository with its pinned refs to the fixture source's `upstreamRepositories`, and say in the task's prompt where it is. [`UpstreamRepository`](src/models.ts) describes what each session gets.

### Search for a context change

A task's candidate can be an `optimization` instead of a context change: the context files a change may edit and a search budget of proposals and trials per proposal. The editable files cannot be the task's outcome files or files it withholds, so a proposal cannot write the answer. The optimizer uses the definition's `model`, and the search judges with the task's rubric. [`rex-review-context-search`](experiments/rex-review-context-search/experiment.ts) is one. Running the task:

1. Runs the starting context's search trials, then lets [Ax](https://github.com/ax-llm/ax)'s GEPA optimizer propose new text for the editable files from each search trial's full response, whether it passed and the blind judge's reasons for the required checks it failed; the frozen judgments keep every check's reason. Each proposal runs on fresh search trials, judged blind like an experiment's. A proposal that names a file of the task's change is refused before it runs.
2. Selects, among the proposals whose search pass rate is higher than the starting context's, the one with the highest, the first generated on ties.
3. Writes `optimization.json` with every search score and the selected change, then compares the selected change with the starting context in the task's experiment. Only that experiment's result says whether the change helps. When no proposal beats the starting context, the candidate runs no trials and its decision is `not-accepted`.

The search ends early, with no further proposals, once the starting context or a proposal passes every search trial. It stops, and the task fails without a selected change, at the first search trial without an outcome or judgment, failed optimizer model call or spent budget. A searched task's directory also holds, under `<candidate>/`:

| File | Holds |
| --- | --- |
| `search/<proposal>-<task>-<slots>/` | One searched context's outcomes, frozen judgments and blind assignment for one task; `starting` is the starting context |
| `optimization.json` | Each searched context's pass rate and judge feedback, refused proposals, the selected change and the search cost |

A definition's `search` writes the same files to `shared-search/` at the top, and its `holdout` decision goes to `holdout.json`.

## What a session can reach

- **Reads:** its own fresh directories, the package-local Node, `node_modules`, which holds the Claude Code binary `claude-agent` sessions run, and the two source files the session runner imports. The rest of `/Users`, `/Volumes` and the temporary directories is denied. System paths such as `/usr`, `/etc` and `/Applications` stay readable, because SRT's reads are deny-list based.
- **Writes:** its own home and state directories, and its workspace. A task session's upstream repositories are read-only.
- **Network:** only the session model's API host, through SRT's proxy: the Azure endpoint's host, or `api.anthropic.com` for `claude-agent`. Every other host is refused.
- **Credentials:** the session model's own: the Azure API key in the session's OpenCode config, or the Claude subscription token in the runner's environment. The agent's tools can read them; the network rule keeps them from reaching any other host. They are removed with the session's directories and are never written to `run.json`. A trial whose outcome holds the credential has no outcome, so the credential never reaches the judge or the run's files.
- **System services:** the Mach services SRT allows, plus `com.apple.SystemConfiguration.configd`, so uv can read the system proxy settings when it starts; without it, uv-backed scripts in a fixture cannot run.
- **Starting state:** no OpenCode config, sessions, Claude Code settings or history from the host. A task session gets the fixture's own `AGENTS.md`, skills and `.opencode/` config.

## Notes

- Optimizations depend strongly on whether the judge is judging the right thing.
- Reports should trace how agents behaved during trials so that we can figure out if the optimization is real
- Tuning is also required to see which files should be included in edit scope 
- Generalizability is an issue since it maybe overconstraining the instruction to solve that one problem. So we need to start gathering more data before accepting a change
- Reviewer may not do well if we are changing code and doing an experiment in the same PR. So let's separate out the 2.
- Running evals often tells us what is left ambiguous. Its a glimpse into what words mean to agents


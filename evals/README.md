# Evals

Tests whether changing only an agent's context, such as one `AGENTS.md` paragraph, makes fresh OpenCode sessions pass a task more often. Each experiment runs the baseline and each candidate in fresh sandboxes, has a blind judge score every outcome and compares pass rates. The [evaluation contract](docs/EVALS_CONTRACT.md) defines the method and the [glossary](GLOSSARY.md) its terms.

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
| `environment` | The model judge and optimizer calls run on, and task sessions unless `sessionModel` is set, with its endpoint, settings and token price; optionally `sessionModel`, a Claude Agent model for task sessions (see [Replay a conversation on Claude Agent](#replay-a-conversation-on-claude-agent)) |
| `execution` | The task sessions' agent and permissions, and the fixture source: base and change commits, excluded paths, base edits and, optionally, upstream repositories |
| `judgment` | When there is one, a judge-only reference such as the accepted commit |
| `search`, `holdout` | Optional: one search across several tasks and the tasks whose pooled result decides acceptance; see [`DefinitionSearch` and `Holdout`](src/models.ts) |
| `checkBaseline` | Optional: a function that sees every task's [`BaselineSummary`](src/models.ts), its pass counts and each check's pass and fail counts, once its judgments are frozen, and returns null to go on or the reason to stop the run before any search or candidate trial, such as a baseline that does not reproduce a historical decision |
| `tasks.<id>.execution` | The prompt, the withheld paths, the outcome to capture, optionally a `stopCondition`, the task's own `fixture`, a `bin` directory, a `scenario` and a `replay`, and the candidates: one context change, an `optimization` that searches for one, neither when the task runs the definition's `search`, or `candidates`, named candidates that are each a `contextChange` or `{"search": "definition"}` |
| `tasks.<id>.judgment` | The rubric: the task as the judge sees it, its materials, its checks and an example |
| `tasks.<id>.experiment` | Trials per variant and the target pass rate |

Running it calls the paid model for every trial, every judgment and every optimizer model call. A definition with a `sessionModel` also needs `EVALS_ANTHROPIC_API_KEY`.

```sh
EVALS_AZURE_API_KEY=… mise exec pnpm -- pnpm exec node src/cli.ts experiments/rex-split-and-fork-docs/experiment.ts --budget-usd 15
```

A run goes in three phases, each finished before the next starts:

1. Every task's baseline trials, judged blind and frozen. In a run that searches or has `checkBaseline`, a baseline with a trial that has no outcome or no judgment stops the run here, before any search; in other runs that task's comparison is incomplete and the other tasks go on. Otherwise `checkBaseline`, when the definition has one, sees the summaries and can stop it. Each summary is also in the task's `baseline/summary.json`.
2. Every search: the definition's `search` and each task's own `optimization`. Each writes its selected change, and each task then writes `candidates.json` with every candidate's change, null for a search that selected none.
3. Each task's candidates that have a change, in one shuffled order and judged blind together, each compared with the task's one set of baseline trials. A candidate without a change is `not-accepted` with no trials; the task's other candidates still run.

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
- `scenario` holds data for the stand-ins by path, such as the results they fake. The definition can read it from files git ignores: before each session the host writes it into a directory outside the workspace that the session can read but not write, `$EVALS_SCENARIO`, and `run.json` records only each file's SHA-256.
- `simulationErrorPaths` names workspace files whose presence after the session makes the trial an error, never judged, such as a stand-in's log of requests it could not answer. Before the session's directories are removed, however the session ended, those files are kept, owner-readable only, in the phase directory's `diagnostics/<trial>/` for diagnosis; they can hold scenario values, so they never go into a recorded run.
- Stand-ins can write into `$EVALS_ACTIONS`, a writable directory outside the workspace, such as a log of the actions they faked. The outcome's `actionPaths` names the files there the judge sees, as `actions/<path>`.

The output directory gets one directory per task. Its `baseline/` and `candidates/` directories each hold one phase's trials:

| File | Holds |
| --- | --- |
| `outcome-<trial>.json` | The outcome: the files or response the task is about, and the session's models, agents, reads, cost, tokens and how it ended: `finished` by itself, `stopped` by its stop file, or `asked`, with the question form that stopped it. A Claude Agent session's outcome also holds `relay`, what the relay saw of its model requests |
| `judgments.json` | Every judgment of the phase by blind ID, written before any is matched to a variant |
| `assignment.json` | The order the phase's trials started in, and which trial each blind ID belongs to |

Beside them, the task's directory holds:

| File | Holds |
| --- | --- |
| `candidates.json` | Each candidate's context change, written before any candidate trial starts |
| `result.json` | The baseline's pass count and rate, and each candidate's with its decision |

`run.json` at the top holds the resolved run configuration and the run's totals:

- `run`: the run ID, start and finish times and the definition's path.
- `environment`, `execution` and `judgment`: the definition's sections with the limits the run applied, the Node version and platform, and judgments per outcome.
- `experiment`: concurrency, trial order, budget and the acceptance rule.
- `tasks`: the tasks that ran, after `--only` and `--trials`, with their check IDs but not the judge's materials or example, which the definition rebuilds from its commits. A replay is recorded as its message count and SHA-256, and a scenario as each file's SHA-256, never their content.
- `totals`: the recorded cost, whether it passed the budget, whether the run was stopped and, as `baselineStop`, why the run stopped after its baselines, and for each searched task its search cost and whether a change was selected.

### Give task sessions an upstream repository

When a task needs another project's history, such as the tool a change updates, add the repository with its pinned refs to the fixture source's `upstreamRepositories`, and say in the task's prompt where it is. [`UpstreamRepository`](src/models.ts) describes what each session gets.

### Search for a context change

A task's `execution` can hold an `optimization` instead of a context change: the context files a change may edit and a search budget of proposals and trials per proposal. The editable files cannot be the task's outcome files or files it withholds, so a proposal cannot write the answer. The optimizer uses the definition's one model, and the search judges with the task's rubric. [`rex-review-context-search`](experiments/rex-review-context-search/experiment.ts) is one. Running the task:

1. Runs the starting context's search trials, then lets [Ax](https://github.com/ax-llm/ax)'s GEPA optimizer propose new text for the editable files from each search trial's full response, whether it passed and the blind judge's reasons for the required checks it failed; the frozen judgments keep every check's reason. Each proposal runs on fresh search trials, judged blind like an experiment's. A proposal that names a file of the task's change is refused before it runs.
2. Selects, among the proposals whose search pass rate is higher than the starting context's, the one with the highest, the first generated on ties.
3. Writes `optimization.json` with every search score and the selected change. The task's experiment then compares the selected change with its baseline trials, which ran before the search; only that comparison says whether the change helps. When no proposal beats the starting context, that candidate is `not-accepted` with no trials.

The search ends early, with no further proposals, once the starting context or a proposal passes every search trial. It stops, and the task fails without a selected change, at the first search trial without an outcome or judgment, failed optimizer model call or spent budget. A searched task's directory also holds:

| File | Holds |
| --- | --- |
| `search/<proposal>-<task>-<slots>/` | One searched context's outcomes, frozen judgments and blind assignment for one task; `starting` is the starting context |
| `optimization.json` | Each searched context's pass rate and judge feedback, refused proposals, the selected change and the search cost |

A definition's `search` writes the same files to `shared-search/` at the top, and its `holdout` decision for each candidate name goes to `holdout.json`. A candidate is accepted on the holdout when its pooled pass rate is strictly higher than the baseline's and at least its pooled target, each holdout task's target weighted by the candidate's trials of that task. The search never sees a baseline or holdout trial: it runs its own search trials on its own tasks only.

## Replay a conversation on Claude Agent

A task can start its session from an earlier conversation, such as the one an agent was in when it made a decision under test, on the same model and Claude Code version it ran on. Set `environment.sessionModel` to a [`ClaudeAgentModel`](src/models.ts): OpenCode's Claude Agent provider, alias and variant, the API model every agent step must use, the pinned Claude Code, the Anthropic endpoint and the price of every model a session may call. The pinned Claude Code is the optional dependency `@anthropic-ai/claude-agent-sdk-darwin-arm64`, which pnpm installs only on macOS on Apple silicon; elsewhere a run with a `sessionModel` fails at the start.

The task's `execution.replay` holds the conversation as Claude Code sends it, and its `prompt` a string that occurs nowhere else. In every agent step, a request with tools, the relay puts the replay in place of the prompt:

- Claude Code's own environment block and reminders, such as the git status, describe the trial's workspace and stay where a fresh request has them; [`checkAgentStep`](src/messages.ts) places them. The replay adds no reminders beyond its own system messages.
- File segments show the variant's files before the agent changes them, through the definition's `render` function, so each variant's skill or guide text reads as if the original session had read it.
- The original checkout paths in `workspacePaths` read as the trial's workspace.

A trial is an error, never judged, when:

- an agent step lacks the prompt, repeats it or does not extend the step before it, as a compaction would; OpenCode's automatic compaction is off for these sessions;
- an agent step asks for another model, or another effort at the top level or as its effective per-turn effort, the last one a system message sets in the request as sent, including the replay's, or comes from another Claude Code version, or a response reports another model;
- an auxiliary request, such as a session title, names an unpriced model or exceeds six per session;
- an assistant message ran on another model reference or agent, or no agent step reached the relay.

OpenCode reports these sessions as free, so the outcome's cost is the relay's recorded usage at the definition's prices. The outcome's `relay.replaySha256` identifies the replay as the trial's variant rendered it, so trials of one variant share it. The relay also records the thinking configuration and effort each agent step asked for and how many thinking blocks its response held; a response without one does not show thinking was off.

What still differs from the original session:

- The replay has no thinking blocks, whose signatures bind them to the original conversation, so the model continues without its earlier reasoning. Anthropic documents that it may turn thinking off for a history it finds incompatible.
- Every arm runs the OpenCode version in `package.json`. Sessions recorded on OpenCode 2.4.4 or 2.4.5 saw a different Code Mode tool catalog in the system prompt and different wording in the `execute` tool's description; in fakes, their messages, other tools and request fields matched.
- Session titles are generated from the task's prompt, not from the replayed conversation.
- The environment block and git status describe the trial's workspace and date, not the original's.
- A subagent's model calls carry no replay and are refused.

## What a session can reach

- **Reads:** its own fresh directories, including its scenario, the package-local Node, `node_modules`, which holds the pinned Claude Code, and the two source files the session runner imports. The rest of `/Users`, `/Volumes` and the temporary directories is denied. System paths such as `/usr`, `/etc` and `/Applications` stay readable, because SRT's reads are deny-list based.
- **Writes:** its own home and state directories, and its workspace. A task session's upstream repositories are read-only.
- **Network:** only the host's model relay, through SRT's proxy. The relay accepts the session's synthetic token, forwards only what the token allows to the configured endpoint, and adds the real key there.
- **System services:** the Mach services SRT allows, plus `com.apple.SystemConfiguration.configd`, so uv can read the system proxy settings when it starts; without it, uv-backed scripts in a fixture cannot run.
- **Starting state:** no OpenCode config, sessions or credentials from the host. A task session gets the fixture's own `AGENTS.md`, skills and `.opencode/` config.

## Notes

- Optimizations depend strongly on whether the judge is judging the right thing.
- Reports should trace how agents behaved during trials so that we can figure out if the optimization is real
- Tuning is also required to see which files should be included in edit scope 
- Generalizability is an issue since it maybe overconstraining the instruction to solve that one problem. So we need to start gathering more data before accepting a change
- Reviewer may not do well if we are changing code and doing an experiment in the same PR. So let's separate out the 2.
- Running evals often tells us what is left ambiguous. Its a glimpse into what words mean to agents


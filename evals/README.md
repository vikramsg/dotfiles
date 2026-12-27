# Evals

Tests whether changing only an agent's context, such as one `AGENTS.md` paragraph, makes fresh OpenCode sessions pass a task more often. Each experiment runs the starting context and one or more candidate contexts in fresh sandboxes, has a blind judge score every outcome and compares each candidate's pass rate with the starting context's. The [evaluation contract](docs/EVALS_CONTRACT.md) defines the method and the [glossary](GLOSSARY.md) its terms.

Task sessions use [Anthropic's sandbox runtime](https://github.com/anthropics/sandbox-runtime) (SRT), with `sandbox-exec` on macOS and bubblewrap on Linux.

## Set up

Requires Node.js >= 26.8.1 and pnpm >= 12.29.0 (see [`package.json`](package.json)).

- **From a clone of this package:** Run `pnpm install`, then `pnpm exec node src/cli.ts <command>` wherever this page says `evals <command>`.
- **In another project, before npm publication:** Run `pnpm pack`, then install the resulting `.tgz` with your package manager, for example `pnpm add -D ./evals-0.1.0.tgz`, to get the `evals` command.

Task sessions and the real tests also need host tools:

- **Linux:** Install `bwrap`, `socat` and `rg` in system tool directories on `PATH`, such as `/usr/bin`. Bubblewrap needs permission to create unprivileged user namespaces.
- **uv scripts:** The real tests and some fixtures need `uv` and system Python 3.12 or newer. Put Python in a system tool directory such as `/usr/bin` or `/opt/homebrew/bin`. Put the real `uv` executable on `PATH`, not a version manager's shim.

### Credentials

Azure task sessions, judges and optimizers use the active Azure API key in OpenCode, read through `opencode auth export azure`. Sign in with `opencode auth login`, or set `EVALS_AZURE_API_KEY` to override the active key.

Task sessions on `claude-agent` run the package-local Claude Code and use the host sign-in from macOS Keychain or `~/.claude/.credentials.json` on Linux. A cached access token needs more than five minutes left and is read once, without refresh during the run. For a run that may outlast it, set `EVALS_CLAUDE_CODE_OAUTH_TOKEN` to a long-lived token from `claude setup-token`. Judging and search still need Azure credentials.

## Test

```sh
pnpm typecheck
pnpm lint
pnpm test        # fast, in-process fakes
pnpm test:real   # real SRT and embedded OpenCode against a fake model; no paid calls
```

## Run an experiment

An experiment definition is a module whose default export takes a `Git` function for the fixture repository and returns the definition. Use `Promise<DefinitionInput>` for the return type to omit settings the CLI fills in.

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
evals run ./example/experiment.ts --repo /path/to/worktree --budget-usd 15
```

By default, `run` uses the current Git worktree and writes to `.evals/runs/<run-id>` inside it. Use `--repo <path>` to select a worktree or `--out <dir>` to select a runs directory. The definition path is relative to the working directory.

- `--only <task id>` runs one task. If a selected candidate needs a shared search whose tasks are missing, use `--baseline-only` or select a candidate that does not need it. A holdout is pooled only when all of its tasks run.
- `--trials <n>` overrides the trials per variant for a pilot.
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

### Give task sessions an upstream repository

When a task needs another project's history, such as the tool a change updates, add the repository with its pinned refs to the fixture source's `upstreamRepositories`, and say in the task's prompt where it is. [`UpstreamRepository`](src/models.ts) describes what each session gets.

### Search for a context change

A candidate can use an `optimization` to search for a context change. Set the editable files and the limits on proposals and trials per proposal. Editable files cannot overlap outcome or withheld paths in the tasks that use the change.

- **GEPA** (default) rewrites one or more editable files.
- **ACE** (`optimizer: "ace"`) appends learned guidance to one editable file. Set `ace` to override the [playbook settings](src/models.ts).

Search uses the task's blind rubric and selects the best proposal that improves on the starting context under the [search score](docs/EVALS_CONTRACT.md#searching-for-δ). A proposal that introduces a changed, withheld or scored task path is refused. Search stops when a context passes every trial, or stops without a selected change if a trial or model call fails or the budget runs out. When no proposal improves on the starting context, the candidate is `not-accepted` without comparison trials.

## Output

`run.json` records the definition path, resolved configuration and totals, including cost and stop status. `run.log` holds the same JSON-line progress events sent to stderr.

| File | Holds |
| --- | --- |
| `<task>/outcome-<trial>.json` | The captured files or response, session summary and stop reason, or a trial error |
| `<task>/judgments.json` | Judgments by blind ID, saved before unblinding |
| `<task>/assignment.json` | Trial start order and the blind ID mapping |
| `<task>/result.json` | Pass rates and decisions |
| `<task>/<candidate>/optimization.json` | Search scores, feedback, refused proposals, selected change and search cost |
| `<task>/<candidate>/search/` | Search outcomes, judgments and blind assignments by proposal, task and trial slots |

A definition's `search` writes the same files to `shared-search/` at the top, and its `holdout` decision goes to `holdout.json`.

## What a session can reach

- **Files:** Sessions work in a fresh workspace, home and state. They see the fixture's instructions, skills and configuration, permitted runtime files and any pinned read-only upstream. The host checkout and sibling sessions are denied. System paths such as `/usr` and `/etc` remain readable; on Linux, a write into a masked directory can succeed inside the sandbox without persisting on the host.
- **Network:** Only the session model's API host is reachable through SRT's proxy. Sessions cannot connect directly to host loopback.
- **Credentials:** Tools inside the session can read the session's own provider credential. A captured outcome or runner error containing that credential becomes an error without the credential text.

## Inspect a run

`evals api get /api/doc` lists the routes and their JSON Schemas.

```sh
evals api get /api/run
evals api get /api/run/2026-12-26T120000Z
evals api get /api/run/2026-12-26T120000Z/result --out /path/to/runs
```

Inspection uses the same [runs directory settings](#set-a-default-worktree-or-runs-directory) as `run`. Use `--out <dir>` to read another directory. A stopped run may have only some task results and no holdout result.

### Set a default worktree or runs directory

Both `run` and inspection read `~/.config/evals/config.json` (under `$XDG_CONFIG_HOME` if it is set to an absolute path). Add either or both settings:

```json
{ "repo": "/path/to/worktree", "runsDir": "artifacts" }
```

Paths in the file are relative to its directory. Select a different file with `evals --config <file> …` or `EVALS_CONFIG`. `EVALS_REPO` and `EVALS_RUNS_DIR` override file values; command flags take precedence. Relative paths in flags and environment variables use the working directory.

## Calibrate a judge

Run `evals api post /api/judge --data @calibration.json` to judge a known submission against a rubric before running an experiment. See `evals api get /api/doc` for the schemas. Pass JSON directly, use `@file` for a path relative to the current directory, or use `-` to read from stdin.

Calibration uses the same [Azure credentials](#credentials) and paid judge calls as a run. A scored judgment includes the answer and reason for each check and reports usage and cost. A failed judgment reports the error and any invalid replies.

## Use the bundled skill

Run `evals skill install agent-eval` to install the skill and its references in `.agents/skills` in the current directory. Use `--global` for `~/.agents/skills` or `--dir <path>` for another skills directory. Replacing an existing install requires `--force`.

Use `evals skill list` to see what's bundled, `evals skill show agent-eval` to read the skill, or `evals skill path agent-eval` to find the bundled directory.

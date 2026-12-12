# Handoff CLI

`handoff.py` delegates work from OpenCode or Antigravity CLI (`agy`) into a separate git worktree shown in Herdr or Rex. Run it from the coordinator's checkout, except `review-scope`, which runs from any checkout, directly or with `uv run --no-project --script handoff.py`. uv supplies its Pydantic runtime dependency from inline script metadata. It changes no installed configuration.

## Select a worker

```sh
./handoff.py check
./handoff.py open task --recipe new-change
./handoff.py open task --recipe new-change --worker agy --model claude-sonnet-5-5-high
./handoff.py send task < brief.md
```

`check` prefers `OPENCODE_SESSION_ID`; when unset, `ANTIGRAVITY_CONVERSATION_ID` identifies an agy coordinator. App detection uses `HC_TERMINAL_ID` for Herdr or `TERM_PROGRAM=rex` and `REX_BLOCK` for Rex. Pass `--backend herdr|rex` to `check`/`open` when detection is ambiguous.

| Coordinator | Default worker | Other worker | Observation |
| --- | --- | --- | --- |
| OpenCode | OpenCode child session with mini | None | Native background results and `watch task` every five minutes |
| `agy` | Top-level OpenCode session with full `opencode`, without `parentID` | `--worker agy`: interactive `agy --mode auto --settings <overlay>` | Run `wait task` as a background command |

An explicit OpenCode model uses `provider/model[#variant]`. An explicit agy model must match an exact first-column ID from `agy models`. Omit `--model` to use the selected CLI's default. Model validation runs before resource creation.

OpenCode sessions are created and moved into their worktree before attachment. An explicit model and variant are set with `POST /api/session/<id>/model` before the TUI starts. Full attachment uses `opencode --session <id>`: OpenCode v2.4.5 has no full-TUI `--model` flag and reads the session's model, unless an in-pane model draft takes precedence. Child attachment uses `opencode mini --session <id>` with `--model` when specified. Mini retains its selected model; ordinary typed input in its pane can undo a later API model change.

`open --pr <n>` uses the PR's head branch on origin. Fork heads and a local branch that differs from the PR head are refused. New branches start from origin's fetched default branch with no upstream.

`--recipe new-change|continue-pr|research-issue|research-pr` is required. `continue-pr` and `research-pr` need `--pr`; `new-change` and `research-issue` need a branch name. A mismatch is refused before any `gh` or `git` call. `--issue <n>` records the GitHub issue the task works on.

## Tracking issue

`open`, `track` and `remove` keep one row per active handoff in the body of one GitHub issue of the checkout's `origin` repository, read with `gh issue view <n> --json body` and written with `gh issue edit <n> --body-file -`:

```markdown
<!-- handoff-tracker:start -->
| Branch | Recipe | PR | Issue | Stage | Updated |
| --- | --- | --- | --- | --- | --- |
| `task` | new-change | #42 | #12 | in-review | 2026-12-07 |
<!-- handoff-tracker:end -->
```

The markers and table are appended to a body that has none; text outside the markers is kept. A body with a missing, repeated or misordered marker, a different header, an unreadable row or two rows for one branch is refused, not overwritten. A row holds only public repository metadata: the date is UTC, and nothing local to the machine, user or session is written. Branch names with whitespace, control characters, `|`, `` ` ``, `<` or `>` are refused because they would break the table.

| Stage | Means |
| --- | --- |
| `design` | A change recipe's start: the worker writes its design |
| `implementing` | The design is approved or skipped |
| `in-review` | The work is in a PR |
| `blocked` | A decision or permission is pending |
| `research` | A research recipe's start and usual stage |

The issue number comes from `HANDOFF_TRACKER_ISSUE`, or else from `.agents/skills/handoff/tracker.json` in the coordinator's checkout, as `{"issue": <n>}`. The file is read only without the variable. With neither, tracking is disabled. A value that cannot be read or parsed affects only `open`, `track` and `remove`, as the table below says; other commands ignore it.

| Command | Tracking |
| --- | --- |
| `open` | Adds or replaces the branch's row after the handle is saved. Prints `"tracker"`: `{"kind": "synced", "issue": <n>}`, `{"kind": "disabled"}`, or `{"kind": "failed", "error": …}` for an invalid setting or a GitHub failure. A failure keeps the worker and every created resource |
| `track <branch> [--recipe r] [--pr n] [--issue n] [--stage s]` | Replaces the given fields and the date. Requires the branch's handle and at least one option. A branch without a row needs `--recipe` to add one. Disabled tracking prints `"tracker": {"kind": "disabled"}` and calls no `gh`; an invalid setting or a GitHub failure exits one |
| `remove` | Deletes the branch's row after every local step succeeded, reporting `"tracker"` as `open` does. A branch without a row leaves the issue unedited |

Concurrent writers are not coordinated: the last `gh issue edit` wins.

## Messages and results

OpenCode `send` uses its steer-message API. Agy `send` saves stdin as markdown and submits one line, `Read and follow <path>`, through the pane runtime, only while idle with no queued input. The first send waits up to 15 seconds for idle boot state. Later sends require a resolved previous receipt as well as idle state, so a delayed statusline redraw cannot admit overlapping inputs. Wait for completion or confirm interruption with `stop` before sending another brief.

An agy-coordinated OpenCode worker also requires a resolved previous receipt before another send. Its terminal result is stored per submitted input, and stop cancels that input if it is still in the inbox before interrupting. Native OpenCode coordinators retain unrestricted steer delivery and native results.

The turn is reserved before typing. Failed boot retains only the message file; an uncertain submission also retains its pending receipt. Inspect the pane before retrying an Enter failure rather than blindly submitting another message.

Agy delivery requires the default non-modal editor. A statusline `vim` field causes send to refuse before reservation or terminal input, retaining the markdown file and any previous receipt. Active stop/remove also refuse unverified Vim key handling. Select **Editor Mode → default** through `/settings` in the worker pane before retrying. Handoff does not change global editor preferences or add editor keys to the two-key overlay.

For agy coordinators, launch `wait <branch>` through a background-shell facility after sending work. It exits with one JSON object when a turn finishes, a permission/question/review is pending, the worker fails or its process/session exits:

```json
{"branch": "task", "kind": "completed", "worker": {"kind": "opencode", "session_id": "ses_..."}, "report": "..."}
```

`kind` is `completed`, `blocked`, `failed` or `exited`; each result includes its applicable evidence. Worker failure/exit is a successful observation with exit code zero. CLI refusals or invalid inputs print `{"error": ...}` on stderr and exit one.

Results for submitted agy turns include `handoff_message_id`. A new send replaces the current receipt reference, while existing waits remain bound to their original message. Repeated waits return its recorded terminal result. Blocked observations, invalid-state reads and conversation changes leave the turn pending rather than admitting another send.

OpenCode results for agy coordinators carry the submitted `message_id` and retain the same per-input lifetime across stop/follow-up. The native coordinator path uses no receipt or result files.

OpenCode completion remains pending while subagents run or queue work, and until the parent's completed run is at least as recent as its subagents' completed runs. An intermediate reply before a background review cannot become the cached final report.

An idle agy TUI can have no conversation ID before its first input. The first send stores an unbound receipt; `wait` or `stop` records its first observed conversation in a per-message binding file. That binding survives blocked waits and is reused by subsequent waits/stops. Switching conversations, including resetting to an empty ID, leaves the original turn pending; resume its bound conversation before observing or stopping it. `initializing` and `authenticating` are boot states, not failures. A nonzero `pending_input_count` keeps wait running. Mid-turn agy delivery is refused so a preceding task cannot produce the new receipt's report.

`wait` checks snapshots internally every second and has no ordinary-turn deadline. It does not use OpenCode's session wait endpoint alone, which can remain waiting while a permission request is pending. Agy completion requires idle state after observed activity or a final transcript row newer than the send watermark. Tool-call prose is not a final report; an interrupted turn can become idle without a new report.

`diagnose <branch>` reads state, subagents and the last 40 nonblank screen lines. `stop <branch>` interrupts work without closing resources.

For agy, `stop`/`remove` refuse a nonzero `pending_input_count`, including a queue appearing while interruption settles. Clear queued inputs in the pane before retrying. No unverified queue-cancellation gesture is sent, and `--force` does not bypass this refusal. A pending receipt with no completed report or observed active turn also refuses; idle alone does not establish quiescence. Confirmed interruption records a failed/interrupted result for outstanding waits. Commit-safety checks run only after quiescence is established.

An idle agy parent can still have background work. Running subagents, subagents without a verified lifecycle status, and a nonzero `task_count` prevent idle completion and refuse stop/remove. Stop that work in the pane and retry once subagents report `completed` and `task_count` is zero. Parent Ctrl-C is not treated as proof that background work was cancelled.

Agy activity is recorded per input, including a blocked confirmation, and survives queued-input observations. If that confirmation is cancelled in the pane and the worker becomes idle without a final report, a later wait or stop can settle the same input with `report: null`. An idle snapshot without recorded activity or a newer report remains pending.

Agy records a stopping transition before Ctrl-C. An outstanding wait defers successful completion while stop owns that transition, continuing to observe blocks/errors until stop records its result. Failed key dispatch removes its newly created request; later stop attempts can settle an earlier request once the worker is quiescent.

## Review scope

`review-scope <branch>` prints the commits a reviewer should read, as a range of two commit IDs that stay fixed when branches move. It needs no handoff and runs from any checkout of the repository:

```json
{"branch": "task", "pr": 42, "base": "origin/main", "range": "<merge base>..<tip>"}
```

- The tip is the last commit on the local branch, including commits not yet pushed. Uncommitted changes are not in it, and a revision such as `task~1` is refused as not a local branch.
- The base is the base branch of the branch's open PR in origin's repository, such as the parent PR's branch for a stacked PR. Without an open PR, it is origin's default branch. The base is fetched from origin each time, so a stale local `main` or `origin/main` does not change the range.
- The range starts at the merge base of the fetched base and the tip. When the local branch matches the PR's head, `git diff <range>` shows the same changes as the PR; local unpushed commits are added to it.

It refuses, with `{"error": …}`, a branch with no local ref, a branch that heads more than one open PR in origin's repository, a base branch missing from origin, and a base with no common ancestor. For a stacked PR whose parent was squash-merged and which was retargeted to the default branch, the range still includes the parent's commits.

## Remove

`remove <branch> [--force]`, run from the coordinator's checkout, in order:

1. Deletes the native watch and interrupts every subagent at every depth, deepest first, then the worker, waiting for each to stop. Idle subagents are included because a cancelled subagent's report wakes its parent.
2. Refuses lost commits: commits on the branch that are neither on origin nor the head of a merged PR. Refuses dirty or untracked files in the worktree unless `--force` is given.
3. Moves an OpenCode worker's session, and the subagent sessions still in the worktree, to the checkout with `POST /api/session/<id>/move`.
4. Copies every gitignored file under the worktree's `.agents/`, except `.agents/skills/`, into the checkout. An identical file already there is skipped; a different one is copied as `<stem>.<branch><suffix>`, such as `plan.task.md`, then `plan.task-2.md` and so on, with `/` in the branch written as `-`.
5. Closes the worker's Herdr space or Rex tab. Herdr kills and removes the terminals in every tab of that space; Rex closes the tab with all its panes.
6. Removes the worktree and the branch, drops a local `origin/<branch>` ref when the branch is gone from origin, and deletes the handle, receipt and the handle's private auxiliary directory.
7. Deletes the branch's row in the tracking issue, as [Tracking issue](#tracking-issue) describes.

The OpenCode session is kept, not deleted, so it and its subagents can be read, exported, forked or attached after the worktree is gone; output names it in `session_kept` and its new folder in `session_directory`. Agy conversation archives also remain. A refusal or a failed move leaves the checkout, worktree, branch, pane and handle unchanged, so `remove` can be rerun; only the watch is gone and the work interrupted. The agy refusals for queued input and background work are described above.

## State files

All handoff files live under `<git common dir>/handoff/`, shared by repository checkouts. `<branch>.json` is the saved handle; native watch deduplication stays in `<branch>.watch-status`.

Worker auxiliary files live in a private `.workers/<name>/` directory inside the handle's parent, where `<name>` is the handle filename without `.json`. For branch `feature/task`, this is `handoff/feature/.workers/task/`. Git branch components cannot start with `.`, so another branch's handle cannot occupy this namespace.

| File | Lifetime and contents |
| --- | --- |
| `<name>.wait.json` | Current turn reference for agy coordinators; only send replaces it, and `remove` deletes it |
| `<name>.wait.results/<id>.json` | Immutable OpenCode terminal results for agy coordinators; `remove` deletes the folder |
| `<name>.agy-settings.json` | Only `trustedWorkspaces: [<worktree>]` and `statusLine`; agy overlays global preferences but replaces the global `statusLine` object, so the overlay sets `stack_with_default: true` only when no enabled user statusline is delegated to, keeping agy's built-in row in place of the mirror's empty output |
| `<name>.agy-statusline.sh` | Executable POSIX mirror: captures stdin, atomically publishes state, then delegates to the user's enabled statusline |
| `<name>.agy-state.json` | Live statusline JSON including conversation ID, transcript path, agent state, confirmations and subagents |
| `<name>-messages/msg-<n>.md` | Exact markdown messages, without overwriting earlier messages |
| `<name>-messages/msg-<n>.<handoff_message_id>.binding.json` | First observed conversation for an initially unbound input; wait/stop publish it once, and `remove` deletes it |
| `<name>-messages/msg-<n>.<handoff_message_id>.active.json` | Recorded running/blocked activity, retained across wait invocations so cancelled confirmations can settle |
| `<name>-messages/msg-<n>.<handoff_message_id>.stopping.json` | Stop's transition recorded before key dispatch; completion waits for its result |
| `<name>-messages/msg-<n>.<handoff_message_id>.result.json` | Agy terminal result for that input; atomic first-result publication prevents late wait/stop results replacing it, and `remove` deletes it |

`remove` deletes the handle's private auxiliary directory but retains agy conversation archives and OpenCode sessions, which it moves to the checkout. It never writes global settings. The statusline mirror runs with `/bin/sh`, not uv, on redraw. Agy preflight reads global settings only to select an enabled delegate; an omitted `enabled` means true, matching agy. Invalid JSON, a non-object settings file or a non-string enabled command refuses before branch/worktree creation.

After successful state publication, a delegate's nonzero exit is ignored so rendering errors do not count as mirror failures. Publication errors still fail the command. Delegated rendering remains subject to agy's five-second command limit; the configured delegate must finish within that limit.

Transcript lookup prefers the reported path. If missing, it uses `~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/logs/transcript.jsonl`; agy 1.5.25 can report the corresponding `antigravity/` path instead.

## Checks

From this folder:

```sh
just check
```

It runs `ruff format --check`, `ruff check`, `ty check` and `pytest` across the CLI modules and tests, including extensionless fake executables, with the development tools in `pyproject.toml` and `uv.lock`. That project is not a member of the repository's uv workspace, and nothing in CI runs it.

## Tests

Most tests run in-process. `actions`, `workers` and the app classes take their dependencies as arguments, so tests pass the in-memory fakes in `tests/fake_services.py` (`FakeOpenCode`, `FakeGitHub`, `FakeAgy`, `FakeApp` with its `FakePane`, and a `Clock` that advances only when the code pauses) and nothing sleeps or patches globals. The fakes that take part in one test share a `calls` list, so a test can check the order of effects across services.

- `tests/test_actions.py` runs each command on a real git repository with a bare `origin`, copied per test from a template built once, with the services faked. Tests that need only a saved handle, such as `watch`, `send` or `track`, write it without a branch or worktree.
- `tests/test_workers.py` checks OpenCode and agy turns: launch ordering, boot deadlines, completion correlation, interruption and the agy statusline mirror.
- `tests/test_apps.py` runs the Herdr and Rex classes on `ScriptedCommands`, which answers `hc` and `rex` in-process, to check the Herdr layout, its retried writes and teardown, and the Rex window and process handling.
- `tests/test_services.py` checks each command-line service's command and error mapping.
- `tests/test_models.py` checks parsing, status rules, receipts and the tracking-issue table.
- `tests/test_cli.py` runs `handoff.py` as a process: the `uv run --script` entrypoint, and one open, send and remove with the fakes in `tests/fakes/` (`hc`, `opencode`, `gh`) first on `PATH`. Each keeps its state as JSON in `$FAKE_STATE` and fails on any call that flow does not make.

The implementation separates pure Pydantic models (`models.py`), git operations (`git_ops.py`), the Herdr and Rex apps and their panes (`apps.py`), worker runtimes (`workers.py`) and effect ordering (`actions.py`). Each OpenCode session target owns both its parentage payload and TUI attachment arguments. `services.py` owns the OpenCode, GitHub and agy services, their command-line implementations, and the `Services` bundle the actions take. `processes.py` owns subprocess execution with the entrypoint-supplied environment. `handoff.py` owns argparse and is the only place that builds the real services.

When the CLI calls a new endpoint or subcommand, add a method to the service it belongs to, and to that service's fake only when a test relies on it.

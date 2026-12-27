# Handoff CLI

`handoff.py` prepares an isolated Git worktree, optionally with an OpenCode or Antigravity CLI (`agy`) worker in Herdr or Rex. Run it directly or with `uv run --no-project --script handoff.py`. It changes no installed configuration. Commands print JSON; an operational refusal prints `{"error": …}` on stderr and exits 1. Use `<command> --help` for syntax.

The target defaults to the Git checkout containing the current directory. To select another checkout, pass `--repo <path>` before the subcommand. For example, from the dotfiles root, run `.agents/skills/handoff/cli/handoff.py --repo ../evals check`. The path can be the checkout root or a directory inside it; relative paths are resolved from the current directory. Keep targeting the same checkout for follow-up commands.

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
| `agy` | Top-level OpenCode session in the full TUI, without `parentID` | `--worker agy`: interactive `agy --mode auto --settings <overlay>` | Run `wait task` as a background command |

An explicit OpenCode model uses `provider/model[#variant]`; list IDs and variants with `opencode api get /api/model`. An explicit agy model must match an exact first-column ID from `agy models`. Omit `--model` to use the selected CLI's default. Model validation runs before resource creation.

OpenCode workers run in `opencode-native`, which `just mise` installs. A worker starts with the explicit model and variant, or the default when none is given; in the full TUI, a model the user picks in the pane takes precedence. Mini keeps the model it started with, so typing in its pane can undo a later API model change.

`open` requires `--recipe new-change|continue-pr|research-issue|research-pr`. `continue-pr` and `research-pr` need `--pr`; `new-change` and `research-issue` need a branch name. A mismatch is refused before branch preparation. `--issue <n>` records the GitHub issue the task works on. If a child cannot start a subagent and reports `Subagent depth limit reached`, check the worker checkout's OpenCode depth setting before retrying.

## Prepare or adopt a worktree

```sh
./handoff.py worktree task
./handoff.py worktree --pr 42
./handoff.py open --pr 42 --recipe continue-pr
```

`worktree <branch>` starts a new branch from origin's fetched default branch, with no upstream. `worktree --pr <n>` starts from a same-repository PR's head on origin. Creation refuses a fork, a PR head that differs from origin or the local branch, or an already occupied worktree path. These rules also apply when `open` creates a worktree. Both commands report the worktree path, `start_sha`, `base` and `review.merge_base`.

`worktree` needs neither a coordinator session nor a terminal app. It records a handoff with no worker or pane; use `track` and `remove` on it. `open` can attach a worker to the same saved target: use the original branch name or the same PR number. It refuses an existing worker and a missing, detached or switched worktree. Adoption keeps the worktree's local commits and edits; `start_sha` is its actual `HEAD`. A launch failure leaves an adopted worktree and its handle in place. If an error lists resources already created and kept, resolve those effects before retrying.

## Review

`review <branch> --range <merge_base>..<head> [--verification '<command>' '<result>']…` opens a live OpenCode reviewer to the right of the worker without changing focus. Target a checkout outside the worker's worktree and run the command in the background; it waits for the reviewer and returns `branch`, `range` and `report`. The reviewer uses the worker's worktree and stays visible after the report.

Pass two full 40-character commit SHAs, with the base an ancestor of the head. Fetch the PR base first, then use the output of `git merge-base origin/<base> HEAD` and `git rev-parse HEAD` in the worker worktree. The reviewer receives the fixed range and any checks already run, as repeated `--verification` command/result pairs. The range stays fixed if the branch moves. An invalid range or a run that ends without a final text reply fails.

The reviewer reads `REVIEW.md` from the worker's worktree. If it is absent, the reviewer uses `REVIEW.md` at the root of the repository containing `handoff.py`. If neither file exists, the prompt omits the instruction.

For a follow-up round, pass `--continue` with the new `--range` and any updated verification pairs. It sends those inputs to the last reviewer session, reusing its pane or reopening it if closed. Without `--continue`, the command interrupts the previous reviewer and replaces its pane with a fresh session. Both modes require a live worker pane.

## Tracking issue

`worktree`, `open`, `track` and `remove` keep one row per handoff in a GitHub issue in the checkout's `origin` repository:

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

The issue number comes from `HANDOFF_TRACKER_ISSUE`, or else from `.agents/skills/handoff/tracker.json` in the target checkout, as `{"issue": <n>}`. The file is read only without the variable. With neither, tracking is disabled.

| Command | Tracking |
| --- | --- |
| `worktree`, `open` | Add or update the row after saving the handle. `worktree` uses `new-change` for a branch and `continue-pr` for a PR. Adoption keeps the recorded issue or PR when omitted. Prints `"tracker"`: `{"kind": "synced", "issue": <n>}`, `{"kind": "disabled"}`, or `{"kind": "failed", "error": …}` for an invalid setting or GitHub failure. A failure keeps every created resource |
| `track <branch> [--recipe r] [--pr n] [--issue n] [--stage s]` | Replaces the given fields and the date. Requires the branch's handle and at least one option. A branch without a row needs `--recipe` to add one. Disabled tracking prints `"tracker": {"kind": "disabled"}` and calls no `gh`; an invalid setting or a GitHub failure exits one |
| `remove` | Deletes the branch's row after every local step succeeded, reporting `"tracker"` as `open` does. A branch without a row leaves the issue unedited |

Concurrent writers are not coordinated: the last `gh issue edit` wins.

## Message and observe

`send <branch>` reads Markdown from stdin. An OpenCode coordinator can steer mid-turn and uses native background results plus `watch <branch>`. The watch reports new pending requests or messages queued without a run for a whole five-minute interval. `unwatch <branch>` deletes the watch.

An agy coordinator runs `wait <branch>` as a background command after each successful `send` or resolved prompt. `wait` returns `completed`, `blocked`, `failed` or `exited`; after a block, use `diagnose`, answer what is pending, and start another `wait`. A previous send must settle through `wait` or `stop` before another send. Agy workers also require an idle pane with no queued input and the default (non-Vim) editor. The first send waits up to 15 seconds for agy input readiness.

`diagnose <branch>` shows worker and subagent state and the pane's screen. Interpret its `status` as follows:

| Status | Meaning and action |
| --- | --- |
| `running` | Work is active; wait for a result rather than polling |
| `idle` | No active run; use the turn report if it arrived. For an agy worker with an unresolved send, an idle snapshot alone is not completion evidence |
| `queued` | The worker has pending input; for agy, clear queued input in the pane before interruption or removal |
| `blocked` | The worker or a subagent needs an answer; use `answer` for OpenCode and the pane for agy |
| `failed`, `interrupted` | The last run failed or was interrupted; read the error and screen if unexpected |
| `booting` | Agy has not reported a ready input state |
| `exited` | The session or process is gone; read the exit evidence |

`terminal_live: false` means the Herdr pane is gone. An OpenCode session can keep running in the service; an agy worker runs in its pane.

## Answer

`answer` replies to a pending permission request or form of an OpenCode worker or one of its subagents:

```sh
./handoff.py answer task per_… once
./handoff.py answer task per_… reject [--message <text>]
./handoff.py answer task frm_… submit <<'EOF'
{"<field key>": <value>}
EOF
./handoff.py answer task frm_… cancel [--message <text>]
```

The request ID is the `id` of an entry in `diagnose`'s `permissions` or `forms`, for the worker or a subagent. The CLI looks it up among the pending requests of the worker session and its subagents at every depth, and replies in the session that holds it; no other session is read or answered. Output names that `session_id`, the `kind` (`permission` or `form`) and the `reply`.

| Reply | Request | OpenCode call |
| --- | --- | --- |
| `once`, `reject` | Permission | `POST /api/session/<id>/permission/<request>/reply` with `{"decision": …}`, and `"message"` for `reject` |
| `submit` | Form | `POST /api/session/<id>/form/<request>/reply` with `{"answer": <stdin>}` |
| `cancel` | Form | `DELETE /api/session/<id>/form/<request>?message=…` |

`submit` reads a JSON object of field values by field key from stdin; OpenCode checks them against the form's fields and its error is printed unchanged. `--message` goes with `reject` and `cancel` and is passed on to the asker; OpenCode passes on no message with `once` or a submitted form, so it is refused there. There is no `always`: it would save a permission rule that outlives the handoff and applies to the user's other sessions.

These are refused with exit 1 and nothing sent:

- An ID that is not pending in the worker or its subagents, including one that was answered or cancelled meanwhile.
- A permission reply to a form, or a form reply to a permission request.
- An agy worker: answer its prompts in its pane.

## Stop

`stop <branch>` interrupts the worker and removes its native watch. It keeps the worktree, branch, worker pane, worker session and tracker row so work can resume. It applies only to a handoff with a worker.

Both `stop` and `remove` interrupt any reviewer, close its split, and clear the state used by `review --continue`. The OpenCode review transcript is kept.

An agy worker with queued input, active or unverified background work, or an unresolved turn with only stale idle evidence refuses interruption. Resolve the active work in its pane or let the turn settle via `wait` before retrying. Confirmed interruption settles any outstanding wait.

## Remove

`remove <branch>` refuses to run from the worktree it would remove. From the coordinator's checkout it:

1. If there is a worker, deletes its native watch and interrupts its work. For OpenCode, this interrupts subagents deepest first, then the worker.
2. Refuses lost commits.
3. If there is an OpenCode worker, moves its session and any subagent sessions still in the worktree to the checkout.
4. Copies every gitignored file under the worktree's `.agents/`, except `.agents/skills/`, into the checkout. An identical file already there is skipped; a different one is copied as `<stem>.<branch><suffix>`, such as `plan.task.md`, then `plan.task-2.md` and so on, with `/` in the branch written as `-`.
5. If there is a worker, closes its Herdr space or Rex tab and its panes.
6. Removes the worktree and the branch, drops a local `origin/<branch>` ref when the branch is gone from origin, and deletes the handle, receipt and the handle's private auxiliary directory.
7. Deletes the branch's row in the tracking issue, as [Tracking issue](#tracking-issue) describes.

The OpenCode session ID is returned in `session_kept` and its new folder in `session_directory`. Agy conversation archives also remain. Changed note paths are returned in `renamed_notes`. Cleanup discards other uncommitted changes and untracked files. Commits must be kept by origin or a merged PR; a detached head with commits no retained branch or remote ref keeps also blocks removal. These refusals and a failed session move leave the worktree, branch, pane and handle in place, though work may already be stopped. The same agy interruption refusals as [`stop`](#stop) apply.

## State files

Handoff state lives under `<git common dir>/handoff/`, shared by repository checkouts. `<branch>.json` is the saved handle. Native watch deduplication stays in `<branch>.watch-status`.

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


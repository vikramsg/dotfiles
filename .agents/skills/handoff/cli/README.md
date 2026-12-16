# Handoff CLI

`handoff.py` delegates work from OpenCode or Antigravity CLI (`agy`) into a separate git worktree shown in Herdr or Rex. Run it from the coordinator's checkout, directly or with `uv run --no-project --script handoff.py`. uv supplies its Pydantic runtime dependency from inline script metadata. It changes no installed configuration.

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

An explicit OpenCode model uses `provider/model[#variant]`. An explicit agy model must match an exact first-column ID from `agy models`. Omit `--model` to use the selected CLI's default. Model validation runs before resource creation.

OpenCode workers run in `opencode-native`, which `just mise` installs. A worker starts with the explicit model and variant, or the default when none is given; in the full TUI, a model the user picks in the pane takes precedence. Mini keeps the model it started with, so typing in its pane can undo a later API model change.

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

## Remove

`remove <branch>`, run from the coordinator's checkout, in order:

1. Deletes the native watch and interrupts every subagent at every depth, deepest first, then the worker, waiting for each to stop. Idle subagents are included because a cancelled subagent's report wakes its parent.
2. Refuses lost commits.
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


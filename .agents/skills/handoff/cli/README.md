# Handoff CLI

`handoff.py` prepares a Git worktree and can open an OpenCode or Antigravity CLI (`agy`) worker in Herdr or Rex. Run `.agents/skills/handoff/cli/handoff.py` from the checkout, or pass `--repo <path>` before the subcommand to target another checkout. Use `<command> --help` for options. Commands print JSON; an operational refusal prints `{"error": …}` on stderr and exits 1.

Examples below use `./handoff.py` from this directory.

## Select a worker

```sh
./handoff.py check
./handoff.py open task --recipe new-change
./handoff.py open task --recipe new-change --worker agy --model claude-sonnet-5-5-high
```

`check` reports the detected backend, coordinator and target checkout. If app detection fails, pass `--backend herdr` or `--backend rex` to `check` and `open`. If both coordinator IDs are set, `OPENCODE_SESSION_ID` takes precedence over `ANTIGRAVITY_CONVERSATION_ID`.

| Coordinator | Default worker | Alternative |
| --- | --- | --- |
| OpenCode | OpenCode child session in mini | None |
| `agy` | OpenCode session in the full TUI | `--worker agy` opens an interactive agy worker |

OpenCode workers require `opencode-native`, installed by `just mise`. Find model IDs and variants with `opencode api get /api/model`, or use the first column of `agy models` for an agy worker. In the full OpenCode TUI, a model picked in the pane takes precedence over `--model`.

Use `--pr` with `continue-pr` or `research-pr` and a branch name with `new-change` or `research-issue`. If a child worker reports `Subagent depth limit reached`, check the worker checkout's OpenCode depth setting.

## Prepare or adopt a worktree

```sh
./handoff.py worktree task
./handoff.py worktree --pr 42
./handoff.py open --pr 42 --recipe continue-pr
```

A new branch starts at origin's default branch with no upstream. `--pr` requires a same-repository PR whose head matches origin and any existing local branch. An occupied worktree path is refused. Use a branch name without `|`, backticks or angle brackets, even when tracking is disabled.

`worktree` needs no coordinator or terminal app. To attach a worker later, `open` with the original branch name or PR number. Adoption keeps local commits and edits. It requires the prepared worktree to be on its original branch with no worker attached. A failed launch leaves the adopted worktree available. If an error lists resources already created and kept, check them before retrying.

Both commands report `worktree`, `start_sha`, `base` and `review.merge_base`. On adoption, `start_sha` is the worktree's current `HEAD`. `open` also reports the backend, pane and worker identity.

## Review

Run `./handoff.py review task --range "$base..$head" --verification '<command>' '<result>'` as a background command outside the worker's worktree. Use `--verification` for checks already run; the reviewer is told not to repeat them.

The reviewer opens beside the worker without taking focus, stays visible, and returns `branch`, `range` and `report`. It uses the worker checkout's `REVIEW.md` or falls back to this repository's [`REVIEW.md`](../../../../REVIEW.md).

In the worker worktree, fetch the PR base branch, set `base` to the result of `git merge-base origin/<base-branch> HEAD` and `head` to the result of `git rev-parse HEAD`. Review covers those commits even if the branch moves; a run without a final text reply fails.

Use `--continue` to review a new range with the same reviewer. A fresh review replaces the previous reviewer. Starting a review or reopening a closed reviewer pane requires a live worker pane.

## Tracking issue

Set `HANDOFF_TRACKER_ISSUE` to the issue number in the target checkout's `origin` repository, or put `{"issue": <n>}` in that checkout's `.agents/skills/handoff/tracker.json`. The environment variable takes precedence. With neither setting, tracking is disabled.

The issue gets one row per handoff, with its branch, recipe, PR, issue, stage and UTC update date. Other issue text is kept. Invalid tracker tables are refused. Concurrent updates can overwrite each other; the last write wins.

| Stage | Means |
| --- | --- |
| `design` | Initial stage for a change |
| `implementing` | Design approved or skipped |
| `in-review` | Change is in a PR |
| `blocked` | Waiting for a decision or permission |
| `research` | Initial stage for a research task |

`worktree` and `open` record the handoff. Worktree-only handoffs start with `new-change` for a branch or `continue-pr` for a PR. Adoption keeps a recorded issue or PR when omitted. `remove` clears the row. These commands report `tracker.kind` as `synced` (with `issue`), `disabled` or `failed` (with `error`); failure to update the issue does not undo local work.

Use `./handoff.py track task --stage in-review --pr 42` to update a row. If a failed update left no row, include `--recipe` to add it. `track` reports `disabled` when tracking is off and exits 1 on a tracker error.

If `remove` reports `tracker.kind: failed`, clear the stale row manually in the issue. The local handoff is already gone, so neither `track` nor retrying `remove` can clear it.

## Message and observe

```sh
./handoff.py send task < brief.md
```

An OpenCode coordinator can send mid-turn and receives native background results. `watch task` reports new requests or input queued without a run for five minutes. Use `unwatch task` to stop those reports.

An agy coordinator runs `wait task` in the background after each successful send or answered prompt. It returns `completed`, `blocked`, `failed` or `exited`. A successful turn may have no text report. If blocked, inspect `diagnose`, answer the prompt, then start another `wait`. Settle the previous send with `wait` or `stop` before sending again.

An agy worker's pane must be idle with no queued input and use the default editor before sending. Select the default editor in the worker's `/settings` if Vim mode is enabled.

`diagnose task` reports worker and subagent state and the pane's screen. Use `permissions` and `forms` to find blocked OpenCode requests; for agy, inspect the pane. An idle snapshot alone does not confirm completion. `terminal_live: false` means the Herdr pane is gone; an OpenCode session can keep running without it, while an agy worker runs in its pane.

## Answer

```sh
./handoff.py answer task per_… once
./handoff.py answer task per_… reject --message 'Use the existing fixture'
./handoff.py answer task frm_… submit < answers.json
./handoff.py answer task frm_… cancel
```

Use the `id` from `diagnose`'s `permissions` or `forms`. `submit` takes a JSON object keyed by the form's field keys. The reply reaches the worker or subagent holding that request. The result identifies the recipient in `session_id`, with `kind` (`permission` or `form`) and `reply`.

If the request is no longer pending, nothing is sent; run `diagnose` again. `once` applies only to that request. Answer agy prompts in the worker pane.

## Stop

`stop <branch>` interrupts work and stops watch notifications. The worker, pane, worktree, branch and tracker row are kept for resumption. `stop` and `remove` also end any review and close its pane; the transcript remains, but `review --continue` cannot resume it.

For agy, clear queued input and end any outstanding background work in the pane before retrying a refusal. If a turn is still pending, let `wait` settle it before retrying. Confirmed interruption settles the outstanding turn.

## Remove

Run `remove <branch>` outside the worktree. If there is a worker, it closes the entire Herdr space or Rex tab and all its panes, including any extra shells. It deletes the worktree and local branch and clears its [tracking row](#tracking-issue).

It discards uncommitted changes and untracked files except gitignored files under `.agents/` outside `.agents/skills/`. Those files are copied to the target checkout; identical files are skipped and differing files at the same path are kept under a branch-tagged name such as `plan.task.md`. See `copied_notes`, `identical_notes` and `renamed_notes` in the result.

OpenCode sessions are kept in the target checkout; the result gives the worker ID in `session_kept` and the destination in `session_directory`. Agy conversation archives remain.

`remove` refuses to discard commits. Push commits from the branch or finish merging its PR before retrying; if the worktree has a detached HEAD with unsaved commits, save those to a branch first. The same agy refusals as [`stop`](#stop) apply. Lost-commit refusals and failed session moves leave the branch, worktree and worker pane in place, though the worker may already have stopped.

## Checks

Run `just check` from this directory.

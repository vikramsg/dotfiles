# Handoff CLI

Run `uv run --project .agents/skills/handoff/cli handoff <command>` from the coordinator's checkout. Put `--repo <path>` before the subcommand to use another checkout. Results are JSON.

## Open and send

```sh
uv run --project .agents/skills/handoff/cli handoff check
uv run --project .agents/skills/handoff/cli handoff worktree task --base main
uv run --project .agents/skills/handoff/cli handoff open task --model 'provider/model#variant' --title 'Work on task'
uv run --project .agents/skills/handoff/cli handoff open --pr 42
uv run --project .agents/skills/handoff/cli handoff send task < brief.md
```

`open` can create the worktree directly or attach to one prepared with `worktree`. `--base` prefers a local branch, then `origin`; without it, a new branch starts from origin's default branch. `--pr` selects an existing same-repository PR. Use `--backend herdr` or `--backend rex` on `check` or `open` to override detection.

OpenCode coordinators receive native child results. From `agy`, run `handoff wait task` in the background after `send` and after answering a blocked request. Finish or stop the current send before sending another.

## Diagnose

- Run `handoff diagnose task`; read `permissions` and `forms` for pending requests.
- Check `subagents` for requests and work still running.
- Read `screen` for errors or prompts; `terminal_live` tells you whether the Herdr terminal is alive.
- Read `status` for current activity; `outcome` describes the last finished run.
- Use `handoff answer task <id> once` or `reject` for permissions.
- Use `handoff answer task <id> submit < answer.json` or `cancel` for forms. Submit a JSON object of field values.
- Run the printed `export_command` if the snapshot does not explain the problem.

## Review and remove

```sh
worktree=/path/to/task-worktree
git -C "$worktree" fetch origin main
base_sha=$(git -C "$worktree" merge-base origin/main HEAD)
head_sha=$(git -C "$worktree" rev-parse HEAD)
uv run --project .agents/skills/handoff/cli handoff review task --range "$base_sha..$head_sha" --verification 'just check' 'passed'
uv run --project .agents/skills/handoff/cli handoff review task --range "$base_sha..$head_sha" --continue
uv run --project .agents/skills/handoff/cli handoff stop task
uv run --project .agents/skills/handoff/cli handoff remove task
```

Run `review` in the background outside the target worktree. Use the PR's base branch in place of `main`, or use `review.merge_base` from `open` if the base and history have not changed. Repeat `--verification COMMAND RESULT` for each check already run. The reviewer opens to the worker's right; `--continue` reuses its session.

`stop` interrupts work and closes the review split. Finish or abort any rebase before running `remove` from outside the target worktree. It closes the worker's space or window and refuses to lose commits. It keeps the OpenCode session in the primary checkout and copies ignored notes from `.agents/plans/`, `.agents/implementation-notes/`, and `.agents/research/`. Other uncommitted changes and untracked files are discarded.

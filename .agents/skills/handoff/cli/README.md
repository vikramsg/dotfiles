# Handoff CLI

Run these examples from this directory. Pass `--repo <path>` before the subcommand to target another checkout. Commands print JSON; operational refusals print `{"error": ...}` on stderr and exit 1.

## Open a worker

```sh
./handoff.py check
./handoff.py worktree task
./handoff.py open task --recipe new-change
./handoff.py send task < brief.md
```

Use `open <branch> --base <base>` or `worktree <branch> --base <base>` to start from another branch. The local branch wins even if unpublished; otherwise the CLI uses the branch on origin. When `open` attaches a worker to a prepared worktree, it reuses the saved base if `--base` is omitted.

List `--model` IDs with `opencode api get /api/model` or `agy models`. `just mise` installs `opencode-native`.

## Observe and stop

```sh
./handoff.py watch task  # OpenCode coordinator
./handoff.py wait task   # agy coordinator; run in the background
./handoff.py diagnose task
./handoff.py answer task "$request_id" once  # or reject, submit, cancel
./handoff.py stop task
```

## Review

```sh
worktree=/path/to/worker
pr_base=main
pr_head=task  # PR branch or commit SHA; HEAD works for a single-PR worktree
git -C "$worktree" fetch origin "$pr_base"
head=$(git -C "$worktree" rev-parse "$pr_head")
base=$(git -C "$worktree" merge-base "origin/$pr_base" "$head")
./handoff.py review task --range "$base..$head" --verification 'just check' 'passed'
./handoff.py review task --continue --range "$base..$head"
```

Run `review` in the background outside the worker worktree. It uses that worktree's `REVIEW.md` or falls back to this repo's [`REVIEW.md`](../../../../REVIEW.md).

## Tracking issue

```sh
HANDOFF_TRACKER_ISSUE=12 ./handoff.py track task --stage in-review --pr 42
```

Set `HANDOFF_TRACKER_ISSUE=<n>` or put `{"issue": <n>}` in the target checkout's `.agents/skills/handoff/tracker.json`. Stages: `design`, `implementing`, `in-review`, `blocked`, `research`. Include `--recipe` when adding a missing row. Concurrent edits overwrite each other; the last write wins. If `remove` reports a tracker failure, clear the stale row manually.

## Remove

`./handoff.py remove task` — run outside the worker worktree. It closes the entire Herdr space or Rex tab, including extra shells. It preserves ignored `.agents/` notes (except `.agents/skills/`) and OpenCode sessions, discards other uncommitted changes and untracked files, and refuses to lose commits.

## Checks

Run `just check` from this directory.

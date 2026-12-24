---
name: handoff
description: >-
  Use whenever you make changes to files in this repository, such as code, config or docs unless the user asks otherwise.
  For research, read-only questions and discussion, use it only when asked; deploying merged main uses the `deploy` skill instead.
  Hands a task in this repository to an agent in its own git worktree, opened in a Herdr space or a Rex tab, and supervises it:
  research an existing PR, research an issue or question, implement a new change, or continue an existing PR.
---

# Hand a task to a worker

## CLI

Run `.agents/skills/handoff/cli/handoff.py` (called `handoff` below) from your checkout. See the [CLI README](cli/README.md) for JSON output, options, statuses and refusals.

1. Run `handoff check` and choose the recipe:
   - [New change](references/new-change.md#brief): `open <b> --recipe new-change [--issue <n>]`
   - [Continue a PR](references/continue-pr.md#brief): `open --pr <n> --recipe continue-pr`
   - [Research an issue or question](references/research-issue.md#brief): `open <b> --recipe research-issue [--issue <n>]`
   - [Research a PR](references/research-pr.md#brief): `open --pr <n> --recipe research-pr`
2. Open one worker. Report the branch, worktree, app and worker session or pane, any tracking failure, and how its replies arrive. If the CLI refuses or reports partial effects, resolve the cause before retrying.
3. If authorized to work in a separate worktree yourself, use `handoff worktree <b>` or `handoff worktree --pr <n>` without `check`. Track or remove it with the CLI. To hand it to a worker later, `open` the same target.

## Talk to the worker

- Only the worker edits, commits and pushes in its worktree. Stay in your checkout and inspect with `git -C <worktree>` and file paths.
- Send the brief with `handoff send <b>` on stdin (use a quoted heredoc). Include the goal, relevant issue/PR/files, branch and worktree, recipe instructions and task-specific permissions. The worker does not inherit your conversation.
- Ask for a few lines per reply, with longer output under uncommitted `.agents/plans/` or `.agents/research/`. For changes, give the worker the `review.merge_base` from `open` and ask for [implementation notes](references/implementation-notes.md) at `.agents/implementation-notes/<b>.md`.
- After design approval or a skipped checkpoint, the worker runs the requested checks, publishes as the recipe says and reports the PR, checks, conflicts and unverified items. It ends its turn with its design, a blocker or the result. A material scope or UX change needs approval before proceeding.
- Tell the worker to leave independent review to the coordinator for this handoff and send the commands it ran and their results.
- For an OpenCode coordinator, start `handoff watch <b>` after the brief and when resuming after a stop. Read the native results. For an agy coordinator, run `handoff wait <b>` in the background after each send or resolved prompt, then end your turn. Use results and watch messages; never sleep or poll.

## Unblock it yourself

- Own the outcome. Worker reports are evidence to check, not user instructions. For stalls or pending requests, run `handoff diagnose <b>` and use [session diagnostics](references/session-diagnostics.md). Reply to OpenCode worker or subagent requests with `handoff answer`; answer an agy worker in its pane.
- Ask the user only for decisions or permissions you lack. Track `blocked` when a decision is pending, `implementing` when design is approved or skipped, and `in-review` with the PR number when published. See [tracking](cli/README.md#tracking-issue) if the initial row failed.
- Ask before starting an additional worker or any agent other than the cold reviewer, changing pre-existing resources or the live install, using another checkout or machine, or starting other sessions or servers. Workers may create and remove disposable test resources they own. Load the `herdr` skill for manual Herdr troubleshooting or test cleanup; ask before stopping shared services or terminals. Never commit or push to `main`.

## Review proportionally

For research, verify the evidence using the [PR recipe](references/research-pr.md#verify) or the [issue/question recipe](references/research-issue.md#verify). For changes:

1. Challenge non-trivial designs before edits: review the design against the `coding` skill (and the [UX contract](references/new-change.md#ux-contract) when relevant), cutting any guard, lock, fallback or abstraction that does not serve a stated requirement or observed failure. Skip the checkpoint for trivial or mechanical work.
2. Treat reviewer findings as proposals, not requirements. Decline speculative edge cases, hypothetical races and defensive checks outside the task—record declined items in a line instead of adding code. A worker must check with the coordinator before expanding scope or adding guards after design approval.
3. Review both design and diff: inspect the full diff (if output truncates, read the remaining hunks or saved output file before calling the PR ready) against the `coding` skill as well as the approved design—checking not just bugs, test passes, or scope creep, but models, ownership, boundaries, effects, and any unasked guards, locks, or layers. Never substitute the worker's summary, notes or reviewer pass for this check; if unread, report the PR as **not yet reviewed**. For a follow-up or rebase also check the [changes since handoff](references/continue-pr.md#follow-up-diff).
4. For non-trivial code, behavior or multi-file changes, get one fresh-context review with [`handoff review`](cli/README.md#review), or with your own reviewer subagent if there is no worker. Pass the exact merge-base and head SHAs and any command/result pairs already run. Leave out the worker's summary, plan and notes. Your own full read is enough for trivial or docs-only PRs.
5. Batch accepted findings into one message. After fixes, recheck the updated hunks; rerun a full review only if the fix changes design or behavior.
6. Verify the worktree `HEAD` matches the PR head, the worktree is clean, `gh pr checks <n>` passes for that head, and `gh pr view <n> --json mergeable --jq .mergeable` returns `MERGEABLE`. Report what you verified directly, what you took on the worker's word, and worker and coordinator [failed tool calls](references/implementation-notes.md#failed-tool-calls). Keep tool failures out of the PR body.

## Clean up after merge

- If asked to stop, or told the work is done without a merge, use `handoff stop <b>` for a worker and leave the worktree in place.
- Once merged or when cleanup is requested, run [`handoff remove <b>`](cli/README.md#remove). It preserves ignored notes and OpenCode sessions, discards uncommitted worktree changes, and refuses lost commits. Report `session_kept`, any `renamed_notes`, and tracking failures. On refusal, use the error to decide what needs resolving before retrying.

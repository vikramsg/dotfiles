---
name: handoff
description: >-
  Use whenever you make changes to files in this repository or a managed companion repository (such as ../evals), unless the user asks otherwise.
  For research, read-only questions and discussion, use it only when asked.
---

# Coordinate handoffs

## Open and brief workers

Run `.agents/skills/handoff/cli/handoff.py` (called `handoff` below) from your checkout. Keep the main checkout clean: only workers edit, commit and push in their worktrees. Inspect with `git -C <worktree>`. See the [CLI README](cli/README.md) for command usage.

For a companion repository, pass `--repo <path>` before each subcommand. From the primary dotfiles checkout use `--repo ../evals`; from a linked worktree use the absolute path to `evals`.

1. Run `handoff check` and choose a recipe for each worker:
   - [New change](references/new-change.md#brief): `open <b> --recipe new-change [--issue <n>]`
   - [Continue a PR](references/continue-pr.md#brief): `open --pr <n> --recipe continue-pr`
   - [Research an issue or question](references/research-issue.md#brief): `open <b> --recipe research-issue [--issue <n>]`
   - [Research a PR](references/research-pr.md#brief): `open --pr <n> --recipe research-pr`
2. Repeat `handoff open` for parallel workers. For a stack across workers, open a dependent branch with `--base <branch>` once its base commits exist. A worker can also use `gh stack` for multiple PRs in its own worktree.
3. Report each branch, worktree, worker session or pane, reply channel and any tracking failure. Resolve refusals or partial effects before retrying.
4. Send each brief with `handoff send <b>` on stdin (quoted heredoc): goal, scope, dependencies, branch, worktree, relevant links, recipe and permissions. Workers do not inherit the conversation. For companion repos, give absolute paths to the dotfiles `coding` and `writing` skills and, if needed, the dotfiles [PR template](../../../.github/pull_request_template.md).
5. For changes, pass `review.merge_base` from `open` and ask for [implementation notes](references/implementation-notes.md) at `.agents/implementation-notes/<b>.md`. Ask for a few lines per reply and commands with results; longer plans or research go under uncommitted `.agents/plans/` or `.agents/research/`. After design approval or a skipped checkpoint, workers run checks, publish as briefed, and report PRs, checks, conflicts and gaps. Material scope or UX changes need approval.

## Observe and unblock

- **OpenCode:** Start `handoff watch <b>` per worker after briefing and when resuming after a stop. Read native results and watch messages.
- **agy:** Run `handoff wait <b>` in the background for each active worker after each send or resolved prompt. Run these waits in parallel, then end your turn and use the results as they arrive.
- For stalls or prompts, use `handoff diagnose <b>` and [session diagnostics](references/session-diagnostics.md). Use `handoff answer` for OpenCode requests and answer agy workers in their panes. Ask the user only for decisions or permissions you lack.
- Track each branch as `blocked` when a decision is pending, `implementing` after design approval or a skipped checkpoint, and `in-review` when published. See [tracking](cli/README.md#tracking-issue) to update a failed row.

## Review the work

For research, verify the evidence using the [PR recipe](references/research-pr.md#verify) or [issue/question recipe](references/research-issue.md#verify). For changes:

1. Judge designs and diffs cold against the request, `REVIEW.md`, `coding` and `writing`. Read the full diff, changed user-facing docs, new or rewritten files and each PR body. For follow-ups and rebases, also read the [changes since handoff](references/continue-pr.md#follow-up-diff). Report unread PRs as **not yet reviewed**.
2. Run [`handoff review <b>`](cli/README.md#review) on each PR's range using the worker's handoff branch as `<b>`. Batch accepted findings for each worker.
3. Before reporting ready, verify worktrees are clean and every PR passes `gh pr checks <url>` and shows `MERGEABLE` in `gh pr view <url> --json mergeable --jq .mergeable`. Report what you verified, what came from workers, and any gaps. Record worker and coordinator [failed tool calls](references/implementation-notes.md#failed-tool-calls) in the implementation notes.

## Stop or remove workers

- To stop without cleanup, run `handoff stop <b>` and leave the worktree in place.
- Once a worker's PRs merge or cleanup is requested, run [`handoff remove <b>`](cli/README.md#remove). Report `session_kept`, renamed notes and tracking failures; resolve refusals before retrying.
- After a dotfiles merge, use `deploy`. Companion repositories own their own release process.

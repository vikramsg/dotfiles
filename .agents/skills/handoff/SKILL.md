---
name: handoff
description: >-
  Use whenever you make changes to files in this repository or a managed companion repository (such as ../evals), unless the user asks otherwise.
  For research, read-only questions and discussion, use it only when asked.
---

# Coordinate handoffs

Use `uv run --project .agents/skills/handoff/cli handoff --help` and `handoff <command> --help` (with the same `uv run` prefix) for CLI syntax and flags.

1. Run `uv run --project .agents/skills/handoff/cli handoff check` from the coordinator's checkout. Split independent work across parallel workers: repeat `open <branch>` or `open --pr <n>` for each task. For dependent branches, use `--base <branch>` once the base commits exist. Use `worktree` first when only a checkout is needed. For `evals`, pass `--repo ../evals` from the primary dotfiles checkout or the absolute path from a linked worktree.
2. Send a brief with `send <branch>` on stdin. Include the goal, scope, dependencies, worktree, relevant links, expected deliverable and permissions. Workers do not inherit the conversation. For changes, include `review.merge_base` and request [implementation notes](references/implementation-notes.md) at `.agents/implementation-notes/<branch>.md`.
3. Read native OpenCode child results. From `agy`, always launch `wait <branch>` in the background immediately after each `send`, with one background wait per worker in parallel. After using `answer` on a blocked prompt, restart only that worker's background wait. End your turn and handle results as they arrive. For stalled work, use `diagnose` to inspect the worker and `answer` to reply to pending requests.
4. Review before reporting ready:
   - Review designs and diffs cold against the request and the `coding` and `writing` skills.
   - Push back on worker plans and review responses that work around a check or constraint instead of fixing the underlying cause—even when framed against a false alternative or backed by a reviewer's keep-and-justify escape hatch.
   - Run `review` on the exact commit range with `--verification` for checks already run.
   - Vet each reviewer finding before batching accepted ones for the worker; decline findings that conflict with the request or guides.
   - After the final commit, read the full `<merge-base>..HEAD` diff and PR body, and verify the PR's checks and mergeability.
5. Use `stop` to pause work and `remove` after merge or when cleanup is requested. Report what you verified, a brief summary of every review finding (what was fixed and why anything was declined), and any gaps.

## Brief a change

- For a new change, specify the commit message and where to publish using the repository's PR template. Push the base branch before opening a dependent PR, then link PRs across workers with `gh stack link`. A worker can also use `gh stack` within its own worktree.
- Require a design checkpoint for nontrivial changes: save the plan at `.agents/plans/<branch>.md` and wait for approval before editing. Interactive and UI plans start with a UX contract: known gaps and unverified input paths; keys, pointer, focus and resize by state; and collisions with neighboring panes or mods. Get approval before changing that contract.
- To continue a PR, push to its existing head branch without opening another PR. Only reply to or resolve GitHub comments when asked. Ask before rebasing a stacked PR. Compare `start_sha` from `open --pr` with the final head; after a rebase use `git range-diff` and inspect conflict resolutions.

## Brief research

Keep research read-only: no tracked edits, commits, pushes, PRs or GitHub comments. Keep notes under `.agents/research/`. Ask for `file:line` evidence for code claims and distinguish what was observed, suspected and proposed. For a PR, read the discussion, inline comments, diff against the current base and CI. Before reporting, open the cited lines and verify key claims with quick read-only checks.

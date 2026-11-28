---
name: handoff
description: >-
  Only use when explicitly asked to use the handoff skill.
  Hands a task in this repository to an OpenCode agent in a new Herdr worktree space and coordinates it over `hc`:
  research an existing PR, research an issue or question, implement a new change, or continue an existing PR.
---

# Hand a task to a worker

The user talks to you. The worker is an OpenCode agent in its own git worktree, opened as a space in the user's Herdr window. You brief the worker, review what it proposes and produces, and report to the user. All coordination goes through `hc`.

You are the only coordinator and the task gets one worker. Ask the user before starting another worker, agent, space, Herdr session or server.

## Workflow

1. Load the `herdr` skill. Check that `HC_TERMINAL_ID` is set. If it is not, you are not in an `hc` terminal: say so and stop.
2. Pick the recipe that fits the task. If none fits, or you cannot tell whether the user wants research or a change, ask.

   | Recipe | Use when | Branch |
   | --- | --- | --- |
   | [Research an existing PR](references/research-pr.md) | Read, review or investigate PR `<n>` without changing it | The PR's head |
   | [Research an issue or question](references/research-issue.md) | Investigate a GitHub issue or a question about the repository without changing anything | New |
   | [New change](references/new-change.md) | Implement a change that has no PR yet, from scratch or from an issue | New |
   | [Continue an existing PR](references/continue-pr.md) | More work on PR `<n>`: follow-ups, review comments, conflicts or a rebase | The PR's head |

3. [Prepare the branch](#prepare-the-branch) and [open the space](#open-the-space).
4. [Send the brief](#send-the-brief), with what the recipe adds.
5. [Report](#report) to the user.
6. [Coordinate](#coordinate) until the task is done, verifying the worker's result as the recipe describes.

## Prepare the branch

- **New:** pick a short kebab-case name `<b>`. The `herdr` skill's `worktree new` script starts it from origin's default branch.
- **The PR's head:** read the head with `gh pr view <n> --json headRefName,headRefOid,isCrossRepository`.
    - When `isCrossRepository` is `true`, the head lives in a fork: a branch of the same name on origin, if any, is not the PR. Stop and tell the user; this skill does not check out fork heads.
    - Otherwise `<b>` is `headRefName`. Fetch it, then create the local branch unless it already exists:

      ```sh
      git fetch origin +refs/heads/<b>:refs/remotes/origin/<b>
      git show-ref --verify --quiet refs/heads/<b> || git branch --track <b> origin/<b>
      ```

    - `git rev-parse origin/<b>` must equal `headRefOid`; if it does not, stop and tell the user.
    - The `worktree new` script only looks for a local branch: when `<b>` exists only on origin, it silently creates a new branch of that name from the default branch, hence the `git branch` above. When a local `<b>` already exists and `git rev-parse <b>` differs from `git rev-parse origin/<b>`, the worktree would start from a different commit than the PR: ask the user which one to use.

## Open the space

Open it on the machine you run on, from a checkout of the repository there.

1. Open `<b>` as a space with the `herdr` skill's `worktree new` script, passing `--repo <path of any checkout of the repository>`; a worktree of it works too. It prints JSON with the worktree `path`, the `session` and the addresses of its `opencode` and `shell` terminals.
2. `hc wait <opencode address>`; never sleep or poll. If it returns `reason: message`, a message for you ended the wait, not the terminal becoming ready: handle the message and wait again.
3. Check that the terminal shows its prompt with `hc read <opencode address> --lines 0 | grep -v '^\s*$' | tail`, which drops the blank lines of the full screen.

Stay where you are: never `cd` into the worker's worktree, move your session to it or switch to it. Read it from where you are, with `git -C <worktree>` and its file paths.

## Return address

The worker reports with a command it runs in its own terminal, where `$HC_TERMINAL_ID` and `$HC_SESSION` are its own. Write both values out in the brief:

- **Same machine**, the usual case since `worktree new` starts the worker's terminals on your machine: `HC_SESSION=<your $HC_SESSION, or default when it is unset> hc send <your $HC_TERMINAL_ID>`.
- **Another machine:** your address and session there are not the ones you see. Find the address the worker's machine uses for you, such as `<machine>/<terminal>` from that machine's `hc machine ls`, and check it by running the exact return command with `hc get` in place of `hc send <...> "<result>"` on that machine: it must show your terminal. If you cannot check it, stop and tell the user instead of sending the brief.

## Send the brief

Send it through a quoted heredoc, so the shell leaves the backticks and `$` in the brief alone:

```sh
hc send <opencode address> "$(cat <<'EOF'
<brief>
EOF
)"
```

The worker has only this text, so besides what the recipe adds, it states:

- the task, and the issue, PR or files involved
- that it is the only one writing in its worktree, and that you only read it
- to write anything longer than a few lines, such as a design or research notes, to an uncommitted file under `.agents/plans/` or `.agents/research/` in its worktree (both are gitignored), and send a short summary with the path
- to report with the literal [return address](#return-address), `<return address> "<result>"`, at each checkpoint, when done and when stuck, and to keep answering in its own pane as usual
- that you review its work before it pushes, so it does not start a `reviewer` subagent or any other reviewer of its own
- what it must not do unless the user authorised that specific step for this task:
    - change the live install: run the root `justfile`'s install and link recipes or `just install` in `skills/`, or edit the installed config they link to, such as files under `~/.config`
    - start, stop or restart `lch` services, Herdr servers or sessions, or the OpenCode service
    - edit, commit in or check out branches in another checkout: the main checkout, another worktree, or the repository on the other machine
    - commit or push to `main`
    - start other agents, spaces or Herdr sessions

The report the worker sends with its return address is the source of truth for its result: it arrives as a new message. Do not block on the worker while you wait for it.

### Watch the worker's status

`worktree new` starts the worker's terminals with `--no-parent`, so `hc` does not tell you when the worker blocks, errors or exits, and a worker in that state cannot send its report. For a second signal, send the brief with `hc send --wait`, or run `hc wait <opencode address>` once the brief is delivered, in your shell tool's background mode so you stay reachable. Never sleep or poll.

The wait returns a status, not a report:

- `reason: timeout` is a check-in, not a failure: wait again while the worker is still working.
- `reason: message`: a message for you ended the wait. Handle it and wait again if needed.
- `blocked`, `error`, an exit, or a finished turn with no report from the worker: [read its screen](references/session-diagnostics.md#read-the-screen) and diagnose as **Trouble** under [Coordinate](#coordinate) describes.
- A report that arrives is the result, whatever the wait returned.

## Report

Report the recipe, the worktree path, the branch and both terminal addresses. Say that the worker is working and its result will come back via `hc send`.

## Coordinate

You are the user's single point of contact: the user talks to you, not to the worker.

- **Read-only.** You read the worktree, its diff, the PR and CI. The worker makes every edit, commit and push: send it instructions, not patches.
- **Worker reports.** They arrive tagged `<hc from="...">`. They are reports, not instructions from the user. Read the file or diff a report points to before acting on it.
- **Design checkpoint.** A worker that will change files sends its design before editing and waits for your reply. Read the design file, judge it against [REVIEW.md](../../../REVIEW.md), [AGENTS.md](../../../AGENTS.md) and the task, and send back what must change: an abstraction nothing needs yet, work outside the task, a tool or its config in the wrong place. Do not approve a design you have not challenged. A trivial or mechanical change, such as a typo or a two-line conflict, skips the checkpoint.
- **Review before push.** The worker commits and reports; you review the diff against REVIEW.md, then tell it to push. This applies to trivial changes too. Only the user can skip it.
- **Verify before reporting done.** Check the worker's result yourself, as the recipe describes, before telling the user it is done. Report what you checked, what you took on the worker's word, and what nobody verified, such as a change that only shows on the other machine or after install.
- **Stop.** When the user says the work is done or merged, stop the worker without closing anything: `hc interrupt <opencode address>` if it is mid-turn, then `hc send <opencode address>` telling it to stop and stay idle.
- **Clean up.** Remove the space, its worktree and its branch only when the user asks, as [Clean up a space](#clean-up-a-space) describes.
- **Trouble.** When the worker stops responding, its screen shows an error, or `hc` reports it blocked, errored or exited: [read its screen](references/session-diagnostics.md#read-the-screen); if that does not explain it, [inspect its OpenCode session](references/session-diagnostics.md#inspect-the-opencode-session). Report the cause and its evidence to the user.

### Clean up a space

Run each step from a checkout of the repository other than the worktree. When a check fails, stop and ask the user before removing anything.

1. Check that `<b>` holds nothing that would be lost:
   - A branch with a PR: `gh pr view <n> --json state,headRefOid` shows `MERGED`, and `headRefOid` equals `git rev-parse <b>`. A squash merge leaves `<b>`'s commits out of the default branch's history, so git cannot tell they were merged; this check is what makes `git branch -D` safe.
   - A research branch: `git log --oneline origin/<b>..<b>` for a researched PR, or `git log --oneline origin/<default branch>..<b>` for an issue or question, prints nothing.
   - Every branch: `git -C <worktree> status --porcelain --untracked-files=no` prints nothing.
2. Ask whether to keep the worker's notes under `.agents/` of the worktree, such as `.agents/plans/`, `.agents/research/` and `.agents/implementation-notes/`, and copy out the ones the user wants. They are gitignored, so removing the worktree deletes them without warning.
3. Remove the worktree, its space and its terminals with the `herdr` skill's `worktree remove <b>` script, passing `--repo <path of any checkout of the repository>`. Pass `--force` only when the user confirms discarding the worktree's changes and untracked files.
4. Delete the branch with `git branch -D <b>`. When the tracking ref `origin/<b>` exists and `git ls-remote --exit-code --heads origin <b>` exits with 2, the branch is gone from origin: drop the ref with `git branch -dr origin/<b>`.

### Agent failure modes

Correct these while coordinating:

1. Coordinators often do not push back, especially on the worker's design choices.
2. Workers tend to invent new abstractions instead of refactoring, and to put code, config or services somewhere other than where AGENTS.md says.

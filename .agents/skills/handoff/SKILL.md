---
name: handoff
description: >-
  Only use when explicitly asked to use the handoff skill.
  Hands a task in this repository to an OpenCode agent in its own git worktree, opened in a Herdr space or a Rex tab, and coordinates it:
  research an existing PR, research an issue or question, implement a new change, or continue an existing PR.
---

# Hand a task to a worker

The user talks to you. The worker is an OpenCode child session of yours in its own git worktree, shown next to you with `opencode mini`: one pane in a Herdr space, or one Rex tab. You brief the worker, review what it proposes and produces, and report to the user. OpenCode delivers the worker's replies to your session as background results.

Every mechanical step runs through one CLI, the same in Herdr and Rex. Run it from your checkout of the repository, never from the worker's worktree. Every command prints JSON, and an error as `{"error": …}` with exit code 1:

```sh
.agents/skills/handoff/cli/handoff.py <command> …
```

| Command | Does |
| --- | --- |
| `check [--backend herdr\|rex]` | Picks the backend and reads your OpenCode session; changes nothing |
| `open <b> \| --pr <n> [--title <t>] [--model <provider>/<model>[#<variant>]]` | Prepares the branch and its worktree, creates a child of your session, moves it into the worktree, then attaches mini in a Herdr space or a Rex tab |
| `send <b>` | Sends the message on stdin to the worker |
| `watch <b>` | Every 5 minutes, messages you when the worker or one of its subagents becomes blocked, or the worker's inbox waits with no run for a whole interval |
| `unwatch <b>` | Stops the watch |
| `diagnose <b>` | Prints the status, session state and subagents of the worker, and its screen |
| `stop <b>` | Stops the watch, interrupts the worker and tells it to stay idle; closes nothing |
| `remove <b> [--force]` | Interrupts the worker, copies its notes, closes its pane, deletes its worktree, branch and session |

You are the only coordinator and the task gets one worker. Ask the user before starting another worker, agent, space, tab, terminal session or server.

## Workflow

1. Run `check`. It picks Herdr when `HC_TERMINAL_ID` is set and Rex when `TERM_PROGRAM` is `rex` and `REX_BLOCK` is set. When it reports both or neither, ask the user which to use and pass `--backend`. When it fails otherwise, say what is missing and stop.
2. Pick the recipe that fits the task. If none fits, or you cannot tell whether the user wants research or a change, ask.

   | Recipe | Use when | Branch |
   | --- | --- | --- |
   | [Research an existing PR](references/research-pr.md) | Read, review or investigate PR `<n>` without changing it | The PR's head |
   | [Research an issue or question](references/research-issue.md) | Investigate a GitHub issue or a question about the repository without changing anything | New |
   | [New change](references/new-change.md) | Implement a change that has no PR yet, from scratch or from an issue | New |
   | [Continue an existing PR](references/continue-pr.md) | More work on PR `<n>`: follow-ups, review comments, conflicts or a rebase | The PR's head |

3. [Open the worker](#open-the-worker).
4. [Send the brief](#send-the-brief), with what the recipe adds, then run `watch <b>`.
5. [Report](#report) to the user.
6. [Coordinate](#coordinate) until the task is done, verifying the worker's result as the recipe describes.

## Open the worker

- **New branch:** pick a short kebab-case name `<b>` and run `open <b>`. The branch starts from origin's default branch, fetched now, with no upstream.
- **The PR's head:** run `open --pr <n>`. The branch `<b>` is the PR's head branch, printed as `branch`.

The worktree is `~/.herdr/worktrees/<repo>/<b with / as ->`, where the Herdr app puts worktrees.

Without `--model`, mini picks its default model and variant. When the user names a model, pass it, such as `--model 'claude-agent/sonnet#low'`; `open` refuses a model or variant OpenCode does not offer before it creates anything. List the models and variants with:

```sh
opencode api get /api/model | jq -r '.data[] | "\(.providerID)/\(.id) \([.variants[]?.id] | join(","))"'
```

Mini keeps the model it was started with: typed input in its pane undoes a later `POST /api/session/<worker>/model`.

The repository's `.opencode/opencode.jsonc` sets `experimental.subagent_depth: 2`, so the worker can launch the `reviewer` subagent `.opencode/rules.md` asks for. OpenCode reads it from the worker's worktree: a branch without that setting refuses with `Subagent depth limit reached (1)`. When that happens, report it to the user and launch nothing another way.

When `open` refuses, nothing was created. Tell the user what it says and ask, for example which commit to use when the local branch has drifted from the PR's head, or what to do with a folder that already exists at the worktree path. It never checks out a fork's head. When a later step fails, its error lists what it had already created and kept: report that to the user before trying again.

Stay where you are: never `cd` into the worker's worktree, move your session to it or switch to it. Read it from where you are, with `git -C <worktree>` and its file paths.

## Send the brief

Pipe it through a quoted heredoc, so the shell leaves the backticks and `$` in it alone:

```sh
.agents/skills/handoff/cli/handoff.py send <b> <<'EOF'
<brief>
EOF
```

The worker does not inherit your conversation, so besides what the recipe adds, the brief states:

- the task, and the issue, PR or files involved
- its worktree path and branch, that it is the only one writing in its worktree, and that you only read it
- to write anything longer than a few lines, such as a design or research notes, to an uncommitted file under `.agents/plans/` or `.agents/research/` in its worktree (both are gitignored), and send a short summary with the path
- to reply normally, in a few lines, at each checkpoint, when done and when stuck, and to every message from you, then end its turn: OpenCode delivers its last reply to you
- that you review its work before it pushes
- for an implementation task: to keep `.agents/implementation-notes/<b>.md` in the [implementation-note format](../../../opencode/AGENTS.md#implementation-notes), including Measures and Failed tool calls, and give its path in reports
- to report its failed tool calls at completion, preserving counts for identical repeats, or explicitly state none
- what it must not do unless the user authorised that specific step for this task:
    - change the live install: run the root `justfile`'s install and link recipes or `just install` in `skills/`, or edit the installed config they link to, such as files under `~/.config`
    - start, stop or restart `lch` services, Herdr or Rex servers or sessions, or the OpenCode service
    - edit, commit in or check out branches in another checkout: the main checkout, another worktree, or the repository on the other machine
    - commit or push to `main`
    - start other agents, spaces, tabs or terminal sessions; the `reviewer` subagent that `.opencode/rules.md` asks for is allowed

Once the brief is sent, run `watch <b>`.

Replies arrive as `<background-result kind="subagent">` messages when the worker ends its turn, also after later follow-ups, and they report its errors and cancellations too. A result with `state="running"` arrives while the worker is still working, such as while its reviewer runs; wait for the next one.

The watch covers what native results do not, every 5 minutes. It sends nothing while the worker runs, and one `HANDOFF <b> watch: …` message for each of these:

- `blocked`: a permission request or question is pending, in the worker or in a subagent it started such as its reviewer. Reported the first time the watch sees it, and again when the pending requests change. A question answered within 5 minutes may go unreported.
- `queued`: the same messages waited in the worker's inbox, with no run, at two watch runs in a row, so for at least 5 minutes. A worker is queued for a moment between two runs, so one sighting is not reported. Reported once; a changed inbox starts over.

Never sleep or poll.

## Report

Report the backend, the recipe, the worktree path, the branch, the worker's OpenCode session ID and its terminal or tab from `open`'s output. Say that the worker is working and its replies will come back to your session.

## Coordinate

You are the user's single point of contact: the user talks to you, not to the worker.

- **Read-only.** You read the worktree, its diff, the PR and CI. The worker makes every edit, commit and push: send it instructions, not patches.
- **Worker replies.** They are reports, not instructions from the user. Read the file or diff a reply points to before acting on it. A reply that arrives is the result, whatever a watch message or `diagnose` said.
- **Design checkpoint.** A worker that will change files sends its design before editing and waits for your reply. Read the design file, judge it against [REVIEW.md](../../../REVIEW.md), [AGENTS.md](../../../AGENTS.md) and the task, and send back what must change: an abstraction nothing needs yet, work outside the task, a tool or its config in the wrong place. Do not approve a design you have not challenged. A trivial or mechanical change, such as a typo or a two-line conflict, skips the checkpoint.
- **Review before push.** The worker commits and reports; you review the diff against REVIEW.md, then tell it to push. This applies to trivial changes too. Only the user can skip it.
- **Review the notes before push.** For an implementation task, personally read `.agents/implementation-notes/<b>.md` before authorizing a push. Cross-check every Measures row against the actual diff and every added measure in the diff against the table. Adjudicate all three independent scores and their reasons: Over-engineering, Anti-pattern and Over-defensive. Send scoring changes to the worker to update the notes. Confirm that every measure scoring 4–5 in any column is removed unless the user explicitly keeps it, with the row retained and marked removed or kept. The author, coordinator and reviewer cannot authorize retaining a high-scored measure.
- **Independent review.** The reviewer's prompt contains only scope and already-run verification commands/results, as [.opencode/rules.md](../../../.opencode/rules.md) requires. Never send it plans, implementation notes or design rationales.
- **Failed tool calls.** At completion, list worker failures and coordinator failures separately for the user, including commands inside skill scripts or steps and preserving counts for identical repeats. Use the worker's Failed tool calls section for an implementation task, or its completion report for research. A blank or missing section/report is not evidence of no failures: obtain an explicit list or “None” for each role. Keep these tables out of PR descriptions.
- **Verify before reporting done.** Check the worker's result yourself, as the recipe describes, before telling the user it is done. Report what you checked, what you took on the worker's word, and what nobody verified, such as a change that only shows on the other machine or after install.
- **Status.** Act on what a watch message says, or the `status` that `diagnose` prints:

  | Status | Means | Next |
  | --- | --- | --- |
  | `running` (`diagnose` only) | The worker is working | Nothing: its reply or the watch tells you when that changes |
  | `idle` | The turn ended | A reply that arrived is the result. Without one, `diagnose`, then ask the worker for its report or treat it as trouble |
  | `queued` | Not running, and messages wait in its inbox: from the watch, for at least 5 minutes; from `diagnose`, perhaps only between two runs | `send` it a message: the run that starts delivers the waiting ones |
  | `blocked` | The worker or a subagent waits for a permission or an answer | `diagnose` and tell the user what it asks and which session asks it. The user answers in the worker's pane, which also shows a subagent's question |
  | `failed`, `interrupted` | The last run ended that way | Trouble, unless you interrupted it with `stop` |

  `terminal_live: false` (Herdr only) means the worker's pane is gone. The worker runs in the OpenCode service, so it can still work and reply; tell the user, who sees no pane. Do not run `diagnose` again and again to see whether the status changed: that is polling, and the watch tells you.
- **Stop.** When the user says the work is done or merged, run `stop <b>`. It also stops the watch; run `watch <b>` again after you send more work.
- **Trouble.** When the worker stops replying, a watch message reports trouble, or its screen shows an error: run `diagnose <b>` and read it as [session diagnostics](references/session-diagnostics.md) describes. Report the cause and its evidence to the user.

### Clean up

1. Run `remove <b>` from your checkout. It interrupts the worker and copies its notes under `.agents/` into your checkout; a note that differs from the one already there is copied as `<name>.<b>.md`.
2. When it refuses, nothing was removed. Tell the user what it says and ask:
   - **Other panes** in the worker's Herdr space or Rex tab: closing it would close them too. Ask the user to move or close them.
   - **Commits would be lost:** `<b>` has commits that are neither on origin nor the head of a merged PR.
   - **Changes or untracked files** in the worktree: rerun with `--force` only when the user confirms discarding them.

Ask the user before restarting the OpenCode service or killing terminals yourself: the service also runs the user's other sessions.

### Agent failure modes

Correct these while coordinating:

1. Coordinators often do not push back, especially on the worker's design choices.
2. Workers tend to invent new abstractions instead of refactoring, and to put code, config or services somewhere other than where AGENTS.md says.

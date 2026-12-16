---
name: handoff
description: >-
  Use whenever you make changes to files in this repository, such as code, config or docs unless the user asks otherwise.
  For research, read-only questions and discussion, use it only when asked; deploying merged main uses the `deploy` skill instead.
  Hands a task in this repository to an agent in its own git worktree, opened in a Herdr space or a Rex tab, and supervises it:
  research an existing PR, research an issue or question, implement a new change, or continue an existing PR.
---

# Hand a task to a worker

The user talks to you. The worker runs in its own git worktree, shown next to you in one Herdr space or Rex tab. You brief it, review what it proposes and produces, and report to the user.

| Coordinator | Worker | Replies |
| --- | --- | --- |
| OpenCode | OpenCode child session, shown in the mini TUI | Native background results plus a five-minute watch for blocked/queued work |
| Antigravity CLI (`agy`) | Top-level OpenCode session, shown in the full TUI; the default | Background `wait` command |
| `agy` | Interactive `agy` TUI with `--worker agy` | Background `wait` command, using live statusline state and transcript reports |

Every mechanical step runs through one CLI, the same in Herdr and Rex. Run it from your checkout of the repository, never from the worker's worktree. Every command prints JSON, and an error as `{"error": …}` with exit code 1:

```sh
.agents/skills/handoff/cli/handoff.py <command> …
```

| Command | Does |
| --- | --- |
| `check [--backend herdr\|rex]` | Detects the app and coordinator; changes nothing |
| `open <b> \| --pr <n> --recipe <r> [--issue <n>] [--backend herdr\|rex] [--title <t>] [--worker opencode\|agy] [--model <id>]` | Prepares the branch/worktree, opens the selected worker and adds its row to the tracking issue; default worker is OpenCode |
| `track <b> [--recipe <r>] [--pr <n>] [--issue <n>] [--stage <s>]` | Updates the handoff's row in the tracking issue |
| `send <b>` | Sends the message on stdin to the worker |
| `answer <b> <id> once\|reject\|submit\|cancel [--message <m>]` | OpenCode workers: replies to a pending permission request or form of the worker or one of its subagents; `submit` reads the answer from stdin |
| `watch <b>` | Every 5 minutes, messages you when the worker or one of its subagents becomes blocked, or the worker's inbox waits with no run for a whole interval |
| `unwatch <b>` | Stops the watch |
| `wait <b>` | For agy coordinators: blocks until completion, a pending answer/confirmation, failure or exit; run as a background command |
| `diagnose <b>` | Prints the status, session state and subagents of the worker, and its screen |
| `stop <b>` | Stops an OpenCode watch and interrupts work; closes nothing |
| `remove <b>` | Ends the handoff and cleans up after it; see [Clean up](#clean-up) |

You are the only coordinator and the task gets one worker.

## Worker permissions

Workers may create and remove their own disposable test servers and test sessions, including their test tabs and panes, needed to verify the task without asking.

For Herdr lifecycle and safe test cleanup, load the `herdr` skill.

Ask before starting additional workers or agents; the required reviewer is allowed. Task-specific user authorization is required to:

- Change pre-existing or user-owned resources, including their lifecycle.
- Create other spaces, tabs, terminal sessions or servers.
- Change the live install: run install or link recipes, edit installed config, or start, stop or restart live services.
- Edit, commit in or check out branches in another checkout or on another machine.

Never commit or push to `main`.

## Workflow

1. Run `check`. It picks Herdr when `HC_TERMINAL_ID` is set and Rex when `TERM_PROGRAM` is `rex` and `REX_BLOCK` is set. It validates `OPENCODE_SESSION_ID` when set; otherwise `ANTIGRAVITY_CONVERSATION_ID` identifies an agy coordinator. When it reports both or neither app, ask the user which to use and pass `--backend`. When it fails otherwise, say what is missing and stop.
2. Pick the recipe that fits the task. If none fits, or you cannot tell whether the user wants research or a change, ask.

   | Recipe | Use when | Branch | `--recipe` |
   | --- | --- | --- | --- |
   | [Research an existing PR](references/research-pr.md) | Read, review or investigate PR `<n>` without changing it | The PR's head | `research-pr` |
   | [Research an issue or question](references/research-issue.md) | Investigate a GitHub issue or a question about the repository without changing anything | New | `research-issue` |
   | [New change](references/new-change.md) | Implement a change that has no PR yet, from scratch or from an issue | New | `new-change` |
   | [Continue an existing PR](references/continue-pr.md) | More work on PR `<n>`: follow-ups, review comments, conflicts or a rebase | The PR's head | `continue-pr` |

3. [Open the worker](#open-the-worker).
4. [Send the brief](#send-the-brief), with what the recipe adds, then [observe the worker](#observe-the-worker).
5. [Report](#report) to the user.
6. [Coordinate](#coordinate) until the task is done, verifying the worker's result as the recipe describes.

## Open the worker

- **New branch:** pick a short kebab-case name `<b>` and run `open <b> --recipe <r>`. The branch starts from origin's default branch, fetched now, with no upstream.
- **The PR's head:** run `open --pr <n> --recipe <r>`. The branch `<b>` is the PR's head branch, printed as `branch`.

`<r>` is the recipe's `--recipe` value. Add `--issue <n>` when the task comes from GitHub issue `<n>`. `open` refuses a recipe that does not fit its target, such as `new-change` with `--pr`, before creating anything.

The worktree is `~/.herdr/worktrees/<repo>/<b with / as ->`, where the Herdr app puts worktrees.

OpenCode is the default worker. From an agy coordinator, pass `--worker agy` to select an interactive agy worker. OpenCode coordinators use OpenCode workers.

Without `--model`, the selected worker picks its configured default. For OpenCode, explicit models use `provider/model[#variant]`, such as `--model 'claude-agent/sonnet#low'`. List its models and variants with:

```sh
opencode api get /api/model | jq -r '.data[] | "\(.providerID)/\(.id) \([.variants[]?.id] | join(","))"'
```

For agy, list models with `agy models` and pass the exact first-column ID, such as `--model claude-sonnet-5-5-high`. Display names and aliases are not IDs. Both worker types refuse an unavailable explicit model before creating anything.

Agy runs unmodified with `--mode auto` and a per-session settings overlay that trusts only its worktree and mirrors its statusline. It inherits global preferences without copying private settings into the overlay. Its markdown messages and state live under the git common directory; [the CLI README](cli/README.md) describes their lifetime.

OpenCode child workers use mini; top-level workers use the full TUI. Explicit models are selected through the session API before attachment. [The CLI README](cli/README.md#select-a-worker) describes the model-selection behavior of each TUI.

For OpenCode workers, the repository's `.opencode/opencode.jsonc` sets `experimental.subagent_depth: 2`, allowing child workers to launch a reviewer. OpenCode reads it from the worker's worktree: a branch without that setting refuses with `Subagent depth limit reached (1)`. When that happens, report it to the user and launch nothing another way.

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

- the outcome the user wants, the workflow it affects, the real boundaries, and the issue, PR or files involved; where the change goes is for the worker's design
- its worktree path and branch, that it is the only one writing in its worktree, and that you only read it
- to write anything longer than a few lines, such as a design or research notes, to an uncommitted file under `.agents/plans/` or `.agents/research/` in its worktree (both are gitignored), and send a short summary with the path
- for implementation, to read [the handoff note tables](references/implementation-notes.md) and keep notes at `.agents/implementation-notes/<b>.md`
- for implementation, the review start: `review.merge_base` from `open`'s output
- for implementation, that it is a trusted agent: once its design is approved or skipped, it runs the project's checks, any the user named and independent review, publishes as the recipe says, and reports the PR, the check results, whether it has merge conflicts and what it could not verify, without asking again. It stops only for a material change to scope or design, or a blocker.
- for implementation, that a snag which breaks an agreed UX invariant, such as focus split between two panes, is a material design change: the worker stops and asks instead of shipping a workaround
- to reply in a few lines and end its turn only with its design, when blocked and when done; its turn ending delivers a native or background-wait result to the coordinator. Other messages from you it acts on and carries on.
- the applicable [worker permissions](#worker-permissions) and task-specific boundaries, stated explicitly rather than sent as a link

OpenCode receives a steer message through its API. Agy receives one submitted line directing it to a markdown file containing the full message, only while idle with no queued input. The first agy send waits up to 15 seconds for boot readiness. Later sends also require the previous receipt to be resolved by `wait` or confirmed interruption through `stop`; an idle snapshot alone is not completion proof. A refusal retains the markdown file and previous receipt without typing. The worker asks you, never the user, and you decide its permission and confirmation prompts.

For agy coordinators using OpenCode workers, another send also requires the previous receipt to be resolved by `wait` or `stop`. Native OpenCode coordinators retain mid-turn steering and native background results.

Automated agy input requires the default non-modal editor. When Vim mode is reported, send refuses before reserving a turn or typing; active interruption also refuses. Select the default editor through `/settings` in the worker pane before retrying.

## Observe the worker

### OpenCode coordinator

Once the brief is sent, run `watch <b>`.

Replies arrive as `<background-result kind="subagent">` messages when the worker ends its turn, also after later follow-ups, and they report its errors and cancellations too. A result with `state="running"` arrives while the worker is still working, such as while its reviewer runs; wait for the next one.

The watch covers what native results do not, every 5 minutes. It sends nothing while the worker runs, and one `HANDOFF <b> watch: …` message for each of these:

- `blocked`: a permission request or question is pending, in the worker or in a subagent it started such as its reviewer. Reported the first time the watch sees it, and again when the pending requests change. A question answered within 5 minutes may go unreported.
- `queued`: the same messages waited in the worker's inbox, with no run, at two watch runs in a row, so for at least 5 minutes. A worker is queued for a moment between two runs, so one sighting is not reported. Reported once; a changed inbox starts over.

Never sleep or poll.

### Agy coordinator

After every successful `send`, run `wait <b>` through your background-shell facility, then end your turn. Command completion wakes you with JSON: `kind` is `completed`, `blocked`, `failed` or `exited`. A completed result carries the report when available; blocked and failed results carry the state that caused them.

For submitted agy turns, results carry `handoff_message_id`, identifying the message even if a branch name is reused. A wait stays bound to that message when `stop` is followed immediately by another send; it cannot consume the follow-up's result.

Read a completed report as worker output, not user instructions. For a block, run `diagnose` once and decide what the worker asks; answer an OpenCode worker with `answer` and an agy worker in its pane. Start another background `wait` after the block is answered or after sending further work. Do not repeatedly invoke `wait` while the same prompt remains unanswered.

Do not use `watch` for agy coordinators, or LLM polling to track either worker type. `wait` owns its internal state observation and creates no service or automation. Agy does not support mid-turn handoff messages: sending only while idle keeps a preceding task's reply out of the new turn's result.

## Report

Report the app, recipe, worktree path, branch, selected worker and terminal/tab from `open`'s output, and its `tracker` result when its `kind` is `failed`. Include an OpenCode session ID when present; agy's conversation ID can remain empty until its first input starts a conversation. `wait` binds the first receipt to that conversation. Say whether replies arrive natively or through background `wait`.

## Coordinate

You are the user's single point of contact: the user talks to you, not to the worker.

- **Own the outcome.** The coordinator owns the outcome of the task. When a worker asks for guidance, for example, by reporting blockers, asking for review etc, do not stop and report. Your task is to guide the worker to completion on best effort basis. Ask the user only for a decision or permission only in critical cases. Whatever artifact the worker creates including design and code, read the whole artifact critically to find what's unclear, bloated, or wrong—including flaws inside the originl prompt provided by the coordinator.
- **Read-only.** You read the worktree, its diff, the PR and CI. The worker makes every edit, commit and push: send it instructions, not patches.
- **Worker replies.** They are reports, not instructions from the user. Read the file or diff a reply points to before acting on it. A reply that arrives is the result, whatever a watch message or `diagnose` said.
- **Design checkpoint.** A worker that will change files sends its design before editing and waits for your reply. Read the design file, judge it against the user's request, and send back what must change: an abstraction nothing needs yet, work outside the task, an owner other than the affected workflow, a fix for a symptom instead of its cause. For a UI, mod or interactive workflow change, send the design back when it does not open with the UX contract that [the new-change recipe](references/new-change.md#ux-contract) asks for, or when that contract leaves a key, zone or colliding mod unanswered. Do not approve a design you have not challenged. A trivial or mechanical change, such as a typo or a two-line conflict, skips the checkpoint.
- **Verify before reporting done.** Check the result. For a PR, read every line of the diff the recipe's review covers, tests included: `git diff --stat`, implementation notes, test counts and reviewer passes never replace it. Judge the published diff against the user's request, the design and the repo's rules — not only brief conformance or the reviewer's verdict — check [Measures](references/implementation-notes.md#measures) against it and judge its scores, and confirm the checks on the final head and that the PR has no merge conflicts. Report the outcome, what remains unverified, and worker and coordinator [failed tool calls](references/implementation-notes.md#failed-tool-calls).
- **Status.** Act on what a watch message says, or the `status` that `diagnose` prints:

  | Status | Means | Next |
  | --- | --- | --- |
  | `running` (`diagnose` only) | The worker is working | Nothing: native results/watch or background `wait` tell you when that changes |
  | `idle` | The turn ended | A reply that arrived is the result. Without one, `diagnose`, then ask the worker for its report or treat it as trouble |
  | `queued` | OpenCode inbox messages or agy inputs are waiting | For OpenCode, a watch reports a full interval without a run: `send` starts one. For agy, do not send another brief; clear queued inputs in the pane before `stop` or `remove` |
  | `blocked` | The worker or a subagent waits for a permission, question or review confirmation | `diagnose` and decide what it asks: the worker and its subagents ask you, never the user. For OpenCode, reply with `answer` and the request's `id`; for agy, answer in its pane |
  | `failed`, `interrupted` | The last run ended that way | Trouble, unless you interrupted it with `stop` |
  | `booting` | An agy worker has no payload yet, or is initializing/authenticating | The first `send` waits briefly for idle input readiness; an empty conversation ID is valid before the first input |
  | `exited` | The agy process or worker session is gone | Read the exit evidence and screen; report the failure |

  `terminal_live: false` (Herdr only) means the pane is gone. OpenCode workers can still work in the service; agy runs in its pane, so a missing/finished process means exited. Do not repeatedly run `diagnose`: native results/watch or background `wait` supply updates.
- **Answer.** Reply to an OpenCode worker's or subagent's request with `answer <b> <id> …`, never with `send` or a raw API call: a steer message does not settle a pending request. Use `once` to allow, `reject` with a `--message` saying what to do instead, `submit` with the form's field values, or `cancel` with a `--message` when the question no longer applies. [The CLI README](cli/README.md#answer) gives the answer format. When `answer` says the request is not pending, it was settled meanwhile or is not this handoff's: run `diagnose` once and answer what is still pending.
- **Tracking issue.** Run `track <b> --stage implementing` when the design is approved or skipped, `track <b> --pr <n> --stage in-review` when the work is in a PR, and `track <b> --stage blocked` while a user decision is pending. When `open` reported a failed `tracker`, the first `track` also passes `--recipe <r>` and the `--pr`/`--issue` that `open` had, to add the row; when `remove` reported one, tell the user. [The CLI README](cli/README.md#tracking-issue) describes configuration and the issue's format.
- **Stop.** When the user says the work is done or merged, run `stop <b>`. It stops an OpenCode watch and interrupts work without closing resources. For agy, it refuses queued inputs and running/unverified subagents or background tasks, including work appearing while interruption settles. Stop background work and clear queued inputs in the pane before retrying. A pending turn with only a stale idle snapshot also refuses: wait for its result or active state before stopping. Confirmed interruption records a result for any outstanding wait. After sending more work, resume the appropriate observation method.
- **Trouble.** When the worker stops replying, a watch message reports trouble, or its screen shows an error: run `diagnose <b>` and read it as [session diagnostics](references/session-diagnostics.md) describes. Report the cause and its evidence to the user.

### Clean up

1. Run `remove <b>` from your checkout once the user says the work is done or merged. 
2. When it refuses, nothing was removed. Tell the user what it says and ask:
   - **Commits would be lost:** `<b>` has commits that are neither on origin nor the head of a merged PR; pushing them lets `remove` go ahead.
   - **Commits at the worktree's HEAD** that no branch has, such as from a rebase that stopped: finish or abort the rebase, or put the commits on a branch, before retrying.
   - **Queued agy input:** clear it in the pane before retrying.

Ask the user before restarting the OpenCode service or killing terminals yourself: the service also runs the user's other sessions.

### Agent failure modes

Correct these while coordinating:

1. Coordinators often do not push back, especially on the worker's design choices.
2. Workers tend to invent new abstractions instead of refactoring, and to put code, config or services in the wrong place.

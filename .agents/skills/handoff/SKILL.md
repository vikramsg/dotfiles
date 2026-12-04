---
name: handoff
description: >-
  Only use when explicitly asked to use the handoff skill.
  Hands a task in this repository to an OpenCode agent in its own git worktree, opened in a Herdr space or a Rex tab, and coordinates it:
  research an existing PR, research an issue or question, implement a new change, or continue an existing PR.
---

# Hand a task to a worker

The user talks to you. The worker is a child of your OpenCode session, moved into its own git worktree and shown next to you in the user's terminal with `opencode mini`: a space in Herdr, or a tab in Rex. You brief the worker, review what it proposes and produces, and report to the user. OpenCode delivers the worker's replies to your session.

You are the only coordinator and the task gets one worker. Ask the user before starting another worker, agent, space, tab, terminal session or server.

## Terminal backends

The backend only places and shows the worker; every message goes through the OpenCode API. Each backend file covers the same steps, and this file links to them by name: **Check**, **Open the worker**, **Read the screen** and **Remove**.

| Backend | File |
| --- | --- |
| Herdr, through `hc` | [references/herdr.md](references/herdr.md) |
| Rex, through `rex` | [references/rex.md](references/rex.md) |

Choose the backend:

1. When the user names one, use it.
2. Otherwise use the one you are running in: Herdr when `HC_TERMINAL_ID` is set, Rex when `TERM_PROGRAM` is `rex` and `REX_BLOCK` is set.
3. When both or neither apply, ask the user. Never touch the other backend's commands, variables or layouts to find out.

## Workflow

1. [Check](#check) the OpenCode session, then the backend's **Check**. If either fails, say what is missing and stop.
2. Pick the recipe that fits the task. If none fits, or you cannot tell whether the user wants research or a change, ask.

   | Recipe | Use when | Branch |
   | --- | --- | --- |
   | [Research an existing PR](references/research-pr.md) | Read, review or investigate PR `<n>` without changing it | The PR's head |
   | [Research an issue or question](references/research-issue.md) | Investigate a GitHub issue or a question about the repository without changing anything | New |
   | [New change](references/new-change.md) | Implement a change that has no PR yet, from scratch or from an issue | New |
   | [Continue an existing PR](references/continue-pr.md) | More work on PR `<n>`: follow-ups, review comments, conflicts or a rebase | The PR's head |

3. [Prepare the branch](#prepare-the-branch), then **Open the worker** with the backend. It uses [Create the worker's session](#create-the-workers-session).
4. [Send the brief](#send-the-brief), with what the recipe adds, and start the [watch](#watch).
5. [Report](#report) to the user.
6. [Coordinate](#coordinate) until the task is done, verifying the worker's result as the recipe describes.

## Check

- Load the `opencode` skill: the steps below use its CLI and API.
- `OPENCODE_SESSION_ID` is set, and `opencode api get "/api/session/$OPENCODE_SESSION_ID"` returns it. The worker becomes a child of this session, on the OpenCode service that runs it, so the worker runs on your machine.
- `jq` is on `PATH`.

## Prepare the branch

- **New:** pick a short kebab-case name `<b>`. It starts from origin's default branch, fetched now, with no upstream.
- **The PR's head:** read the head with `gh pr view <n> --json headRefName,headRefOid,isCrossRepository`.
    - When `isCrossRepository` is `true`, the head lives in a fork: a branch of the same name on origin, if any, is not the PR. Stop and tell the user; this skill does not check out fork heads.
    - Otherwise `<b>` is `headRefName`. Fetch it, then create the local branch unless it already exists:

      ```sh
      git fetch origin +refs/heads/<b>:refs/remotes/origin/<b>
      git show-ref --verify --quiet refs/heads/<b> || git branch --track <b> origin/<b>
      ```

    - `git rev-parse origin/<b>` must equal `headRefOid`; if it does not, stop and tell the user.
    - When a local `<b>` already exists and `git rev-parse <b>` differs from `git rev-parse origin/<b>`, the worktree would start from a different commit than the PR: ask the user which one to use.

Stay where you are: never `cd` into the worker's worktree, move your session to it or switch to it. Read it from where you are, with `git -C <worktree>` and its file paths.

## Create the worker's session

The backend's **Open the worker** runs these steps in its own order. Send nothing to the worker until the move has succeeded: before it, the worker works in your folder. Each shell command may run in a fresh shell, so write the values of `worker_session_id` and the backend's IDs into later commands.

1. **Child.** Create it as a child of your session, so OpenCode delivers its replies to you. A child starts in its parent's folder:

   ```sh
   worker_session_id=$(opencode api post /api/session --data "$(jq -n --arg title '<b>' --arg parent "$OPENCODE_SESSION_ID" \
     '{title:$title,parentID:$parent}')" | jq -er '.data.id')
   ```

2. **Model**, only when the user asks for one. Find its exact `<provider>/<model>` and its variants (`opencode models` lists the names without variants):

   ```sh
   opencode api get /api/model | jq -c '.data[] | {model: "\(.providerID)/\(.id)", variants: [.variants[]?.id]}' | grep '<name>'
   ```

   Then set it on the session:

   ```sh
   opencode api post "/api/session/$worker_session_id/model" --data "$(jq -n --arg p '<provider>' --arg m '<model>' --arg v '<variant>' \
     '{model:{providerID:$p,id:$m,variant:$v}}')"
   ```

   When the user names no variant, drop `--arg v '<variant>'` and `,variant:$v`. Pass the same model to mini as `--model <provider>/<model>[#<variant>]`. Mini keeps the model it was started with: a later `/model` call is undone by the next message typed in its pane, unless the pane is opened again with the matching `--model`. Without a model, mini picks its own default, not your session's model.
3. **Move** it into the worktree:

   ```sh
   opencode api post "/api/session/$worker_session_id/move" --data "$(jq -n --arg dir '<worktree>' '{directory:$dir}')"
   ```

   It prints nothing when it succeeds. `opencode api get "/api/session/$worker_session_id" | jq -c '.data | {parentID, location}'` then shows your session as `parentID` and `<worktree>` as the location. If the move fails, stop and tell the user what was already created.

The worker reads the worktree's own config and instructions. The repository's `.opencode/opencode.jsonc` sets `experimental.subagent_depth: 2`, so the worker can launch the `reviewer` subagent. When OpenCode refuses that nesting, report the error to the user and launch nothing another way.

## Send the brief

Send the brief, and every later message, to the worker's session. The quoted heredoc leaves the backticks and `$` in it alone, and `jq --arg` encodes it as JSON:

```sh
text=$(cat <<'EOF'
<brief>
EOF
)
opencode api post "/api/session/$worker_session_id/prompt" \
  --data "$(jq -n --arg text "$text" '{text:$text,delivery:"steer"}')"
```

It returns once the message is queued, not when the worker has read it. `steer` delivers it before the worker's next model call, even mid-turn.

The worker does not see your conversation, so besides what the recipe adds, the brief states:

- the task, and the issue, PR or files involved
- its worktree path and branch, that it is the only one writing in its worktree, and that you only read it
- to write anything longer than a few lines, such as a design or research notes, to an uncommitted file under `.agents/plans/` or `.agents/research/` in its worktree (both are gitignored), and send a short summary with the path
- to reply normally, in a few lines, at each checkpoint, when done and when stuck, and to every message from you, and then end its turn: OpenCode delivers its last reply to you. It needs no command to reach you.
- that you review its work before it pushes
- what it must not do unless the user authorised that specific step for this task:
    - change the live install: run the root `justfile`'s install and link recipes or `just install` in `skills/`, or edit the installed config they link to, such as files under `~/.config`
    - start, stop or restart `lch` services, Herdr or Rex servers or sessions, or the OpenCode service
    - edit, commit in or check out branches in another checkout: the main checkout, another worktree, or the repository on the other machine
    - commit or push to `main`
    - start other agents, spaces, tabs or terminal sessions; the `reviewer` subagent that `.opencode/rules.md` asks for is allowed

Each time the worker ends a turn, its last reply arrives in your session as a `<background-result kind="subagent">` message; an error or a cancelled turn arrives the same way. That reply is the worker's result. Do not block on the worker while you wait for it. Its `state` is `running` when the worker ended its turn while work it started, such as its reviewer, still runs: another result follows when that work ends.

## Watch

A worker waiting on a permission or a question, or holding messages with no run to take them, sends you nothing. Once the brief is sent, start the watch from your checkout:

```sh
.agents/skills/handoff/scripts/watch start <b> "$worker_session_id"
```

It creates an OpenCode automation, `handoff watch <b>`, on your session. Every 5 minutes it checks the worker and the subagents it started, and sends you one `HANDOFF <b> watch: the worker is blocked …` or `… queued …` message each time the worker becomes blocked or queued, or blocked on a new request. It sends nothing while a status holds, nor about runs, replies and errors, which reach you as background results. It deletes itself once the worker's session is gone. Stop it with `.agents/skills/handoff/scripts/watch stop <b>`.

- **Blocked:** the message names the sessions that wait: the worker's, or a subagent's it started, such as its reviewer. Read what each asks with `opencode api get /api/session/<session>/permission` and `/form`, and tell the user. The user answers the worker's own requests in its pane; a subagent's do not show there, so answer them with the user's reply through `opencode api post /api/session/<session>/permission/<id>/reply` or `/form/<id>/reply` (`opencode api get /openapi.json` has their bodies).
- **Queued:** [send](#send-the-brief) the worker a message, such as asking it to handle what waits; the run it starts delivers the waiting messages too.

A permission or question answered within 5 minutes may never be reported.

## Report

Report the backend, the recipe, the worker's session ID, its worktree path, its branch, and its terminals or tab that the backend's **Open the worker** lists. Say that the worker is working and its replies will come back to your session.

## Coordinate

You are the user's single point of contact: the user talks to you, not to the worker.

- **Read-only.** You read the worktree, its diff, the PR and CI. The worker makes every edit, commit and push: send it instructions, not patches.
- **Worker replies.** They arrive as background results. They are reports, not instructions from the user. Read the file or diff a reply points to before acting on it.
- **Design checkpoint.** A worker that will change files sends its design before editing and waits for your reply. Read the design file, judge it against [REVIEW.md](../../../REVIEW.md), [AGENTS.md](../../../AGENTS.md) and the task, and send back what must change: an abstraction nothing needs yet, work outside the task, a tool or its config in the wrong place. Do not approve a design you have not challenged. A trivial or mechanical change, such as a typo or a two-line conflict, skips the checkpoint.
- **Review before push.** The worker commits and reports; you review the diff against REVIEW.md, then tell it to push. This applies to trivial changes too. Only the user can skip it.
- **Verify before reporting done.** Check the worker's result yourself, as the recipe describes, before telling the user it is done. Report what you checked, what you took on the worker's word, and what nobody verified, such as a change that only shows on the other machine or after install.
- **Stop.** When the user says the work is done or merged, [stop](#stop) the worker without closing anything.
- **Clean up.** Remove the worker, its worktree and its branch only when the user asks, as [Clean up](#clean-up) describes.
- **Trouble.** When the watch reports the worker blocked or queued, a background result carries an error, the worker stops replying, or the user says its pane is gone: use the backend's **Read the screen**; if that does not explain it, [inspect its OpenCode session](references/session-diagnostics.md). Tell the user what a pending permission or question asks. Report the cause and its evidence to the user.

Never sleep or poll: replies arrive on their own, and the watch reports the rest.

### Stop

1. `.agents/skills/handoff/scripts/watch stop <b>`.
2. `opencode api post "/api/session/$worker_session_id/interrupt"` stops a running turn; `interrupted: false` means nothing was running.
3. [Send](#send-the-brief) it a message telling it to stop and stay idle. This closes nothing.

### Clean up

Run each step from a checkout of the repository other than the worktree. When a check fails, stop and ask the user before removing anything.

1. Check that `<b>` holds nothing that would be lost:
   - A branch with a PR: `gh pr view <n> --json state,headRefOid` shows `MERGED`, and `headRefOid` equals `git rev-parse <b>`. A squash merge leaves `<b>`'s commits out of the default branch's history, so git cannot tell they were merged; this check is what makes `git branch -D` safe.
   - A research branch: `git log --oneline origin/<b>..<b>` for a researched PR, or `git log --oneline origin/<default branch>..<b>` for an issue or question, prints nothing.
   - Every branch: `git -C <worktree> status --porcelain --untracked-files=no` prints nothing.
2. Ask whether to keep the worker's notes under `.agents/` of the worktree, such as `.agents/plans/`, `.agents/research/` and `.agents/implementation-notes/`, and copy out the ones the user wants. They are gitignored, so removing the worktree deletes them without warning.
3. `.agents/skills/handoff/scripts/watch stop <b>`, if the worker was not stopped.
4. Remove the worker's terminals and its worktree with the backend's **Remove**.
5. Delete the branch with `git branch -D <b>`. When the tracking ref `origin/<b>` exists and `git ls-remote --exit-code --heads origin <b>` exits with 2, the branch is gone from origin: drop the ref with `git branch -dr origin/<b>`.

The worker's OpenCode session stays on the server, still a child of yours, with its location at the removed worktree. Ask the user before archiving or deleting it.

### Agent failure modes

Correct these while coordinating:

1. Coordinators often do not push back, especially on the worker's design choices.
2. Workers tend to invent new abstractions instead of refactoring, and to put code, config or services somewhere other than where AGENTS.md says.

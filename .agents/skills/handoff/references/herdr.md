# Herdr backend

The worker opens as a space in the user's Herdr window: `opencode mini` on top, a shell in its worktree below. `hc` runs and shows the terminals; messages go through the OpenCode API as the [handoff workflow](../SKILL.md) describes. This file holds the Herdr steps of that workflow.

## Check

Load the `herdr` skill. Check that `HC_TERMINAL_ID` is set. If it is not, you are not in an `hc` terminal: say so and stop.

## Open the worker

Open it on your machine, from a checkout of the repository there. The worktree script is `skills/herdr/scripts/worktree` in that checkout: the copy that matches this skill, which the installed `herdr` skill may not be.

1. [Create the worker's session](../SKILL.md#create-the-workers-session): the child, and the model when the user asks for one. Do not move it yet: the worktree does not exist.
2. Open `<b>` as a space with a shell on top, where mini starts once the session is moved:

   ```sh
   skills/herdr/scripts/worktree new <b> --repo <path of any checkout of the repository> -- "$SHELL"
   ```

   It prints JSON with the worktree `path`, the `session`, and the addresses of its `top` and `shell` terminals. A new branch starts from origin's default branch.
3. Move the session to `path`, as the last step of [Create the worker's session](../SKILL.md#create-the-workers-session) describes.
4. Start mini in the top terminal; add `--model <provider>/<model>[#<variant>]` when you set a model. Mini shows the session's folder from when it starts, so it starts after the move:

   ```sh
   hc send <top address> "exec opencode mini --session <worker_session_id>"
   ```

5. Check that mini's first line shows the worktree: `hc read <top address> --lines 0 | grep -v '^\s*$' | head -3`, which drops the blank lines of the full screen. Mini may not have drawn yet: when it shows only the shell, read it once more before you report.

The script only looks for a local branch: when `<b>` exists only on origin, it silently creates a new branch of that name from the default branch. That is why [Prepare the branch](../SKILL.md#prepare-the-branch) creates the local branch of a PR's head first.

Mini reports no turn status to Herdr, so `hc wait`, `hc send --wait` and `hc interrupt` tell you nothing about the worker: use the OpenCode API steps of the workflow.

Report the worktree path, the `hc` session, the `top` and `shell` addresses, and `worker_session_id`.

## Read the screen

```sh
hc get <top address>
hc read <top address> --lines 0 | grep -v '^\s*$' | tail -40
```

A permission or question on the screen is waiting for an answer: tell the user what it asks. Then [inspect the OpenCode session](session-diagnostics.md) with `worker_session_id`.

## Remove

Remove the worktree, its space and its terminals with `skills/herdr/scripts/worktree remove <b>`, passing `--repo <path of any checkout of the repository>`. Pass `--force` only when the user confirms discarding the worktree's changes and untracked files.

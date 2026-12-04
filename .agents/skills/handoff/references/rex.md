# Rex backend

The worker opens as a new tab in the user's Rex window: `opencode mini` on top, a shell in its worktree below. Rex runs and shows the terminals; messages go through the OpenCode API as the [handoff workflow](../SKILL.md) describes, never pasted into a terminal. This file holds the Rex steps of that workflow.

## Names

Rex and OpenCode both have "sessions". Keep these apart and use these names in every command:

| Name | What it is | Taken by |
| --- | --- | --- |
| `rex_session_id` | Rex session that holds your window, e.g. `session:01a2…` | `rex window new -s` |
| `rex_window_id` | Rex window: the worker's tab, e.g. `window:01a2…` | `rex window inspect`, `rex window close` |
| `worker_block_id` | Rex block running the worker's mini, e.g. `block:01a2…` | `rex capture`, `rex split -b` |
| `shell_block_id` | Rex block with a shell in the worktree | the report |
| `worker_session_id` | OpenCode session of the worker, a child of yours, e.g. `ses_…` | `opencode mini --session`, the OpenCode API |

Rex commands take only `rex_session_id`, `rex_window_id`, `worker_block_id` and `shell_block_id`; the OpenCode API takes only OpenCode session IDs. An OpenCode session ID never goes into `rex capture` or `rex … close`.

## Check

- `REX_BLOCK` names a live block: `rex capture -b "$REX_BLOCK" --trim >/dev/null` succeeds.

The installed manuals are the authority for flags: `rex <command> -h`, and `opencode api get /openapi.json` for the API.

## Open the worker

Run each step from where you are, never `cd`.

1. **Worktree path.** List the repository's worktrees with `git worktree list --porcelain`. Pick an absolute path `<worktree>` next to its existing worktrees, such as `<their parent folder>/<b>`. The list always includes the checkout you are in; when it lists no other worktree to sit next to, use `<repository parent folder>/<repository name>.worktrees/<b>`. The path must not exist, and no listed worktree may have `branch refs/heads/<b>`. Write the path into the brief.
2. **Worktree.**
    - **New:** `git ls-remote --symref origin HEAD` names the default branch in its first line, `ref: refs/heads/<default>`; the local `origin/HEAD` may be unset. `git show-ref --verify --quiet refs/heads/<b>` must fail; if `<b>` exists, ask the user. Then:

      ```sh
      git fetch origin <default>
      git worktree add --no-track -b <b> <worktree> origin/<default>
      ```

    - **The PR's head:** after the checks in [Prepare the branch](../SKILL.md#prepare-the-branch), `git worktree add <worktree> <b>`.
3. **OpenCode session.** [Create the worker's session](../SKILL.md#create-the-workers-session): the child, the model when the user asks for one, and the move to `<worktree>`.
4. **Tab.** Open it in your Rex session without taking focus, with mini attached to the worker's session; add `--model <provider>/<model>[#<variant>]` at the end when you set a model. `--keep-open` keeps the screen readable if mini exits; `--shell none` starts it directly.

   ```sh
   rex_session_id=$(rex block inspect "$REX_BLOCK" --json | jq -er '.session_id') &&
   window_json=$(rex window new -s "$rex_session_id" <b> --cwd <worktree> --focus=false --keep-open --shell none --json \
     -- "$(command -v opencode)" mini --session "$worker_session_id") &&
   rex_window_id=$(jq -er '.window_id' <<<"$window_json") &&
   worker_block_id=$(jq -er '.block_ids[0]' <<<"$window_json")
   ```

5. **Shell.**

   ```sh
   split_json=$(rex split -b "$worker_block_id" --split below --ratio 30 --focus=false --cwd <worktree> --label shell --json)
   shell_block_id=$(jq -er '.block_ids[0]' <<<"$split_json")
   ```

6. **Ready.** `rex capture -b "$worker_block_id" --trim | head -3` shows mini with the worktree in its first line. Mini may not have drawn yet: when the capture is empty, read it once more before you report.

Report the worktree path, `rex_window_id`, `worker_block_id`, `shell_block_id` and `worker_session_id`.

## Read the screen

```sh
rex capture -b "$worker_block_id" --trim | tail -40
```

A permission or question on the screen is waiting for an answer: tell the user what it asks. Then [inspect the OpenCode session](session-diagnostics.md) with `worker_session_id`.

## Remove

1. Check that the tab holds only this task's blocks, `worker_block_id` and `shell_block_id`:

   ```sh
   rex window inspect "$rex_window_id" --json | jq -c '[.layers[].blocks[].block_id]'
   ```

   If it shows any other block, or the window is gone, stop and inspect it with the user instead of closing it.
2. `rex window close "$rex_window_id"` closes the tab and both blocks.
3. From a checkout other than the worktree, `git worktree remove <worktree>`. Pass `--force` only when the user confirms discarding the worktree's changes and untracked files.

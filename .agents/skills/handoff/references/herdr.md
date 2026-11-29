# Herdr backend

The worker opens as a space in the user's Herdr window, and all coordination goes through `hc`. This file holds the Herdr steps of the [handoff workflow](../SKILL.md).

## Check

Load the `herdr` skill. Check that `HC_TERMINAL_ID` is set. If it is not, you are not in an `hc` terminal: say so and stop.

## Open the worker

Open it on the machine you run on, from a checkout of the repository there.

1. Open `<b>` as a space with the `herdr` skill's `worktree new` script, passing `--repo <path of any checkout of the repository>`; a worktree of it works too. It prints JSON with the worktree `path`, the `session` and the addresses of its `opencode` and `shell` terminals. A new branch starts from origin's default branch.
2. `hc wait <opencode address>`; never sleep or poll. If it returns `reason: message`, a message for you ended the wait, not the terminal becoming ready: handle the message and wait again.
3. Check that the terminal shows its prompt with `hc read <opencode address> --lines 0 | grep -v '^\s*$' | tail`, which drops the blank lines of the full screen.

The `worktree new` script only looks for a local branch: when `<b>` exists only on origin, it silently creates a new branch of that name from the default branch. That is why [Prepare the branch](../SKILL.md#prepare-the-branch) creates the local branch of a PR's head first.

Report the worktree path, the `hc` session, and the `opencode` and `shell` addresses.

## Return address

The worker reports with a command it runs in its own terminal, where `$HC_TERMINAL_ID` and `$HC_SESSION` are its own. Write both values out in the brief:

- **Same machine**, the usual case since `worktree new` starts the worker's terminals on your machine: `HC_SESSION=<your $HC_SESSION, or default when it is unset> hc send <your $HC_TERMINAL_ID> "<result>"`.
- **Another machine:** your address and session there are not the ones you see. Find the address the worker's machine uses for you, such as `<machine>/<terminal>` from that machine's `hc machine ls`, and check it by running the exact return command with `hc get` in place of `hc send <...> "<result>"` on that machine: it must show your terminal. If you cannot check it, stop and tell the user instead of sending the brief.

Reports arrive tagged `<hc from="...">`.

## Send

Send the brief, and every later message, through a quoted heredoc, so the shell leaves the backticks and `$` in it alone:

```sh
hc send <opencode address> "$(cat <<'EOF'
<brief>
EOF
)"
```

## Watch status

`worktree new` starts the worker's terminals with `--no-parent`, so `hc` does not tell you when the worker blocks, errors or exits, and a worker in that state cannot send its report. For a second signal, send the brief with `hc send --wait`, or run `hc wait <opencode address>` once the brief is delivered, in your shell tool's background mode so you stay reachable.

The wait returns a status, not a report:

- `reason: timeout` is a check-in, not a failure: wait again while the worker is still working.
- `reason: message`: a message for you ended the wait. Handle it and wait again if needed.
- `blocked`, `error`, an exit, or a finished turn with no report from the worker: [read its screen](#read-the-screen) and diagnose as the workflow's **Trouble** under [Coordinate](../SKILL.md#coordinate) describes.
- A report that arrives is the result, whatever the wait returned.

## Read the screen

```sh
hc get <opencode address>
hc read <opencode address> --lines 0 | grep -v '^\s*$' | tail -40
```

A permission or trust prompt on the screen is waiting for an answer: tell the user what it asks.

To [inspect the OpenCode session](session-diagnostics.md), find the worker's session ID first: list the project's sessions from a checkout of the repository and pick the one whose `directory` is the worker's worktree path:

```sh
opencode session list -n 20 --format json
```

## Stop

`hc interrupt <opencode address>` if it is mid-turn, then [send](#send) it a message telling it to stop and stay idle.

## Remove

Remove the worktree, its space and its terminals with the `herdr` skill's `worktree remove <b>` script, passing `--repo <path of any checkout of the repository>`. Pass `--force` only when the user confirms discarding the worktree's changes and untracked files.

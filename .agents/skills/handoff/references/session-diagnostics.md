# Diagnose a worker session

These checks find out why a worker stopped responding, shows an error, or was reported blocked, errored or exited by `hc`. They cover diagnosis only: instructions to the worker always go through `hc send`, never through `opencode`. Ask the user before restarting the OpenCode service, deleting a session or killing the worker's terminals: the service also runs the user's other sessions.

## Read the screen

```sh
hc get <opencode address>
hc read <opencode address> --lines 0 | grep -v '^\s*$' | tail -40
```

A permission or trust prompt on the screen is waiting for an answer: tell the user what it asks.

## Inspect the OpenCode session

Load the `opencode` skill and use its troubleshooting. To find the worker's session, list the project's sessions from a checkout of the repository and pick the one whose `directory` is the worker's worktree path:

```sh
opencode session list -n 20 --format json
opencode session export <session id> --sanitize
```

The export shows the last tool calls and any provider error.

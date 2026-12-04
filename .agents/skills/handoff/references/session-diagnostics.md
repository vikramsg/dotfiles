# Diagnose a worker session

These checks find out why a worker stopped replying, shows an error, or is blocked, failed or interrupted. They cover diagnosis only: instructions to the worker always go through the CLI's `send`. Ask the user before restarting the OpenCode service, deleting a session or killing the worker's terminal: the service also runs the user's other sessions.

## Read the snapshot

`.agents/skills/handoff/cli/handoff.py diagnose <b>` prints one read-only snapshot. Read its fields in this order:

| Field | What it tells you |
| --- | --- |
| `permissions`, `forms` | Pending permission requests and questions of the worker. It waits for an answer: tell the user what each asks. |
| `subagents` | The sessions the worker started, such as its reviewer, each with its `status`, `permissions` and `forms`. A subagent's request can leave the worker idle with no reply to you; tell the user what it asks and which session asks it. |
| `screen` | The last 40 non-blank lines of the worker's mini pane. A permission prompt, a provider error or a crash shows here. |
| `status`, `outcome` | `outcome` is how the last finished run ended (`succeeded`, `failed` or `interrupted`). It keeps that value while a new run is active, so a `failed` from an earlier run is not trouble when `status` is `running`. |
| `time` | `busy` and `idle` are when the last run started and stopped (epoch ms). A run that stopped before your last message was sent has not seen it. |
| `inbox` | Messages not yet delivered to the agent. A non-zero count with nothing running means the worker has not started on them. |
| `terminal_live` | Herdr only. `false` means the pane is gone; the session can still run in the OpenCode service. |

Mini reports no Herdr turn status, so `hc wait` and `hc send --wait` say nothing about the worker's turn. Use native results, the watch and this snapshot instead.

## Inspect the OpenCode session

When the snapshot does not explain it, run the snapshot's `export_command` (`opencode session export <session id> --sanitize`). The export shows the last tool calls and any provider error. Load the `opencode` skill for its troubleshooting.

After `remove`, the kept session still has its parent, but its folder points to the deleted worktree.

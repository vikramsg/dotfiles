# Diagnose a worker session

These checks find out why an OpenCode or agy worker stopped replying, shows an error or waits for an answer. Instructions always go through the CLI's `send`, and replies to an OpenCode session's pending requests through its `answer`. Ask the user before restarting a service or killing a terminal: other sessions share them.

## Read the snapshot

`.agents/skills/handoff/cli/handoff.py diagnose <b>` prints one read-only snapshot. For OpenCode workers, read its fields in this order:

| Field | What it tells you |
| --- | --- |
| `permissions`, `forms` | Pending permission requests and questions of the worker. It waits for an answer, which you decide: the worker asks you, never the user. Reply with `handoff.py answer <b> <id> …`, passing the entry's `id`. |
| `subagents` | The sessions the worker started, such as one searching the codebase, each with its `status`, `permissions` and `forms`. A subagent's request can leave the worker idle with no reply to you; you decide what it asks, never the user, and reply with `answer` and the request's `id` as for the worker. |
| `screen` | The last 40 non-blank lines of the worker's mini pane. A permission prompt, a provider error or a crash shows here. |
| `status`, `outcome` | `outcome` is how the last finished run ended (`succeeded`, `failed` or `interrupted`). It keeps that value while a new run is active, so a `failed` from an earlier run is not trouble when `status` is `running`. |
| `time` | `busy` and `idle` are when the last run started and stopped (epoch ms). A run that stopped before your last message was sent has not seen it. |
| `inbox` | Messages not yet delivered to the agent. A non-zero count with nothing running means the worker has not started on them. |
| `terminal_live` | Herdr only. `false` means the pane is gone; the session can still run in the OpenCode service. |

Mini reports no Herdr turn status, so `hc wait` and `hc send --wait` say nothing about the worker's turn. Use native results, the watch and this snapshot instead.

### Agy workers

Read `tool_confirmation_pending`, `agent_state`, `subagents` and `screen` first. A pending confirmation or `reviewing` state maps to `blocked`; `working` and `tool_use` map to `running`; `error` maps to `failed`. An omitted confirmation flag means false. `initializing` and `authenticating` map to `booting`; the first input can start the conversation after the TUI becomes idle. The worker and its subagents ask you, never the user: you decide their permission, question and review prompts.

`conversation_id` and `transcript_path` identify the worker's log once a conversation starts. `pending_input_count` is zero when omitted; a nonzero count means input is queued even when a prior task's report is visible. Handoff sends to agy only while idle; it refuses `stop`/`remove` until queued inputs are cleared in the pane. `report` is the latest final planner response, not tool-call prose. It may belong to an earlier turn; use `wait` for the submitted turn's result.

An idle snapshot may precede processing of a submitted prompt. An unresolved turn blocks another send until `wait` records completion or `stop` confirms interruption. Results for submitted agy turns carry `handoff_message_id`. Handoff keeps the current turn only; if a later send replaces it before a background wait reads its result, that wait reports the replacement.

An initially unbound input retains its first observed conversation after a blocked wait. If the pane switches conversations, wait reports the identity change and stop refuses; resume the original conversation before retrying.

Running/blocked activity is also retained per input. Cancelling a confirmation can leave the worker idle without a final planner reply; a later wait can then return completion with no report. Idle without recorded activity or a newer final reply does not settle a submitted input.

Read each subagent's `status` and the parent's `task_count` before treating idle as quiescent. A subagent is quiescent only when its status is `completed`; missing status remains unverified. Running/unverified subagents or nonzero background tasks refuse stop/remove until stopped in the pane, including work appearing during interruption.

`editor_mode` is `default` when the statusline has no Vim object; otherwise it reports the current Vim mode. Automated send and active interruption require the default editor. Use `/settings` in the worker pane to select it before retrying a Vim refusal.

Agy runs in its pane, so a finished or missing process maps to `exited` even when the last mirrored status says working. Rex process evidence comes from `rex block call -b <block> process` without `--json`; `last_exit: null` means running. Herdr uses its terminal state.

When the reported transcript path does not exist, diagnosis checks `~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/logs/transcript.jsonl`. In agy 1.5.25, statusline can report the corresponding path under `antigravity/` instead. Read these logs without rewriting them.

## Inspect the OpenCode session

When the snapshot does not explain it, run the snapshot's `export_command` (`opencode session export <session id> --sanitize`). The export shows the last tool calls and any provider error. Load the `opencode` skill for its troubleshooting.

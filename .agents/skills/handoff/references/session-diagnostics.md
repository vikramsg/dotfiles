# Diagnose a worker session

These checks find out why a worker stopped replying, sent an error, or was reported blocked or queued. Read its screen first with the backend's **Read the screen** ([Herdr](herdr.md#read-the-screen), [Rex](rex.md#read-the-screen)). They cover diagnosis only: instructions to the worker always go through the workflow's [Send](../SKILL.md#send-the-brief). Ask the user before restarting the OpenCode service, deleting a session or killing the worker's terminals: the service also runs the user's other sessions.

Background results report every turn the worker ends, including errors and cancellations. Pending permissions and questions, and messages queued with no run to take them, reach you only through the [watch](../SKILL.md#watch) or the checks below.

## Inspect the OpenCode session

Load the `opencode` skill and use its troubleshooting. You need the worker's OpenCode session ID, `<worker_session_id>`, from **Open the worker**.

```sh
opencode api get /api/session/active | jq '.data["<worker_session_id>"]'   # {"type":"running"} while running, null when idle
opencode api get /api/session/<worker_session_id> | jq '.data | {parentID, location, outcome, time}'   # parentID is your session; location is its worktree; outcome of the last run that stopped (succeeded, failed or interrupted), unchanged while a new run is active; time.busy and time.idle are when it last started and stopped (epoch ms); outcome and both times are absent before the first run
opencode api get /api/session/<worker_session_id>/permission   # pending permission requests
opencode api get /api/session/<worker_session_id>/form         # pending questions
opencode api get /api/session/<worker_session_id>/inbox        # messages not yet delivered to the agent
opencode api get '/api/session/<worker_session_id>/message?limit=5&order=desc'   # latest messages
opencode session export <worker_session_id> --sanitize
```

A pending permission or question waits for an answer: tell the user what it asks. The export shows the last tool calls and any provider error.

A subagent the worker started, such as its reviewer, is a child of the worker: `opencode api get '/api/session?parentID=<worker_session_id>'` lists them, and the checks above work on their session IDs too.

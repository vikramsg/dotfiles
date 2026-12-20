# Inspecting past sessions

Where to find observed agent failures, prompts, tool calls and review pushback when mining candidate tasks or diagnosing a recurring defect class. Start with repository records to identify which sessions matter, then inspect the matching OpenCode or Antigravity (`agy`) transcripts.

## Repository records

- `.agents/plans/` indexes per-branch plans.
- `.agents/implementation-notes/` indexes per-branch decisions, review findings and outcomes.
- `git log` and `gh pr view <n> --comments` show merged fixes and review feedback.
- The [experiment index](../../../../evals/experiments/runs/README.md) links to recorded evals and their findings.

## OpenCode sessions

- List project sessions, newest first: `opencode session list`
- Export one session's turns, tool calls and errors as JSON: `opencode session export <session-id> --sanitize`
- Load the `opencode` skill when installed for deeper OpenCode API or service troubleshooting.

## Antigravity (`agy`) sessions

Use this section only from inside an `agy` session.

- **Discover sessions:** load the `conversations` skill and call `ListConversations` or `GetConversation` to filter by project, recency, parent or tags and read session summaries.
- **Read transcripts:** inspect `~/.gemini/antigravity-cli/brain/<conversation-id>/.system_generated/logs/transcript.jsonl` for compact per-turn user messages, replies and tool calls (grep `invoke_subagent` to trace subagents). Read only the matching lines from `transcript_full.jsonl` when `transcript.jsonl` marks `truncated_fields`.

## Hygiene

Never copy credentials, tokens, local filesystem paths or raw session IDs from exported sessions or transcripts into committed definitions or recorded runs.

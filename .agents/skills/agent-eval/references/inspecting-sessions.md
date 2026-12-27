# Inspecting past sessions

Start with project history to identify an observed failure, then inspect the matching session. Keep the prompt, earlier turns, tool calls and surrounding context needed to reproduce the failure.

## Repository records

Look for concrete failures in merged fixes, review feedback, experiment records and implementation notes. Check whether several failures share a cause before turning one into a task.

## OpenCode sessions

- List project sessions, newest first: `opencode session list`
- Export one session's turns, tool calls and errors as JSON: `opencode session export <session-id> --sanitize`

## Hygiene

Never copy credentials, tokens, local filesystem paths or raw session IDs from exported sessions or transcripts into committed definitions or recorded runs.

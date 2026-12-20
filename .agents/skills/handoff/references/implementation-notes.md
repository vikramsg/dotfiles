# Handoff implementation notes

Keep decisions, checks, review findings and what to look for in review in the uncommitted implementation notes.

## Failed tool calls

Include one table with a row for every tool call that failed during the work, including commands run by a skill's scripts or steps. Keep this table out of the PR description.

| Call | Where | Error | What happened next |
| --- | --- | --- | --- |
| Tool and command or arguments | Step, or skill and step | Error, quoted briefly | Retried, worked around, or left failing |

Group repeats of the same failure into one row with a count.

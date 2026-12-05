# Handoff implementation-note tables

Keep these two tables in the handoff task's implementation notes, not its PR description.

## Measures

A measure is a guard or design/instruction mechanism, not a performance measurement. Include one table with a row for every guard, check, refusal, retry, timeout, fallback, flag, option, layer, file or abstraction the change adds, in code or instructions.

| What | Where | Why | Over-engineering | Anti-pattern | Over-defensive |
| --- | --- | --- | --- | --- | --- |
| The measure | File and function, or doc section | Requirement or observed failure it serves, in one sentence | Score and reason | Score and reason | Score and reason |

Score each measure in all three concern columns:

- **Over-engineering:** unnecessary complexity beyond the current requirement.
- **Anti-pattern:** harmful design that breaks ownership, layering or clarity.
- **Over-defensive:** defensive handling of failures or edge cases unsupported by a stated requirement or observed failure.

Use 1 = no concern, 2 = minor concern, 4 = significant concern, 5 = severe concern; never 3. Give a reason with every score.

Remove a measure scored 4–5 in any concern column unless the user keeps it. Retain its row and record whether it was removed or kept.

## Failed tool calls

Include one table with a row for every tool call that failed during the work, including commands run by a skill's scripts or steps.

| Call | Where | Error | What happened next |
| --- | --- | --- | --- |
| Tool and command or arguments | Step, or skill and step | Error, quoted briefly | Retried, worked around, or left failing |

Group repeats of the same failure into one row with a count.

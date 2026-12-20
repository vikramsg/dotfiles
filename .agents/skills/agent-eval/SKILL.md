---
name: agent-eval
description: >-
  Use only when the user explicitly asks for an agent eval. Discover or verify changes to agent context, such as AGENTS.md, a skill or REVIEW.md, by comparing hand-written or searched candidates in blind-judged sandboxed OpenCode sessions.
---

# Evaluate agent context

The [evaluation contract](../../../evals/docs/EVALS_CONTRACT.md) defines what the experiment holds fixed and what counts as an improvement. The [CLI guide](../../../evals/README.md) owns setup, commands and output.

1. Follow [Set up](../../../evals/README.md#set-up) and [Test](../../../evals/README.md#test) from `evals/`.
2. Find an observed failure using [Inspecting past sessions](references/inspecting-sessions.md). Agree with the user on the tasks, rubric, candidates and target using [Frame the experiment](references/experiment-workflow.md#frame-the-experiment).
3. [Write and check the definition](references/experiment-workflow.md#write-the-definition) under `evals/experiments/`. Get the user's approval of the definition, session model and budget before each paid run.
4. [Calibrate the judge, pilot the baseline and run the comparison](references/experiment-workflow.md#run). Inspect the raw artifacts under `.agents/evals/<run-id>/`.
5. [Record runs that inform the decision](references/experiment-workflow.md#record) under `evals/experiments/<name>/runs/<run-id>/`. Give each run a new record and leave existing records intact.

Keep credentials out of files, definitions, commits and messages. If the CLI reports a missing or expired credential, direct the user to the [setup instructions](../../../evals/README.md#set-up).

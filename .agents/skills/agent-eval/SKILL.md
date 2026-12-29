---
name: agent-eval
description: >-
  Use only when the user explicitly asks for an agent eval. Discover or verify changes to agent context, such as AGENTS.md, a skill or REVIEW.md, by comparing hand-written or searched candidates in blind-judged sandboxed OpenCode or agy sessions.
---

# Evaluate agent context

Use `evals --help` for CLI flags, `evals api get /api/schema/definition` for the experiment schema, and `evals api get /api/doc` for API and calibration schemas.

## 1. Find a real failure

Start from a concrete failure in git history, PR reviews, notes, or a past session (`opencode session list`, `opencode session export <session-id> --sanitize`).

## 2. Frame the experiment with the user

- **Problem:** 1–2 plain sentences on what agents do wrong (no file paths, optimizer names or guardrail lists), e.g. "Agents write implementation details into user-facing READMEs instead of sticking to how to use the tool."
- **Tasks:** Reproduce the prompt, relevant earlier turns and starting change. Withhold target files and exclude anything that gives away the answer.
- **Outcome:** Capture the files, response or question that matters. Use a `stopCondition` when the evidence appears before the session ends.
- **Rubric:** The judge runs blind with no tools, so put all needed evidence in the outcome and `materials`. Include required checks for both the problem and regression guardrails (`kind`: `precision` or `recall`).
- **Candidates and holdout:** Include context files with conflicting rules in `editablePaths`. When guidance should generalize, reserve tasks with distinct triggers for `holdout`.
- **Harness:** the agent that runs task sessions, `execution.harness`: OpenCode (`kind: "opencode"`, its model, agent and permissions) or agy (`kind: "agy"`, an agy model ID such as `gemini-4-neon-high`, and permissions). agy cannot continue earlier turns, so tasks with a `seed` need OpenCode.
- **Target pass rate and trials.**

## 3. Write and approve the experiment file

Write a `.ts` file whose default export builds the experiment definition from `git`:

```ts
import type { DefinitionInput, Git } from "@vikramsg/evals";

export default async function (git: Git): Promise<DefinitionInput> {
  // Return an object matching `evals api get /api/schema/definition`
}
```

- Every commit SHA in a fixture must exist in your local repo or on `origin`.
- Run the repo's typecheck/lint checks on the file.
- Get the user's approval on the experiment file, models and `--budget-usd` before any paid call.

## 4. Run

1. **Calibrate the judge:** Write a calibration JSON (schema under `POST /api/calibrate` in `evals api get /api/doc`) with a `pass` case, plus `fail-precision` and `fail-recall` cases for any required checks of those kinds. Run `evals calibrate <file> --budget-usd <budget>`. Fix the rubric or `materials` until every verdict and reason matches.
2. **Pilot the baseline:** Run `evals run <file> --baseline-only --trials 3 --budget-usd <budget>` and inspect raw outcomes, judgments and per-check passes (`evals api get /api/run/<id>/result`). The baseline should fail the problem checks and pass the guardrails. If a guardrail fails repeatedly (e.g. >1 of 3 trials), fix it or replace the task before running a search—otherwise the optimizer spends its edits on the guardrail instead of the problem.
3. **Run the comparison:** Run the approved candidates and inspect `evals api get /api/run/<id>/result`. Report task and holdout pass rates separately, decisions, cost and what agents did differently. Incomplete runs do not establish an improvement.

## 5. Record the run

Save a new report for each run that informs a decision (including pilots and incomplete runs); never overwrite existing records or raw run files. Include:

- Problem statement, run ID, experiment commit SHA, `@vikramsg/evals` version, harness and its model, and judge model.
- Task and holdout results, cost, and the evidence behind the decision.
- The unified diff of the best or selected candidate, even when rejected.

## Hygiene

Never put credentials, tokens, local filesystem paths or raw session IDs in experiment files, calibration JSON, run records or messages. Review before sharing.

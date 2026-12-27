# Context experiment workflow

Compare a change in agent context with the starting context while keeping the task, fixture outside the context, prompt, harness and model fixed. Blind the judge to which context produced the submission. A candidate helps only if its observed pass rate exceeds the baseline's and reaches the target.

## Frame the experiment

Start from a session, review or PR where an agent did the wrong thing. Agree with the user on:

- **Failure class:** Name the general behavior that failed. Inspect all the context the agent used; conflicting instructions can explain a failure as well as a missing rule.
- **Tasks:** Reproduce the prompt, earlier turns if relevant, and the change the agent saw. Withhold the files the agent must produce and exclude material that gives away the answer.
- **Outcome:** Capture the files, response or question that matters. Use a stop condition when the evidence appears before the session ends.
- **Rubric:** Give a blind judge enough evidence in the outcome and judge-only materials to decide every check without tools. Require the checks that distinguish a working change from a failure or regression.
- **Candidates:** Compare a proposed edit, a search, or both against the same baseline. Include context files with conflicting guidance among the editable paths. If the guidance should generalize, reserve tasks with distinct triggers for the holdout.
- **Target and trials:** Agree on the pass rate worth adopting and how many trials to run. A small run shows what happened in those trials; it does not establish a confidence bound.

## Write the definition

Use the definition format in the evals package's README. Put the definition in a location chosen for the project. Fixture commits must be present locally or fetchable from `origin`. Run the project's relevant checks and review the resolved inputs with the user. For a run that informs a decision, record the exact definition revision separately from the context changes it tests.

## Run

Obtain the user's approval of the definition, models and budget before a paid call. Keep credentials out of definitions, calibration JSON, run records and messages.

- **Judge calibration:** Build a known good submission from the accepted files, response or question and combine it with the experiment's judge model and rubric. Use `evals api get /api/doc` to get the body schema for `POST /api/judge`. Send the JSON with `evals api post /api/judge --data @calibration.json`. Check that every required check passes for reasons supported by the submission. If one fails, correct the rubric or judge-only materials before comparing candidates.
- **Baseline pilot:** Use `evals run <definition> --baseline-only --trials 3 --budget-usd <approved-budget>`. Inspect the raw outcomes and judgments in the run directory. Check that the trial saw the intended fixture, that the reasons are supported by the outcomes, and that the baseline leaves room to improve.
- **Full comparison:** Run the approved candidates with the approved budget. From the target repository, inspect the result with `evals api get /api/run/<id>/result`. Use `--out <dir>` if the run used a custom output directory or you are inspecting from another directory. Report task pass rates, decisions, cost, and what the outcomes show the agents did differently. Report the holdout separately when there is one. An incomplete comparison cannot establish an improvement.

## Record

Record the run ID, exact definition and runner revisions, session and judge models, task and holdout results, cost, and the evidence behind the decision. Include an incomplete run or pilot if it informed the decision. Keep raw files and existing records intact, and review any material for sensitive content before sharing it.

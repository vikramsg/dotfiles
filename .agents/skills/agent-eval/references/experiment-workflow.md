# Context experiment workflow

The [evaluation contract](../../../../evals/docs/EVALS_CONTRACT.md) defines what counts as an improvement. The [CLI guide](../../../../evals/README.md) documents definitions, commands and output.

## Frame the experiment

Start from a session, review or PR where an agent did the wrong thing. Agree with the user on:

- **Failure class:** Name the general behavior that failed. Inspect all the context the agent used; conflicting instructions can explain a failure as well as a missing rule.
- **Tasks:** Reproduce the prompt, earlier turns if relevant, and the change the agent saw. Withhold the files the agent must produce and exclude material that gives away the answer.
- **Outcome:** Capture the files, response or question that matters. Use a stop condition when the evidence appears before the session ends.
- **Rubric:** Give a blind judge enough evidence in the outcome and judge-only materials to decide every check without tools. Require the checks that distinguish a working change from a failure or regression.
- **Candidates:** Compare a proposed edit, a search, or both against the same baseline. Include context files with conflicting guidance among the editable paths. If the guidance should generalize, reserve tasks with distinct triggers for the holdout.
- **Target and trials:** Agree on the pass rate worth adopting and how many trials to run. A small run shows what happened in those trials; it does not establish a confidence bound.

## Write the definition

Create `evals/experiments/<name>/experiment.ts` using [Run an experiment](../../../../evals/README.md#run-an-experiment). Fixture commits must be present locally or fetchable from `origin`. From `evals/`, run `mise exec pnpm -- pnpm typecheck`, `mise exec pnpm -- pnpm lint` and `mise exec pnpm -- pnpm test`. For a run that informs a decision, commit and push the definition using the [recording guide](../../../../evals/experiments/README.md#record-a-run). Keep that work in a separate PR from the context changes it tests.

## Run

Every run calls paid models. Obtain the user's approval of the definition, session model and budget before starting.

- **Judge calibration:** For a task derived from a merged change, read the scored files from the accepted commit or take the accepted response or question from the source session. In a disposable TypeScript script under `.agents/research/`, build a `Submission` with those fields and pass it to [`judgeOutcome`](../../../../evals/src/judgment.ts) with the definition's model and rubric, a fresh blind ID and a timeout. Run the script from `evals/` using `mise exec pnpm -- pnpm exec node`; obtain the key at runtime using the [CLI credential setup](../../../../evals/README.md#credentials). Check that the returned judgment passes every required check. Correct the rubric or judge-only materials before comparing candidates if it does not.
- **Baseline pilot:** Use `--baseline-only --trials 3` with a budget that covers the pilot. Inspect the outcomes and judgments under `.agents/evals/<run-id>/`. Check that the trial saw the intended fixture, that the reasons are supported by the outcomes, and that the baseline leaves room to improve.
- **Full comparison:** Use the approved budget. Report per-task baseline and candidate pass rates, decisions, costs and what the outcomes show the agents did differently. Report the holdout separately when there is one. An incomplete comparison cannot establish an improvement.

## Record

Follow [Record a run](../../../../evals/experiments/README.md#record-a-run) to turn raw artifacts in `.agents/evals/<run-id>/` into a record under `evals/experiments/<name>/runs/<run-id>/`. Record a pilot or incomplete run when it informs the decision. Leave the raw files and existing records intact.

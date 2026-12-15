# Evaluation contract

When an agent session fails at a task, can changing only its context make fresh sessions succeed reliably? This contract says what an experiment holds fixed, what it varies, and when a context change counts as an improvement. Terms are defined in the [glossary](../GLOSSARY.md).

## What is held fixed and what varies

- The fixture's filesystem is S = (B, s). B is everything except the context; s is the context.
- The baseline runs s. A candidate runs s′ = s + Δ, where Δ adds, modifies or deletes context files. A task may have several candidates, each compared with the same baseline trials.
- Δ is part of the fixture's first commit, so every variant sees the same uncommitted task change.
- The prompt P, the harness X with its agent model and settings, and the sandbox policy are the same in every trial.
- A replayed conversation is part of P: every variant starts from the same history, in which only the context files it shows are the variant's own.

## Target

Let p(s) be the probability that a fresh trial with context s passes. Δ helps when:

- p(s′) > p(s), and
- p(s′) ≥ p_target, where p_target is an experiment input.

An experiment estimates each p as the observed pass rate of its N trials. With small N these are estimates, so a result is exploratory: it shows what happened in N trials, not a confidence bound on p.

## Steps

1. Build a fresh fixture for each trial of each variant, in a shuffled order. The baseline's trials run and are judged first; the candidates' run once every candidate's Δ is frozen.
2. Run the harness with P in a fresh sandbox environment that holds only that fixture. The run leaves a final filesystem T and a final response R.
3. Extract the outcome O from T and R: the files or the response the task is about, and the question form the agent raised when the session stopped at one. A session that changed nothing useful still has an outcome to score.
4. Give each outcome a blind ID. A fresh judge model call scores O against the desired outcome D, stated as rubric checks. It sees no session, variant or context.
5. Store every judgment before any is matched to its variant.
6. Compare: a trial passes when every required check passes, so its loss L(O, D), the number of failed required checks, is below δ = 1. A candidate is accepted when its pass rate is strictly higher than the baseline's and at least p_target.

A trial with no outcome, or an outcome with no judgment, is not a failure of the agent. It makes the comparison incomplete, and an incomplete comparison is never accepted.

## Searching for Δ

An optimization may generate Δ instead of a person writing it. Its search trials follow steps 1 to 5 for each proposal, and an incomplete search stops without a selected Δ. The selected Δ is frozen before any candidate trial starts, and only those fresh trials decide whether Δ helps: search pass rates never count toward acceptance. The optimizer never sees a baseline trial or a holdout task's trial.

## Data flow

```text
host: fixture (commits → files) ─► sandbox: OpenCode session ─► host: outcome (plain file reads)
                                         │ model calls
                                         ▼
                      host relay (synthetic token → real key; replay in place of P) ─► model provider
host: blind ID ─► host relay: judge model call ─► host: frozen judgments ─► unblind ─► metrics and decision
```

## Out of scope

- Judging whole sessions or transcripts.
- Changes to the prompt, the harness or the model.

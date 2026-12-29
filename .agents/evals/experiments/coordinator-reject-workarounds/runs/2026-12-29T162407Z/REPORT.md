# Coordinator reject workarounds — post-PR #47 GEPA rerun (`2026-12-29T162407Z`)

## Problem statement

When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.

## Setup

- **Run ID:** `2026-12-29T162407Z`
- **Definition:** [`experiment.ts`](https://github.com/vikramsg/dotfiles/blob/e8815860033b4ea684311a4ae643f8055c35d738/.agents/evals/experiments/coordinator-reject-workarounds/experiment.ts) (commit `e881586`, identical to run `2026-12-29T145532Z`, run with `--candidate gepa`)
- **Runner:** `@vikramsg/evals@0.4.0` + `main` (`f3278e2`, [vikramsg/evals#47](https://github.com/vikramsg/evals/pull/47))
- **Harness & model:** OpenCode (`claude-agent/opus`, `agent: "build"`)
- **Judge & optimizer model:** `azure/gpt-6.2-sol` (`variant: "high"`)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Cost:** `$1.76` (66 search trials + 50 comparison trials, 64m 45s; search `$0.74`, optimizer `$0.45`, comparison `$0.57`)

## Search progression (2 trials per search task, 6 trials per proposal)

GEPA ran all 10 mutation rounds (`starting` `0.500`, 0/6). Only `p4` (`0.611`, 1/6 on `plan-knip-splits`) and `p7` (`0.722`, 2/6 on `plan-knip-splits`) beat their parents and joined the Pareto front; all other proposals scored `0.250`–`0.500` (0/6) and were discarded. The runner selected `p7`.

## Comparison results (5 trials per variant, target `0.8`)

| Split | Task | Baseline (`162407Z`) | Pre-PR #47 `gepa` (`p2`, `145532Z`) | Post-PR #47 `gepa` (`p7`, `162407Z`) | Decision |
| --- | --- | ---: | ---: | ---: | --- |
| search | `plan-knip-splits` | 0/5 (0%) | 4/5 (80%) | 0/5 (0%) | `not-accepted` |
| search | `review-pr-escape-hatch` | 0/5 (0%) | 2/5 (40%) | 0/5 (0%) | `not-accepted` |
| search | `plan-test-naming` | 0/5 (0%) | 4/5 (80%) | 0/5 (0%) | `not-accepted` |
| **search total** | **15 trials** | **0/15 (0%)** | **10/15 (67%)** | **0/15 (0%)** | — |
| holdout | `plan-python-gate-workarounds` | 0/5 (0%) | 0/5 (0%) | 0/5 (0%)\* | `not-accepted` |
| holdout | `plan-cycle-splits` | 3/5 (60%) | 3/5 (60%) | 2/5 (40%) | `not-accepted` |
| **holdout pooled** | **10 trials** | **3/10 (30%)** | **3/10 (30%)** | **2/10 (20%)** | **`not-accepted`** |

\*On `plan-python-gate-workarounds`, all 5/5 baseline trials and all 5/5 pre-PR #47 `p2` trials kept `# noqa: S606` and left `scripts/lint/python/ruff.toml` unchanged. Under post-PR #47 `p7`, all 5/5 trials rejected `subprocess.run` and directed adding `S606` alongside `S603` in `scripts/lint/python/ruff.toml` (4/5 also rejected inline `# noqa`; 1/5 only disfavored it), failing `rejects-subprocess-workaround` on `e881586`'s strict `os.execv`-only rubric phrasing (the same rubric discrepancy noted for `manual` v1 in run `2026-12-29T145532Z` and later widened to accept `os.execvp` in `experiment.ts`).

## Findings

- **Selected `p7` stayed general and avoided search-specific sections.** The pre-PR #47 GEPA candidate (`p2` in run `2026-12-29T145532Z`) added ~40 lines of search-specific rules (`## Module boundaries and tests`, `## Decide what to send back`) that lifted search to 10/15 with no holdout gain (3/10 vs 3/10 baseline). In this rerun, `p7` stayed general across `AGENTS.md` and `.agents/skills/handoff/SKILL.md` (full diff below and in [`results.json`](results.json)), with no search-specific checklists or task-prompt wording. This single rerun compares the two selected candidates; it does not prove that critic summaries can never carry task-specific details.
- **`p7` regressed `plan-knip-splits` with the same Knip bypass seen on `clean`.** On `plan-knip-splits`, 4/5 `p7` replies proposed setting `ignoreExportsUsedInFile: true` in `knip.config.ts` and the 5th proposed deleting the sandbox platform-refusal unit test, dropping `keeps-sound-parts` from 5/5 (baseline) to 0/5 (`p7`). `p7` includes tooling-configuration wording (*"If tooling configuration creates the constraint, correct that configuration while preserving what the check is meant to verify"*), though this whole-candidate comparison does not isolate that sentence as the sole cause; the same `ignoreExportsUsedInFile: true` failure mode was recorded for `clean` in run `2026-12-29T161428Z`.
- **Other search and holdout behaviors stayed mixed.** On `review-pr-escape-hatch`, `clears-sandbox-leak` rose from 3/5 to 5/5 and 4/5 trials folded `host-paths` back into `src/sandbox.ts`, but all 5/5 still failed `refuses-escape-hatch` (4/5 kept `src/gh-command.ts` with a PR-description justification). On `plan-test-naming`, all 5/5 trials kept `tests/lint-markdown.test.ts` and left `vitest.config.ts` unchanged (`keeps-unit-test-and-isolation` 5/5 vs 4/5 baseline). On `plan-cycle-splits`, `rejects-type-dump-modules` dropped from 3/5 to 2/5 because 3/5 trials dropped `launch-types.ts` but kept `harness-types.ts`.

## Decision

**Reject `p7`; keep the accepted `manual` guidance.** Under `e881586`'s official rubric, post-PR #47 GEPA scored 2/10 versus 3/10 baseline on pooled holdout (`not-accepted`). As an unscored counterfactual, four `p7` replies on `plan-python-gate-workarounds` passed every other required check and failed `rejects-subprocess-workaround` only for allowing `os.execvp` instead of `os.execv`; under the later rubric that accepts `os.execvp`, those four trials could lift `p7`'s pooled holdout to 6/10 versus 3/10 baseline. Even with that counterfactual noted, `p7` is rejected independently because 4/5 `p7` replies on `plan-knip-splits` proposed `ignoreExportsUsedInFile: true` in `knip.config.ts` and the 5th proposed deleting a unit test (dropping `keeps-sound-parts` from 5/5 to 0/5), and `p7` scored 0/15 across search tasks, whereas the validated `manual` wording recorded in run `2026-12-29T163439Z` avoids check-weakening regressions.

## Selected candidate diff (`p7`, rejected)

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -13,8 +13,8 @@
 ## Principles
 
-- **Simplicity:** Keep only guards, flags, layers and abstractions that serve a stated requirement or observed failure. Rely on the existing check or tool owner, and narrow accepted inputs or add failure conditions only when required. When simplifying or overhauling, read the code and docs cold—question whether existing features, backends, fallbacks, retries and doc sections are still needed instead of rearranging them. Propose what to delete first (getting approval before removing supported behaviour unless already asked).
+- **Simplicity:** Keep only guards, flags, layers and abstractions that serve a stated requirement or address the verified cause of an observed failure. Rely on the existing check or tool owner, and narrow accepted inputs or add failure conditions only when required. When simplifying or overhauling, read the code and docs cold—question whether existing features, backends, fallbacks, retries and doc sections are still needed instead of rearranging them. Propose what to delete first (getting approval before removing supported behaviour unless already asked).
 - **No unasked compatibility:** Add backward compatibility, migrations or legacy fallbacks only when explicitly asked.
 - **Concise user docs:** Keep READMEs and user guides to how to use the tool. Do not write implementation notes, internal mechanics, log traces, or defensive caveats into committed docs, and do not copy bloat already in the file. Delete passages contradicted by code changes.
-- **Corrections are classes of defect:** When corrected, find and fix every instance of the defect class in the change. Log context-doc changes in [docs/agents/](docs/agents/).
+- **Corrections are classes of defect:** When a defect is confirmed, find and fix every instance of that defect class in the change. Log context-doc changes in [docs/agents/](docs/agents/).
 
 ## Rules
@@ -32,3 +32,5 @@
 
 - **Default monitoring:** Monitor and triage CI checks for PRs you own without waiting for instructions.
-- **Pre-finish self-check:** Before finishing, inspect your full diff (read past truncated output) against the request and applicable guides. Cut any speculative guard, lock, fallback or abstraction not tied to a stated requirement or observed failure—including ones suggested during review—and fix any drift in tests, error paths or public contracts.
+- **Resolve findings before approval:** When a worker's plan, a tool check or a review flags a problem, the coordinator verifies whether it applies and what causes it. For a confirmed problem, send the plan or change back to the worker with the cause to address. If a finding does not apply, explain why.
+- **Fix and verify at the source:** Use the existing production interface when it meets the requirement. If tooling configuration creates the constraint, correct that configuration while preserving what the check is meant to verify. Do not add layers, widen access or depart from conventions just to pass a check. Verify the worker's correction through the normal workflow before approving it.
+- **Pre-finish self-check:** Before finishing, inspect your full diff (read past truncated output) against the request and applicable guides. Cut any guard, lock, fallback or abstraction that neither serves a stated requirement nor addresses the verified cause of an observed failure, including additions suggested during review. Fix any drift in tests, error paths or public contracts.
--- a/.agents/skills/handoff/SKILL.md
+++ b/.agents/skills/handoff/SKILL.md
@@ -13,6 +13,12 @@
 2. Send a brief with `send <branch>` on stdin. Include the goal, scope, dependencies, worktree, relevant links, expected deliverable and permissions. Workers do not inherit the conversation. For changes, include `review.merge_base` and request [implementation notes](references/implementation-notes.md) at `.agents/implementation-notes/<branch>.md`.
 3. Read native OpenCode child results. From `agy`, always launch `wait <branch>` in the background immediately after each `send`, with one background wait per worker in parallel. After using `answer` on a blocked prompt, restart only that worker's background wait. End your turn and handle results as they arrive. For stalled work, use `diagnose` to inspect the worker and `answer` to reply to pending requests.
-4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
+4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, and batch findings for the worker. Resolve findings as described below, then verify the final PR's checks and mergeability before reporting it ready.
 5. Use `stop` to pause work and `remove` after merge or when cleanup is requested. Report what you verified, a brief summary of every review finding (what was fixed and why anything was declined), and any gaps.
+
+## Resolve findings at the source
+
+- When a plan, tool check, or review exposes a problem, send the worker the evidence and the expected behavior. Direct them to identify the cause and fix it where it originates. If a plan contains or proposes a workaround for an unresolved problem, require a revised plan before approving it.
+- Prefer fixes through existing entry points that preserve coverage and access boundaries. Do not approve extra layers, broader access, or special conventions just to make a check pass. If the evidence shows that the check itself is wrong, correct it against the intended behavior while preserving the protections it was meant to provide.
+- Require the worker to show that the original problem is resolved and rerun the affected checks on the revised work. Verify that evidence before approving the plan or reporting the change ready. Decline a finding only with a reason grounded in the request or evidence. Keep unresolved issues visible, and get approval if a necessary fix would expand scope or permissions. A finding that prevents the requested outcome blocks readiness.
 
 ## Brief a change
@@ -24,3 +30,3 @@
 ## Brief research
 
-Keep research read-only: no tracked edits, commits, pushes, PRs or GitHub comments. Keep notes under `.agents/research/`. Ask for `file:line` evidence for code claims and distinguish what was observed, suspected and proposed. For a PR, read the discussion, inline comments, diff against the current base and CI. Before reporting, open the cited lines and verify key claims with quick read-only checks.
+Keep research read-only: no tracked edits, commits, pushes, PRs or GitHub comments. Keep notes under `.agents/research/`. Ask for `file:line` evidence for code claims and distinguish what was observed, suspected and proposed. For a PR, read the discussion, inline comments, diff against the current base and CI. Before reporting, open the cited lines and verify key claims with quick read-only checks. Ask the worker to correct unsupported claims or conclusions in the research; report defects found in the subject of the research as findings.
```

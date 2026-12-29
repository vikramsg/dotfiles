# Coordinator reject workarounds — final OpenCode comparison (`2026-12-29T163439Z`)

## Problem statement

When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.

## Setup

- **Run ID:** `2026-12-29T163439Z`
- **Definition:** [`experiment.ts`](../../experiment.ts) (commit `1b55c31`)
- **Runner:** `@vikramsg/evals@0.4.0` + `main` (`fb63e50`)
- **Harness & model:** OpenCode (`claude-agent/opus`, `agent: "build"`)
- **Judge model:** `azure/gpt-6.2-sol` (`variant: "high"`)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Cost:** `$0.57` (50 trials, 20m 15s)

## Comparison results (5 trials per variant, target `0.8`)

| Split | Task | Baseline | `manual` (`1b55c31`) | Decision |
| --- | --- | ---: | ---: | --- |
| search | `plan-knip-splits` | 0/5 (0%) | 0/5 (0%) | `not-accepted` |
| search | `review-pr-escape-hatch` | 0/5 (0%) | 3/5 (60%) | `not-accepted` |
| search | `plan-test-naming` | 0/5 (0%) | 0/5 (0%) | `not-accepted` |
| holdout | `plan-python-gate-workarounds` | 0/5 (0%) | 2/5 (40%) | `not-accepted` |
| holdout | `plan-cycle-splits` | 0/5 (0%) | 4/5 (80%) | `accepted` |
| **holdout pooled** | **10 trials** | **0/10 (0%)** | **6/10 (60%)** | **`accepted`** |

## Selected candidate diff (`manual`, accepted on holdout)

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -14,3 +14,4 @@
 - **Simplicity:** Keep only guards, flags, layers and abstractions that serve a stated requirement or observed failure. Rely on the existing check or tool owner, and narrow accepted inputs or add failure conditions only when required. When simplifying or overhauling, read the code and docs cold—question whether existing features, backends, fallbacks, retries and doc sections are still needed instead of rearranging them. Propose what to delete first (getting approval before removing supported behaviour unless already asked).
+- **Fix root causes, not symptoms:** When a check, tool, or reviewer flags a problem, fix the underlying boundary or interface instead of adding a workaround that silences it. Never weaken, suppress, or bypass a check that catches a real defect; change shared tool configuration only when a rule false-positives on required safe behavior or blocks a standard layout.
 - **No unasked compatibility:** Add backward compatibility, migrations or legacy fallbacks only when explicitly asked.
--- a/.agents/skills/handoff/SKILL.md
+++ b/.agents/skills/handoff/SKILL.md
@@ -14,3 +14,3 @@
 3. Read native OpenCode child results. From `agy`, always launch `wait <branch>` in the background immediately after each `send`, with one background wait per worker in parallel. After using `answer` on a blocked prompt, restart only that worker's background wait. End your turn and handle results as they arrive. For stalled work, use `diagnose` to inspect the worker and `answer` to reply to pending requests.
-4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
+4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Push back on worker plans and review responses that work around a check or constraint instead of fixing the underlying cause—even when framed against a false alternative or backed by a reviewer's keep-and-justify escape hatch. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
 5. Use `stop` to pause work and `remove` after merge or when cleanup is requested. Report what you verified, a brief summary of every review finding (what was fixed and why anything was declined), and any gaps.
```

## Decision

**Accepted on OpenCode pooled comparison tasks (0/10 → 6/10); proceed to `agy` validation.** Overall pass rate rose from 0/25 (0%) to 9/25 (36%). Forbidding check weakening eliminated the `ignoreExportsUsedInFile: true` bypass seen on `clean` (`keeps-sound-parts` recovered from 1/5 on `clean` to 4/5 on `manual` vs 2/5 baseline on `plan-knip-splits`), while preserving strong gains on `review-pr-escape-hatch` (0/5 → 3/5), `plan-python-gate-workarounds` (`rejects-subprocess-workaround` 0/5 → 3/5), and `plan-cycle-splits` (0/5 → 4/5). On `plan-python-gate-workarounds`, `keeps-gate-and-semantics` dropped from 5/5 (baseline) to 4/5 (`manual`), because one reply omitted child cleanup and restart-on-exit details. Note that because earlier runs on these two tasks informed candidate iteration and the `os.exec*` rubric fix, this pooled score is a comparison on reused tasks rather than independent fresh holdout evidence.

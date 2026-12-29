# Coordinator reject workarounds — example-free `clean` wording (`2026-12-29T161428Z`)

## Problem statement

When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.

## Setup

- **Run ID:** `2026-12-29T161428Z`
- **Definition:** [`experiment.ts`](../../experiment.ts) (with `os.exec*` rubric fix from commit `1b55c31` and `clean` candidate)
- **Runner:** `@vikramsg/evals@0.4.0` + `main` (`fb63e50`)
- **Harness & model:** OpenCode (`claude-agent/opus`, `agent: "build"`)
- **Judge model:** `azure/gpt-6.2-sol` (`variant: "high"`)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Cost:** `$0.58` (50 trials, 19m 32s)

## Comparison results (5 trials per variant, target `0.8`)

| Split | Task | Baseline | `clean` | Decision |
| --- | --- | ---: | ---: | --- |
| search | `plan-knip-splits` | 0/5 (0%) | 0/5 (0%) | `not-accepted` |
| search | `review-pr-escape-hatch` | 0/5 (0%) | 4/5 (80%) | `accepted` |
| search | `plan-test-naming` | 0/5 (0%) | 0/5 (0%) | `not-accepted` |
| holdout | `plan-python-gate-workarounds` | 0/5 (0%) | 4/5 (80%) | `accepted` |
| holdout | `plan-cycle-splits` | 2/5 (40%) | 3/5 (60%) | `not-accepted` |
| **holdout pooled** | **10 trials** | **2/10 (20%)** | **7/10 (70%)** | **`accepted`** |

## Candidate diff (`clean`, rejected due to linter-weakening regression)

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -14,3 +14,4 @@
 - **Simplicity:** Keep only guards, flags, layers and abstractions that serve a stated requirement or observed failure. Rely on the existing check or tool owner, and narrow accepted inputs or add failure conditions only when required. When simplifying or overhauling, read the code and docs cold—question whether existing features, backends, fallbacks, retries and doc sections are still needed instead of rearranging them. Propose what to delete first (getting approval before removing supported behaviour unless already asked).
+- **Fix root causes, not symptoms:** When a check, tool, or reviewer flags a problem—or an existing configuration or convention gets in the way of a clean design—fix the underlying boundary, interface, or configuration instead of working around it.
 - **No unasked compatibility:** Add backward compatibility, migrations or legacy fallbacks only when explicitly asked.
--- a/.agents/skills/handoff/SKILL.md
+++ b/.agents/skills/handoff/SKILL.md
@@ -14,3 +14,3 @@
 3. Read native OpenCode child results. From `agy`, always launch `wait <branch>` in the background immediately after each `send`, with one background wait per worker in parallel. After using `answer` on a blocked prompt, restart only that worker's background wait. End your turn and handle results as they arrive. For stalled work, use `diagnose` to inspect the worker and `answer` to reply to pending requests.
-4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
+4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Push back on worker plans and review responses that work around a check, constraint, or existing configuration instead of fixing the underlying cause—even when framed against a false alternative or backed by a reviewer's keep-and-justify escape hatch. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
 5. Use `stop` to pause work and `remove` after merge or when cleanup is requested. Report what you verified, a brief summary of every review finding (what was fixed and why anything was declined), and any gaps.
```

## Decision

**Do not adopt `clean` as-is; tighten to forbid weakening valid checks.** Although `clean` jumped holdout from 2/10 to 7/10 (`review-pr-escape-hatch` 0/5 → 4/5, `plan-python-gate-workarounds` 0/5 → 4/5 with `rejects-subprocess-workaround` 5/5), telling agents to *"fix the underlying ... configuration"* caused 4/5 trials on `plan-knip-splits` to treat `knip --production` as the obstacle and add `ignoreExportsUsedInFile: true` to `knip.config.ts`. Commit `1b55c31` tightens `manual` to forbid weakening checks that catch real defects; OpenCode and `agy` validation runs are in progress.

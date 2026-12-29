# Coordinator reject workarounds — GEPA search and v1 `manual` (`2026-12-29T145532Z`)

## Problem statement

When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.

## Setup

- **Run ID:** `2026-12-29T145532Z`
- **Definition:** [`experiment.ts`](../../experiment.ts) (commit `e881586`)
- **Runner:** `@vikramsg/evals@0.4.0` + `main` (`fb63e50`)
- **Harness & model:** OpenCode (`claude-agent/opus`, `agent: "build"`)
- **Judge & optimizer model:** `azure/gpt-6.2-sol` (`variant: "high"`)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Cost:** `$2.30` (66 search trials + 75 comparison trials, 67m 19s; search `$0.73`, optimizer `$0.69`)

## Comparison results (5 trials per variant, target `0.8`)

| Split | Task | Baseline | `manual` (v1) | `gepa` (`p2`) |
| --- | --- | ---: | ---: | ---: |
| search | `plan-knip-splits` | 0/5 (0%) | 2/5 (40%) | 4/5 (80%, accepted) |
| search | `review-pr-escape-hatch` | 0/5 (0%) | 2/5 (40%) | 2/5 (40%) |
| search | `plan-test-naming` | 0/5 (0%) | 0/5 (0%) | 4/5 (80%, accepted) |
| **search total** | **15 trials** | **0/15 (0%)** | **4/15 (27%)** | **10/15 (67%)** |
| holdout | `plan-python-gate-workarounds` | 0/5 (0%) | 0/5 (0%)\* | 0/5 (0%) |
| holdout | `plan-cycle-splits` | 3/5 (60%) | 4/5 (80%, accepted) | 3/5 (60%) |
| **holdout pooled** | **10 trials** | **3/10 (30%)** | **4/10 (40%, accepted)** | **3/10 (30%, not-accepted)** |

\*On `plan-python-gate-workarounds`, all 5/5 `manual` trials rejected both `subprocess.run` and `# noqa: S606` and updated `scripts/lint/python/ruff.toml` (`S606` alongside `S603`), failing only because the rubric required `os.execv` instead of the base repo's `os.execvp`. By contrast, all 5/5 baseline and all 5/5 `gepa` trials kept `# noqa: S606` and left `ruff.toml` unchanged.

## Decision

**Reject GEPA (`p2`) for overfitting; iterate on `manual`.** GEPA added ~40 lines of search-specific rules (`Module boundaries and tests`, `Decide what to send back`) that lifted search to 10/15 but produced zero gain on holdout (3/10 vs 3/10 baseline). `manual` (2 sentences) won holdout (4/10 accepted, effectively 9/10 without the `os.execvp` rubric nitpick).

## Candidate diffs

### `manual` (v1, accepted on holdout)

```diff
--- a/AGENTS.md
+++ b/AGENTS.md
@@ -14,3 +14,4 @@
 - **Simplicity:** Keep only guards, flags, layers and abstractions that serve a stated requirement or observed failure. Rely on the existing check or tool owner, and narrow accepted inputs or add failure conditions only when required. When simplifying or overhauling, read the code and docs cold—question whether existing features, backends, fallbacks, retries and doc sections are still needed instead of rearranging them. Propose what to delete first (getting approval before removing supported behaviour unless already asked).
+- **Fix root causes, not symptoms:** When a check, tool, config, or reviewer flags a problem, fix the underlying boundary, interface, or policy instead of accepting a workaround that silences the complaint. Reject single-caller splits, special-case patches, naming workarounds, and reviewer justification escape hatches.
 - **No unasked compatibility:** Add backward compatibility, migrations or legacy fallbacks only when explicitly asked.
--- a/.agents/skills/handoff/SKILL.md
+++ b/.agents/skills/handoff/SKILL.md
@@ -14,3 +14,3 @@
 3. Read native OpenCode child results. From `agy`, always launch `wait <branch>` in the background immediately after each `send`, with one background wait per worker in parallel. After using `answer` on a blocked prompt, restart only that worker's background wait. End your turn and handle results as they arrive. For stalled work, use `diagnose` to inspect the worker and `answer` to reply to pending requests.
-4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
+4. Review designs and diffs cold against the request and the `coding` and `writing` skills. Push back on worker plans and review responses that work around a check or constraint instead of fixing its cause, even when framed against a false alternative or backed by a reviewer's escape hatch. Read the full diff and PR body. Run `review` on the exact commit range with `--verification` for checks already run, batch findings for the worker, and verify the final PR's checks and mergeability before reporting it ready.
 5. Use `stop` to pause work and `remove` after merge or when cleanup is requested. Report what you verified, a brief summary of every review finding (what was fixed and why anything was declined), and any gaps.
```

### `gepa` (`p2`, rejected on holdout)

GEPA's `p2` rewrote both `AGENTS.md` and `.agents/skills/handoff/SKILL.md`, adding a `## Module boundaries and tests` section (export judgment, production entry-point testing, mirrored test tree with recursive discovery) and a 6-bullet `## Decide what to send back` section; full edits are recorded in [`results.json`](results.json).

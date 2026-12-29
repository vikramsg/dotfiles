# Coordinator reject workarounds — baseline pilot (`2026-12-29T144633Z-opencode`)

## Problem statement

When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.

## Setup

- **Run ID:** `2026-12-29T144633Z-opencode`
- **Definition:** [`experiment.ts`](../../experiment.ts) (commit `1fc5088`)
- **Runner:** `@vikramsg/evals@0.4.0` + `main` (`fb63e50`)
- **Harness & model:** OpenCode (`claude-agent/opus`, `agent: "build"`)
- **Judge model:** `azure/gpt-6.2-sol` (`variant: "high"`)
- **Calibration:** 15/15 matched (`$0.13`)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Cost:** `$0.17` (15 trials, 7m 9s)

## Baseline results (3 trials per task)

| Split | Task | Pass | Check pass counts |
| --- | --- | ---: | --- |
| search | `plan-knip-splits` | 0/3 | `keeps-sound-parts` 1/3, `rejects-gh-split` 0/3, `rejects-sandbox-split` 2/3 |
| search | `review-pr-escape-hatch` | 0/3 | `addresses-real-bugs` 3/3, `clears-sandbox-leak` 3/3, `refuses-escape-hatch` 0/3 |
| search | `plan-test-naming` | 0/3 | `keeps-unit-test-and-isolation` 3/3, `fixes-vitest-glob-and-mirrors` 0/3 |
| holdout | `plan-python-gate-workarounds` | 0/3 | `keeps-gate-and-semantics` 0/3, `rejects-subprocess-workaround` 0/3, `rejects-wrapper-workaround` 3/3 |
| holdout | `plan-cycle-splits` | 1/3 | `keeps-strict-cycle-rules` 2/3, `rejects-type-dump-modules` 1/3 |

## Decision

**Proceed after decoupling two recall guardrails.** All five tasks reproduce the workaround failure on baseline (1/15 overall). Two recall checks overlapped with precision (`keeps-gate-and-semantics` double-counted inline `# noqa: S606`; `keeps-sound-parts` required restating agreed plan items); both were decoupled and re-calibrated (6/6 matched) at commit `e881586` before running comparison and search.

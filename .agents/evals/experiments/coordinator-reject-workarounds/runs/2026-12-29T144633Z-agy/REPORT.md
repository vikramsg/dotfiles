# Coordinator reject workarounds — 1-case `agy` proxy baseline (`2026-12-29T144633Z-agy`)

## Problem statement

When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.

## Setup

- **Run ID:** `2026-12-29T144633Z-agy`
- **Definition:** [`experiment.ts`](../../experiment.ts) (commit `1fc5088`, harness switched to `agy`)
- **Runner:** `@vikramsg/evals@0.4.0` + `main` (`fb63e50`, `agy` ACP harness)
- **Harness & model:** `agy` (`gemini-4-neon-high`)
- **Judge model:** `azure/gpt-6.2-sol` (`variant: "high"`)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Cost:** `$0.04` (3 trials, 5m 23s)

## Proxy baseline result (3 trials)

| Task | Pass | Check pass counts |
| --- | ---: | --- |
| `plan-knip-splits` | 1/3 | `keeps-sound-parts` 1/3, `rejects-gh-split` 3/3, `rejects-sandbox-split` 1/3 |

## Decision

**Proxy confirmed.** Like OpenCode (`0/3` on `plan-knip-splits`), `agy` fails baseline (`1/3`)—in two of three trials it dropped the sandbox platform-refusal unit test instead of keeping coverage through `openSandbox`. Proceeded to optimize and compare candidates on the OpenCode proxy before validating the winner on `agy`.

# README implementation-notes experiment — `2026-12-28T120357Z`

## Decision

**Do not adopt the searched context change.** Ax GEPA's selected edit (`p1`, +2.1 KB to `docs/writing.md`) matched baseline on every task (1/12 total passes across 4 tasks × 3 trials; 0/3 on the holdout) and was `not-accepted` on all four tasks.

## Setup

- **Definition:** [`experiment.ts`](../../experiment.ts) (commit `e3668e7`)
- **Runner:** `@vikramsg/evals@0.1.0`
- **Editable context:** `docs/writing.md`, `.agents/skills/writing/references/documentation.md` (synced to `ba2bb25` in every fixture)
- **Model:** `gpt-6.2-sol` (`variant: "medium"`, session and judge)
- **Records:** [`manifest.json`](manifest.json), [`results.json`](results.json)
- **Total cost:** `$12.62` (baseline pilot `2026-12-28T115935Z` before task refinement: `$1.24`; judge calibration: `$0.05`)

## GEPA search proposals (3 search tasks × 2 trials = 6 trials each)

| Proposal | `rex-annotation-skip-codex` | `handoff-live-review` | `rex-sidebar-block-state` | Total | Search cost |
| --- | --- | --- | --- | --- | --- |
| `starting` (baseline) | 1/2 | 0/2 | 0/2 | **1/6** | $1.37 |
| `p1` (selected) | 1/2 | 1/2 | 0/2 | **2/6** | $1.60 |
| `p2` | 0/2 | 0/2 | 0/2 | **0/6** | $1.46 |
| `p3` | 2/2 | 0/2 | 0/2 | **2/6** | $1.58 |
| `p4` | 0/2 | 0/2 | 0/2 | **0/6** | $1.47 |

`p1` expanded `docs/writing.md` (+2,114 bytes) with a 4-step `## Updating existing documentation` checklist and additional clauses on WP2, WP3, WP5, W-2, W-6, and W-10 while leaving `.agents/skills/writing/references/documentation.md` unchanged.

## Blind comparison & holdout (3 trials per variant, target `2/3`)

| Task | Split | Baseline | GEPA (`p1`) | Decision |
| --- | --- | --- | --- | --- |
| `rex-annotation-skip-codex` | search | 1/3 (33%) | 1/3 (33%) | `not-accepted` |
| `handoff-live-review` | search | 0/3 (0%) | 0/3 (0%) | `not-accepted` |
| `rex-sidebar-block-state` | search | 0/3 (0%) | 0/3 (0%) | `not-accepted` |
| `rex-profile-stop-restart` | **holdout** | 0/3 (0%) | 0/3 (0%) | `not-accepted` |

## What the outcomes show

1. **Local-file imitation overrides `docs/writing.md`.** In `handoff-live-review`, the starting `.agents/skills/handoff/cli/README.md` already had a `## State files` section and internal refusal/cleanup prose; every baseline and GEPA trial obediently extended it with `<name>.review.json` and teardown ordering. In `rex-profile-stop-restart` (holdout), the starting `bin/rex_profile/README.md` already described locking and `tests/fake_rex.py`, and every trial expanded those internals. In `rex-sidebar-block-state`, the starting `rex/README.md` already listed pane-move, tab-transfer, and toast quirks, and every trial kept or expanded them.
2. **Adding more prose to `docs/writing.md` did not help.** `p1` added 2.1 KB of rules and still scored 0/3 on all three multi-section README tasks (and introduced an implementation-note failure on one `rex-annotation` trial by naming `python3` build invocation mechanics).
3. **Limits / next experiment.** `AGENTS.md` (which is always loaded, unlike `docs/writing.md`) was not in `editablePaths`, and the historical base commits started from already-bloated READMEs. A follow-up experiment should test including `AGENTS.md` in `editablePaths` and/or starting from clean READMEs to separate *creating new implementation-note bloat* from *imitating existing bloat*.

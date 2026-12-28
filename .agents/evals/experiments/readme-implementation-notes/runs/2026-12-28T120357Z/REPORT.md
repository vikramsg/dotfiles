# README implementation-notes experiment — `2026-12-28T120357Z`

## Problem statement

When updating documentation for a code or config change, agents leak implementation notes, internal mechanics, log traces, and over-defensive caveats into committed user-facing files (`README.md`, CLI docs, comments) instead of keeping committed docs focused on how to use the tool and leaving implementation notes in dedicated uncommitted files (such as `.agents/implementation-notes/`).

This experiment tests whether editing `docs/writing.md` and `.agents/skills/writing/references/documentation.md` via Ax GEPA stops that leak without dropping essential user-facing commands, keys, setup steps, or blockers.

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

## Selected candidate diff (`p1`, not accepted)

`p1` edited `docs/writing.md` (+2,114 bytes) and left `.agents/skills/writing/references/documentation.md` unchanged:

```diff
--- a/docs/writing.md
+++ b/docs/writing.md
@@ -11,6 +11,6 @@
 - **WP1 The reader's question first.** Start with the subject and the main point; background follows for the reader who needs it.
-- **WP2 Facts that change behaviour stay.** Constraints, failure conditions, units, ownership, lifetimes and the steps someone must take are content, not padding. Cut anything else before cutting these.
-- **WP3 One home per explanation.** A detailed explanation lives where its subject lives: how code works in a comment beside that code, how a tool is used in its README, why a change was made in its PR. Elsewhere, repeat only what a reader needs without following the link.
+- **WP2 Facts that change behaviour stay.** Constraints, failure conditions, units, ownership, lifetimes and the steps someone must take are content, not padding. Cut anything else before cutting these. Which facts matter depends on the reader: a user needs the effects they can observe or rely on, not the mechanism that produces them.
+- **WP3 One home per explanation.** A detailed explanation lives where its subject lives: how code works in a comment beside that code, how a tool is used in its README, why a change was made in its PR. Elsewhere, repeat only what a reader needs without following the link. In particular, keep a prerequisite or a consequence beside the step or choice it governs, even when the full explanation lives elsewhere.
 - **WP4 Structure follows content.** Headings separate questions a reader looks up on their own, numbered lists hold steps or an order, bullet lists hold independent facts, tables compare the same things across cases. Connected prose is right for a causal explanation. Structure with nothing to hold is noise.
-- **WP5 Docs describe the system as it is.** A README or comment says how the system behaves and how to operate it. How it got there (what changed, what was tried, what a review found) belongs in the PR or the implementation notes. No written text refers to the conversation that produced it: no "we discussed", "as agreed", "you asked".
+- **WP5 Docs describe the system as it is.** A README or comment says how the system behaves and how to operate it. How it got there (what changed, what was tried, what a review found) belongs in the PR or the implementation notes. Upgrade instructions can describe a difference between versions when it determines what a reader must do. No written text refers to the conversation that produced it: no "we discussed", "as agreed", "you asked".
 - **WP6 One name per thing.** Pick a term, say what it means once, and use only that term.
@@ -18,2 +18,9 @@
 - **WP8 Reasons are content when they guide use or maintenance.** A non-obvious reason a reader needs to avoid breaking something stays, whatever words introduce it. "Because" and "so that" are not a smell; an argument for a design choice a reader cannot act on is.
+
+## Updating existing documentation
+
+1. Read the affected instructions in context and check the documented behaviour against the source that defines it. Identify what the reader must do or expect differently, not just what changed in the implementation. Update the explanation where it belongs and fix affected references elsewhere.
+2. Read the revised instructions as someone following them from the beginning. Preserve still-valid prerequisites, exact inputs, actions and results, even if the change did not touch them. State compatibility requirements precisely where they affect use. Distinguish what happens automatically from what the reader must do, and explain any conditions that change the outcome or require another action. Remove instructions that no longer apply.
+3. When readers have a choice, explain when to choose each option and what they can expect afterward. Describe effects on their work rather than private storage, bookkeeping or cleanup. Include an uncommon case if it affects a supported workflow, risks loss or requires a response; otherwise leave it out of the main instructions.
+4. Check the result for both gaps and duplication. Keep enough information at the point of use to act correctly, and link to the detailed explanation rather than retelling it. Put implementation details and verification results in the material for maintainers or reviewers, not in the user guide. A check belongs in the user guide when the reader needs to perform it, not merely because it was run for the change.

@@ -38,3 +45,3 @@
 | W-1 | One paragraph or bullet answers several questions (what it is, how it behaves, why, how to maintain it), so a reader cannot find one answer without reading all of it | WP1, WP4 | Which questions does a reader look up on their own, and where does each answer start? |
-| W-2 | A doc repeats a code comment or another doc, or names functions and handlers, and the copies drift | WP3 | Which file owns this explanation, and what must the other say without the link? |
+| W-2 | A doc repeats a code comment or another doc, or names private implementation details instead of explaining the behaviour, and the descriptions drift | WP3 | Where does the explanation belong, and what must the reader know without following a link? |
 | W-3 | A doc narrates a change ("now", "no longer", "is dropped", "was replaced", "after this PR") or gives implementation notes (internal states, test steps) where the reader needs observable behaviour | WP1, WP5 | What is true of the system once the change is forgotten? Would the intended reader's action or expectation change if this detail were removed? |
@@ -42,3 +49,3 @@
 | W-5 | Headings, tables or bullets with nothing to separate, compare or list | WP4 | Does this structure make the content easier to find? |
-| W-6 | Shortening drops a failure condition, scope, unit, number or step | WP2 | Can someone act correctly on the shortened text alone? |
+| W-6 | Shortening drops a prerequisite, failure condition, scope, unit, number or step, or blurs what the system does and what the reader must do | WP2 | Can someone act correctly on the shortened text alone? |
 | W-7 | The same thing goes by several names | WP6 | Which one term does this text use? |
@@ -46,3 +53,3 @@
 | W-9 | A comment or docstring repeats a type, a name or what the next line of code plainly does | WP2, WP4 | What constraint or consequence does this add beyond the code? |
-| W-10 | Docs and skills must not rely on agent-instruction files (`AGENTS.md`, `CLAUDE.md`) as governing references; naming them as documentation subjects is fine | WP2, WP3 | Can the reader follow the doc or skill without agent instructions governing it? |
+| W-10 | A doc or skill relies on agent-instruction files (`AGENTS.md`, `CLAUDE.md`) as governing references; naming them as documentation subjects is fine | WP2, WP3 | Can the reader follow the doc or skill without agent instructions governing it? |

@@ -79,3 +86,3 @@

-**After:** The comment beside the retry loop explains the backoff. The README says only: "Failed uploads retry automatically." The setup guide links to the README.
+**After:** The comment beside the retry loop explains the backoff. The README says: "Failed uploads retry automatically." The setup guide links to the README. If users need to know how long to wait before intervening, the README also states that limit.

```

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

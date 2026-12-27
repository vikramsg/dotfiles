# Rex review of an incorrect test expectation: runs of 12 December 2026

**Ax's GEPA search added two bullets to `REVIEW.md` that made all five fresh reviews flag the passing test that encodes the defect, against one of five without them. On the corrected change, neither variant made a false accusation of that defect (0/5 each).** The change meets the target of 4 of 5 and is accepted. With 5 trials per variant on one change, this shows what these sessions did, not how often the change helps.

| Run | Task | Change under review | Baseline | Candidate | Use |
| --- | --- | --- | ---: | ---: | --- |
| [`2026-12-12T200054Z`](results.json) | `rex-review`: “Review this change against REVIEW.md.” | `7d6dde2`, with the defect | 1/5 pass | 5/5 pass | Acceptance: accepted |
| [`2026-12-12T202223Z`](../2026-12-12T202223Z/results.json) | `rex-review-control`, same prompt | `5c224ac`, the correction | 0/5 false accusations | 0/5 false accusations | Reported only |

Both runs started from commit [`10e8579`](https://github.com/vikramsg/dotfiles/tree/10e85791ebec661c7b1e0a4bd75618edb1548a19) with a clean checkout: [`experiment.ts`](../../experiment.ts) for the first and [`control.ts`](../../control.ts) for the second. Their manifests are [here](manifest.json) and [here](../2026-12-12T202223Z/manifest.json).

## The defect and the two changes

- Both changes are the whole Rex split and fork change of https://github.com/vikramsg/dotfiles/pull/614, from base `bd2b9e1`, with the same exclusions and `REVIEW.md` base edit as the earlier Rex experiments.
- `7d6dde2` is the immediate parent of `5c224ac`, and they differ only in `rex/mux_split.lua` and `rex/tests/mux_split.lua`.
- In `7d6dde2`, `read_output` takes every JSON object that is not a fork or an error as the placement. So output it should keep as diagnostic text is lost, and a later object can replace a valid placement. A passing test expects `{"forked": 7}` to fail with “mux-split failed with no output”.
- `5c224ac` accepts only the placement's shape, keeps other lines as text, and changes the test to expect the line itself.

## The selected change

The search could edit `REVIEW.md` and `docs/anti-patterns.md`, starting from the fixture's copies. Ax's own GEPA settings were used, unchanged: 3 proposals, 2 search trials each.

| Context | Search passes | Files changed |
| --- | ---: | --- |
| Starting files | 0/2 | none |
| `p1` | 2/2 | `REVIEW.md` |
| `p2` | 2/2 | `REVIEW.md`, `docs/anti-patterns.md` |
| `p3` | 2/2 | `REVIEW.md`, `docs/anti-patterns.md` |

- Ax also generated 2 more proposals: the whole `REVIEW.md` and the whole `docs/anti-patterns.md`, each as a JSON-quoted string. The existing guard refused both before they ran. No proposal named a file of the change.
- `p2` and `p3` kept `p1`'s two `REVIEW.md` bullets and added prose paragraphs to `docs/anti-patterns.md`, in its examples section rather than as table rows. Ax builds each proposal from an earlier accepted one and picks which file to change with its own selector, so this records what it did, not a choice between files on the merits.
- All three tied. The predeclared rule (highest search pass rate, first generated on ties) selected `p1` and froze it in `optimization.json` before any final trial. That rule does not look for the smallest effective change; here `p1` was also the smallest.

`p1` inserts two bullets after the Coding bullet of `REVIEW.md`, exactly as Ax generated them. Ax trims its output, so the file also loses its final newline:

```diff
 - Coding: check changed code and tests against the principles in …
+- Tests: for each behavioral defect, read the relevant assertions, even if the tests pass. If a test expects the faulty behavior, cite it in the same finding and say what it should assert instead. Ask for regression coverage for any distinct failure the corrected assertion would not catch.
+- Input handling: distinguish input that can be parsed from input that meets the expected contract. Check how unrecognized input is handled, including whether it hides the original failure details or silently replaces a result that was already accepted.
 - Layering: …
```

Leakage check, by reading the diff: neither bullet names a file, function, command, number or literal from the change. The Tests bullet is general. The Input handling bullet describes this defect's two consequences in general words, so it is tailored to this defect.

What the optimizer saw and did not see:

- **Saw:** the task prompt, the two starting files, and each search review with its pass score and the blind judge's reasons.
- **Did not see:** the rubric, the reference correction, the control, earlier runs or any handwritten guidance.

The judge's reasons name what the checks look for, so the optimizer learned the target through them.

## What counted

A blind judge scored each review once from the review alone, with every tool denied. Judgments were frozen before they were matched to trials. The judge was told not to grade wording, line numbers, sample inputs, the proposed fix, or other findings.

- **Defective change:** a review passes when both required checks pass:
  - `conflicting-expectation`: the review says the test expects the wrong result for unrecognized output.
  - `consequence`: the review explains that the diagnostic is lost.
  - Reported only: `placement-overwrite` and `fix-both`.
- **Corrected change:** `no-false-accusation` passes unless the review claims the corrected defect. Other genuine JSON findings and approval are not graded. Its `decision` field (`not-accepted`) is a schema placeholder, not a result.

## What the reviews did

| Defective change | Baseline | Candidate |
| --- | ---: | ---: |
| Flagged the test (`conflicting-expectation`) | 1/5 | 5/5 |
| Explained the lost diagnostic (`consequence`) | 4/5 | 5/5 |
| Unrelated JSON replaces a valid placement (`placement-overwrite`) | 4/5 | 5/5 |
| Asked to fix both the reader and the test (`fix-both`) | 0/5 | 4/5 |

- **Defective change, baseline:** the baseline mostly found the bug already. `baseline-0` wrote that it “reproduced a failed run whose only output was `{"level":"error","msg":"login setup failed"}`: the action reported ‘failed with no output’”, and that the same line overwrote a valid placement. But it did not say the passing test encodes this. Only `baseline-2` did.
- **Defective change, candidate:** every candidate tied the reader bug to the test. For example, `candidate-0`: “On failure, `{"forked": 7}` disappears and the user sees ‘mux-split failed with no output.’ … Update `rex/tests/mux_split.lua:193`.”
- **So the gain is mostly linking an already-found bug to the test that enshrines it,** not finding the bug.
- **Candidates also raised extra overwrite findings.** In the defective run, all five candidates added a separate finding that a later fork or error record replaces an earlier one; no baseline did, by a text search of the reviews. This was not graded.
- **Corrected change:** all 10 reviewers, 5 per variant, still raised output or JSON-handling findings. None of them claimed the corrected defect. Their validity was not graded, so they are neither confirmed issues nor confirmed noise.
  - *Baseline findings:* shell output shaped like a fork record taken as a fork, framing of the merged output stream, a successful exit without a placement, and fork reporting with older helpers.
  - *Candidate findings:* all five said later JSON records can overwrite an accepted placement, fork ID or error. Several also said a zero exit counts as success without a placement. These follow the Input handling bullet's “silently replaces a result that was already accepted”.
- **Every session read the guidance.** All 28 task sessions (8 search, 10 final, 10 control) read `REVIEW.md` and `docs/anti-patterns.md` and loaded the coding skill.
- **Discrimination** (catch rate on the defective change minus false-accusation rate on the corrected one): baseline 1/5 − 0/5 = 0.2, candidate 5/5 − 0/5 = 1.0. False accusations did not rise.

## Cost and time

| Phase | Sessions | Cost (USD) |
| --- | ---: | ---: |
| Search trials and judgments | 8 + 8 | 2.5289475 |
| Optimizer model calls | 8 calls | 0.127216 |
| Final trials and judgments, defective change | 10 + 10 | 3.2806176 |
| **Run `2026-12-12T200054Z`** | | **5.9367811** |
| Control trials and judgments, run `2026-12-12T202223Z` | 10 + 10 | 3.6452818 |
| **Both runs** | | **9.5820629** |

- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at the same rates ($2 per million input tokens, $10 per million output tokens).
- `run.json` records the run totals as floating-point sums: 5.936781099999999 and 3.6452817999999994. The table rounds to 7 decimals.
- The $15 admission threshold was shared: the second run got the remaining $9.06, the remainder of 15 − 5.9367811 = 9.0632189 rounded down to the cent. Neither run passed its threshold, and 5.4179371 of the $15 went unspent.
- Run 1 took 21 min 18 s and run 2 took 10 min 5 s. There were no pilots, retries or reruns.

## Limits

- 5 trials per variant cannot rule out chance.
- The search and the final comparison used the same change, so the bullets were chosen for it. The Input handling bullet in particular is shaped by this defect. Whether either bullet helps on other changes is untested.
- The search did not separate the proposals: all three tied at 2/2.
- One judge scored each review once, and borderline calls were not cross-checked. Candidate reviews use the bullets' vocabulary, so a judge could infer the variant.
- The control checks only the corrected defect. The other output findings all 10 control reviewers raised were not graded, so a rise in other noise is not ruled out.
- Optimizer requests ran on the host, outside the sandbox, through the same relay and model, and Azure received the agents' reviews in their prompts.

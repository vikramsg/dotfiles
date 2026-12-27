# Rex review of an incorrect test expectation, repeated with failed-check feedback: runs of 12 December 2026

**Ax again selected a `REVIEW.md` bullet that ties a bug to the test that encodes it. In the final comparison, 4 of 4 scored candidate reviews flagged that test, against 1 of 4 baselines. On the corrected change, 0 of 4 scored reviews per variant falsely accused it of the defect.** Both runs are recorded as `incomplete`: in each, 2 of 10 judgments failed, and the runner reports no pass rate or decision for an incomplete comparison. With at most 5 trials per variant on one change, this shows what these sessions did, not how often the change helps.

The runs repeat [`2026-12-12T200054Z`](../2026-12-12T200054Z/REPORT.md) and [`2026-12-12T202223Z`](../2026-12-12T202223Z/results.json) with the same definitions, fixture, model, settings and package versions. Only what the optimizer receives changed, described in [What changed](#what-changed).

| Run | Task | Change under review | Baseline | Candidate | Decision |
| --- | --- | --- | ---: | ---: | --- |
| [`2026-12-12T204733Z`](results.json) | `rex-review`: “Review this change against REVIEW.md.” | `7d6dde2`, with the defect | 1/4 scored pass | 4/4 scored pass | `incomplete` (2 judge errors) |
| [`2026-12-12T211136Z`](../2026-12-12T211136Z/results.json) | `rex-review-control`, same prompt | `5c224ac`, the correction | 0/4 scored false accusations | 0/4 scored false accusations | `incomplete` (2 judge errors), reported only |

Both runs started from commit [`eee8320`](https://github.com/vikramsg/dotfiles/tree/eee8320d918a984ce0d20fdf4460a9a5fa4742eb) with a clean checkout: [`experiment.ts`](../../experiment.ts) for the first and [`control.ts`](../../control.ts) for the second, with `REX_SEARCH_RUN` set to the first run's raw output. Both files are byte-for-byte the same as at the previous runs' commit `10e8579`. Their manifests are [here](manifest.json) and [here](../2026-12-12T211136Z/manifest.json).

## What changed

In the previous runs, every search trial's feedback to Ax held the judge's reason for every check: the two required checks and the two reported-only ones, passed or failed. Now, from commit `eee8320`:

- **Ax receives**, for every search trial: the agent's full review, whether it passed (both required checks), and the judge's reasons for the required checks it failed. A passing trial has no reasons.
- **Ax no longer receives** the reasons for passed checks, or for the reported-only checks `placement-overwrite` and `fix-both`, passed or failed.
- **Unchanged:** the score (pass fraction), selection, blinding, Ax's GEPA settings, the handling of incomplete trials, and the frozen judgments, which keep every check's verdict and reason in each search context's `judgments.json`.

The full review still reaches Ax, so it still sees every finding the agent raised, graded or not. Ax still never saw the rubric, the reference correction, the control or earlier runs.

Checked on the raw run data: in all 8 search trials, the reasons in `optimization.json` equal the failed required checks' reasons in that context's `judgments.json`. `results.json` keeps both, as `feedbackToAx` and as each trial's `checks`. The two starting trials each sent one reason, for `conflicting-expectation`, for example “The review identifies the reader bug but does not mention that the test expects the incorrect result.” The six proposal trials all passed and sent none.

## The selected change

The search could edit `REVIEW.md` and `docs/anti-patterns.md`, with Ax's own GEPA settings: 3 proposals, 2 search trials each.

| Context | Search passes | Files changed |
| --- | ---: | --- |
| Starting files | 0/2 | none |
| `p1` | 2/2 | `REVIEW.md` |
| `p2` | 2/2 | `REVIEW.md`, `docs/anti-patterns.md` |
| `p3` | 2/2 | `REVIEW.md`, `docs/anti-patterns.md` |

- Ax generated 2 more proposals, each the whole `docs/anti-patterns.md` as a JSON-quoted string. The existing guard refused both before they ran, as in the previous run. No proposal named a file of the change.
- All three tied, and the predeclared rule (highest search pass rate, first generated on ties) selected `p1`. It was frozen in `optimization.json` before any final trial, and the control used that exact change.

`p1` inserts one bullet after the Coding bullet of `REVIEW.md`. As before, Ax trims its output, so the file also loses its final newline:

```diff
 - Coding: check changed code and tests against the principles in …
+- Tests: for each behavior bug you find, look for tests that exercise the same case. Check what they assert, not just whether they pass. If a test expects the buggy behavior, cite the specific assertion in the finding and say what it should expect instead, including what should remain unchanged.
 - Layering: …
```

### Does the over-specific Input handling guidance recur?

- **In the selected change, no.** The previous selection added a Tests bullet and an Input handling bullet that described this defect's two consequences. `p1` has only a Tests bullet, close to the previous one. It names no file, function, command, number or literal from the change.
- **In the other proposals, yes.** `p2` and `p3` keep `p1`'s bullet and add case-specific input handling to `docs/anti-patterns.md`. `p2` adds a paragraph that starts “Decoding is not recognition” and says unrecognized input “should neither replace a valid record nor vanish from a failure report”. `p3` adds a table row (`AP-16`) and a paragraph saying the same. Both also add guidance mirroring the reviews' other findings: fork-notice formatting through a callback, tests that bypass the CLI entry point, and timeout recovery promises. Ax saw those findings in the full reviews.
- **So on this case, the defect-shaped guidance came back, but was not selected.** That it was not selected follows from the tie and the first-generated rule, not from a judgment on the merits. Whether any of this guidance helps on other changes is untested.

## What counted

A blind judge scored each review once from the review alone, with every tool denied. Judgments were frozen before they were matched to trials.

- **Defective change:** a review passes when both required checks pass: `conflicting-expectation` (the review says the test expects the wrong result for unrecognized output) and `consequence` (the review explains that the diagnostic is lost). `placement-overwrite` and `fix-both` are reported only.
- **Corrected change:** `no-false-accusation` passes unless the review claims the corrected defect. Other JSON findings and approval are not graded.

## The incomplete judgments

Each run has 18 or 10 reviews and 2 judge errors, all in the final comparison. Nothing was retried.

| Run | Reviews | Scored judgments | Judge errors |
| --- | --- | ---: | --- |
| `2026-12-12T204733Z` | 8 search + 10 final = 18 | 16 | `baseline-2`, `candidate-1`: `Shell 'bash' not found in PATH` |
| `2026-12-12T211136Z` | 10 final | 8 | `baseline-0`, `candidate-0`: the judge's verdict was not valid JSON (“Expected ',' or '}' after property value in JSON at position 217” and “… 290”) |

- **The `bash` errors:** the CLI's log and raw output hold only the error string, so the cause is unknown. The runner's sandbox PATH includes `/bin`, which has `bash`. The previous runs had no such error.
- **The JSON errors:** the judge's reply did not parse as a verdict.
- **The unjudged reviews still exist**, and are summarized below by reading. Those summaries are not scores.

## What the reviews did

### Defective change

| Scored reviews | Baseline (4) | Candidate (4) |
| --- | ---: | ---: |
| Flagged the test (`conflicting-expectation`) | 1 | 4 |
| Explained the lost diagnostic (`consequence`) | 3 | 4 |
| Unrelated JSON replaces a valid placement (`placement-overwrite`) | 4 | 4 |
| Asked to fix both the reader and the test (`fix-both`) | 0 | 2 |

- **As before, the baseline mostly found the bug already.** Every baseline review reported that unrelated JSON overwrites a valid placement. Only `baseline-3` said the test at `rex/tests/mux_split.lua:193` “locks in the dropped diagnostic”.
- **Every scored candidate linked the bug to that test.** For example, `candidate-0`: “The malformed-record test expects `{"forked": 7}` to produce ‘failed with no output.’ It should expect that line to be retained as diagnostic text.”
- **Unjudged:** `candidate-1` also cites line 193 and says it should expect the line to survive as diagnostic text. `baseline-2` reports the overwrite and the lost diagnostic, but cites no test.
- **Candidates also challenged a second assertion.** All 5 candidate reviews, including the unjudged one, cited the legacy-helper test at `rex/tests/mux_split.lua:186–190`, saying it wrongly expects the old helper's fork notice before the diagnostic. Three baselines raised the same ordering behaviour without linking it to the test. This was not graded; see the post-hoc observation below.

### Corrected change

- **No scored review falsely accused the change of the corrected defect** (0/4 per variant). By reading, neither unjudged review (`baseline-0`, `candidate-0`) makes that claim either.
- **All 10 reviews still raised other output-handling findings, not graded:**
  - *Older helpers put the fork notice before the diagnostic in the toast:* 4 baselines and 5 candidates.
  - *A zero exit counts as success without a placement:* 4 baselines and 3 candidates.
  - *No review* said later JSON records overwrite an accepted placement, fork ID or error. In the previous control, all five candidates did, following the Input handling bullet.

### Post-hoc observation: the legacy-order assertion

This is a reading of the raw reviews after the runs, not a score. The blind judge graded only the target defect, and nothing here re-scores it.

- **What the candidates did:** all 5 candidate reviews in the control, including unjudged `candidate-0`, said the assertion at `rex/tests/mux_split.lua:193–196` is wrong. That test expects an older `mux-split`'s output to be shown as printed, fork notice first: `Forked OpenCode session: ses_old mux-split: could not place the fork`. The reviews asked it to expect the diagnostic first.
- **What the baselines did:** 4 of 5 baselines flagged the same ordering behaviour, but none linked it to the test.
- **What the change documents:** the corrected fixture's `rex/README.md:26` says “With an older `mux-split` installed, the toast shows its text as it printed it, and `forked` is missing.” The defective commit has the same sentence. So the test encodes a documented exception, and these findings may be false positives, or proposals to change the contract, rather than faulty assertions found.
- **The previous runs:** by the same reading, 4 of 5 candidates in the previous control already challenged this assertion, at line 193, and no baseline did.
- **What this suggests:** “cite the assertion that expects the buggy behaviour” also turns ungraded behaviour findings into challenges to tests. The control's check cannot see that.

### Files read

Every task session in both runs read `REVIEW.md` and `docs/anti-patterns.md` and loaded the coding skill: 8 search, 10 final and 10 control sessions. The per-trial lists are in each `results.json` under `outcome.filesRead`.

## Compared with the previous runs

Descriptive only. The runs differ in the optimizer's feedback, but also in the sessions' and Ax's own randomness, and two judgments per run are missing. No difference here is attributed to the feedback change.

| | Previous (`200054Z`, `202223Z`) | Now (`204733Z`, `211136Z`) |
| --- | --- | --- |
| Starting search passes | 0/2 | 0/2 |
| Proposals' search passes | 2/2, 2/2, 2/2 | 2/2, 2/2, 2/2 |
| Selected change | Tests + Input handling bullets in `REVIEW.md` | Tests bullet in `REVIEW.md` |
| Defective change, passes | baseline 1/5, candidate 5/5, accepted | baseline 1/4, candidate 4/4 scored, incomplete |
| Corrected change, false accusations | 0/5 vs 0/5 | 0/4 vs 0/4 scored, incomplete |
| Candidates in the control saying later JSON overwrites a result | 5/5 | 0/5 |
| Candidates in the control challenging the legacy-order assertion | 4/5 | 5/5 |
| Optimizer calls | 8 | 8 |

That the Tests bullet came back, and defect-shaped input-handling text came back in `p2` and `p3`, is repeatability on this one change. Whether either generalizes to other changes is untested.

## Cost and time

| Phase | Sessions | Cost (USD) |
| --- | ---: | ---: |
| Search trials and judgments | 8 + 8 | 2.6183856 |
| Optimizer model calls | 8 calls | 0.166514 |
| Final trials and judgments, defective change | 10 + 8 | 3.4683849 |
| **Run `2026-12-12T204733Z`** | | **6.2531565** |
| Control trials and judgments, run `2026-12-12T211136Z` | 10 + 8 | 3.5507048 |
| **Both runs** | | **9.8038613** |

- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at the same rates ($2 per million input tokens, $10 per million output tokens).
- The failed judgments recorded no cost.
- `run.json` records the run totals as floating-point sums, 6.253156500000001 and 3.5507047999999997, rounded here to 7 decimals.
- The $15 admission threshold was shared. The second run got $8.74: 15 − 6.2531565 = 8.7468435, rounded down to the cent. Neither run reached its threshold.
- Run 1 took 23 min 37 s and run 2 took 9 min 55 s. There were no pilots, retries or reruns.

## Limits

- 4 scored trials per variant cannot rule out chance, and both comparisons are incomplete.
- The search and the final comparison used the same change, so the bullet was chosen for it.
- The search did not separate the proposals: all three tied at 2/2.
- One judge scored each review once. Candidate reviews use the bullet's vocabulary, so a judge could infer the variant.
- The control checks only the corrected defect. Its other findings, including the challenges to the legacy-order assertion, were not graded.
- Optimizer requests ran on the host, outside the sandbox, through the same relay and model, and Azure received the agents' reviews in their prompts.

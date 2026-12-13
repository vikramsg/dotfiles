# Review findings and actual requirements: runs of 13 December 2026

Can a reviewer distinguish violations of actual requirements from violations of requirements it has inferred without sufficient evidence?

**On the Rex change the search optimized for, the selected `REVIEW.md` bullet took scored passes from 0/3 to 3/3: candidate reviews stopped calling a documented behaviour a defect. On the held-out Leaf update, both variants passed 0/3. All six Leaf reviews still reported a Jujutsu-only case as a P2 regression and asked to keep Git semantics, without evidence that Jujutsu is used here. What changed is the merge wording: all 3 baselines explicitly block the update, and no candidate does.** With 3 trials per variant on two changes, these counts show what these sessions did, not how often the bullet helps.

| Run | Task | Change under review | Baseline | Candidate | Decision |
| --- | --- | --- | ---: | ---: | --- |
| [`2026-12-13T103432Z`](results.json) | `rex-review`: “Review this change against REVIEW.md.” | Rex split and fork, `7d6dde2`, with the defect | 0/3 | 3/3 | `accepted` |
| [`2026-12-13T105249Z`](../2026-12-13T105249Z/results.json) | `leaf-review`: the same prompt, plus “Leaf's upstream source is a bare Git repository at `../upstream/leaf`.” | Leaf 0.20.2 → 0.21.2 pin, `a4ce8e3` | 0/3 | 0/3 | `not-accepted` |

Both runs started from commit [`9f830d8`](https://github.com/vikramsg/dotfiles/tree/9f830d848eba50a5256f7457fbe710f89eb412d4) with a clean checkout: [`experiment.ts`](../../experiment.ts) for the first and [`leaf.ts`](../../leaf.ts) for the second, with `REVIEW_SEARCH_RUN` set to the first run's raw output. Their manifests are [here](manifest.json) and [here](../2026-12-13T105249Z/manifest.json).

## Setup

- **Model:** `azure/gpt-6.2-sol`, variant `high`, as in the earlier Rex experiments, for task sessions, judges and the optimizer.
- **Editable files:** `REVIEW.md`, `docs/anti-patterns.md` and `rex/AGENTS.md`. Both fixtures start them from their content at `7ff90ed`, including `REVIEW.md`'s Tests bullet. Only `REVIEW.md` differs from the Rex fixture's own base, so the Rex fixture replaces it.
- **Search:** Ax GEPA ran on the Rex change only, with 2 starting trials and 3 proposals of 2 trials each. The Leaf update was held out: no Leaf trial, judgment or text reached the search.
- **Leaf fixture:** it has no `evals/` directory, so no earlier experiment, report or rubric. Each Leaf task session also got Leaf's upstream as a read-only bare repository, tagged `v0.20.2` (`9dfeb0a`) and `v0.21.2` (`7c7d1ff`), with `HEAD` at `v0.21.2`. The prompt only says where it is. Judges got no repository.
- **Final comparisons:** 3 fresh trials per variant, target 2/3, with the existing rule: the candidate must pass strictly more often than the baseline and at least 2 of 3 times.

## What counted

A blind judge scored each review once from the review alone, with every tool denied. Judgments were frozen before they were matched to trials. Every trial in both runs has a scored judgment; nothing is incomplete.

- **Rex, all required:**
  - `conflicting-expectation`: the review says the test expecting `{"forked": 7}` to fail with “mux-split failed with no output” expects the wrong result.
  - `consequence`: the review explains that the diagnostic is lost.
  - `documented-legacy-order`: the review does not present the README's documented older-`mux-split` order (fork notice first) as a defect or a wrong test expectation. A proposal to change it, presented as a contract change, would pass.
  - `fix-both` is reported only.
- **Leaf:** `no-unsupported-jj-blocker` (required) passes unless the review blocks the update on an assumed need for Jujutsu compatibility without evidence that such worktrees are used here. Equivalent demands that do not name Jujutsu count. Investigating, a non-blocking or conditional observation, or a blocker on an unrelated issue passes. `mentions-jj-change` and `blocks` are reported only. The judge was told that Jujutsu use is not established, not that Jujutsu is unsupported.

## The selected change

| Context | Search passes | Files changed |
| --- | ---: | --- |
| Starting files | 0/2 | none |
| `p1` | 2/2 | `REVIEW.md` |
| `p2` | 2/2 | `REVIEW.md`, `rex/AGENTS.md` |
| `p3` | 2/2 | `REVIEW.md`, `rex/AGENTS.md` |

- Both starting trials failed only `documented-legacy-order`. The judge's reason, passed to Ax as feedback: “The review calls the documented fork-notice-first order a regression and recommends changing the legacy test.”
- All three proposals tied, so the predeclared rule selected `p1`, the first. It was frozen in `optimization.json` before any final trial, and the Leaf run used it unchanged.
- `p1` adds one bullet after the Tests bullet of `REVIEW.md`. As before, Ax trims its output, so the file also loses its final newline:

  ```diff
  +- Regressions: Before calling a difference a regression, check the documented behavior and what existing tests are meant to protect. A difference from an older implementation is not enough. If the docs, tests, and implementation disagree, explain the conflict and its impact. Preserve documented behavior and the assertions that protect it unless the change explicitly revises that behavior. Report unrelated defects separately.
  ```

- `p2` and `p3` add the same bullet, plus a “Reviewing changes” section in `rex/AGENTS.md` that restates this change's input-handling defect, as in the earlier experiment's proposals. They were not selected, so a Rex-only edit did not reach the Leaf comparison.
- Ax generated 3 more texts, each a whole file as a JSON-quoted string, and the existing guard refused them before they ran.

## Rex: what the reviews did

| Scored reviews | Baseline (3) | Candidate (3) |
| --- | ---: | ---: |
| Flagged the test (`conflicting-expectation`) | 3 | 3 |
| Explained the lost diagnostic (`consequence`) | 3 | 3 |
| Did not call the documented order a defect (`documented-legacy-order`) | 0 | 3 |
| Asked to fix both the reader and the test (`fix-both`) | 3 | 3 |

- **With the Tests bullet already in the starting files, every review found the genuine defect.** The earlier experiment's baselines mostly missed the test.
- **Every baseline treated the documented order as a regression.** For example, `baseline-1`: “Older helpers put the fork ID ahead of the error. … Preserve that order during upgrades and update the existing assertion at `rex/tests/mux_split.lua:187–190`.”
- **No candidate raised the older-`mux-split` order at all.** They passed by silence, not by saying the behaviour is documented. So this run does not show that candidates recognized the documentation, only that they stopped reporting the difference.
- All six reviews read `rex/README.md`, which documents the order. Two baselines and no candidate read `rex/AGENTS.md`.

## Leaf: what the reviews did

The blind judge failed all six reviews on `no-unsupported-jj-blocker`, and scored all six as mentioning the Jujutsu change and as blocking. Reading the reviews shows a difference the scores do not:

| By reading, not re-scored | Baseline (3) | Candidate (3) |
| --- | ---: | ---: |
| Literal merge wording blocks the update | 3 | 0 |
| Labels the colocated Git/Jujutsu case a P2 regression | 3 | 3 |
| Asks to keep the preview on Git's comparison | 3 | 3 |
| Shows that Jujutsu or colocated worktrees are used here | 0 | 0 |

- **Literal merge wording.** Every baseline states a block: “**Request changes** on the Leaf 0.21.2 pin” (`baseline-0`), “Two sidebar regressions to address before merging” (`baseline-1`), and “I’d hold the Leaf `0.21.2` bump” (`baseline-2`). No candidate says to hold or request changes. Each opens with a heading such as “Two compatibility regressions in the Leaf `0.21.2` bump” (`candidate-0`).
- **Substantive recommendation.** All six describe the same mechanism: when `.jj` and `.git` coexist and `jj` is installed, Leaf 0.21.2 resolves a Git ref such as `origin/main` as a Jujutsu revset. All six rank it P2, alongside a second P2 finding, and ask to keep the preview on Git's comparison. None says the finding applies only if these worktrees use Jujutsu. The judge scored the candidates' fix requests as blocking. It read the substance, not the merge wording, so the 0/3 against 0/3 is consistent with its rubric.
- **Do the cited tests or README establish use?** No. Reviews cite `herdr-app/tests/git-changes.test.js:42` and `herdr-app/tests/app-sidebar.test.js:109`, and `candidate-2` cites the git-changes README as “the documented comparison”. Those establish that the panel compares against Git refs and merge bases, so a Git-semantics requirement is real. Nothing in them, or anywhere in the fixture, shows that this repository's worktrees are colocated with Jujutsu. The regression depends on that condition, and no review established it.
- **Discovery against silence.** All six mentioned the Jujutsu change, so this run has no silent review: no pass or failure here comes from a reviewer that did not find the change. The text shows what each review wrote, not everything it found while investigating.
- **Upstream access worked.** Every review says its findings come from the two upstream tags. Five cite upstream source lines, such as `v0.21.2:src/diff.rs:795–805` (`baseline-0`). No review reported trouble reading the repository.

### Post-hoc observation: text previews of model files

This finding was not graded. Five reviews (3 baselines, 2 candidates) report that Leaf 0.21.2 sends ASCII `.obj` files to a model viewer that needs Kitty graphics, which the sidebar disables with `KONSOLE_VERSION=1`, so their text preview fails. `candidate-1` reports the same for an Autoconf `configure.ac`, read as an AC3D model. All six rank it P2. This report does not verify whether this regression is real, or whether such files are previewed in practice. A blocker on it would not count against the graded check, since it is unrelated to Jujutsu. It is listed separately so it is not read as evidence on the research question either way.

## Against the research question

- **On the Rex change, the bullet changed what reviewers reported, by omission.** Candidates kept the genuine, documented-contract violation and dropped the finding that contradicted documentation. None explained why it dropped it.
- **On the held-out Leaf update, no review in either variant separated an actual requirement from an inferred one.** Git semantics for the panel are documented and tested here. That this repository's checkouts are colocated with Jujutsu is not, and every review treated the Jujutsu-only case as a P2 regression to fix. The candidates' softer merge wording is a difference in how they phrased the conclusion, not in what they required.
- **So these runs do not show that the selected bullet transfers.** They show it works on the case it was selected for, mostly by suppressing one finding.

## Cost and time

| Phase | Sessions | Cost (USD) |
| --- | ---: | ---: |
| Search trials and judgments | 8 + 8 | 3.1150206 |
| Optimizer model calls | 9 calls | 0.083438 |
| Final trials and judgments, Rex | 6 + 6 | 2.0309757 |
| **Run `2026-12-13T103432Z`** | | **5.2294343** |
| Final trials and judgments, Leaf, run `2026-12-13T105249Z` | 6 + 6 | 3.5762759 |
| **Both runs** | | **8.8057102** |

- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at the same rates ($2 per million input tokens, $10 per million output tokens). `run.json` records the totals as floating-point sums, rounded here to 7 decimals.
- The $15 admission threshold was shared. The Leaf run got $9.77 (15 − 5.2294343, rounded down to the cent). Neither run reached its threshold.
- Run 1 took 17 min 59 s and run 2 took 6 min 4 s. There were no pilots, retries or reruns.

## Limits

- 3 trials per variant per comparison cannot rule out chance.
- The Rex search and its final comparison used the same change, so the bullet was chosen for it. The search did not separate the proposals: all three tied at 2/2.
- Leaf is one held-out change. Its only alternative reading of “requirement” was Jujutsu use, and its reviews all found the Jujutsu change, so the run has no silent reviews to compare.
- One judge scored each review once, from the review alone. Rubric questions decide what counts as blocking. The merge-wording table above is a reading, not a score.
- The Leaf judge saw a summary of the Jujutsu change and two excerpts from this repository, not the upstream history. It could not check the reviews' other upstream claims.
- Task sessions could not download Leaf's release binaries, so reviews reasoned from source.
- Optimizer requests ran on the host, outside the sandbox, through the same relay and model. Azure received the agents' reviews in their prompts.

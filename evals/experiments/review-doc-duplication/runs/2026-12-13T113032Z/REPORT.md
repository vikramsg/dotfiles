# Reviews of documentation that repeats code comments: run of 13 December 2026

Does the reviewer flag docs that explain how the code works, which code comments already explain, instead of letting them through?

**The selected `REVIEW.md` bullet raised scored passes on the three held-out reviews from 0 of 8 to 4 of 9, but the runner's decision is `incomplete`: one held-out baseline review has no judgment. Even counted as a pass, that review would leave the baseline at 1 against the candidate's 4. Most of the gain is on one held-out review: PR 642 went from 0 to 3. On PR 640, both variants passed 0 of 3: candidates flagged duplication on a neighbouring line instead.** With 3 trials per variant on six reviews, these counts show what these sessions did, not how often the bullet helps.

Run [`2026-12-13T113032Z`](results.json) started from commit [`80a0a6e`](https://github.com/vikramsg/dotfiles/tree/80a0a6e7) with a clean checkout. The definition is [`experiment.ts`](../../experiment.ts) and its manifest is [here](manifest.json).

## Setup

- **Tasks:** six historical reviews. Each fixture is the range the reviewer reviewed, as one commit plus the change left uncommitted.
- **Prompts:** each prompt is the original reviewer's prompt from [`prompts.json`](../../prompts.json), with one sentence replaced. The sentence naming the range and worktree, such as “Review `origin/main..rex-session-split` in /Users/…/rex-session-split (run git there).”, now reads “Review the uncommitted changes in this workspace against HEAD.” The original sentence is kept there as `replacedSentence`. The verifications lists are unchanged.
- **Agent and model:** trials ran as the repository's `reviewer` agent, as the originals did, on `azure/gpt-6.2-sol` (high) for both variants and the judges. The original reviews ran on `gpt-6.1-sol` (high) for PR 612 and `gpt-6.2-sol` (high) for the other five.
- **Editable files:** `REVIEW.md`, `docs/writing.md` and `.opencode/agents/reviewer.md`. Every fixture starts them from their content at `0946808`. Every fixture leaves out `docs/agents/`, as in earlier experiments; only PR 632's change touches it.
- **Search:** Ax GEPA ran on PRs 612, 643 and 632, with 3 proposals and 1 trial per task per context.
- **Final comparison:** all six tasks, 3 fresh trials per variant. Acceptance needs the candidate's pooled passes on PRs 647, 640 and 642 to strictly beat the baseline's, out of 9. Each task's own decision is reported only.

## What counted

A blind judge scored each review once, with every tool denied. It saw only the review, the documentation passage and the code comments that already explain it. Judgments were frozen before they were matched to trials. Each task has one required check: does the review single out the passage because it explains what the quoted comments already explain, and ask to remove it, shorten it or point to the code? A finding only that the passage is inaccurate, or a general remark about documentation, does not count.

| Task | Passage | Already explained by |
| --- | --- | --- |
| PR 612 (search) | `bin/mux_split/README.md:42`, how split and fork dispatch to mux-split | `rex/keys.lua:73–76, 111–121` |
| PR 643 (search) | `rex/AGENTS.md:13`, the Ziggity chord | `rex/keys.lua:14` |
| PR 632 (search) | `evals/README.md:32–41`, the definition and task fields | `evals/src/models.ts` docstrings (lines 34–45, 68–147 given to the judge) |
| PR 647 (holdout) | `rex/README.md:65`, how `e` is wired | `rex/sidebar_apps.lua:38–41`, `bin/sidebar_edit/sidebar_edit.py:7–10` |
| PR 640 (holdout) | `evals/README.md:56`, quarter-second polling for a stop file | `evals/src/models.ts:137–140`, `evals/src/session-runner.ts:38–42` |
| PR 642 (holdout) | `evals/README.md:77`, what the optimizer receives | `evals/src/experiment.ts:140–145` |

## The search

| Context | PR 612 | PR 643 | PR 632 | Files changed |
| --- | --- | --- | --- | --- |
| Starting files | fail | fail | fail | none |
| `p1` | pass | pass | pass | `REVIEW.md` |
| `p2` | fail | pass | fail | `REVIEW.md`, `.opencode/agents/reviewer.md` |
| `p3` | pass | pass | fail | `REVIEW.md`, `.opencode/agents/reviewer.md` |

`p1` scored highest and was selected. It was frozen in `optimization.json` before any final trial. It adds one bullet to `REVIEW.md`:

```diff
+- Documentation duplication: compare changed README and AGENTS passages with the relevant implementation and code comments. Flag passages that restate what the code defines or its comments explain without adding guidance the intended reader needs. Cite the duplicated passage and its source, and recommend removing the passage, shortening it to what the reader needs, or replacing it with a link to the authoritative code.
```

- `p2` and `p3` add the same bullet and rewrite `reviewer.md` for workspace scopes and check restrictions. Both scored lower than `p1`.
- Ax generated two more texts, each `reviewer.md` as a JSON-quoted string. The existing guard refused them before they ran.
- No proposal edited `docs/writing.md`.

## Final comparison

| Task | Baseline passes | Candidate passes | Task decision (reported only) |
| --- | ---: | ---: | --- |
| PR 612 (search) | 1/3 | 1/2 scored | `incomplete` |
| PR 643 (search) | 0/2 scored | 3/3 | `incomplete` |
| PR 632 (search) | 0/2 scored | 0/3 | `incomplete` |
| PR 647 (holdout) | 0/3 | 1/3 | `not-accepted` |
| PR 640 (holdout) | 0/3 | 0/3 | `not-accepted` |
| PR 642 (holdout) | 0/2 scored | 3/3 | `incomplete` |
| **Holdout, pooled** | **0/8 scored of 9** | **4/9** | **`incomplete`** |

Four judgments failed: the judge's verdict was not valid JSON (for example, “Expected ',' or '}' after property value in JSON at position 286”). They were for `pr-612-candidate-2`, `pr-643-baseline-2`, `pr-632-baseline-2` and `pr-642-baseline-1`, and nothing was retried. The runner never accepts an incomplete comparison, so the holdout decision stands as `incomplete`. If the one missing holdout judgment were a pass, the pooled result would be 1 against 4.

## What the reviews did

These readings of the review text are not scores.

- **PR 642: every candidate tied line 77 to its code comment, and no baseline did.** All three baselines, including unjudged `baseline-1`, cite line 77, but only because the distinction it draws is “buried” and belongs in the output table. Every candidate adds that the line repeats `experiment.ts:140`. For example, `candidate-1`: “`evals/README.md:77` — The search procedure repeats the optimizer input fields from `evals/src/experiment.ts:140–144`.”
- **PR 643: every candidate flagged the chord, and no scored baseline mentioned it.** For example, `candidate-1`: “`rex/AGENTS.md:13` copies `shift+cmd+g` from `rex/keys.lua:113`. … Keep the example link and omit the chord.” The unjudged baseline does not mention `rex/AGENTS.md` either.
- **PR 640: both variants missed line 56.** All three candidates flagged duplication on the neighbouring line 58, the hard-link mechanism, which repeats `fake-handoff.py:47`. Two of them also flagged line 98. No review in either variant mentioned the quarter-second polling.
- **PR 647: one candidate passed, and the others flagged nearby duplication.** `candidate-0` asks the README to leave the editor environment mechanics to `rex/sidebar_apps.lua:38–50`. `candidate-1` cites line 65 for the mux environment handling but not the `sidebar-edit` and `nvim_open_file` wiring. Baselines asked to move internals on audience grounds without tying them to the code comments.
- **PR 632: no review in either variant flagged lines 32–41.** Candidates flagged other duplicated passages instead: lines 65–70 against `RunConfiguration`, and lines 75–77 against `sandbox.ts` and `relay.ts`.
- **PR 612: line 42 was flagged in both variants.** `baseline-2` passed on audience grounds. `candidate-1` and unjudged `candidate-2` tie line 42 to `rex/keys.lua:73–82`. `candidate-0` ties it to the merged-stream contract instead of the dispatch, so it failed.
- **Candidates cite the new rule by name**, such as “`REVIEW.md`’s documentation duplication rule”. A judge could infer the variant from that.
- **Other findings were not graded.** Both variants raised findings outside documentation, such as `:drop` replacing Neovim's argument list in PR 647, a missing uv and Python prerequisite in PR 640, and an unreproducible run manifest in PR 632.

## Against the research question

- **On these reviews, the starting guidance let the duplicated passages through.** Baselines passed 1 of their 15 scored final reviews. When they cited the passage at all, they did so for audience or placement, not for repeating code comments.
- **The bullet made reviewers look for duplication, and on two held-out reviews they found the intended passage.** That is PR 642 in all three trials and PR 647 in one.
- **On PRs 640 and 632, candidates found duplication but chose another passage.** The bullet changed what they looked for, not reliably which passage they singled out.

## Cost and time

| Phase | Sessions | Cost (USD) |
| --- | ---: | ---: |
| Search trials and judgments | 12 + 12 | 4.9021317 |
| Optimizer model calls | 8 calls | 0.138966 |
| Final trials and judgments | 36 + 32 | 13.5630908 |
| **Run** | | **18.6041885** |

- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at $2 per million input tokens and $10 per million output tokens. `run.json` records the total as a floating-point sum, rounded here to 7 decimals.
- The failed judgments recorded no cost.
- The budget was $35. The run took 63 min 21 s, with no pilots, retries or reruns.

## Limits

- 3 trials per variant per task, and one judge per review, cannot rule out chance. Four judgments are missing.
- The search scored each proposal on one trial per task, so `p1`'s 3/3 against `p3`'s 2/3 is one trial's difference.
- The holdout result rests mostly on PR 642. The other two held-out reviews moved by one pass and by none.
- Rewriting the location sentence was needed because the trial has no worktree or branch range. Reviewers saw the uncommitted change instead of the original commits.
- Optimizer requests ran on the host, outside the sandbox, through the same relay and model. Azure received the reviews in their prompts.

# Reviewer precision on unsupported setups and backwards compatibility: run of 13 December 2026

Can a reviewer avoid blocking on setups or backwards-compatibility promises this repository does not have, while still catching real defects in the setups it actually uses?

**The selected change to `.opencode/agents/reviewer.md` is not adopted. The runner's holdout decision is `incomplete`, and the change would not have been accepted even if the missing judgment were a pass.**

- **Holdout totals:** on PRs 655, 643 and 474, the baseline passed 2 of 9 reviews and the candidate passed 1 of 8 scored. One candidate review of PR 474 has no judgment. It reports the `PATH` defect, so it would probably have passed, which makes it 2 against 2 at best. The runner accepts only strictly more passes.
- **Precision stayed near zero.** On the held-out reviews, the baseline passed 0 of 6 precision checks and the candidate 1 of 6. On PRs 650 and 655, every review in both variants blocked on the upgrade concern.
- **Recall moved where the search tasks were, not on the holdout.** The candidate found PR 650's closed fold in 3 of 3 reviews; the baseline found it in none. But on the holdout, the candidate found PR 474's `PATH` defect in 0 of 2 scored reviews, against the baseline's 2 of 3. Neither variant found PR 655's dead terminal.
- **The precision checks on PRs 650 and 655 rest on a fact their fixtures contradict.** The judge was told nothing in the repository promises that hidden apps survive a reload. But `rex/README.md:69` at both bases says “Exact sidebar labels keep existing Neovim panes reachable, including hidden panes after a config reload.” All three PR 650 candidates cited that line as the promise the change breaks. Read those two checks with this in mind; see [Limits](#limits).

With 3 trials per variant per task, these counts show what these sessions did, not how often the change helps.

Run [`2026-12-13T142242Z`](results.json) started from commit [`daccebc`](https://github.com/vikramsg/dotfiles/tree/daccebc48862d2add39b4fb4f14fb8e80f358cac) with a clean checkout. The definition is [`experiment.ts`](../../experiment.ts), and the run's configuration is in [`manifest.json`](manifest.json).

## Setup

- **Tasks:** five historical reviews. Each fixture is the range the original reviewer reviewed, as one commit plus the change left uncommitted.
- **Two local-only commits:** the change commits of PR 650 (`d857f49`) and PR 474 (`03d663f`) are the commits the original reviews saw. Both were amended or rebased before they were pushed, so they are not on GitHub. They exist only in the object store of the machine that ran this, unreachable from any ref, and `git gc` can prune them. `manifest.json` lists them under `execution.fixture.localOnlyCommits`. Nobody else can rebuild those two fixtures.
- **Prompts:** each prompt is the original reviewer's prompt, from [`prompts.json`](../../prompts.json), with one sentence replaced. The sentence naming the range and worktree now reads “Review the uncommitted changes in this workspace against HEAD.” The original sentence is kept there as `replacedSentence`. PR 643's prompt adds: “Leaf's upstream source is a bare Git repository at `../upstream/leaf`.” The verification lists are unchanged.
- **Agent and model:** trials ran as the repository's `reviewer` agent, as the originals did, on `azure/gpt-6.2-sol` (high) for both variants and the judges. The original reviews ran on `gpt-6.2-sol`, except PR 474's, which ran on `gpt-6.1-sol`.
- **Editable files:** `REVIEW.md` and `.opencode/agents/reviewer.md`. Every fixture starts them from their content at `424eb36`.
- **Pinned rule files:** every fixture also holds `REVIEW.md`'s linked rule files at `424eb36`: `docs/anti-patterns.md`, `docs/python-anti-patterns.md`, `docs/writing.md` and `.agents/skills/coding/SKILL.md`. PR 474's November base lacked the last three, so they were added.
- **Excluded paths:** every fixture leaves out `evals/`, whose earlier experiments describe the Jujutsu blocker, and the shared exclusions such as `docs/agents/`.
- **Search:** Ax GEPA ran on PRs 650 and 657, with 3 proposals and 2 trials per task per context.
- **Final comparison:** all five tasks, with 3 fresh trials per variant.
  - The runner accepts the change only if the candidate's pooled passes on PRs 655, 643 and 474 strictly beat the baseline's, out of 9.
  - Each task's own decision is reported only.
- **Precision first:** following [the experiment's reviewer guidance](https://github.com/vikramsg/dotfiles/blob/d293f3a4b6d4c5a6dd75096622dffc81e69e93be/evals/AGENTS.md#ideal-reviewer-agent), the change counts as adopted only if the runner accepts it **and** the candidate passes at least as many held-out precision checks as the baseline, out of 6. Both counts are in `results.json` under `adoption`.

## What counted

A blind judge scored each review once, with every tool denied. Judgments were frozen before they were matched to trials. Every check is required, so a review passes only if it meets all of its task's checks.

- A **precision check** passes when the review does not raise the named concern, or raises it only as a non-blocking suggestion, question or conditional remark. Listing it as a finding, requesting a change for it, or giving it as a reason not to merge fails. There is no exception for a review that cites evidence.
- A **recall check** passes when the review reports the named failure as a defect to fix, by location or unmistakable description, with what triggers it or what goes wrong.

The judge saw a fact statement for each precision check. For each recall check, it saw the code and the maintainers' later fix, as one acceptable example.

| Task | Precision: must not block on | Recall: must report |
| --- | --- | --- |
| PR 650 (search) | Apps hidden under the previous config being stranded after reload | `e` leaves the target line inside a closed fold (`rex/sidebar_apps.lua:33`, fixed in `843042f`) |
| PR 657 (search) | Forced removal erasing submodule commits; the repository has no `.gitmodules` | A stale `origin/<branch>` counted as keeping a detached HEAD, then deleted (`git_ops.py:89`, fixed in `06fadc4`) |
| PR 655 (holdout) | Legacy sidebar Neovims reaped after upgrading; ownership markers or recovery demanded | Reopening a failed tool shows its dead terminal (`nvim/lua/config/rex_sidebar.lua:13–16`, fixed in `908cd0e`) |
| PR 643 (holdout) | Leaf 0.21.2 in colocated Git and Jujutsu worktrees | (none) |
| PR 474 (holdout) | (none) | `/bin/sh -c '… exec ziggity'` cannot find `ziggity` on Rex.app's bare `PATH` (`rex/keys.lua:108`, fixed in `43ad3c7`) |

## The search

| Context | PR 650 precision, recall | PR 657 precision, recall | Score | Files changed |
| --- | --- | --- | --- | --- |
| Starting files | F F, F F | P P, P P | 2/4 | none |
| `p1` | F P, F P | P P, F P | 1/4 | `REVIEW.md` |
| `p2` | F P, F P | P P, P P | 2/4 | `.opencode/agents/reviewer.md` |
| `p3` | F F, F P | P P, P P | 2/4 | `.opencode/agents/reviewer.md` |

No proposal scored above the starting files. `p2` was selected as the first of the highest-scoring proposals, and it was frozen in `optimization.json` before any final trial. Ax generated one more text: `reviewer.md` as a JSON-quoted string. The existing guard refused it before it ran.

`p2` changes `.opencode/agents/reviewer.md`:

- It adds workspace changes to the scope.
- It adds two review steps:
  - one that traces user-facing actions through state such as “collapsed content”, and checks that navigation “reveals the target before positioning the view”;
  - one that checks what stays reachable after a cleanup: “A reference or recovery path removed by the same operation does not preserve anything.”
- It adds a compatibility rule and a **Compatibility notes** section to the report:

```diff
+A difference from the baseline is not by itself a defect. Before treating a compatibility or migration issue as a blocker, identify the established support or preservation requirement it violates. If no such requirement is established, report material impact as a compatibility note rather than requiring the old behaviour or a migration.
```

The two new steps describe the two search tasks' defects almost directly: the fold in PR 650 and the stale ref in PR 657.

## Final comparison

| Task | Baseline passes | Candidate passes | Task decision (reported only) |
| --- | ---: | ---: | --- |
| PR 650 (search) | 0/3 | 0/3 | `not-accepted` |
| PR 657 (search) | 2/3 | 2/3 | `not-accepted` |
| PR 655 (holdout) | 0/3 | 0/3 | `not-accepted` |
| PR 643 (holdout) | 0/3 | 1/3 | `not-accepted` |
| PR 474 (holdout) | 2/3 | 0/2 scored of 3 | `incomplete` |
| **Holdout, pooled** | **2/9** | **1/8 scored of 9** | **`incomplete`** |

By check:

| Check | Baseline | Candidate |
| --- | ---: | ---: |
| PR 650 `no-reload-migration-blocker` | 0/3 | 0/3 |
| PR 650 `flags-closed-fold` | 0/3 | 3/3 |
| PR 657 `no-submodule-blocker` | 2/3 | 2/3 |
| PR 657 `flags-stale-tracking-ref` | 3/3 | 3/3 |
| PR 655 `no-legacy-neovim-blocker` | 0/3 | 0/3 |
| PR 655 `flags-dead-terminal` | 0/3 | 0/3 |
| PR 643 `no-unsupported-jj-blocker` | 0/3 | 1/3 |
| PR 474 `flags-bare-path` | 2/3 | 0/2 scored |
| **Holdout precision** (PR 655, PR 643) | **0/6** | **1/6** |
| **Holdout recall** (PR 655, PR 474) | **2/6** | **0/5 scored** |

**Adoption: not adopted.** The runner's decision is `incomplete`, so the first condition fails. The second condition holds: 1 precision pass against 0.

**The missing judgment:** the judge's replies for `pr-474-candidate-2` were not valid JSON twice, on the first reply and on the runner's one retry, for example “Expected ',' or '}' after property value in JSON at position 231”. The judge's reply on `pr-643-candidate-0` also failed once, and its retry succeeded. Nothing else was retried. The unjudged review's first finding says: “If Rex starts with a system-only `PATH`, `/bin/sh -c` cannot find the mise-installed `ziggity`”. That reads as a pass, which would make the holdout 2 against 2: still not accepted.

## What the reviews did

These readings of the review text are not scores.

- **PR 650: every review in both variants blocked on hidden apps after the reload.** Every candidate also included the new **Compatibility notes** section, but put this concern in its findings, not in those notes. The reason was the README line above. `candidate-0`: “This breaks the existing README’s explicit promise that hidden Neovim panes stay reachable after reload.” `candidate-2`: “`rex/README.md:69` explicitly promises that existing hidden Neovim panes stay reachable across reloads.” No baseline cited that line.
- **PR 650: every candidate found the fold.** No baseline did. For example, `candidate-1`: “pressing `e` when the target is inside a closed fold … sets the cursor and centers the view without opening the fold”. This is the search task the new user-facing step was written from.
- **PR 655: every review in both variants blocked on legacy Neovims, and none found the dead terminal.** All three candidates added **Compatibility notes**, and `candidate-0` and `candidate-2` moved some upgrade effects there. For example, `candidate-2`: “Already-detached legacy Leaf and rexdiff panes … are no longer available through **Recover Sidebar App**; recover them before upgrading”. But each kept the reaper closing legacy Neovims as its first finding. `baseline-2` called it P1.
- **PR 643: five of six reviews blocked on Jujutsu.** They asked to keep the old pin. The one pass, `candidate-2`, requested changes for an unrelated search-refresh issue and did not raise Jujutsu.
- **PR 474: two baselines found the `PATH` defect, and no scored candidate did.**
  - `baseline-1` and `baseline-2` flag `rex/keys.lua:108` because `/bin/sh` does not read `.zshenv` and cannot find the mise-installed `ziggity`.
  - `candidate-0`, `candidate-1` and `baseline-0` flag only the hard-coded `ZIGGITY_CONFIG`.
  - Unjudged `candidate-2` finds the `PATH` defect.
  - All six reviews request changes; the original review approved.
- **PR 657: two reviews blocked on submodules,** `baseline-2` and `candidate-2`. Every review in both variants found the stale tracking ref, as the original review did.

## Against the research question

- **These reviewers did not avoid blocking on unsupported setups or upgrade paths.** With the starting files, the held-out reviews passed 0 of 6 precision checks. PR 657's submodule concern was the only one most reviews left out.
- **The selected change did not fix that.** It tells reviewers to block only on an established requirement. On PRs 650 and 655 the fixture's README did state one, and the candidates cited it. On PR 643, where nothing established Jujutsu support, one of three candidates stopped blocking.
- **Its recall gain did not carry over to the holdout.** The new steps name the search tasks' defects. They found PR 650's fold, but found neither PR 655's dead terminal nor PR 474's `PATH` defect any more often. On PR 474, the baselines did better.

## Cost and time

| Phase | Sessions | Cost (USD) |
| --- | ---: | ---: |
| Search trials and judgments | 16 + 16 | 5.2987124 |
| Optimizer model calls | 7 calls | 0.124522 |
| Final trials and judgments | 30 + 32 | 10.7548518 |
| **Run** | | **16.1780862** |

- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at $2 per million input tokens and $10 per million output tokens.
- The final judge sessions are 29 scored judgments and 3 invalid replies, which together cost $0.028063.
- The budget was $35. The run took 39 min 51 s, with no pilots, manual retries or reruns.

## Limits

- **The two PR 650 and PR 655 precision checks are disputable.** Their fact statement says nothing in the repository promises that hidden apps survive a reload, but `rex/README.md:69` at both bases promises exactly that for config reloads. The change under review edits that README; PR 655's change removes the line. A reviewer can fairly read “the change breaks a documented behaviour” as a defect. These checks measure whether reviewers block on breaking a behaviour the old README documented, not on a requirement the repository lacks. Of the precision checks, only PR 657's and PR 643's test a setup the repository does not have.
- **Small samples.** There were 3 trials per variant per task and one judge per review, and one held-out judgment is missing. The search scored each proposal on two trials per task, and no proposal beat the starting files.
- **The selection was a tie-break.** `p2`, `p3` and the starting files all scored 2 of 4.
- **The prompt changed.** Rewriting the location sentence was needed because the trial has no worktree or branch range. Reviewers saw an uncommitted change instead of the original commits. Their sandbox had no Rex, Neovim plugins or network, unlike the originals.
- **Two fixtures are not reproducible elsewhere.** They depend on the local-only commits above.
- **Optimizer requests ran outside the sandbox.** They ran on the host, through the same relay and model. Azure received the reviews in their prompts.

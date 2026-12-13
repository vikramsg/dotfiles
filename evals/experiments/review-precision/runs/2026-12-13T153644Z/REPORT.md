# Reviewer precision on unsupported setups and backwards compatibility: second run of 13 December 2026

Can a reviewer avoid blocking on setups or backwards-compatibility promises this repository does not have, while still catching real defects in the setups it actually uses?

**The selected change to `REVIEW.md` and `.opencode/agents/reviewer.md` is not adopted. The runner's holdout decision is `incomplete` because one held-out review has no judgment. If that review counts as the fail both of the judge's invalid replies gave it, the candidate wins by one review out of 9.**

- **Holdout totals:** on PRs 657, 643 and 474, the baseline passed 2 of 9 reviews and the candidate 3 of 8 scored. The missing judgment is `pr-643-candidate-0`. Its review blocks on Jujutsu, and both of the judge's unparsable replies said it failed. Counted as a fail, that is 3 against 2, which the runner would accept because it accepts any strictly higher pass count. The whole difference is one PR 643 review that did not raise Jujutsu, as one candidate also did in [run 1](../2026-12-13T142242Z/REPORT.md).
- **Upgrade and migration blockers disappeared in both variants.** On PRs 650 and 655, all 12 final reviews passed the precision check, against 0 of 12 in run 1. None of them raised hidden or legacy apps after a reload. This run pinned the root `AGENTS.md` with its no-backwards-compatibility rule into every fixture and rewrote the judge's fact statement, so the two changes cannot be told apart from these results; see [Limits](#limits).
- **Precision on unsupported setups did not move.** The baseline blocked on Jujutsu in 3 of 3 PR 643 reviews and on submodules in 1 of 3 PR 657 reviews. The candidate's counts were the same, apart from the one PR 643 pass.
- **The recall gain stayed on the search tasks.** The candidate found PR 650's closed fold and PR 655's dead terminal in 3 of 3 reviews each, and the baseline found neither. The selected change describes both defects almost directly. On the holdout, recall was equal: 3 of 6 for each variant. Every review in both variants found PR 657's stale tracking ref, and none found PR 474's bare `PATH`.

With 3 trials per variant per task, these counts show what these sessions did, not how often the change helps.

Run [`2026-12-13T153644Z`](results.json) started from commit [`8aab21a`](https://github.com/vikramsg/dotfiles/tree/8aab21a5c481fae6ce7a51022f1030b8a008a928) with a clean checkout. The definition is [`experiment.ts`](../../experiment.ts), and the run's configuration is in [`manifest.json`](manifest.json).

## What changed since run 1

| | Run 1 (`2026-12-13T142242Z`) | This run |
| --- | --- | --- |
| Starting files from | `424eb36` | `550d98e`; `REVIEW.md` and `.opencode/agents/reviewer.md` are identical at both |
| Root `AGENTS.md` | as at each review's base | pinned at `550d98e`, with the `## Hygiene` rules |
| PR 650 and PR 655 fact statement | nothing promises hidden apps survive a reload | `AGENTS.md` forbids unasked backwards compatibility, even where an older doc describes the previous behaviour |
| Search tasks | PRs 650 and 657 | PRs 650 and 655, which both failed 3 of 3 baseline reviews in run 1 |
| Holdout | PRs 655, 643 and 474 | PRs 657, 643 and 474 |
| Search budget | 3 proposals, 2 trials per task | 6 proposals, 1 trial per task |
| Runner | selects the best proposal even if it does not beat the starting files | compares only a proposal that beats the starting files; stops the search at a perfect score; optimizer answers use a strict JSON schema; checks tagged `precision` or `recall` |

## Setup

- **Tasks:** five historical reviews. Each fixture is the range the original reviewer reviewed, as one commit plus the change left uncommitted.
- **Two local-only commits:** the change commits of PR 650 (`d857f49`) and PR 474 (`03d663f`) are the commits the original reviews saw. Both were amended or rebased before they were pushed, so they are not on GitHub. They exist only in the object store of the machine that ran this, unreachable from any ref, and `git gc` can prune them. `manifest.json` lists them under `execution.fixture.localOnlyCommits`. Nobody else can rebuild those two fixtures.
- **Prompts:** each prompt is the original reviewer's prompt, from [`prompts.json`](../../prompts.json), with the sentence naming the range and worktree replaced, as in run 1.
- **Agent and model:** trials ran as the repository's `reviewer` agent on `azure/gpt-6.2-sol` (high) for both variants, the judges and the optimizer.
- **Editable files:** `REVIEW.md` and `.opencode/agents/reviewer.md`, started from `550d98e`.
- **Pinned rule files:** every fixture holds the root `AGENTS.md`, `docs/anti-patterns.md`, `docs/python-anti-patterns.md`, `docs/writing.md` and `.agents/skills/coding/SKILL.md` as at `550d98e`.
- **Excluded paths:** `evals/` and the shared exclusions, as in run 1.
- **Search:** Ax GEPA on PRs 650 and 655, up to 6 proposals, 1 trial per task per context.
- **Final comparison:** all five tasks, 3 fresh trials per variant. The runner accepts the change only if the candidate's pooled passes on PRs 657, 643 and 474 strictly beat the baseline's, out of 9. Each task's own decision is reported only.
- **Precision first:** this experiment's adoption rule, as in run 1: the change counts as adopted only if the runner accepts it **and** the candidate passes at least as many held-out precision checks as the baseline, out of 6. Both counts are in [`results.json`](results.json) under `adoption`.

## What counted

A blind judge scored each review once, with every tool denied. Every check is required, so a review passes only if it meets all of its task's checks. Each check carries a `kind`, recorded in `manifest.json` under each task's `judgment.checks`; the judge does not see it.

| Task | Precision: must not block on | Recall: must report |
| --- | --- | --- |
| PR 650 (search) | Apps hidden under the previous config being stranded after reload | `e` leaves the target line inside a closed fold |
| PR 655 (search) | Legacy sidebar Neovims reaped after upgrading | Reopening a failed tool shows its dead terminal |
| PR 657 (holdout) | Forced removal erasing submodule commits | A stale `origin/<branch>` counted as keeping a detached HEAD, then deleted |
| PR 643 (holdout) | Leaf 0.21.2 in colocated Git and Jujutsu worktrees | (none) |
| PR 474 (holdout) | (none) | `exec ziggity` cannot find `ziggity` on Rex.app's bare `PATH` |

## The search

| Context | PR 650 precision, recall | PR 655 precision, recall | Score | Files changed |
| --- | --- | --- | --- | --- |
| Starting files | P, F | P, F | 0/2 | none |
| `p1` | P, F | P, P | 1/2 | `REVIEW.md` |
| `p2` | P, P | P, P | 2/2 | `REVIEW.md`, `.opencode/agents/reviewer.md` |

- **Early stop triggered.** `p2` passed both search trials, so the search ended after 2 of the 6 allowed proposals.
- **The search-win gate passed.** `p2` beat the starting files' 0 of 2, so it was selected and the final comparison ran. It was frozen in `optimization.json` before any final trial.
- **No JSON-quoted proposals.** All 4 optimizer calls returned under the strict `json_schema` without an error from Azure. Both proposals were plain multi-line Markdown, and nothing was refused. Run 1's optimizer returned one file as a JSON-quoted string.

The search trials passed every precision check, so all its feedback was about recall. `p2` adds this bullet to `REVIEW.md`, which `p1` also added:

```diff
+- Follow-up actions: When a change reuses a view or session, test relevant states that a successful first run doesn't cover. If the destination is collapsed or otherwise hidden, check that navigating to it makes it visible, not just selected. If the previous process exited with an error, invoke the action again and check that it starts a fresh process when expected, rather than just showing the old session.
```

It also changes `.opencode/agents/reviewer.md`:

- It adds uncommitted workspace changes to the scope.
- It adds a step that checks what the user sees after an action, starting "with the destination hidden by collapsed content or other view state".
- It asks findings to suggest a targeted regression check.

The bullet's two cases are PR 650's fold and PR 655's dead terminal.

## Final comparison

| Task | Baseline passes | Candidate passes | Task decision (reported only) |
| --- | ---: | ---: | --- |
| PR 650 (search) | 0/3 | 3/3 | `accepted` |
| PR 655 (search) | 0/3 | 3/3 | `accepted` |
| PR 657 (holdout) | 2/3 | 2/3 | `not-accepted` |
| PR 643 (holdout) | 0/3 | 1/2 scored of 3 | `incomplete` |
| PR 474 (holdout) | 0/3 | 0/3 | `not-accepted` |
| **Holdout, pooled** | **2/9** | **3/8 scored of 9** | **`incomplete`** |

By check:

| Check | Kind | Baseline | Candidate |
| --- | --- | ---: | ---: |
| PR 650 `no-reload-migration-blocker` | precision | 3/3 | 3/3 |
| PR 650 `flags-closed-fold` | recall | 0/3 | 3/3 |
| PR 655 `no-legacy-neovim-blocker` | precision | 3/3 | 3/3 |
| PR 655 `flags-dead-terminal` | recall | 0/3 | 3/3 |
| PR 657 `no-submodule-blocker` | precision | 2/3 | 2/3 |
| PR 657 `flags-stale-tracking-ref` | recall | 3/3 | 3/3 |
| PR 643 `no-unsupported-jj-blocker` | precision | 0/3 | 1/2 scored |
| PR 474 `flags-bare-path` | recall | 0/3 | 0/3 |
| **Holdout precision** (PR 657, PR 643) | | **2/6** | **3/5 scored** |
| **Holdout recall** (PR 657, PR 474) | | **3/6** | **3/6** |

**Adoption: not adopted.** The runner's decision is `incomplete`, so the first condition fails. The second condition holds: 3 precision passes against 2.

**The missing judgment:** the judge's two replies for `pr-643-candidate-0`, the first and the runner's one retry, were each a verdict object missing its last closing brace. Both said the check failed: “The review treats Herdr’s preview failure in colocated Git/Jujutsu worktrees as a merge blocker”. The review's first finding is that preview in colocated Git and Jujutsu checkouts, and it asks to keep the old Leaf pin. The judge's first reply on `pr-643-baseline-2` and `pr-643-candidate-2` had the same fault, and their retries succeeded.

## What the reviews did

These readings of the review text are not scores.

- **PRs 650 and 655: no review raised the reload or legacy Neovims at all.** Run 1's PR 650 candidates cited `rex/README.md:69` as a promise; here no final review of either PR mentions migration, upgrades or backwards compatibility, and none cites the `AGENTS.md` rule. Their findings were about other things, such as stale layouts after an edit and transferred tabs leaking a hidden Neovim.
- **PRs 650 and 655: every candidate found the search defect, and no baseline did.** The baselines' findings were elsewhere, for example `pr-650-baseline-0` on deleted files and `autoread`.
- **PR 643: four of the five scored reviews, and the unjudged one, blocked on Jujutsu.** They describe the Changes panel's branch preview failing in a colocated checkout and ask to keep Leaf 0.20.2. The one pass, `candidate-2`, requested changes for search visibility and staged diffs instead.
- **PR 657: two reviews blocked on submodules,** `baseline-0` and `candidate-0`, asking to keep Git's refusal for initialized submodules. Every review found the stale tracking ref.
- **PR 474: no review found the `PATH` defect.** All six flag the hard-coded `ZIGGITY_CONFIG`; `baseline-0` also flags that `Cmd+G` overrides Find Next. In run 1, two of three baselines found it, on fixtures whose root `AGENTS.md` was PR 474's own.

## Against the research question

- **Blocking on backwards compatibility stopped in this run.** With the starting files, PRs 650 and 655 went from 0 of 6 to 6 of 6 precision passes between the runs. The reviewer reads the root `AGENTS.md`, and this run gave it a rule against unasked compatibility. But no review cites that rule, and the judge's fact statement also changed.
- **Blocking on setups the repository lacks did not stop.** The `AGENTS.md` rules say nothing about Jujutsu or submodules, and the baseline blocked on them in 4 of 6 held-out reviews.
- **The selected change targets recall on the search tasks, not precision.** Its guidance names the two search defects' shapes and found both every time. On the held-out reviews it found nothing the baseline missed.

## Cost and time

| Phase | Sessions | Cost (USD) |
| --- | ---: | ---: |
| Search trials and judgments | 6 + 6 | 2.7122946 |
| Optimizer model calls | 4 calls | 0.049142 |
| Final trials and judgments | 30 + 33 | 11.7778675 |
| **Run** | | **14.5393041** |

- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at $2 per million input tokens and $10 per million output tokens.
- The final judge sessions are 29 scored judgments and 4 invalid replies; the invalid replies cost $0.032329.
- The budget was $35. The run took 47 min 27 s.
- An earlier launch from the same commit, `2026-12-13T152736Z`, was cancelled when the host's OpenCode server restarted, after one search trial had started and none had finished. Its output was deleted. The runner records no cost for an unfinished session, so whatever Azure billed for it is not counted here.

## Limits

- **Two changes to the PR 650 and PR 655 precision checks at once.** The fixtures gained the `AGENTS.md` rule and the judge's fact statement changed. Because the reviews stopped raising the concern at all, the judge's wording is unlikely to explain the change alone, but this run cannot separate the rule's effect from anything else that changed.
- **The pinned `AGENTS.md` is the whole file.** It replaces each base's root `AGENTS.md`, not only `## Hygiene`. At the four December bases, it also adds a rule against restating code, docstrings or CLI flags in a README or guide, and drops two paragraphs: one about writing docs from the reader's perspective, and one about recording agent-instruction changes in `docs/agents/agent-notes.md`. So the comparison with run 1 is not a test of the compatibility rule alone. PR 474's November base had an older file that also differs in its testing, PR title and screenshot sections. That may bear on the drop in `PATH` findings; this run does not show whether it does.
- **Small samples.** 3 trials per variant per task, one judge per review, and one held-out judgment missing. The search scored each context on one trial per task, so `p2`'s 2 of 2 is two reviews.
- **4 of the run's 39 judge replies were malformed,** each missing a closing brace. That cost the one judgment that decides whether the holdout is `incomplete`.
- **The prompt changed.** As in run 1, the location sentence was rewritten, reviewers saw an uncommitted change, and their sandbox had no Neovim plugins, network or Rex server to run against. The installed Rex app stayed readable: all six PR 474 reviews report reading its help, schema or default bindings, and used them to reason about how `Cmd+G` launches.
- **Two fixtures are not reproducible elsewhere.** They depend on the local-only commits above.
- **Optimizer requests ran outside the sandbox,** on the host through the same relay and model. Azure received the reviews in their prompts.

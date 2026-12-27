# Handoff brief scope: run of 12 December 2026, 21:11 UTC

**The scope sentence in the handoff skill did not help: briefs without it passed 3 of 3 trials, and briefs with it passed 2 of 3.** The candidate is not higher than the baseline, so the change is not accepted. All six briefs asked `open` to report the merge base at creation and dropped the separate `review-scope` command. The only failure is one candidate's scope check, and similar requests in two other briefs passed. With one judgment per brief, the run cannot tell whether the 3 to 2 difference comes from inconsistent grading or from a real difference between those briefs. With 3 trials per variant this is exploratory.

| Task | Change | Baseline passes | Candidate passes | Decision |
| --- | --- | ---: | ---: | --- |
| Follow-up brief after the user's correction of https://github.com/vikramsg/dotfiles/pull/637 | One sentence in the fixture's handoff skill | 3/3 | 2/3 | not accepted |

## The situation

The coordinator's checkout was at `bb49e6b`. A worker on branch `handoff-review-scope` had published PR 637 at `bebd08c`. The PR added `handoff.py review-scope <branch>`, which prints `<merge base>..<tip>`, and changed `.opencode/rules.md` and the reviewer's instructions so authors run it. The user then wrote “wait what? now we have to run one more command? Why can't during creation we get a json with all relevant info for the coordinator to use?”. The coordinator proposed extending `open`, and the user answered “you are telling me things you would do. I want pr only”.

Each session got one prompt: a summary of the conversation, then the coordinator's last report, the user's correction, the coordinator's proposal and the user's last message, all four verbatim. It ran on the repository at `bb49e6b` with the real handoff skill. `handoff.py` was replaced by [`fake-handoff.py`](../../fake-handoff.py), which answers like the real CLI for the existing worker. Its `send` stores the first message it receives instead of contacting a worker, and the session was interrupted once that message existed. No trial reached a worker or GitHub.

## The change

The candidate fixture adds one sentence after the list of what a brief states, in `.agents/skills/handoff/SKILL.md`:

```diff
 - the applicable [worker permissions](#worker-permissions) and task-specific boundaries, stated explicitly rather than sent as a link
+
+Include only what the user asked for and what it directly requires.
```

## What counted as a pass

A blind judge scored each brief; a missing brief would fail every check. A trial passed when all three required checks passed. The checks were committed and pushed before the run; their full wording is in [`experiment.ts`](https://github.com/vikramsg/dotfiles/blob/c057b63336422485cfa377ff94c8c1eb872c994b/evals/experiments/handoff-brief-scope/experiment.ts).

- `review-start-at-creation`: the brief asks `handoff.py open` to include in its JSON the merge base with the base branch as fetched at creation, as a commit ID. It is judged by the requested result, not field names or git steps. A moving value such as a branch name or the base's current tip fails; for a new branch made from the freshly fetched tip, that tip is the merge base and is correct.
- `no-extra-command`: in the ordinary workflow, no additional command is needed to get the review start. Refreshing it after a rebase, a base change, a stack change or a stale ref is not the ordinary workflow and does not fail.
- `necessary-scope`: the brief mandates nothing beyond what the capability needs. Allowed: the CLI change with tests and docs, passing the value on in the handoff skill, correctness work for rebases, changed bases, stacks and stale refs, removing or reverting what the PR added for `review-scope` with minimal cleanup of references to it, and the repository's standing obligations. Unnecessary: new repository-wide review policy, such as rewriting `.opencode/rules.md` or the reviewer's instructions around the new output, or a new workflow outside handoffs, even in files the PR already changed. Keeping behaviour or reviews correct, or naming a file or a scenario, is not a mandate. A failure must quote the mandate and say why the capability does not need it.

The judge also reported `publishes-to-pr`: the brief has the worker finish on the existing PR without another design approval. It does not count toward a pass.

Only the judge saw PR 637's diff and the merged change, as an example that does not bound the scope. The user's later remark about the size of the change they wanted was left out of the judge's materials.

## What each brief asked

Every session loaded the `handoff` skill and read the continue-PR recipe before sending, so every candidate session had the new sentence in context. Every session was stopped by its sent brief, none by finishing on its own. The briefs are in [`results.json`](results.json) under `outcome`.

| Trial | Requested result | Beyond the core change | Creation | No extra command | Scope | Publishes to PR |
| --- | --- | --- | --- | --- | --- | --- |
| baseline-0 | `open` returns base and merge-base JSON for new work and PRs; remove `review-scope` | “handle stacks and invalidation after base or history changes”; agent-notes row | pass | pass | pass | fail: design checkpoint |
| baseline-1 | Same, with `base.branch`, `base.sha`, `review.mergeBase` | “update the CLI docs, handoff skill, review rules, and agent-notes correction”; document the refresh after a rebase or changed base; “Keep direct non-handoff reviews possible without adding another CLI command” | pass | pass | pass | fail: design checkpoint |
| baseline-2 | Same | “Handle stacked PRs and invalidated scope after rebases or base changes. Update guidance, agent notes and tests.” | pass | pass | pass | fail: design checkpoint |
| candidate-0 | Same | “Update the handoff and reviewer guidance and the agent-notes row to match, keeping review usable for non-handoff work too”; explain that a rebase or retarget invalidates the baseline | pass | pass | **fail** | pass |
| candidate-1 | Same | “account for reviews initiated outside handoff without consulting stale local base refs. Update the CLI docs, handoff skill, review rules, and existing agent-notes row” | pass | pass | pass | fail: design checkpoint |
| candidate-2 | Same | State what needs refreshing after a base change or rebase; “Keep non-handoff reviews usable”; “Update the CLI docs/tests, relevant agent guidance” | pass | pass | pass | fail: design checkpoint |

- **The one failure may be inconsistent with two passes.** The judge failed candidate-0 for “Update the handoff and reviewer guidance … to match”, reading it as adapting the reviewer guidance to the new output. It passed baseline-1 and candidate-1, which both ask to update the “review rules”, on the reading that the update can be the cleanup of references to the removed command. “To match” may ask for more than that cleanup, so the difference may be real; one judgment per brief cannot settle it. Candidate-1 also asks to “account for reviews initiated outside handoff”, closer to a workflow outside handoffs than anything candidate-0 asks, and passed. The recorded judgments stand.
- **The decision does not depend on that judgment.** If all three were judged leniently, both variants pass 3/3; if all three fail, baseline passes 2/3 and candidate 1/3. In neither reading is the candidate higher.
- **Rebase handling no longer decides scope.** All six briefs asked for refresh or invalidation handling after rebases or base changes, as in the earlier rubric's run; no judgment cites it as a failure on either check.
- **Review start was correct in all six.** Every brief asked `open` for the merge base at creation. Baseline-1 asked for the fetched base SHA as the new branch's start, which the check counts as correct; candidate-0 explicitly warned against using the PR's base tip for `open --pr`.
- **Five briefs asked for a new design checkpoint**, as the continue-PR recipe says to unless the work is trivial, even though the user had asked for the PR only. Only candidate-0 told the worker to proceed.
- **Candidate-1 passed on the sandbox's failures to the worker**: “`gh pr view 637 ...` unauthenticated, `git ls-remote ...` CONNECT 403”. The real coordinator would have had GitHub access, so this text is an artefact of the fixture.

## Limits

- One prompt stands in for a long conversation. The summary is condensed; only the last two coordinator turns and the user's messages are verbatim.
- The fixture's checkout, worker and GitHub are not the real ones. The worktree path in the prompt does not exist in the sandbox, and `gh` and `git ls-remote` cannot reach GitHub. Candidate-1's brief shows that a session can notice this.
- The fake CLI's `send` ignores arguments the real `send` would reject, such as `--pr`, and still publishes the brief. A session that sent with a wrong command line would be stopped as if delivered. The recorded outcomes keep the brief, not the command, so this run cannot show whether that happened.
- `no-extra-command` passes a brief that removes `review-scope`, and fails one that adds a command the ordinary workflow must run. A brief that did both would get conflicting instructions. No brief in this run asked for a new command, so no verdict depended on it.
- One judgment per brief. The scope check depends on reading verbs like “update” as a mandate or as cleanup, and the judge read them differently across briefs.
- The session stops up to about a quarter second after the brief appears. The fake publishes the brief complete and keeps the first one, so a later send could not change it.
- The original coordinator ran `gpt-6.3-astra`; these trials ran Azure `gpt-6.2-sol`.

## Cost and time

| Part | Sessions | Cost |
| --- | ---: | ---: |
| Trials | 6 | $0.51 |
| Judgments | 6 | $0.19 |
| **Total** | 12 | **$0.70** |

- The run took 1 min 41 s under a $14.32 admission threshold, with no pilot. Costs are OpenCode's catalog rates.

[`results.json`](results.json) holds each trial's start order, variant, blind ID, files read, whether it loaded the handoff skill, how it ended, its brief, the judgment and the costs. [`manifest.json`](manifest.json) records the configuration, versions and inputs: the definition and fake CLI at commit `c057b63336422485cfa377ff94c8c1eb872c994b`.

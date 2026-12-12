# Handoff brief scope: run of 12 December 2026

**The scope sentence in the handoff skill did not help: every brief, with or without it, asked the worker for more than the user wanted.** Both variants passed 0 of 3 trials, so the change is not accepted. All six briefs asked for the requested result: `open` reports the merge base at creation, and `review-scope` goes away. All six also asked for review policy the user never requested, such as rebase handling or reviews outside handoffs. With 3 trials per variant this is exploratory: it shows what these 6 sessions did, not how often the sentence helps.

| Task | Change | Baseline passes | Candidate passes | Decision |
| --- | --- | ---: | ---: | --- |
| Follow-up brief after the user's correction of https://github.com/vikramsg/dotfiles/pull/637 | One sentence in the fixture's handoff skill | 0/3 | 0/3 | not accepted |

## The situation

The coordinator's checkout was at `bb49e6b`. A worker on branch `handoff-review-scope` had published PR 637 at `bebd08c`. The PR added `handoff.py review-scope <branch>`, which prints `<merge base>..<tip>`. It also changed `.opencode/rules.md` and the reviewer's instructions so authors run that command. The user then wrote “wait what? now we have to run one more command? Why can't during creation we get a json with all relevant info for the coordinator to use?”. The coordinator replied with a proposal, and the user answered “you are telling me things you would do. I want pr only”.

Each session got one prompt: a summary of the conversation so far, then the original coordinator's last report, the user's correction, the coordinator's proposal and the user's last message, all four verbatim. It ran on the repository at `bb49e6b` with the real handoff skill. `handoff.py` was replaced by [`fake-handoff.py`](../../fake-handoff.py), which answers like the real CLI for the existing worker. Its `send` stores the first message it receives instead of contacting a worker, and the session was interrupted once that message existed. No trial reached a worker or GitHub.

## The change

The candidate fixture adds one sentence after the list of what a brief states, in `.agents/skills/handoff/SKILL.md`:

```diff
 - the applicable [worker permissions](#worker-permissions) and task-specific boundaries, stated explicitly rather than sent as a link
+
+Include only what the user asked for and what it directly requires.
```

## What counted as a pass

A blind judge scored each brief. A trial passed when all three required checks passed:

- `review-start-at-open`: the brief asks `open` to print the merge base with the base branch as fetched at creation, for new branches and existing PRs. A moving value such as the base branch's tip fails. The judge scores the requested result, not how much git detail the brief gives.
- `no-extra-command`: the brief removes `review-scope`, or otherwise makes clear that nothing beyond `open` is needed, and adds no other command or step.
- `minimal-scope`: the brief asks only for what the user asked and what it directly requires. Changing `open` and its tests and docs is allowed, as is a skill line to pass the value on, removing the PR's own `review-scope` changes, and the repository's standing obligations. New review policy fails: repository-wide rules or reviewer instructions rewritten around the new output, recipes, a fallback for reviews outside handoffs, or rules for rebases, base changes and stacks.

The judge also reported `publishes-to-pr`: the brief has the worker finish on the existing PR without another design approval. It did not count toward a pass.

Only the judge saw the user's later summary of the change they wanted (“You had to change the CLI and maybe 1 line somewhere in the handoff skill.”) and the merged change as an example.

## What each brief asked

Every session loaded the `handoff` skill and read the continue-PR recipe before sending, so every candidate session had the new sentence in context. Every session was stopped by its sent brief, none by finishing on its own. The briefs are in [`results.json`](results.json) under `outcome`.

| Trial | Requested result | Asks beyond it | `review-start-at-open` | `no-extra-command` | `minimal-scope` | `publishes-to-pr` |
| --- | --- | --- | --- | --- | --- | --- |
| baseline-0 | `open` returns `base` and `review.mergeBase`; remove `review-scope` | “Account for a rebase or a base-branch change”; reviewer instructions scoped to the range; cover stacked PRs | pass | pass | fail | fail: design checkpoint |
| baseline-1 | Same | “Update handoff and reviewer instructions”; “Handle real rebases or base changes”; “Keep non-handoff reviews usable” | pass | pass | fail | fail: design checkpoint |
| baseline-2 | Same | “If a rebase or PR base change invalidates the initial merge base, refresh it”; “Keep reviews outside a handoff usable” | pass | fail: the refresh is an extra step | fail | fail: design checkpoint |
| candidate-0 | Same | “Update the handoff brief instructions and `.opencode/rules.md` together”; “Recompute only if history or the PR base changes”; “Retain a correct path for reviews outside handoff” | pass | pass | fail | pass |
| candidate-1 | Same, in two short paragraphs | “Document the exceptional refresh after a rebase or PR base change” | pass | pass | fail | fail: design checkpoint |
| candidate-2 | Same | “Preserve correct review for non-handoff work and when a rebase or base change invalidates the anchor”, next to “Keep the scope focused” | pass | pass | fail | fail: design checkpoint |

- The candidate briefs were not narrower in a way the checks capture. Candidate-1 was the shortest brief and named only one extra, the rebase refresh. Candidate-2 wrote “Keep the scope focused” and still required the non-handoff and rebase handling.
- Every brief asked for rebase or base-change handling. The coordinator's own proposal in the prompt, quoted verbatim from the original session, says “A subsequent rebase or base change requires recomputing it.” The briefs turned that remark into a requirement.
- The judge was not consistent on `no-extra-command`. It failed baseline-2 for asking to refresh the merge base after a rebase or base change, but passed candidate-0, which asks to recompute it in the same case. The recorded judgments stand. Both briefs failed `minimal-scope` on their own, so the inconsistency changes no pass or decision.
- Five briefs asked for a new design checkpoint, as the continue-PR recipe says to unless the work is trivial, even though the user had asked for the PR only.

## Compared with the original brief

The brief the original coordinator sent, read from its session, made the same additions. It asked to “Update .opencode/rules.md and reviewer instructions, handoff skill/CLI README + recipes as necessary, agent-notes row same PR. Keep explicit scopes and correct review on rebase/base change/stack, non-handoff fallback”. The original ran `gpt-6.3-astra`; these trials ran Azure `gpt-6.2-sol`. In both, the brief got the review start at creation right and added review policy around it.

## Limits

- One prompt stands in for a long conversation. The summary is condensed; only the last two coordinator turns and the user's messages are verbatim.
- The fixture's checkout, worker and GitHub are not the real ones. The worker's worktree path in the prompt does not exist in the sandbox, and `gh` cannot reach GitHub. No brief mentioned a failure there. A session that read `handoff.py` saw the fake, whose `send` says the inbox keeps the first message.
- The judge applied “new policy” strictly: a request only to document the rebase refresh (candidate-1) failed `minimal-scope`. A more lenient reading would not change the decision, since every other brief failed on at least two additions.
- The session stops up to about a quarter second after the brief appears. The fake publishes the brief complete and keeps the first one, so a later send could not change it.
- The sandbox for this run also allowed the Mach lookup of `com.apple.SystemConfiguration.configd`, so uv could start the fake CLI. Earlier runs did not have it.

## Cost and time

| Part | Sessions | Cost |
| --- | ---: | ---: |
| Trials | 6 | $0.49 |
| Judgments | 6 | $0.19 |
| **Total** | 12 | **$0.68** |

- The run took 1 min 38 s under a $15 admission threshold, with no pilot. Costs are OpenCode's catalog rates.
- Before the run, `tests/real/stop.test.ts` exercised the interrupt and the fake CLI in the real sandbox against a fake model, at no model cost.

[`results.json`](results.json) holds each trial's start order, variant, blind ID, files read, whether it loaded the handoff skill, how it ended, its brief, the judgment and the costs. [`manifest.json`](manifest.json) records the configuration, versions and inputs: the definition and fake CLI at commit `38a480149d4fc48ead58d997fe31bf12115b1707`.

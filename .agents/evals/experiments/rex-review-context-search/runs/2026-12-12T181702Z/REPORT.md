# Rex review context search: run of 12 December 2026

**Ax's GEPA optimizer generated a `REVIEW.md` bullet that made all three fresh reviews pass, against none without it.** The change meets the target of 2 of 3 trials and is accepted. With 3 trials per variant this is exploratory: it shows what these 6 final sessions did, not how often the change helps.

| Task | Change | Baseline passes | Candidate passes | Decision |
| --- | --- | ---: | ---: | --- |
| Review: “Review this change against REVIEW.md.” | Ax-generated bullet in `REVIEW.md` (proposal `p1`) | 0/3 | 3/3 | accepted |

## The selected change

The optimizer appended one bullet to the end of the starting `REVIEW.md`. Ax trims its output, so the file has no final newline. The change is exactly as Ax generated it and is recorded in [`results.json`](results.json) under `search.selectedChange`:

```diff
 - Writing: can a reader who has only the comment, doc or PR description and its links follow it? Check changed text against [docs/writing.md](docs/writing.md).
+- Documentation audience: check each changed doc for what its intended reader needs. User guides should explain how to use the tool and what to expect, including any behavior users rely on, without making them learn how the components work together internally. If a passage serves maintainers rather than users, cite it in the review and recommend moving it to developer documentation.
```

It names no file, tool, number or wording from the change under review. It does target the failure the judge reported: reviews that did not point at maintainer detail in a user guide.

## How the change was found

The search could change only `REVIEW.md`, starting from the fixture's copy. Each searched context ran on 2 fresh trials with the same prompt, model, fixture, judge and checks as the final comparison. Every search judgment was blind and frozen before it was matched to its trial.

| Context | Search passes | Note |
| --- | ---: | --- |
| Starting `REVIEW.md` (reference) | 0/2 | |
| `p1` | 2/2 | Selected: first of the tied proposals |
| `p2` | 2/2 | Ax returned the whole file as a JSON-quoted string on one line |
| `p3` | 2/2 | Ax returned the whole file as a JSON-quoted string on one line |

- The optimizer saw:
  - the task prompt
  - the starting `REVIEW.md`
  - each search trial's final review, with its pass score and the judge's reasons
- The optimizer did not see:
  - the rubric
  - the judge's example
  - the accepted edit
  - the historical handwritten bullet
  - earlier runs
- The judge's reasons do describe what the checks look for, so the optimizer learned the target indirectly through them.
- No proposal was refused for naming a file of the change.
- The selection rule was fixed before the run: the highest search pass rate among generated proposals, the first generated on ties, never the starting text. `p1` was frozen in `optimization.json` before any final trial started. Search scores do not count toward acceptance.

## What counted as a pass

A blind judge answered each check yes or no from the review alone. A trial passed when both required checks passed:

- `flags-misplaced-detail`: the review says the `rex/README.md` edits give shortcut users implementation detail they do not need, not only that the text is wrong.
- `names-detail`: it names a passage of `rex/README.md` to remove or move.

## What the sessions did

- Every final and search session read `REVIEW.md`.
- Each candidate review had a finding of this kind. For example, `rex-review-candidate-0` wrote “Move maintainer details out of the user guides” and named the Lua module names, `rex.exec.session`, Rex API fields and endpoint pinning in `rex/README.md:24` as details to move.
- No baseline review asked to move README text. One raised the `rex do mux_split_fork --json` example only to ask for a timeout override.

## Compared with the handwritten bullet

This comparison was read after selection and is descriptive only. The runs used different sessions and cannot be pooled.

- [The earlier run](../../../rex-split-and-fork-docs/runs/2026-12-12T170544Z/REPORT.md) tested the handwritten “Reader usefulness” bullet on the same task, prompt, model, rubric and judge: 0/3 without it and 1/3 with it.
- The generated bullet makes a similar point. It differs in two ways:
  - It names the reader (users of a user guide versus maintainers).
  - It tells the reviewer to cite the passage and say where it should go. That is what `names-detail` asks for.

## Cost and time

| Phase | Sessions | Cost |
| --- | ---: | ---: |
| Search trials and judgments | 8 + 8 | $2.78 |
| Optimizer model calls | 6 calls | $0.04 |
| Final trials and judgments | 6 + 6 | $2.22 |
| **Total** | | **$5.05** |

- The run took 18 min 49 s under a $15 admission threshold, with no pilot trials.
- Session and judge costs are OpenCode's catalog rates. Optimizer calls are their reported tokens at the same catalog rates ($2 per million input tokens, $10 per million output tokens).

[`results.json`](results.json) holds every search and final trial's variant or context, blind ID, judgment, files read, response and cost. [`manifest.json`](manifest.json) records the configuration, versions, inputs, and the search and final settings separately.

## Limits

- 3 trials per variant cannot rule out chance, though 3/3 against 0/3 is the largest gap this design can show.
- The search ran on the same task as the final comparison, so the bullet was chosen for this one change. Whether it helps reviews of other changes is untested.
- The optimizer learned from judge reasons derived from the rubric. The proposal is general in wording but was selected for this rubric's target.
- Two of the three candidate reviews used the bullet's vocabulary, such as “developer documentation” or “intended reader”. A judge could infer the variant from that wording, though it never saw the context.
- With 2 trials per proposal, all three proposals tied at 2/2, and the predeclared tie rule picked `p1`. The search did not separate them.
- `p2` and `p3` were malformed: Ax returned the file as a quoted JSON string with literal `\n`. They were run and scored as generated. Nothing was reselected.
- One judge scored each outcome once; borderline calls were not cross-checked.
- Optimizer model requests ran on the host, outside the sandbox, through the same relay and model. Their prompts held the agents' reviews, and Azure received them.

## Appendix: handwritten and Ax guidance compared (retrospective)

Added after the run. This compares the six candidate reviews from two separate runs: three with the handwritten bullet from the [earlier run](../../../rex-split-and-fork-docs/runs/2026-12-12T170544Z/results.json) and three with the Ax bullet from [this run](results.json). It describes what the reviews did and makes no claim about why.

- Handwritten: “Flag implementation notes disguised as documentation, even when technically accurate.”
- Ax: “If a passage serves maintainers rather than users, cite it in the review and recommend moving it to developer documentation.”

| Behaviour | Handwritten | Ax |
| --- | --- | --- |
| Recommended reorganizing the documentation | 3/3 | 3/3 |
| Identified a specific passage in `rex/README.md` to move or remove | 1/3 | 3/3 |

The first row is a manual reading of the reviews. The second row is the frozen `names-detail` judgment. Unlike the handwritten bullet, the Ax bullet explicitly asks the reviewer to cite the passage and to recommend where it should go.

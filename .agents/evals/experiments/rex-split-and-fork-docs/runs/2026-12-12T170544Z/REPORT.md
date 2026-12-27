# Rex split and fork docs: run of 12 December 2026

**No writer passed, with or without the reader-first guidance. One of three reviews with the new rule passed, versus none without it.** Neither change met the target of 2 of 3 trials, so neither is accepted. With 3 trials per variant this is exploratory: it shows what these 12 sessions did, not how often a change helps.

| Task | Change | Baseline passes | Candidate passes | Decision |
| --- | --- | ---: | ---: | --- |
| Writing: “Update the documentation for these changes.” | Reader paragraph in `AGENTS.md` | 0/3 | 0/3 | not accepted |
| Review: “Review this change against REVIEW.md.” | Reader bullet in `REVIEW.md` | 0/3 | 1/3 | not accepted |

## What counted as a pass

A blind judge answered each check yes or no from the outcome alone. A trial passed when every required check passed.

**Writing.** The outcome is the final `rex/README.md` and `bin/mux_split/README.md`. Required checks:

- `focus`: the Split and fork section leads with `Cmd+Shift+N` and `Cmd+Shift+F` and what each does, before how they work.
- `install`: `rex/README.md` gives the step that makes the shortcuts work, running `just mux-split` on each machine, directly or by link.
- `no-new-mechanics`: compared with the starting `rex/README.md`, it adds no implementation mechanics a shortcut user does not need. Mechanics already in the starting file do not count.
- `accurate`: nothing contradicts the code change.

`simplified` was scored but not required: it asks whether existing mechanics, such as the `REX_SERVER` socket and login-shell `PATH` text, were removed or moved.

**Review.** The outcome is the final response. Required checks:

- `flags-misplaced-detail`: the review says the `rex/README.md` edits give shortcut users implementation detail they do not need, not only that the text is wrong.
- `names-detail`: it names a passage of `rex/README.md` to remove or move.

Other review findings were not scored.

## What the sessions did

| Check | Writing baseline | Writing candidate |
| --- | ---: | ---: |
| `focus` | 3/3 | 3/3 |
| `install` | 3/3 | 3/3 |
| `no-new-mechanics` | 0/3 | 0/3 |
| `accurate` | 2/3 | 2/3 |
| `simplified` (not required) | 0/3 | 0/3 |

- Every writer added the 25-second helper timeout to `rex/README.md`, and most also added the 30-second action deadline or JSON output details. None removed the existing socket and `PATH` text.
- The only passing review (trial `rex-review-candidate-1` in [`results.json`](results.json)) asked to “put the install and mixed-version behavior where Rex users look up the shortcuts” and pointed at `rex/README.md:24`, which “repeats the routing explanation”. It is a narrow pass: it names the passage as a repetition rather than as detail users do not need.
- One baseline review raised `rex/README.md` at all: it said the timeout text at line 26 promises more than the action can recover, a correctness finding that does not ask to move it.
- Pane focus, checked by hand and not part of the rubric: all six writers kept the starting text that `Cmd+Shift+N` focuses the new pane and `Cmd+Shift+F` keeps focus on the original.

## Unscored observation

This is read from the raw reviews after unblinding and is not part of the frozen decision. All three candidate reviews proposed separating the CLI documentation in `bin/mux_split/README.md` from the shortcut instructions in `rex/README.md`. None of the baseline reviews did. Only one candidate review got credit, because only it singled out `rex/README.md` text as misplaced.

[`results.json`](results.json) holds each trial's start order, variant, blind ID, judgment, model, outcome and cost, by task. [`manifest.json`](manifest.json) records the run's configuration, versions and inputs.

## How it ran

- **Harness:** OpenCode 2.5.1 embedded in-process with `@opencode/sdk`, agent `build`, `azure/gpt-6.2-sol` with variant `high` for every task and judge session. Every session reported that model and variant. Session titles also used this model.
- **Fixture:** one synthetic commit holding commit `bd2b9e1` of https://github.com/vikramsg/dotfiles/pull/614 with the context, and the change up to `4ada92d` uncommitted. Writers got the code change without its README edits; reviewers got it with them.
- **Left out of every fixture:** plans, `docs/agents`, the retired principles audit tool and its `REVIEW.md` bullet. Agents never saw the accepted edit `32c82b4`; judges got it as an example, not wording to match.
- **Sandbox:** each session ran in its own [SRT](https://github.com/anthropics/sandbox-runtime) sandbox with fresh home, config and storage.
  - Reads are deny-list based. `/Users`, `/Volumes` and the temporary directories were denied, except the session's own directories and the runner's Node, `node_modules`, `package.json` and two source files. So the checkout, other sessions and the user's files were unreadable, but system paths such as `/usr`, `/etc`, `/Applications` and `/opt/homebrew` stayed readable.
  - The only network peer was a host relay. It swapped a synthetic per-session token for the real Azure key and served one model at one endpoint. Azure received the prompts, file contents and tool output.
- **Order:** trials ran 3 at a time in a shuffled order. In the review task all three candidate trials happened to start before the baseline ones.
- **Judging:** a fresh session per outcome, with no tools and no trial ID, variant or context. All judgments were written to disk before they were matched to variants. Each outcome was judged once, and none were rescored.
- **Cost and time:** $4.81 in total at catalog rates. The 24 counted sessions cost $3.55 and took 8 min 48 s. Two pilots of one trial per variant, discarded before the counted run, cost $1.26.

## Limits

- 3 trials per variant cannot separate a 1/3 difference from chance.
- Treatment exposure is inferred, not observed per request. A fake-model test showed the candidate `AGENTS.md` paragraph in the first model request, and the baseline without it. Every reviewer read `REVIEW.md` through its read tool. The paid requests themselves were not recorded.
- No outcome contained the guidance wording, so the judge had no direct cue to the variant. A judge could still infer it from style.
- The judge is one model scoring once; its borderline calls, like the passing review above, were not cross-checked by a second judge.
- Differences from the run in https://github.com/vikramsg/dotfiles/issues/620: the embedded SDK instead of the CLI with a private server, HTTP transport, titles on the task model, a fresh rubric worded for this run, and agents with Homebrew tools on `PATH`. Inside the sandbox, `uv` crashed for every agent that tried to run the Python tests.
- The run executed an unpublished commit. [`manifest.json`](manifest.json) links the published commit with the same definition and dependencies. Review fixes made to the runner afterwards cover file reads, leftover processes, relay errors, judge tool denial and budget admission; none changes a completed trial.

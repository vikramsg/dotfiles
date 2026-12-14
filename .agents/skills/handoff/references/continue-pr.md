# Continue an existing PR

The worker adds work to PR `<n>` on the PR's head branch `<b>`: a follow-up, answers to review comments, a merge conflict or a rebase. It pushes to `<b>` and never opens a new PR.

## Brief

The brief adds:

- what to address, and where it comes from:
    - the PR body and conversation: `gh pr view <n> --comments`
    - the inline review comments: `gh api repos/{owner}/{repo}/pulls/<n>/comments`
    - failing checks: `gh pr checks <n>`
    - merge conflicts with the base
- an earlier commit to follow as a pattern, if there is one
- the design checkpoint, unless the work is trivial or mechanical: before editing, write to `.agents/plans/<b>.md` what it will change for each item, the files and the tests, send a summary with the path, and wait for the reply
- for a conflict or a rebase: rebase onto `origin/<base>`, where `<base>` is `gh pr view <n> --json baseRefName --jq .baseRefName`, after fetching it. Each conflict is resolved so that both sides' changes still hold, and afterwards the checks run again and the PR has no merge conflicts. When the PR is stacked on another PR, ask the user how to rebase before starting.
- the commit message
- to publish by pushing to `<b>`, never opening a new PR
- not to reply to or resolve review comments on GitHub unless the user asked

## Review the design

Read the design file, not only the summary. Reply with what must change, or approve it; the worker edits only after approval. Once you approve it, or the work skips the checkpoint, run `track <b> --stage implementing`.

## Review the diff

When the worker reports that it pushed, run `track <b> --pr <n> --stage in-review`. Review only what changed since the handoff started, from the commit at the end of the `from` that `open --pr` printed: each listed item is addressed and nothing else changed. Read every line of that diff, tests included, and send back defects and tests that only check trivial or standard-library behaviour or repeat another test. After a rebase, compare with `git range-diff`, read each resolved conflict, and `git show` each commit the old head lacks, which `range-diff` lists by title only.

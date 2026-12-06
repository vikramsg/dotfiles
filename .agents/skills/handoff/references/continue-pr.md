# Continue an existing PR

The worker adds work to PR `<n>` on the PR's head branch `<b>`: a follow-up, answers to review comments, a merge conflict or a rebase. It pushes to `<b>` and never opens a new PR.

## Brief

The brief adds:

- what to address, and where it comes from:
    - the PR body and conversation: `gh pr view <n> --comments`
    - the inline review comments: `gh api repos/{owner}/{repo}/pulls/<n>/comments`
    - failing checks: `gh pr checks <n>`
- an earlier commit to follow as a pattern, if there is one
- the design checkpoint, unless the work is trivial or mechanical: before editing, write to `.agents/plans/<b>.md` what it will change for each item, the files and the tests, send a summary with the path, and wait for the reply
- for a conflict or a rebase: rebase onto `origin/<base>`, where `<base>` is `gh pr view <n> --json baseRefName --jq .baseRefName`, after fetching it. Each conflict is resolved so that both sides' changes still hold, and the checks run again afterwards. When the PR is stacked on another PR, ask the user how to rebase before starting.
- the commit message
- to run the project's checks, any the user named, and independent review, then update the existing PR, and report the PR, the check results and anything it could not verify
- not to reply to or resolve review comments on GitHub unless the user asked

## Review the design

Read the design file, not only the summary. Reply with what must change, or approve it; the worker edits only after approval.

## Review the diff

Once the worker reports, review what changed since the handoff started: each item the brief listed is addressed and nothing else changed. Then confirm the checks passed on the PR's current head. The `from` that `open --pr` printed ends with the commit the PR's head was at when the worker started. After a rebase, compare the old and new revisions with `git range-diff` instead of a plain diff, read each hunk where a conflict was resolved, and read each commit the old head lacks with `git show`: `range-diff` lists it by title only.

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
- which checks to run: those the instructions of the repository and of each package the work touches name, such as `AGENTS.md` and a `bin/<tool>/justfile`, and to say what it could not verify
- the commit message
- to commit, report the new commits, the results of the checks and the commit they ran on, and not push until told
- once told to push: `git push`, or `git push --force-with-lease` after a rebase, and report when `gh pr checks <n>` passes or a check fails
- not to reply to or resolve review comments on GitHub unless the user asked

## Review the design

Read the design file, not only the summary. Reply with what must change, or approve it; the worker edits only after approval.

## Review the diff

Before telling the worker to push, read only the new work. `origin/<b>` is still the PR's head as pushed:

```sh
git -C <worktree> diff origin/<b>..HEAD                    # without a rebase
git -C <worktree> range-diff origin/<base> origin/<b> HEAD # after a rebase
```

- Each item the brief listed is addressed, and nothing else changed.
- After a rebase, read every hunk where a conflict was resolved. `range-diff` shows a commit the old head does not have only by its title, not its patch: read each such added commit with `git -C <worktree> show <commit>`.
- The commit the checks ran on is `git -C <worktree> rev-parse HEAD`, and `git -C <worktree> status` shows no edits outside it. Otherwise have the worker run the checks again.

After the push, confirm `gh pr checks <n>` passes before reporting the work to the user as done.

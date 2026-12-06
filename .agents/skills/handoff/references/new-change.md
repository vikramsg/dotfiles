# New change

The worker implements a change that has no PR yet, from scratch or from an issue, on a new branch started from origin's default branch. It ends with an open PR whose checks pass.

## Brief

The brief adds:

- the issue, if there is one
- an earlier commit or PR to follow as a pattern, if there is one
- the design checkpoint, unless the change is trivial or mechanical: before editing, write the design to `.agents/plans/<b>.md`, send a summary with the path, and wait for the reply. The design names the files to add or change and where each sits, such as in the [custom tool layout](../../../../README.md#custom-tools), the functions and their data flow, each test and the behaviour it checks, how it will be verified without changing the live install, and what the change leaves out.
- the commit message
- to commit, run the project's checks and any the user named for the task, run independent review and handle its findings, then push the branch and open the PR in this repository with `gh pr create` against the default branch, never a PR in another repository, with a Conventional Commits title, `type(scope): summary` or `type: summary`. Follow-up commits on the branch, such as one adding the PR's URL to a file, need no new approval.
- to report the PR's URL, its head commit, the commit the checks ran on and what passed, failed or could not be verified, such as behaviour that only shows after install or on the other machine, and what it did with each review finding, once `gh pr checks <n>` passes on that head or a check fails

## Review the design

Read the design file, not only the summary. Reply with what must change, or approve it; the worker edits only after approval.

## Review the diff

Once the worker reports the PR, read its commits:

```sh
git -C <worktree> fetch origin <default branch>
git -C <worktree> log --oneline origin/<default branch>..HEAD
git -C <worktree> diff origin/<default branch>...HEAD
```

- The diff does what the approved design, or the brief for a change without one, says and nothing else. Send back anything outside the design that the worker has not explained.
- The commit the checks ran on is `git -C <worktree> rev-parse HEAD`, it is the PR's head, `gh pr view <n> --json headRefOid --jq .headRefOid`, and `git -C <worktree> status` shows no edits outside it. Otherwise have the worker push and run the checks again.

Confirm `gh pr checks <n>` passes on that head before reporting the PR to the user as done.

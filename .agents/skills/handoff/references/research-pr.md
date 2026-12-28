# Research an existing PR

The worker reads, reviews or investigates PR `<n>` and reports what it found, without changing the PR. Its worktree is on the PR's head branch.

## Brief

The brief adds:

- that the work is read-only: no edits to tracked files, no commits, pushes or PRs, and no GitHub comments or reviews
- what to read:
    - the PR body and conversation: `gh pr view <n> --comments`
    - the inline review comments: `gh api repos/{owner}/{repo}/pulls/<n>/comments`
    - the linked issue
    - the change: `git fetch origin <base>` then `git diff origin/<base>...HEAD`, where `<base>` is `gh pr view <n> --json baseRefName --jq .baseRefName`. The fetch matters for a PR stacked on another, whose base branch may be newer than the checkout's last fetch.
    - the code around the changes
    - the checks: `gh pr checks <n>`
- what the summary must cover, taken from the task
- that the summary cites `file:line` for every claim about the code and keeps what it confirmed apart from what it suspects

## Verify

Before reporting the summary to the user:

- Open the cited lines behind each main conclusion and confirm they say what the summary claims.
- Compare any claim about CI with `gh pr checks <pr>`, using the PR URL or `-R <owner>/<repo>` with the PR number for companion repositories.
- Mark which claims you checked, and give the path of the worker's notes.

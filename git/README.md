# Git Config

Git uses the [GitHub noreply identity](identity.personal) in repositories with an SSH or HTTPS remote under `github.com/vikramsg`. Other repositories use the private identity in `~/.config/git/identity.local`. Repository-local identity settings take precedence.

## Install

Create `~/.config/git/identity.local` from [the example](identity.local.example) and keep it outside the repository. If `~/.gitconfig` holds your private identity, move those values to `identity.local` and move the existing config out of the way before installing.

Run `just git` from this repo to install the symlinks. It refuses to overwrite regular files or redirect symlinks that point elsewhere.

Run `just git-doctor` to verify the setup without printing identity values.

## Push Behavior

Git tracks two separate branch names:

The local branch name, for example `dspy`.

The upstream branch configured for that local branch, for example `origin/cli-v2-v2`.

When those names differ, and with Git's default `push.default=simple`, plain `git push` refuses in that situation because Git assumes pushing a local branch to a differently named upstream branch may be accidental.

This config sets:

```ini
[push]
	default = current
```

That makes plain `git push` push the current local branch to a remote branch with the same name. For example, local `dspy` pushes to `origin/dspy`.

This setting only changes push behavior. It does not rewrite stale upstream tracking. If a branch still tracks the wrong upstream, `git status`, `git pull`, and ahead/behind counts can still mention the old upstream until that branch's upstream is corrected.

This config also sets:

```ini
[branch]
	autoSetupMerge = simple
```

That avoids automatically configuring an upstream when the remote branch name does not match the new local branch name.

# Zsh

Run `just zsh` to link the shell and prompt configuration, and the lsd config that sorts `ls` by time. If `~/.zshenv` already exists outside this repository, migrate its settings before linking it.

`.zshenv` exports `EDITOR=nvim` and `VISUAL=nvim` for interactive and non-interactive Zsh processes. Keep it POSIX-compatible and free of terminal output and interactive setup: the OS Login VM also sources it from Bash.

Run `just mise` to install tools pinned in `mise/config.toml`. `.zshenv` puts mise shims on `PATH` for SSH and non-interactive commands, while `.zshrc` activates mise for interactive shells. After installation, open a new shell or run `eval "$(~/.local/bin/mise activate zsh)"` in an existing Zsh shell.

## Local settings

Keep machine-specific aliases and interactive shell settings in `~/.zshrc.local`. This is a regular host-local file, not a repository file or symlink. The managed `.zshrc` sources it last, so local settings can override shared defaults. `just zsh` does not create, replace, or link it.

When migrating an unmanaged `~/.zshenv`, move its interactive settings into `~/.zshrc.local` and preserve the original as a backup before running `just zsh`. The linked `.zshenv` then supplies the shared editor variables on every Zsh startup.

New interactive shells load both files automatically. To refresh an existing interactive Zsh shell without reinitializing all plugins:

```zsh
source ~/.zshenv
if [[ -f "$HOME/.zshrc.local" ]]; then
    source "$HOME/.zshrc.local"
fi
```

This refreshes that shell and its future child processes, not an already-running GUI, server, or reviewr process. Do not save an old editor buffer for `~/.zshenv` after migration; reopen it to load the managed contents.

## Login shell

Use Zsh as the account's login shell so remote SSH commands, including herdr-core startup, inherit these settings. Setting herdr-core's `shell` only selects the shell inside its terminals; it does not change the account's login shell.

On Linux, check and change the account shell with:

```sh
getent passwd "$USER"
chsh -s /bin/zsh
```

New SSH connections use the new shell. Existing shells and herdr-core retain their environment. Restart herdr-core only when it is safe to end its terminal processes; detaching and reattaching does not refresh its environment.

## Google OS Login VM

Google OS Login manages the account shell outside `/etc/passwd`, so `chsh` cannot change it. A Google Workspace administrator can update the POSIX shell through the Directory API, but that account-wide change may affect other VMs.

Bash therefore stays the VM account shell. `just zsh` adds this hook to the top of an existing `~/.bashrc`, before its non-interactive early return:

```sh
. "$HOME/.zshenv"
```

Bash reads `.bashrc` for SSH remote commands. The hook makes remote herdr-core startup inherit the same `PATH` (including mise shims) and editor exports without loading interactive Zsh plugins. The rest of `.bashrc` stays host-local; the recipe leaves the file alone when the hook line is already present anywhere in it, so check that an existing hook sits before the early return.

On vm-us, `just zsh` also adds a hook to the top of an existing `~/.profile` that hands interactive Bash logins to Zsh, so Rex terminals and `ssh vm-us` open Zsh. Commands run with `bash -c`, including Rex commands and `ssh vm-us <command>`, stay in Bash, and so does a non-login `bash`. On every other host the recipe skips the hook. To get a Bash shell on vm-us, for example when Zsh startup is broken, run `ssh -t vm-us bash`.

Processes launched directly by a service manager do not read `.zshenv`; set their editor environment in the service configuration if they need an editor.

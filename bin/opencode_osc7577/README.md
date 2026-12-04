# opencode-osc7577

> **Temporary.** Deprecated as soon as the installed OpenCode reports OSC 7577 itself ([anomalyco/opencode#66586](https://github.com/anomalyco/opencode/pull/66586)). Then remove it: see [Removing](#removing).

Lets herdr-core reopen the OpenCode session a terminal had open after a reboot, a crash or a core stop. OpenCode tells the terminal how to resume it through [OSC 7577, the Program Resume Protocol](https://www.superlogical.com/rex/docs/build/program-resume); herdr-core 0.1.23 and later run that command again in kept terminals. OpenCode 2.4.4 doesn't send the report, so this package does.

## Use

Start OpenCode as `opencode`, as usual. The wrapper is installed as `opencode` in `~/.local/share/opencode-osc7577/bin`, which [`zsh/.zshenv`](../../zsh/.zshenv) puts first on PATH, so every launcher that starts OpenCode by name goes through it: typed commands, the Herdr app's keys and New worktree, `opencode-split`, and herdr-core's resume.

Later startup files put `~/.local/bin`, which holds the real `opencode`, back in front, so two more places put the wrapper's folder first again:

- The end of `~/.profile` and `~/.zprofile`, a line `just opencode` adds to each that exists. herdr-core takes the environment of the commands it starts from a non-interactive login of the account shell, which reads one of these last: Bash on the OS Login VM reads `~/.profile`, zsh on the Mac reads `~/.zprofile`.
- The end of [`zsh/.zshrc`](../../zsh/.zshrc), for interactive zsh, which reads `.zshrc` after `~/.zprofile`.

A line that an installer later appends after these, such as one prepending `~/.local/bin`, puts the real `opencode` first again.

A running herdr-core core keeps the environment it captured when it started, so after `just opencode` on a machine, refresh each core's environment. Running programs stay alive. `env -i` gives a clean login shell, so this works from inside Herdr too:

```sh
env -i HOME="$HOME" USER="$USER" TERM="$TERM" "$SHELL" -l -c 'HC_SESSION=friday hc server restart --fresh'
```

Repeat it for each session in `~/.local/state/herdr-core/`. Until then, commands the core starts without a shell, such as Herdr's OpenCode keys, New worktree and `opencode-split`, get the real `opencode`.

When OpenCode exits, the plugin prints where the wrapper is and how to remove it, below OpenCode's own exit output (`Session`, `Continue`).

Only terminals herdr-core started after its update to 0.1.23 can resume: herdr-core gives each terminal a token when it starts it, and a report must be signed with it. herdr-core also resumes only kept terminals: the Herdr app's panes are, and `hc run` needs `--keep`.

## How it works

Two parts, because OpenCode copies its whole environment into every command an agent runs. A token left in OpenCode's environment would reach agents, and an `env` would put it in a transcript.

1. The wrapper, [`bin/opencode`](bin/opencode), takes `OSC7577_TOKEN` out of the environment and puts it on file descriptor 3, then `exec`s the real `opencode`: the next one on PATH that isn't the wrapper. OpenCode's child processes, such as a server it starts, don't inherit the descriptor. `OPENCODE_OSC7577_FD=3:<pid>` tells the plugin where to look; the pid keeps an OpenCode that only inherited the variable, such as one an agent starts, from reading a descriptor that isn't the token.
2. The TUI plugin, [`plugin/tui.js`](plugin/tui.js), reads the descriptor once and closes it. It follows the session on screen and writes signed reports to the terminal.

| TUI | Report |
| --- | --- |
| Shows a session, working or idle | `opencode --session <id>` in the session's folder, plus `--auto`, `--standalone` or `--server <url>` if OpenCode was started with them. With `--server`, in the folder OpenCode was started in, since the session's folder is on the server's machine |
| Shows another session | Replaced |
| Shows no session (home), or the session's folder isn't known yet | Cleared |
| The user quits (exit 0) | Cleared |
| The plugin is turned off in OpenCode's Plugins dialog | Cleared |
| SIGHUP, SIGTERM, a crash | Not cleared: when the terminal is going down, herdr-core needs it |
| Started with `--server` and a password in the environment | None: the resumed OpenCode would start without the password |

A command the protocol can't carry, such as a folder with a newline, is reported as a clear, so the terminal doesn't resume an older one. Reports are written to `/dev/tty` once OpenTUI has finished a frame, so they don't land inside one of its escape sequences.

The plugin is registered in [`opencode/cli.json`](../../opencode/cli.json) as `./opencode-osc7577`, which `just opencode` links to `plugin/` in `~/.config/opencode`. It isn't under the config's `plugins/` folder: the OpenCode server scans that too and fails on a plugin with only a TUI part.

## When it does nothing

- **OpenCode started without the wrapper**, by the real binary's full path, in a terminal that has a token: the token is already in OpenCode's environment, so the plugin reports nothing.
- **No token**: a terminal from before the herdr-core update, or a terminal outside herdr-core. Nothing is shown.

## Test

```sh
just --justfile bin/opencode_osc7577/justfile test
```

The tests check reports against the spec's example reports, which flags the resume command keeps, the token handover, and the wrapper with a stand-in `opencode`.

## Removing

Once the installed OpenCode reports OSC 7577 itself, `just opencode-osc7577-cleanup` prints every step: the check to make first, what to delete in the repository, and what to remove on each machine, with which of those this machine still has. It changes nothing.

Resume commands this version saves say `opencode --session <id>`, so they keep working once the wrapper is gone. Commands the first version saved say `opencode-osc7577`; the cleanup lists the terminals that still have one, which must reopen before it is removed.

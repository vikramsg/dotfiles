# opencode-osc7577

> **Temporary.** Deprecated as soon as the installed OpenCode reports OSC 7577 itself ([anomalyco/opencode#66586](https://github.com/anomalyco/opencode/pull/66586)). Then remove it: see [Removing](#removing).

Lets herdr-core reopen the OpenCode session a terminal had open after a reboot, a crash or a core stop. OpenCode tells the terminal how to resume it through [OSC 7577, the Program Resume Protocol](https://www.superlogical.com/rex/docs/build/program-resume); herdr-core 0.1.23 and later run that command again in kept terminals. OpenCode 2.4.4 doesn't send the report, so this package does.

## Use

Start OpenCode as `opencode-osc7577`, with OpenCode's own arguments. In zsh, `opencode` and `opencode2` are aliases for it ([`zsh/.zshrc`](../../zsh/.zshrc)), and the Herdr app's New worktree starts it.

Only terminals herdr-core started after its update to 0.1.23 can resume: herdr-core gives each terminal a token when it starts it, and a report must be signed with it. herdr-core also resumes only kept terminals: the Herdr app's panes are, and `hc run` needs `--keep`.

## How it works

Two parts, because OpenCode copies its whole environment into every command an agent runs. A token left in OpenCode's environment would reach agents, and an `env` would put it in a transcript.

1. The wrapper, `opencode-osc7577`, takes `OSC7577_TOKEN` out of the environment and puts it on file descriptor 3, then `exec`s `opencode`. `OPENCODE_OSC7577_FD=3:<pid>` tells the plugin where to look; the pid keeps an OpenCode that only inherited the variable, such as one an agent starts, from reading a descriptor that isn't the token.
2. The TUI plugin, [`plugin/tui.js`](plugin/tui.js), reads the descriptor once and closes it. It follows the session on screen and writes signed reports to the terminal.

| TUI | Report |
| --- | --- |
| Shows a session, working or idle | `opencode-osc7577 --session <id>` in the session's folder, plus `--auto`, `--standalone` or `--server <url>` if OpenCode was started with them. With `--server`, in the folder OpenCode was started in, since the session's folder is on the server's machine |
| Shows another session | Replaced |
| Shows no session (home), or the session's folder isn't known yet | Cleared |
| The user quits (exit 0) | Cleared |
| The plugin is turned off in OpenCode's Plugins dialog | Cleared |
| SIGHUP, SIGTERM, a crash | Not cleared: when the terminal is going down, herdr-core needs it |
| Started with `--server` and a password in the environment | None: the resumed OpenCode would start without the password |

A command the protocol can't carry, such as a folder with a newline, is reported as a clear, so the terminal doesn't resume an older one. Reports are written to `/dev/tty` once OpenTUI has finished a frame, so they don't land inside one of its escape sequences.

The plugin is registered in [`opencode/cli.json`](../../opencode/cli.json) as `./opencode-osc7577`, which `just opencode` links to `plugin/` in `~/.config/opencode`. It isn't under the config's `plugins/` folder: the OpenCode server scans that too and fails on a plugin with only a TUI part.

## When it does nothing

- **OpenCode started without the wrapper** in a terminal that has a token: the token is already in OpenCode's environment. The plugin shows a toast, "Resume after restart is off", and reports nothing. The global `herdr` skill's worktree script starts `opencode2` directly, so its spaces are like this.
- **No token**: a terminal from before the herdr-core update, or a terminal outside herdr-core. Nothing is shown.

## Test

```sh
just --justfile bin/opencode_osc7577/justfile test
```

The tests check reports against the spec's example reports, which flags the resume command keeps, the token handover, and the wrapper with a stand-in `opencode`.

## Removing

Once the installed OpenCode reports OSC 7577 itself:

1. Check that it reports an idle session switch and clears on quit: herdr-core keeps the record in `~/.local/state/herdr-core/<session>/terminals.json` under `resume`.
2. Delete `bin/opencode_osc7577/`, the `./opencode-osc7577` entry in `opencode/cli.json`, its line in the root `justfile`'s `opencode` recipe, and the two aliases in `zsh/.zshrc`.
3. Put `opencode` back in `herdr-app/mods/worktree-new/main.js` and the `herdr-app/README.md` line that names it.
4. On each machine, remove `~/.local/bin/opencode-osc7577` and `~/.config/opencode/opencode-osc7577`.

Terminals whose record names `opencode-osc7577` would fail to resume once it's gone; the next report from the new OpenCode replaces it.

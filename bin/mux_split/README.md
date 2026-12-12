# mux-split

The command behind **New Split** (`Cmd+Shift+N`) and **Fork Session** (`Cmd+Shift+F`) in Rex and Herdr. It reads what the focused pane shows, on the pane's machine, and opens a pane immediately right of it: in Rex itself, in Herdr through the app's mods.

```sh
just mux-split                                    # install or upgrade ~/.local/bin/mux-split
just --justfile bin/mux_split/justfile test
```

The install is a copy, not editable: pulling or editing this checkout does not change the installed command, so run the install again after updating it. Install it on every machine whose panes the keys act on; `just agy`, `just rex` and `just herdr-app` run the same install.

## What the keys do

What a pane shows is decided from its foreground process and the OSC 7577 report it owns (see [Which report counts](#which-report-counts)). OpenCode and agy are the only apps the keys know.

| The pane shows | `Cmd+Shift+N` (new) | `Cmd+Shift+F` (fork) |
| --- | --- | --- |
| OpenCode with a reported session | A new `opencode` in the reported directory, keeping `--auto` and `--server <url>`; the new pane takes the focus | Forks the whole session shown, including after a switch inside OpenCode, and opens `opencode --session <fork>` with the same flags in the fork's directory, or with `--server`, in the reported directory, since the server's directories may be on another machine; the focus stays |
| `opencode --standalone` with a reported session | A new `opencode --standalone`, with its other flags, in the reported directory; focused | Refused: the standalone server is private, so the session cannot be forked |
| agy with a reported conversation | A new `agy` in the reported directory, keeping `--model`, `--effort`, `--mode`, `--agent`, `--add-dir`, `--project`, `--sandbox`, `--dangerously-skip-permissions`, `--remote-agent` and `--remote-control` as spelled; focused | Refused: agy does not support forking conversations |
| OpenCode or agy without a reported session, such as OpenCode's Home, `/clear`, OpenCode Mini, an OpenCode `--server` whose password is in the environment, or agy before its first message | A bare `opencode` or `agy` in the foreground's directory; focused | Refused: the app has no active session to fork. The launch command's session and stale reports are never used |
| A shell or any other program, including a pane with a stale report left by an app that exited and a program other than OpenCode or agy that reports for itself | A shell in the foreground's directory; when that cannot be read, Rex's default directory or, in Herdr, the focused pane's; focused | Refused, naming the foreground program |
| A report from OpenCode or agy with an argument the keys do not know, a missing or repeated session, or a flag without its value; more than one live report; nothing running; a Rex anchor that is not a placed terminal | Fails with an error | Fails with an error |

- A refusal, or an error while reading the pane and checking what it shows, happens before anything is created: no fork, no pane, no message.
- A fork that fails after OpenCode created it prints `Forked OpenCode session: <id>` first, or `{"forked": "<id>"}` in a [Rex `--json` run](#rex), so it can still be opened; mux-split does not delete it or retry.
- The new program is started by name, through the pane machine's login shell, so `opencode` and `agy` resolve to their [osc7577 wrappers](../osc7577/README.md) and report their sessions in turn.
- agy reports only under the osc7577 wrapper. An agy started any other way, such as through mise's shim when that comes first on `PATH`, is always "without a reported session".

## Which report counts

A report counts only while the program that sent it runs the pane's foreground job:

- OpenCode reports from its own process, which is the foreground.
- agy's wrapper reports for agy. Both Rex and Herdr name the wrapper as the foreground, since it leads agy's job.
- In Rex, the owner may also be an ancestor of the foreground. In Herdr, the foreground may be a process the owner runs under, such as `zsh -lc 'opencode; :'`, but not the terminal's own shell.

A report left behind by a program that crashed or was killed, or by one suspended with `Ctrl-Z`, does not count once a shell or another program is in front. Rex's detected launch commands and the record its restart policy chose never count.

## Rex

`mux-split new|fork --rex-block <block-id> --rex-session <session-id>` acts on that block. It reads the block's `process` and `program_resume_records` and splits with `rex split`; a forked block stays open after OpenCode exits. Rex's actions, in [`rex/mux_split.lua`](../../rex/mux_split.lua), capture both IDs from the focused pane and run `mux-split --json` with `rex.exec.session` in the pane's session, on the session's machine. They set `REX_SERVER` to the owning server's primary Unix socket, including a profile's, over whatever the login files set; mux-split checks that server owns the captured block and pins its endpoint for every read and placement. [Split and fork](../../rex/README.md#split-and-fork) lists the Rex versions the keys need.

With `--json`, a Rex run prints one JSON object per line on stdout:

- `{"forked": "<id>"}` as soon as OpenCode has made the fork;
- then the placement, `{"new": <block>, "anchor": <block>, "where": "<session> / <tab>"}`, or `{"error": "<message>"}` with exit status 1.

Rex returns stdout and stderr as one stream, and the action shows the error first and the fork after it. A line that is not one of these objects, such as the shell's `command not found` or a traceback, is shown as text. The actions pass `--json`, so after updating this checkout run `just mux-split` on every machine whose panes the keys act on; [Split and fork](../../rex/README.md#split-and-fork) says what an older `mux-split` still reports.

The Lua checks for the actions are in [`rex/tests/mux_split.lua`](../../rex/tests/mux_split.lua), run by `just --justfile rex/justfile test`; the tests here run against fake commands.

## Herdr

`mux-split new|fork --terminal <id> --json` reads Herdr terminal `<id>` on this machine, such as `t3`, and prints what to open as one JSON line, `{"cwd": <directory or null>, "argv": [<program and flags>]}`. The Herdr app's `mux-split-new` and `mux-split-fork` mods run it for the focused pane, on the pane's machine, and open that right of the pane with `terminal.open`.

- The report is read from herdr-core's state file, `$XDG_STATE_HOME/herdr-core/$HC_SESSION/terminals.json` (`~/.local/state` and `default` when unset). It is herdr-core's own format, not a public API: a herdr-core upgrade that changes it makes the keys fail with a validation error.
- An empty `argv` opens the machine's login shell, and a `null` `cwd` opens in the focused pane's directory.
- `fork` prints `Forked OpenCode session: <id>` first, then tells the fork which session and terminal it was forked from and to wait for instructions, then prints the JSON line. The fork is told before its pane exists, so it does not know its own terminal.

# mux-split

**New Split** (`Cmd+Shift+N`) and **Fork Session** (`Cmd+Shift+F`) in Rex and Herdr read what the focused pane shows, on the pane's machine, and open a pane immediately right of it: in Rex itself, in Herdr through the app's mods.

This directory is the Python implementation, `mux-split`. The keys run the Go implementation, [`mux-split-go`](../mux_split_go/README.md), which takes the same arguments and behaves as this README describes; install it with `just mux-split-go` on every machine whose panes the keys act on (`just agy`, `just rex` and `just herdr-app` run that install).

```sh
just mux-split                                    # install or upgrade ~/.local/bin/mux-split
just --justfile bin/mux_split/justfile test
```

The install is a copy, not editable: pulling or editing this checkout does not change the installed command, so run the install again after updating it.

## What the keys do

What a pane shows is decided from its foreground process and the OSC 7577 report it owns (see [Which report counts](#which-report-counts)). The keys know two apps: OpenCode, run as `opencode` or `opencode-native`, and agy. "OpenCode" below means either program; a new or forked pane runs the same program as the pane it comes from.

| The pane shows | `Cmd+Shift+N` (new) | `Cmd+Shift+F` (fork) |
| --- | --- | --- |
| OpenCode with a reported session | A new OpenCode in the reported directory, keeping the reported `--auto` and `--server <url>`; the new pane takes the focus | Forks the whole session shown, including after a switch inside OpenCode, and opens `opencode --session <fork>` or `opencode-native --session <fork>` with the same flags in the fork's directory, or with `--server`, in the reported directory, since the server's directories may be on another machine; the focus stays |
| OpenCode `--standalone` with a reported session | A new OpenCode `--standalone`, with its other flags, in the reported directory; focused | Refused: the standalone server is private, so the session cannot be forked |
| agy with a reported conversation | A new `agy` in the reported directory, keeping `--model`, `--effort`, `--mode`, `--agent`, `--add-dir`, `--project`, `--sandbox`, `--dangerously-skip-permissions`, `--remote-agent` and `--remote-control` as spelled; focused | Refused: agy does not support forking conversations |
| OpenCode whose report names no session, such as `opencode-native`'s Home | A new OpenCode with the reported flags in the reported directory; focused | Refused: the app has no active session to fork |
| OpenCode or agy without a report, such as `opencode`, which reports nothing, OpenCode Mini, an `opencode-native --server`, or agy before its first message | A bare `opencode`, `opencode-native` or `agy` in the foreground's directory; focused | Refused: the app has no active session to fork. The launch command's session and stale reports are never used |
| A shell or any other program, including a pane with a stale report left by an app that exited and a program other than OpenCode or agy that reports for itself | A shell in the foreground's directory; when that cannot be read, Rex's default directory or, in Herdr, the focused pane's; focused | Refused, naming the foreground program |
| A report from OpenCode or agy with an argument the keys do not know, a repeated session or `--server`, OpenCode's `--standalone` with `--server`, agy without a conversation, or a flag without its value; more than one live report; nothing running | Fails with an error | Fails with an error |

- A refusal, or an error while reading the pane and checking what it shows, happens before anything is created: no fork, no pane, no message.
- `opencode-native` reports neither `--auto`, which it leaves for the user to grant each time, nor any session under `--server`: a pane split or forked from it starts without `--auto`, and an `opencode-native --server` pane counts as one without a report.
- Both programs fork through `opencode api`, so `opencode` must be on `PATH` to fork from `opencode-native` too; they share OpenCode's local service.
- A fork that fails after OpenCode created it prints `Forked OpenCode session: <id>` first, or `{"forked": "<id>"}` in a [Rex `--json` run](#rex), so it can still be opened; mux-split does not delete it or retry.
- The new program is started by name, through the pane machine's login shell. `opencode-native` reports OSC 7577 itself, and `agy` resolves to its [osc7577 wrapper](../osc7577/README.md), so both report their sessions in turn. The login shell reads no `.zshrc`, so `opencode` there is not aliased to `opencode-native`: a copy of an `opencode` pane is again OpenCode without a report.
- agy reports only under the osc7577 wrapper. An agy started any other way, such as through mise's shim when that comes first on `PATH`, is always "without a reported session".

## Which report counts

A report counts only while the program that sent it runs the pane's foreground job:

- `opencode-native` reports from its own process, which is the foreground.
- agy's wrapper reports for agy. Both Rex and Herdr name the wrapper as the foreground, since it leads agy's job.
- In Rex, the owner may also be an ancestor of the foreground. In Herdr, the foreground may be a process the owner runs under, such as `zsh -lc 'opencode; :'`, but not the terminal's own shell.

A report left behind by a program that crashed or was killed, or by one suspended with `Ctrl-Z`, does not count once a shell or another program is in front. Rex's detected launch commands and the record its restart policy chose never count.

## Rex

The shortcuts are the **New Split** and **Fork Session** actions in [`rex/mux_split.lua`](../../rex/mux_split.lua). They run `mux-split-go` on the machine of the focused pane's session.

They need:

- Rex `1.0.2-preview.1` or later on the server that runs the action. For a pane on another machine, that is the Mac's server. An older server shows an error naming this version and starts nothing.
- The Rex CLI and the pane's running Rex server at stable `1.0.1`/API 31 or later, on the pane's machine.

If a fork fails after OpenCode made it, Rex's error shows the message first, then the fork's session ID; open it with `opencode --session <id>`. mux-split-go is stopped after 25 s so that the ID still shows. If Rex ends the action at its own 30 s limit first, the ID is lost.

`mux-split new|fork --rex-block <block-id>` acts on that block through the Rex server `REX_SERVER` names, which must be a Unix socket on this machine; the actions set it to the server that owns the pane. A forked block stays open after OpenCode exits. With `--json`, it prints one JSON object per line on stdout:

- `{"forked": "<id>"}` as soon as OpenCode has made the fork;
- then the placement, `{"new": <block>, "anchor": <block>}`, or `{"error": "<message>"}` with exit status 1.

The Lua checks for the actions are in [`rex/tests/mux_split.lua`](../../rex/tests/mux_split.lua), run by `just --justfile rex/justfile test`; the tests here run against fake commands.

## Herdr

`mux-split new|fork --terminal <id> --json` reads Herdr terminal `<id>` on this machine, such as `t3`, and prints what to open as one JSON line, `{"cwd": <directory or null>, "argv": [<program and flags>]}`. The Herdr app's `mux-split-new` and `mux-split-fork` mods run `mux-split-go` the same way for the focused pane, on the pane's machine, and open that right of the pane with `terminal.open`.

- The report is read from herdr-core's state file, `$XDG_STATE_HOME/herdr-core/$HC_SESSION/terminals.json` (`~/.local/state` and `default` when unset). It is herdr-core's own format, not a public API: a herdr-core upgrade that changes it makes the keys fail with a validation error.
- An empty `argv` opens the machine's login shell, and a `null` `cwd` opens in the focused pane's directory.
- `fork` prints `Forked OpenCode session: <id>` first, then tells the fork which session and terminal it was forked from and to wait for instructions, then prints the JSON line. The fork is told before its pane exists, so it does not know its own terminal.

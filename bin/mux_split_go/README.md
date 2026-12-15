# mux-split-go

**New Split** (`Cmd+Shift+N`) and **Fork Session** (`Cmd+Shift+F`) in Rex and Herdr read what the focused pane shows, on the pane's machine, and open a pane immediately right of it. Both keys run `mux-split-go`: in Rex through [`rex/mux_split.lua`](../../rex/mux_split.lua), in Herdr through the app's `mux-split-new` and `mux-split-fork` mods.

## What the keys do

What a pane shows is decided from its foreground process and the OSC 7577 report it owns (see [Which report counts](#which-report-counts)). The keys know two apps: `opencode-native` and agy.

| The pane shows | `Cmd+Shift+N` (new) | `Cmd+Shift+F` (fork) |
| --- | --- | --- |
| `opencode-native` with a reported session | A new `opencode-native` in the reported directory; the new pane takes the focus | Forks the whole session shown, including after a switch inside OpenCode, and opens `opencode-native --session <fork>` in the fork's directory; the focus stays |
| `opencode-native --standalone` with a reported session | A new `opencode-native --standalone` in the reported directory; focused | Refused: the standalone server is private, so the session cannot be forked |
| agy with a reported conversation | A new `agy` in the reported directory, keeping the persistent flags its report names, such as `--model` and `--effort`; focused | Refused: agy does not support forking conversations |
| `opencode-native` on its Home, whose report names no session | A new `opencode-native`, with `--standalone` if reported, in the reported directory; focused | Refused: the app has no active session to fork |
| `opencode-native` or agy without a report: OpenCode Mini, `opencode-native --server`, or agy before its first message | A bare `opencode-native` or `agy` in the foreground's directory; focused | Refused: the app has no active session to fork. The launch command's session and stale reports are never used |
| A shell or any other program, including a pane with a stale report left by an app that exited and a program other than `opencode-native` or agy that reports for itself | A shell in the foreground's directory; when that cannot be read, in Rex the directory of the block's first process, usually its shell, else Rex's default, and in Herdr the focused pane's; focused | Refused, naming the foreground program |
| A report from `opencode-native` or agy with an argument the keys do not know, a repeated session, agy without a conversation, or a flag without its value; more than one live report; nothing running | Fails with an error | Fails with an error |

- A refusal, or an error while reading the pane and checking what it shows, happens before anything is created: no fork, no pane, no message.
- An error never quotes a report's values, which may be a prompt or a secret.
- A fork goes through OpenCode's shared local service on the pane's machine, so the service must be running there.
- The fork is told which session and pane it was forked from, and to stop and wait for instructions.
- If a fork fails after mux-split-go has received its session ID, the error names that ID, so the fork can still be opened with `opencode-native --session <id>`. mux-split-go does not delete it or retry.
- agy reports only under its [osc7577 wrapper](../osc7577/README.md). An agy started any other way, such as through mise's shim when that comes first on `PATH`, is always "without a report".

## Which report counts

A report counts only while the program that sent it runs the pane's foreground job. A report left behind by a program that crashed or was killed, or by one suspended with `Ctrl-Z`, does not count once a shell or another program is in front, so a suspended session cannot be forked until it is resumed. Rex's detected launch commands and the record its restart policy chose never count.

## Rex

The shortcuts are the **New Split** and **Fork Session** actions in [`rex/mux_split.lua`](../../rex/mux_split.lua). The action reads the focused pane through the Rex server that owns it, runs `mux-split-go` on the machine of the pane's session to decide what to open, and opens that right of the pane: focused for New Split, and for Fork Session behind the pane and kept open after OpenCode exits.

They need:

- Rex `1.0.2-preview.1` or later on the server that runs the action. For a pane on another machine, that is the Mac's server. An older server shows an error naming this version and starts nothing.
- `mux-split-go` installed on the pane's machine, with `just mux-split-go`. That machine needs no Rex CLI.

If a fork fails after OpenCode made it, Rex's error shows the message first, then the fork's session ID. mux-split-go is stopped after 25 s so that the ID still shows. If Rex ends the action at its own 30 s limit first, the ID is lost.

`mux-split-go --rex-block` only serves the action, which passes it the block's state; it is not run by hand.

## Herdr

The [Herdr app README](../../herdr-app/README.md#mux-split-new-and-mux-split-fork) describes the keys' mods.

Reports are read from herdr-core's own state file, which is not a public API: a herdr-core upgrade that changes it makes the keys fail with a validation error.

## Install, build and test

Go comes from [mise](../../mise/config.toml). From the repository root:

```sh
just mux-split-go                                   # install or upgrade ~/.local/bin/mux-split-go
just --justfile bin/mux_split_go/justfile test      # go test -race and go vet
just --justfile bin/mux_split_go/justfile bench     # Go benchmarks of report parsing and the Rex fork against a local test server
just --justfile bin/mux_split_go/justfile build     # bin/mux_split_go/build/mux-split-go
```

The install is a copy, not a link to this checkout: rerun it after pulling or editing. Install it on every machine whose panes the keys act on; `just agy`, `just rex` and `just herdr-app` run the same install.

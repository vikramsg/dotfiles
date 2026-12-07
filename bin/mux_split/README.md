# mux-split

The command behind **New Split** (`Cmd+Shift+N`) and **Fork Session** (`Cmd+Shift+F`) in Rex and Herdr, and behind OpenCode's `/split`. It reads what the focused pane shows and opens a pane immediately right of it, on the pane's machine.

```sh
just mux-split                                    # install or upgrade ~/.local/bin/mux-split
just --justfile bin/mux_split/justfile test
```

The install is a copy, not editable: pulling or editing this checkout does not change the installed command, so run the install again after updating it. Install it on every machine whose panes the keys act on; `just opencode`, `just agy`, `just rex` and `just herdr-app` run the same install.

## What the keys do

What a pane shows is decided from its foreground process and the OSC 7577 report it owns (see [Which report counts](#which-report-counts)). OpenCode and agy are the only apps the keys know.

| The pane shows | `Cmd+Shift+N` (new) | `Cmd+Shift+F` (fork) |
| --- | --- | --- |
| OpenCode with a reported session | A new `opencode` in the reported directory, keeping `--auto` and `--server <url>`; the new pane takes the focus | Forks the whole session shown, including after a switch inside OpenCode, and opens `opencode --session <fork>` with the same flags in the fork's directory, or with `--server`, in the reported directory, since the server's directories may be on another machine; the focus stays |
| `opencode --standalone` with a reported session | A new `opencode --standalone`, with its other flags, in the reported directory; focused | Refused: the standalone server is private, so the session cannot be forked |
| agy with a reported conversation | A new `agy` in the reported directory, keeping `--model`, `--effort`, `--mode`, `--agent`, `--add-dir`, `--project`, `--sandbox`, `--dangerously-skip-permissions`, `--remote-agent` and `--remote-control` as spelled; focused | Forks the whole conversation with `agy acp` (see [Forking agy](#forking-agy)) and opens `agy <the same flags> --conversation <fork>` in the reported directory; the focus stays |
| agy with a reported conversation and `--remote-agent` on | As above | Refused: the conversation runs on a remote agent, and only conversations saved on the pane's machine are forked |
| OpenCode or agy without a reported session, such as OpenCode's Home, `/clear`, OpenCode Mini, an OpenCode `--server` whose password is in the environment, or agy before its first message | A bare `opencode` or `agy` in the foreground's directory; focused | Refused: the app has no active session to fork. The launch command's session and stale reports are never used |
| A shell or any other program, including a pane with a stale report left by an app that exited and a program other than OpenCode or agy that reports for itself | A shell in the foreground's directory, or the home directory when that cannot be read; focused | Refused, naming the foreground program |
| A report from OpenCode or agy with an argument the keys do not know, a missing or repeated session, or a flag without its value; more than one live report; nothing running; a Rex anchor that is not a placed terminal | Fails with an error | Fails with an error |

- A refusal or error happens before anything is created: no fork, no pane, no message.
- A fork that fails after OpenCode or agy created it prints `Forked OpenCode session: <id>` or `Forked agy conversation: <id>` first, so it can still be opened; mux-split does not delete it or retry.
- An OpenCode fork is told, as a message, where it came from and to wait. An agy fork is told nothing: any prompt to agy starts a model turn, so the fork opens idle.
- The new program is started by name, through the pane machine's login shell, so `opencode` and `agy` resolve to their [osc7577 wrappers](../osc7577/README.md) and report their sessions in turn.
- agy reports only under the osc7577 wrapper. An agy started any other way, such as through mise's shim when that comes first on `PATH`, is always "without a reported session".

## Forking agy

`agy acp` is agy's [Agent Client Protocol](https://agentclientprotocol.com) server. mux-split starts it in the reported directory, from the `agy` on the pane machine's `PATH`, and calls its `session/fork` method over stdin and stdout.

- `agy acp` must advertise `sessionCapabilities.fork` in its reply to `initialize`. Without it, the key is refused before anything is forked. agy 1.5.25 advertises it.
- The source conversation can stay open in its pane while it is forked.
- A conversation forked while its agent is mid-turn gets the prompt in flight without its answer. The source's turn keeps running undisturbed. To fork a finished turn, wait until the source pane is idle.
- `agy acp` cancels its pending work when its stdin closes, so mux-split keeps the process open until the fork's reply. It waits 30 seconds for each reply, then fails and stops the process.
- A conversation started with `--remote-agent` is refused, since it is not saved on the pane's machine.

## Which report counts

A report counts only while the program that sent it runs the pane's foreground job:

- OpenCode reports from its own process, which is the foreground.
- agy's wrapper reports for agy. Both Rex and Herdr name the wrapper as the foreground, since it leads agy's job.
- In Rex, the owner may also be an ancestor of the foreground. In Herdr, the foreground may be a process the owner runs under, such as `zsh -lc 'opencode; :'`, but not the terminal's own shell.

A report left behind by a program that crashed or was killed, or by one suspended with `Ctrl-Z`, does not count once a shell or another program is in front. Rex's detected launch commands and the record its restart policy chose never count.

## Rex

`mux-split new|fork --rex-block <block-id> --rex-session <session-id>` acts on that block. Rex's actions capture both IDs from the focused pane. For a remote pane, the Mac re-runs the action on the owning server, which runs `mux-split` on that machine. Profile calls keep that server's local runtime and pin its endpoint for every read and placement.

The CLI and the pane's running Rex server need stable `1.0.1`/API revision 31 or later. mux-split reads the block's `process` and `program_resume_records` and splits with `rex split`; a forked block stays open after OpenCode or agy exits.

The tests run against fake commands and a Lua/LuaJIT fixture for the actions in [`rex/keys.lua`](../../rex/keys.lua), including an isolated shell for argument and profile-environment handling. The Lua checks are skipped when neither interpreter is installed.

## Herdr

`mux-split new|fork --terminal <id>` acts on Herdr terminal `<id>` on this machine, such as `t3`. The Herdr app's `mux-split-new` and `mux-split-fork` mods run it for the focused pane, on the pane's machine.

- The report is read from herdr-core's state file, `$XDG_STATE_HOME/herdr-core/$HC_SESSION/terminals.json` (`~/.local/state` and `default` when unset). It is herdr-core's own format, not a public API: a herdr-core upgrade that changes it makes the keys fail with a validation error.
- The new terminal starts with `hc run --keep`, where no pane shows it, and then appears right of the pane through an edit of the app's layout document. A terminal the layout does not show is ended.
- `--json` prints the placement as one JSON line. Its `focus` field says whether the new pane should take the focus; the `mux-split-new` mod moves the focus once the app shows the pane, since mux-split itself cannot.

## /split

OpenCode's `/split` runs `mux-split split` in the session's shell. It forks the calling session before its `/split` message and opens the fork right of the pane OpenCode runs in, without moving the focus. See [`opencode/commands/README`](../../opencode/commands/README) for what the fork is told.

- It reads the `/split` text from the file OpenCode's config names for the session's directory (`commands/split.md`), or from `OPENCODE_SPLIT_COMMAND` when that is set, not from this repository.
- It finds the pane from the shell's environment: `REX_BLOCK` for Rex, `HC_TERMINAL_ID` for Herdr, and `TERM_PROGRAM=rex` picks Rex when both are set.
- `/split` runs it as `mux-split split` on its own; inside another command, or more than once in one step, it refuses.

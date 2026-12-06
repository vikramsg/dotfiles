# opencode-split

The command behind OpenCode's `/split` and **Fork OpenCode** (`Cmd+Shift+F`) in Herdr and Rex. It opens the fork immediately right of the source pane, without moving focus. `/split` forks before its command message; the shortcuts fork the full displayed session.

```sh
just --justfile bin/opencode_split/justfile install   # install or upgrade ~/.local/bin/opencode-split
just --justfile bin/opencode_split/justfile test
```

`just opencode` runs the same install. It is a copy, not editable: pulling or editing this checkout does not change the installed command, so run the install again after updating it. The command reads the `/split` text from the file OpenCode's config names for the session's directory (`commands/split.md`), or from `OPENCODE_SPLIT_COMMAND` when that is set, not from this repository.

## From a key

### Rex

`opencode-split --rex-block <block-id> --rex-session <session-id>` forks the session reported by the foreground OpenCode in that block. Rex's **Fork OpenCode** action captures both IDs from the focused pane. For a remote pane it dispatches the action to the owning server, then runs the helper on that machine. Profile calls keep that server's local runtime and pin its endpoint for reads and placement.

The CLI and running pane-owning Rex server need stable `1.0.1`/API revision 31 or later. The helper uses the native `program_resume_records` API:

- Only a program-reported record owned by the live foreground PID **and name** supplies identity. Detected launch commands, activity records and the restart policy's `chosen`/latest record are not substitutes.
- The raw report supplies the displayed session, including after an in-TUI switch, and an explicit `--server` connection when present. A `--standalone` report cannot identify its private server and is refused before a fork.
- Empty, stale, malformed or unsupported reports produce an error and create neither a fork nor a pane. Empty records do not prove that OpenCode is absent.
- A failure after the fork reports its ID. A failure after placement leaves the new pane open; the helper does not retry or delete the fork automatically.

The full TUI needs an OSC 7577 route reporter, such as the existing [opencode-osc7577 package](../opencode_osc7577/README.md). OpenCode Mini `v2.4.5` has a separate frontend and does not load that full-TUI plugin/router, so it publishes no usable route through this reporter. The shortcut refuses Mini's missing report rather than using its launch session.

The tests run against fake commands and a standalone Lua/LuaJIT action fixture, including an isolated shell for argument and profile-environment behavior. The Lua checks are skipped when neither interpreter is installed. They create no live Rex panes or OpenCode sessions.

### Herdr

`opencode-split --terminal <id>` forks all of the session OpenCode shows in Herdr terminal `<id>` on this machine, such as `t3`, and opens the fork right of that terminal's pane. The Herdr app's `Cmd+Shift+F` runs it for the focused pane, on the pane's machine (the `opencode-fork` mod in `herdr-app/mods/`).

- The session is the one OpenCode last reported to herdr-core through OSC 7577, so a session switched to inside OpenCode counts as soon as it shows.
- herdr-core keeps those reports in `$XDG_STATE_HOME/herdr-core/$HC_SESSION/terminals.json` (`~/.local/state` and `default` when unset). The file is herdr-core's own format, not a public API: a herdr-core upgrade that changes it makes `--terminal` fail with a validation error.
- A terminal started before herdr-core supported OSC 7577 has no reports. There the session is the one OpenCode was started on with `--session` or `-s`, even after a switch inside OpenCode.
- It fails, and forks nothing, when the terminal runs no OpenCode or OpenCode has no session open.

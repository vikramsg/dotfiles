# opencode-split

The command behind OpenCode's `/split` (`opencode/commands/split.md`; see `opencode/commands/README`) and the Herdr app's `Cmd+Shift+F`: it forks an OpenCode session into a Herdr or Rex pane to the right.

```sh
just --justfile bin/opencode_split/justfile install   # install or upgrade ~/.local/bin/opencode-split
just --justfile bin/opencode_split/justfile test
```

`just opencode` runs the same install. It is a copy, not editable: pulling or editing this checkout does not change the installed command, so run the install again after updating it. The command reads the `/split` text from the file OpenCode's config names for the session's directory (`commands/split.md`), or from `OPENCODE_SPLIT_COMMAND` when that is set, not from this repository.

## From a key

`opencode-split --terminal <id>` forks all of the session OpenCode shows in Herdr terminal `<id>` on this machine, such as `t3`, and opens the fork right of that terminal's pane. The Herdr app's `Cmd+Shift+F` runs it for the focused pane, on the pane's machine (the `opencode-fork` mod in `herdr-app/mods/`).

- The session is the one OpenCode last reported to herdr-core through OSC 7577, so a session switched to inside OpenCode counts as soon as it shows.
- herdr-core keeps those reports in `$XDG_STATE_HOME/herdr-core/$HC_SESSION/terminals.json` (`~/.local/state` and `default` when unset). The file is herdr-core's own format, not a public API: a herdr-core upgrade that changes it makes `--terminal` fail with a validation error.
- A terminal started before herdr-core supported OSC 7577 has no reports. There the session is the one OpenCode was started on with `--session` or `-s`, even after a switch inside OpenCode.
- It fails, and forks nothing, when the terminal runs no OpenCode or OpenCode has no session open.

# opencode-split

The command behind OpenCode's `/split` (`opencode/commands/split.md`; see `opencode/commands/README`): it forks the current session into a Herdr or Rex pane to the right.

```sh
just --justfile bin/opencode_split/justfile install   # install or upgrade ~/.local/bin/opencode-split
just --justfile bin/opencode_split/justfile test
```

`just opencode` runs the same install. It is a copy, not editable: pulling or editing this checkout does not change the installed command, so run the install again after updating it. The command reads the `/split` text from the file OpenCode's config names for the session's directory (`commands/split.md`), or from `OPENCODE_SPLIT_COMMAND` when that is set, not from this repository.

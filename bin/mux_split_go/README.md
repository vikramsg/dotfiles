# mux-split-go

The Go implementation of [mux-split](../mux_split/README.md), and the command Rex's and Herdr's **New Split** and **Fork Session** keys run: [`rex/mux_split.lua`](../../rex/mux_split.lua) and the Herdr app's `mux-split-new` and `mux-split-fork` mods.

It takes the same arguments and environment as `mux-split` and opens, forks and prints the same things for the same pane, so [mux-split's README](../mux_split/README.md) describes both. It differs in these ways:

- A report argument that is not a flag fails without being quoted, for OpenCode as well as agy, since it may be a prompt.
- Errors start with `mux-split-go:`, and some messages are worded differently, such as for a reply missing a field.
- A fork calls OpenCode's HTTP API itself, without the `opencode` CLI. For the shared local service it reads the URL and password from `$XDG_STATE_HOME/opencode/service.json` (`~/.local/state` when unset) on the pane's machine; a `--server` URL in the report is called directly, with any `user:password` in it sent as Basic auth.

## Rex

In Rex, mux-split-go neither reads the block nor places the split; [`rex/mux_split.lua`](../../rex/mux_split.lua) does both in the Rex server, so mux-split-go starts no `rex` command. This replaces the `REX_SERVER` and placement parts of [mux-split's Rex section](../mux_split/README.md#rex), and the pane's machine needs no Rex CLI.

`mux-split-go new|fork --rex-block <block-id>` reads the block's `program_resume_records` and `process` replies from `MUX_SPLIT_REX_PANE`, as `{"program_resume_records": <reply>, "process": <reply>}`. With `--json` it prints one JSON object per line on stdout:

- `{"forked": "<id>"}` as soon as OpenCode has made the fork;
- then the launch, `{"cwd": <directory or null>, "argv": [<program and flags>]}`, or `{"error": "<message>"}` with exit status 1.

The action opens the launch right of the pane: focused for New Split, and for Fork Session behind it and kept open after OpenCode exits.

## Install, build and test

Go comes from [mise](../../mise/config.toml). From the repository root:

```sh
just mux-split-go                                   # install or upgrade ~/.local/bin/mux-split-go
just --justfile bin/mux_split_go/justfile test      # go test -race and go vet
just --justfile bin/mux_split_go/justfile bench     # Go benchmarks of report parsing and the Rex fork against a local test server
just --justfile bin/mux_split_go/justfile build     # bin/mux_split_go/build/mux-split-go
```

The install is a copy, not a link to this checkout: rerun it after pulling or editing. Install it on every machine whose panes the keys act on; `just agy`, `just rex` and `just herdr-app` run the same install.

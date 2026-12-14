# mux-split-go

The Go implementation of [mux-split](../mux_split/README.md), and the command Rex's and Herdr's **New Split** and **Fork Session** keys run: [`rex/mux_split.lua`](../../rex/mux_split.lua) and the Herdr app's `mux-split-new` and `mux-split-fork` mods.

For Herdr it takes the same arguments and environment as `mux-split` and opens, forks and prints the same things for the same pane, so [mux-split's README](../mux_split/README.md) describes both, except for its Rex section, which [Rex](#rex) below replaces. It also differs in these ways:

- A report argument that is not a flag fails without being quoted, for OpenCode as well as agy, since it may be a prompt.
- Errors start with `mux-split-go:`, and some messages are worded differently, such as for a reply missing a field.
- A fork calls OpenCode's HTTP API itself; the `opencode` CLI is not needed. For the shared local service it reads the URL and password from `$XDG_STATE_HOME/opencode/service.json` (`~/.local/state` when unset) on the pane's machine, so OpenCode's service must be running there. A `--server` URL in the report is called at its root, with any `user:password` in it sent as Basic auth.

## Rex

The shortcuts are the **New Split** and **Fork Session** actions in [`rex/mux_split.lua`](../../rex/mux_split.lua). The action reads the focused pane through the Rex server that owns it, runs `mux-split-go` on the machine of the pane's session to decide what to open, and opens that right of the pane: focused for New Split, and for Fork Session behind the pane and kept open after OpenCode exits.

They need:

- Rex `1.0.2-preview.1` or later on the server that runs the action. For a pane on another machine, that is the Mac's server. An older server shows an error naming this version and starts nothing.
- `mux-split-go` installed on the pane's machine, with `just mux-split-go`. That machine needs no Rex CLI.

If a fork fails after OpenCode made it, Rex's error shows the message first, then the fork's session ID; open it with `opencode --session <id>`. mux-split-go is stopped after 25 s so that the ID still shows. If Rex ends the action at its own 30 s limit first, the ID is lost.

`mux-split-go --rex-block` only serves the action, which passes it the block's state; it is not run by hand.

## Install, build and test

Go comes from [mise](../../mise/config.toml). From the repository root:

```sh
just mux-split-go                                   # install or upgrade ~/.local/bin/mux-split-go
just --justfile bin/mux_split_go/justfile test      # go test -race and go vet
just --justfile bin/mux_split_go/justfile bench     # Go benchmarks of report parsing and the Rex fork against a local test server
just --justfile bin/mux_split_go/justfile build     # bin/mux_split_go/build/mux-split-go
```

The install is a copy, not a link to this checkout: rerun it after pulling or editing. Install it on every machine whose panes the keys act on; `just agy`, `just rex` and `just herdr-app` run the same install.

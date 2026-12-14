# mux-split-go

The Go implementation of [mux-split](../mux_split/README.md), and the command Rex's and Herdr's **New Split** and **Fork Session** keys run: [`rex/mux_split.lua`](../../rex/mux_split.lua) and the Herdr app's `mux-split-new` and `mux-split-fork` mods.

It takes the same arguments and environment as `mux-split` and opens, forks and prints the same things for the same pane, so [mux-split's README](../mux_split/README.md) describes both. It differs in these ways:

- A report argument that is not a flag fails without being quoted, for OpenCode as well as agy, since it may be a prompt.
- Errors start with `mux-split-go:`, and some messages are worded differently, such as for a bad `REX_SERVER` or a reply missing a field.

## Install, build and test

Go comes from [mise](../../mise/config.toml). From the repository root:

```sh
just mux-split-go                                   # install or upgrade ~/.local/bin/mux-split-go
just --justfile bin/mux_split_go/justfile test      # go test -race and go vet
just --justfile bin/mux_split_go/justfile bench     # Go benchmarks of report parsing and the Rex fork
just --justfile bin/mux_split_go/justfile build     # bin/mux_split_go/build/mux-split-go
```

The install is a copy, not a link to this checkout: rerun it after pulling or editing. Install it on every machine whose panes the keys act on; `just agy`, `just rex` and `just herdr-app` run the same install.

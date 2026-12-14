# mux-split-go

A Go implementation of [mux-split](../mux_split/README.md), built to compare speed with the Python tool. No key runs it: Rex's and Herdr's **New Split** and **Fork Session** keys still run `mux-split`.

For each kind of pane, it opens and forks the same things as `mux-split`; [What the keys do](../mux_split/README.md#what-the-keys-do) and [Which report counts](../mux_split/README.md#which-report-counts) hold for both. It differs in these ways:

- In Rex, it takes only the block, not the Rex session, and reads the server from `REX_SERVER`, which must be this machine's Rex server as a `unix:///` socket. It does not check the Rex version or that the block is a placed terminal.
- Its Rex placement JSON has `new` and `anchor` but no `where`, so `rex/mux_split.lua` cannot read it.
- A report argument that is not a flag fails without being quoted, for OpenCode as well as agy.
- Errors start with `mux-split-go:`.

## Build and test

Go comes from [mise](../../mise/config.toml). From the repository root:

```sh
just --justfile bin/mux_split_go/justfile test      # go test -race and go vet
just --justfile bin/mux_split_go/justfile bench     # Go benchmarks of report parsing and the Rex fork
just --justfile bin/mux_split_go/justfile build     # bin/mux_split_go/build/mux-split-go
just --justfile bin/mux_split_go/justfile install   # ~/.local/bin/mux-split-go
```

The install is a copy, not a link to this checkout: rerun it after pulling or editing. Install it on each machine whose panes it should read, like `mux-split`.

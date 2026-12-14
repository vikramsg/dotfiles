# mux-split-go

A Go implementation of [mux-split](../mux_split/README.md), built to compare speed with the Python tool. No key runs it: Rex's and Herdr's **New Split** and **Fork Session** keys still run `mux-split`.

It takes the same arguments and environment as `mux-split` and opens, forks and prints the same things for the same pane, so [mux-split's README](../mux_split/README.md) describes both. It differs in these ways:

- A report argument that is not a flag fails without being quoted, for OpenCode as well as agy, since it may be a prompt.
- Errors start with `mux-split-go:`, and some messages are worded differently, such as for a bad `REX_SERVER` or a reply missing a field.

## Build and test

Go comes from [mise](../../mise/config.toml). From the repository root:

```sh
just --justfile bin/mux_split_go/justfile test      # go test -race and go vet
just --justfile bin/mux_split_go/justfile bench     # Go benchmarks of report parsing and the Rex fork
just --justfile bin/mux_split_go/justfile build     # bin/mux_split_go/build/mux-split-go
just --justfile bin/mux_split_go/justfile install   # ~/.local/bin/mux-split-go
```

The install is a copy, not a link to this checkout: rerun it after pulling or editing. Install it on each machine whose panes it should read, like `mux-split`.

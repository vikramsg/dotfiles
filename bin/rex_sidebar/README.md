# rex-sidebar

The command behind [Rex's right sidebar](../../rex/README.md#right-sidebar). It runs on the session's machine, where it starts the sidebar Neovim, shows Leaf and rexdiff, and opens files in the editor.

```sh
just rex-sidebar                                    # install or upgrade ~/.local/bin/rex-sidebar
just --justfile bin/rex_sidebar/justfile test
just --justfile bin/rex_sidebar/justfile test-native <endpoint>   # disposable Rex server only
```

The install is a copy, not editable: run it again after updating this checkout. Install it on every machine whose panes the keys act on; `just rex` runs the same install. It needs `nvim`, `mise` and this repository's Neovim config on that machine.

`rex-sidebar --help` lists the commands. `edit` is the editor for Leaf and rexdiff; `open` targets the sidebar Neovim of a Rex block. If a sidebar was started outside `rex-sidebar` and cannot accept an open or tool request, quit that Neovim and press `Cmd+E`.

Rex runs `watch` in its own session. See [watcher setup](../../rex/README.md#sidebar-watcher) to start it on a server or pick up a changed watcher script. Neovim's side of the integration is in [`nvim/lua/config/rex_sidebar.lua`](../../nvim/lua/config/rex_sidebar.lua).

## Tests

- `test` runs the CLI and link handling tests in [tests](tests).
- `test-native <endpoint>` exercises real Rex tab closes, transfers and hyperlink clicks. Use a fresh disposable server running this checkout's Rex config, with the checkout's `rex-sidebar` and a Neovim that can load `config.rex_sidebar` on its `PATH`. The server and test need the same `XDG_STATE_HOME` (or the same default state directory). The test creates and removes its sessions, including the watcher.
- The Neovim module's checks are in [`nvim/tests/rex_sidebar_spec.lua`](../../nvim/tests/rex_sidebar_spec.lua), and the Rex actions' in [`rex/tests/sidebar.lua`](../../rex/tests/sidebar.lua).

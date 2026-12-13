# rex-sidebar

The command behind Rex's right sidebar keys (`Cmd+E`, `Cmd+G`, `Cmd+R`; see [Right sidebar](../../rex/README.md#right-sidebar)). It runs on the machine of the pane's session: it starts each tab's sidebar Neovim, shows Leaf and rexdiff in a float inside it, opens their files in that Neovim, and closes the hidden Neovims of closed tabs.

```sh
just rex-sidebar                                    # install or upgrade ~/.local/bin/rex-sidebar
just --justfile bin/rex_sidebar/justfile test
just --justfile bin/rex_sidebar/justfile test-native <endpoint>   # disposable Rex server only
```

The install is a copy, not editable: run it again after updating this checkout. Install it on every machine whose panes the keys act on; `just rex` runs the same install. It needs `nvim`, `mise` and this repository's Neovim config on that machine.

## Commands

| Command | Run by | What it does |
| --- | --- | --- |
| `rex-sidebar nvim` | The pane `Cmd+E` and the tool keys start | Runs `nvim --listen <socket>`, the socket named after `$REX_BLOCK` |
| `rex-sidebar tool [--toggle] BLOCK_ID leaf\|rexdiff` | The tool keys, in the session's hidden command terminal | Shows the tool's float in the Neovim of block `BLOCK_ID`, focused, starting the tool if needed. With `--toggle`, a float that has the cursor is hidden instead |
| `rex-sidebar edit [+LINE] PATH` | Leaf's and rexdiff's `e`, as `$EDITOR` and `$VISUAL` | Opens `PATH` at `LINE` in the Neovim of `$NVIM` and hides the tool's float; makes no Rex call |
| `rex-sidebar reap -S ENDPOINT -s SESSION` | The session's `sidebar:reaper` pane | Runs [reaper.lua](rex_sidebar/reaper.lua) with `rex do` on that server and session until the session ends |

- The socket is `${XDG_STATE_HOME:-~/.local/state}/rex-sidebar/<block uuid>.sock`. Neovim removes it when it exits. A sidebar Neovim started any other way has no socket, and the tool keys fail with "Neovim is not listening"; quit it and press `Cmd+E`.
- `tool` runs the tool binary that `mise which` names, and fails with "… is not installed on this machine" when there is none, before Neovim changes.
- The tool runs with `REX_BLOCK`, `REX_SESSION`, `HERDR_ENV`, `HERDR_PANE_ID`, `TMUX` and `TMUX_PANE` unset. Leaf and rexdiff open their editor in a new multiplexer pane when they see one of them; without them they run `$VISUAL` or `$EDITOR`, which `tool` sets to `rex-sidebar edit`.
- Neovim's side, the float and where `edit` opens a file, is [`nvim/lua/config/rex_sidebar.lua`](../../nvim/lua/config/rex_sidebar.lua). `tool` and `edit` fail with Neovim's error when that module is missing.

## Reaper

The reaper closes the session's detached `sidebar:nvim:<window_id>` blocks whose tab is in no session: once when it starts, and after a tab closes. A tab moved to another session keeps its ID, so its hidden Neovim stays. When a closed tab is found nowhere, the reaper looks again 1 s later before closing, in case the tab is still moving to another session.

The reaper runs in a hidden `sidebar:reaper` pane, one per session, which the first sidebar key in the session starts. If it fails at once, such as before `rex-sidebar` is installed, the pane closes and the next sidebar key starts another.

## Tests

- `test` runs the pytest suite in [tests](tests) against fake `mise` and `nvim` commands.
- `test-native <endpoint>` runs [tests/reaper_native.lua](tests/reaper_native.lua) on that server: it creates two sessions, runs the reaper in one and checks the start sweep, a closed tab, another open tab and a tab moved to the other session, then destroys both. Point it only at a disposable server.
- The Neovim module's checks are in [`nvim/tests/rex_sidebar_spec.lua`](../../nvim/tests/rex_sidebar_spec.lua), and the Rex actions' in [`rex/tests/sidebar.lua`](../../rex/tests/sidebar.lua).

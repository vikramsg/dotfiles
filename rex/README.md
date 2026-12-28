# Rex

`just rex` links this directory to `~/.config/rex`. Key bindings are listed at the top of [keys.lua](keys.lua). On macOS, relaunch running Rex.app instances to apply native app preferences.

## Terminal resume

[init.lua](init.lua) adds resume trust for `agy --conversation <uuid>` and `opencode-native` (with or without `--standalone`). See [osc7577](../bin/osc7577/README.md) and Rex's [resume rules](https://www.superlogical.com/rex/docs/customize/resume-rules).

```sh
REX_CONFIG="$PWD/rex/init.lua" rex config check
rex config reload
```

## Split and fork

| Shortcut | Action |
| --- | --- |
| `Cmd+Shift+N` | Open a fresh instance of the current agent or a shell to the right. |
| `Cmd+Shift+F` | Fork the current OpenCode session to the right, keeping focus on the original. |

Run `just mux-split-go` on each machine where you use these shortcuts. See [mux-split-go](../bin/mux_split_go/README.md) for supported apps and limitations.

## Right sidebars

Each tab can show Neovim and terminal-browser independently. When both are visible, the order is main panes, Neovim, then terminal-browser.

| Key | Action |
| --- | --- |
| `Cmd+E` | Show or hide this tab's Neovim. |
| `Shift+Cmd+B` | Show or hide this tab's [terminal-browser](https://terminal-browser.sh/). |
| `Cmd+G` | Open or toggle [Leaf](https://github.com/DeepanshuMishraa/leaf) (`leaf diff --branch`). Replaces **Find Next**. |
| `Cmd+R` | Open or toggle [rexdiff](https://github.com/rednafi/rexdiff). Replaces **Refresh Sessions**. |

Inside a Leaf or rexdiff float:

| Key | Action |
| --- | --- |
| `e` | Open the selected file and line in Neovim and hide the float. |
| `q` | Quit the tool and return to Neovim. |
| `Ctrl+W` or tool key | Hide the float without stopping the tool. |

- Hiding a sidebar keeps its process running, including Neovim's floats and the browser's tabs. Showing it restores its split ratio. Closing the tab also closes any hidden sidebars, and restarting the Rex server ends the running sidebar processes.
- Clicking a local file link opens it in the tab's sidebar Neovim (supports `:LINE`, `#L<line>`, and `file://` URLs).
- Requires Rex server `1.1.0-preview.4+`, `just rex`, and `just nvim` on each host, with `~/.local/bin` on the login shell's `PATH`.
- Run `terminal-browser setup` explicitly to install its agent skills or enable editor image support.
- On Linux, `just rex` installs the shared X11 clipboard service on `:99` when `Xvfb` is installed. Use `xclip` to read the clipboard. New shells use `:99` when `DISPLAY` is unset and the Xvfb socket exists.

## Plugins

[Amber](https://github.com/rawnly/amber) loads plugins declared in [init.lua](init.lua) (installed via mise). Run `amber install` with the Rex server running after adding a plugin, and `amber update` after bumping a pinned `version`. To upgrade Amber, bump it in [mise/config.toml](../mise/config.toml).

### rex-annotation

[rex-annotation](https://github.com/arrokh/rex-annotation) lets you quote lines from an agent's reply and add comments.

- `Shift+Cmd+A` opens **Annotate** (Bookmarks key is off; use the command palette).
- Supported on macOS clients and iOS clients over Tailscale. See its [requirements](https://github.com/arrokh/rex-annotation/blob/v0.2.36/docs/usage.md#requirements).
- `amber install` / `amber build arrokh/rex-annotation` installs hooks for `claude`/`cux` and `agy` when on `PATH`. It skips Codex so it does not link `~/.agents/skills/rex-annotation`.

## Profiles

Profiles are isolated Rex windows backed by separate Rex servers sharing this config. Install `rex-profile` with `just rex-profile` (macOS only).

```sh
rex-profile setup work    # create the profile and start its server
rex-profile open work     # open a window (creates/starts if needed)
rex-profile list          # list profiles, endpoints, and status
rex-profile stop work     # stop its server
rex-profile restart work  # restart its server (ends programs in its sessions)
rex-profile remove work   # delete the profile and saved sessions (must be stopped)
```

- State lives under `~/.local/state/rex-profile/<name>/`.
- Use `rex -S <endpoint> --autostart=false …` to target a profile server.
- `just rex` reloads only the main server; use `just --justfile rex/justfile reload <endpoint>` for a profile.
- **Known limitation:** `Cmd+B` does not toggle the tab sidebar in profile windows.

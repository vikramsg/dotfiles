# Rex

`just rex` links this directory to `~/.config/rex`. The key bindings are listed at the top of [keys.lua](keys.lua).

On the Mac, safely relaunch each running Rex.app instance to apply native app preferences set by `just rex`.

## Terminal resume

[init.lua](init.lua) trusts `agy --conversation <uuid>` alongside Rex's built-in rules. It keeps the [wrapper's canonical persistent flags](../bin/osc7577/README.md#antigravity), drops one-shot selectors/prompts/settings and refuses unlisted flags.

After a Rex restart, a native OpenCode TUI (`opencode-native`, with or without `--standalone`) reopens the session it showed; one left on Home comes back as a shell.

```sh
REX_CONFIG="$PWD/rex/init.lua" rex config check
rex config reload # After linking this checkout with just rex.
```

See [record verification](../bin/osc7577/README.md#verification) and Rex's [resume rules and diagnostics](https://www.superlogical.com/rex/docs/customize/resume-rules).

## Split and fork

| Shortcut | Action |
| --- | --- |
| `Cmd+Shift+N` | Open a fresh instance of the current agent or a shell to the right, and focus it. |
| `Cmd+Shift+F` | Fork the current OpenCode session to the right, keeping focus on the original. |

Run `just mux-split-go` on every machine where you use these shortcuts.

See [mux-split-go](../bin/mux_split_go/README.md#rex) for what the shortcuts need, and [what the keys do](../bin/mux_split_go/README.md#what-the-keys-do) for supported applications and limitations.

## Right sidebar

Each tab can show one Neovim in a full-height column on the right, beside all of the tab's panes. Leaf and rexdiff open in a float that covers the whole of that Neovim, so any key below works from any pane of the tab.

| Key | Action |
| --- | --- |
| `Cmd+E` | **Toggle Neovim**: show or hide this tab's Neovim. |
| `Cmd+G` | **Toggle Leaf Diff**: [Leaf](https://github.com/DeepanshuMishraa/leaf)'s `leaf diff --branch`, the working tree, untracked files included, against the branch's merge base. Replaces the default shortcut for **Find Next**. |
| `Cmd+R` | **Toggle rexdiff**: [rexdiff](https://github.com/rednafi/rexdiff) reviewing the changes in Neovim's directory. Replaces the default shortcut for **Refresh Sessions**. |

What a key does depends on the tab's sidebar:

| State | `Cmd+E` | `Cmd+G` / `Cmd+R` |
| --- | --- | --- |
| No Neovim yet | Start Neovim in the directory of the pane you pressed it in, and focus it | Start Neovim the same way, then open the tool's float, focused |
| Neovim hidden | Show it, focused | Show Neovim and the tool's float, focused |
| Neovim shown, pressed in another pane | Hide Neovim; the pane focused before it gets the focus back | Focus Neovim and show the tool's float |
| Neovim shown, pressed in Neovim | Hide Neovim | Hide the tool's float if it has the cursor, else show it |

In the Leaf or rexdiff float:

| Key | Action |
| --- | --- |
| `e` | Open the file at the selected line in Neovim and hide the float. The key shows the float again as you left it. |
| `q` | Quit the tool; the float closes and the cursor is back in Neovim. The next key press starts the tool again. |
| `Ctrl+W` or the tool's key again | Hide the float; the tool keeps running. |

- Hiding keeps Neovim running, with its unsaved buffers and its hidden floats. Showing it restores the column's last share of the tab width.
- Leaf and rexdiff run in Neovim's working directory, not in the directory of the pane you pressed the key in. After `:cd` in Neovim, the key starts a second instance for the new directory.
- rexdiff has no agent attached, so its send-to-agent key has nowhere to send.
- Neovim as a tab's only pane is not hidden, as that would close the tab; quit it instead.
- A Neovim pane moved out of the column, into the left panes, a floating layer or another tab's left panes, is an ordinary pane from then on, and the next key starts a new sidebar Neovim. One moved into another tab's right column becomes that tab's sidebar Neovim.
- A shown Neovim's pane header shows the app and path, as other panes do. A pane in the right column that runs `nvim` directly, such as one started with `rex run -- nvim`, also counts as the tab's sidebar Neovim.
- Closing a tab closes its Neovim, hidden or shown. Moving a tab to another session leaves a hidden Neovim behind: `Cmd+E` in the moved tab starts a new one, and the watcher closes the old one when the moved tab closes.

Click a local file link to open it in that tab's sidebar Neovim. The click starts the editor, reveals it, or focuses it if it is already shown. A relative path is relative to the clicked pane's working directory. Both `:LINE` and `#L<line>` select a line; `file:///…` and `file://localhost/…` also work. The sidebar ignores missing files, directories and links with other schemes or hosts.

Rex.app may briefly show its built-in toast for non-web links even when Neovim opens the file. The watcher receives the click as an event and cannot suppress the toast.

### Sidebar watcher

Run `just rex` on every machine whose panes use the sidebar. It installs [rex-sidebar](../bin/rex_sidebar/README.md), Leaf and rexdiff, and sets up the watcher if the target Rex server is running.

If a new server or profile has no watcher yet, run `rex --autostart=false do sidebar_watch_ensure` against it once; select a profile server with `-S` as described below. The watcher runs in its own `sidebar-watch` session inside Rex and comes back with Session Restore. If Rex restores that tab as a shell, the ensure command replaces the shell. To load an upgraded watcher script on a running server, close the watcher tab and run the ensure command again.

## Plugins

[Amber](https://github.com/rawnly/amber) loads the Rex plugins declared in [init.lua](init.lua). mise installs it, so `just rex` sets it up. Without Amber, the rest of the config loads and Rex logs a warning.

Config load and `rex config check` never install a plugin. After adding a plugin, run `amber install` on every machine that runs a Rex server, with that server running: `amber install` talks to it, and `just rex` does not start a stopped one. Each plugin's `version` in `init.lua` pins its release; after bumping one, run `amber update` on each machine. `amber-lock.json` in this directory is local to the machine and not committed.

To upgrade Amber, bump its version in [mise/config.toml](../mise/config.toml); `amber self-update` does not work on this install.

### rex-annotation

[rex-annotation](https://github.com/arrokh/rex-annotation) quotes lines of an agent's reply with your comments into that agent's draft.

- `Shift+Cmd+A` opens **Annotate**. Its Bookmarks key is off; open **Bookmark** from the command palette.
- It opens only for macOS clients, local or over Tailscale, and iOS clients over Tailscale. See its [requirements](https://github.com/arrokh/rex-annotation/blob/main/docs/usage.md#requirements).
- `amber install` runs its build, which merges lifecycle hooks into the Claude Code, Codex and Antigravity configs of whichever of those agents are on that machine's `PATH`. Annotations insert into the drafts of those agents' panes. After installing one of those agents later, run `amber build arrokh/rex-annotation`; `amber install` does not rebuild an installed plugin.
- In other panes, OpenCode included, a macOS client can only copy an annotation. iOS clients cannot copy to the clipboard.

## Profiles

A profile is a second Rex app window whose sessions are kept apart from the main window's. Each profile has a Rex server of its own, which reads the same config as the main server.

```sh
rex-profile setup work    # create the profile and start its server
rex-profile open work     # open a window on it; sets up a missing profile and starts a stopped server
rex-profile list          # each profile, its endpoint, and whether its server is running
rex-profile remove work   # delete the profile and its saved sessions; its server must be stopped
```

`rex-profile` is in `bin/rex_profile/`; install it with `just rex-profile`. It runs on the Mac only.

Names use lower-case letters, digits, `-` and `_`. A name that would make the socket path longer than macOS's 103-byte limit is refused, with that path in the message.

### Where a profile lives

- `~/.local/state/rex-profile/<name>/server.sock`: the server's socket. Its endpoint is `unix://` and this path, with spaces as `%20`.
- `~/.local/state/rex-profile/<name>/state`: the server's saved sessions.

`rex -S <endpoint> …` runs any Rex command against a profile's server; `rex-profile list` prints the endpoints. Add `--autostart=false`, so that a command run while the profile's server is stopped fails instead of starting a server without the profile's state and config.

### Windows and servers

- `open` starts the app with `REX_SERVER` set to the profile's endpoint, as a new app instance. The window sees only that server's sessions, and the main window only the main server's.
- Every `open` starts another app instance, even if the profile already has one.
- Closing a profile's window leaves its server and the programs in its sessions running. `open` connects to them again.
- After the server stops (`rex server stop`, logout or a restart), its programs have ended. The saved sessions come back the next time `open` or `setup` starts it.
- `just rex` reloads only the main server. To reload a running profile and set up its sidebar watcher, run `just --justfile rex/justfile reload <endpoint>`.

### Removing a profile

`remove` refuses while the profile's server is running, and prints the exact command that stops it. Run that command as printed: `server stop` finds the server through the `REX_RUNTIME_DIR` it sets. Stopping the server ends the programs in its sessions. Run `remove` again afterwards to delete `~/.local/state/rex-profile/<name>`, which holds the saved sessions. `rex-profile` itself never stops a server.

### Limitations

- All Rex app instances share one preferences domain, `com.superlogical.rex`: window frames, whether the sidebar is collapsed, the last focused session, and the cached address of the local server. A profile window writes its server's address there. In a check with a profile server running and its address cached, a normal launch of the main app attached only to the main server and wrote the main address back, but its log showed a brief connection to the cached address while it started.
- `Cmd+B` (show or hide the tab sidebar) has not been seen working in a profile window. In the one window where it was tried it did not toggle the sidebar, although that app had loaded the binding from `keys.lua`; the cause is not known.

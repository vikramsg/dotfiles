# Rex

`just rex` links this directory to `~/.config/rex`. The key bindings are listed at the top of [keys.lua](keys.lua).

On the Mac, safely relaunch each running Rex.app instance to apply native app preferences set by `just rex`.

## Terminal resume

[init.lua](init.lua) trusts `agy --conversation <uuid>` alongside Rex's built-in rules. It keeps the [wrapper's canonical persistent flags](../bin/osc7577/README.md#antigravity), drops one-shot selectors/prompts/settings and refuses unlisted flags.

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

Run `just mux-split` on every machine where you use these shortcuts.

See [mux-split](../bin/mux_split/README.md) for supported applications, requirements and limitations.

## Right sidebar

Each tab has one full-height column on the right, beside all of the tab's panes, which shows one app at a time:

| Key | Action | App |
| --- | --- | --- |
| `Cmd+E` | **Toggle Neovim** | Neovim, in the directory of the pane you pressed it in |
| `Cmd+R` | **Toggle rexdiff** | [rexdiff](https://github.com/rednafi/rexdiff)'s review of the changes in the directory of the pane you pressed it in. `Cmd+R` replaces the default shortcut for **Refresh Sessions**. |
| `Cmd+G` | **Toggle Leaf Diff** | [Leaf](https://github.com/DeepanshuMishraa/leaf)'s `leaf diff --branch`: the working tree, untracked files included, against the branch's merge base, in the directory of the pane you pressed it in. `Cmd+G` replaces the default shortcut for **Find Next**. |

Pressing an app's key:

| Current right column | The app's own key | Another app's key |
| --- | --- | --- |
| Hidden | Show the app | Show that app |
| Showing the app | Hide the column | Switch to that app |

- Switching keeps the column's width. Hiding restores the same left pane tree and gives it the column's width back.
- Switching and hiding leave the app running, with its unsaved buffers or draft comments, until you quit it or close its tab. The key shows the same app again.
- From the sidebar, a key starts its app for the left pane you last pressed a sidebar key in. Right after a config reload that pane isn't known, so press the key in a left pane.
- Each tab has its own Neovim, rexdiff and Leaf diff; a key never shows another tab's.
- Showing an app again keeps its original working directory, even if the key is pressed in a different left pane.
- rexdiff runs only in sessions on the Mac. mise installs it on macOS (see [`mise/config.toml`](../mise/config.toml)); to upgrade, change its version there.

### Editing a file from a review

In Leaf diff or rexdiff, `e` opens the file at the selected line in the tab's Neovim, the one `Cmd+E` toggles:

- Neovim takes the review's place in the column and gets the focus. If the tab has no Neovim, one starts at that file and line.
- The review keeps running hidden; its key shows it again as you left it.
- A running Neovim keeps its buffers and unsaved changes. A file it already has open with unsaved changes is shown as it is; one without follows Neovim's own reload settings, such as `autoread`. The line is shown even inside a closed fold.
- If Neovim's focus is in the explorer or a picker, the file opens in a window that holds a file, when there is one.
- If a running Neovim can't open the file, such as one it can't read, the column stays as it was and the review shows the message until you press Enter.

`e` runs `sidebar-edit` (see [bin/sidebar_edit](../bin/sidebar_edit/sidebar_edit.py)), which `just rex` installs into `~/.local/bin`; run `just rex` on each machine whose sessions use the sidebar. It reaches only a Neovim the sidebar started, not one you start yourself in a pane.

The sidebar runs Leaf diff and rexdiff outside Rex, Herdr and tmux, so that `e` stays in their own terminal instead of splitting one. As a result, neither can send review comments to an agent. Your shell's `EDITOR`, other terminals and Neovim's own editors are unchanged.

The apps and their commands are in [sidebar_apps.lua](sidebar_apps.lua); [sidebar.lua](sidebar.lua) places them. `just --justfile rex/justfile test` checks the actions against a fake Rex session.

### Closing a tab

A hidden app isn't in any tab, so Rex doesn't close it with the tab. Instead, each sidebar key press, and `e`, makes sure the tab has a small background process, [sidebar_watch.lua](sidebar_watch.lua), that ends the tab's hidden apps when the tab closes.

- **Closing the tab ends its apps,** hidden or shown, within a few seconds. A Neovim quits with any unsaved changes.
- **Undo Close** brings the tab back with the app that was showing in its column. Hidden apps have already ended.
- **Moving the tab to another session** leaves its hidden apps running in the old session, where no key reaches them.
- **After a Rex server restart,** hidden apps come back hidden, but closing their tab ends them only once you have pressed a sidebar key in that tab. The same holds after Undo Close for an app you then hide.
- Hidden apps that no key reaches show in `rex block ls` with labels `sidebar:<app>:<tab id>`; end them with `rex block close <id>`.
- If a key shows "Can't start the sidebar's tab watcher", nothing changed. The sidebar runs the `rex` that Rex.app installs, so its actions work only on a Mac with Rex.app installed, not when a server on another host runs them, as it does for Rex for iOS.
- For a session on another host, the background process runs on the Mac and connects to that host; this hasn't been tested. If the Mac loses the connection, the tab's hidden apps keep running after it closes.

### Ownership and limits

Exact sidebar labels keep apps reachable after a config reload. An app belongs to the tab it started in. Its key finds it in that tab's full-height right slot or hidden. A pane you move to the left tree, a floating window or another tab stays user-controlled while it is there and isn't ended with its original tab.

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
- `just rex` reloads only the main server. After changing the config, reload a profile's server with `rex --autostart=false -S <endpoint> config reload`.

### Removing a profile

`remove` refuses while the profile's server is running, and prints the exact command that stops it. Run that command as printed: `server stop` finds the server through the `REX_RUNTIME_DIR` it sets. Stopping the server ends the programs in its sessions. Run `remove` again afterwards to delete `~/.local/state/rex-profile/<name>`, which holds the saved sessions. `rex-profile` itself never stops a server.

### Limitations

- All Rex app instances share one preferences domain, `com.superlogical.rex`: window frames, whether the sidebar is collapsed, the last focused session, and the cached address of the local server. A profile window writes its server's address there. In a check with a profile server running and its address cached, a normal launch of the main app attached only to the main server and wrote the main address back, but its log showed a brief connection to the cached address while it started.
- `Cmd+B` (show or hide the tab sidebar) has not been seen working in a profile window. In the one window where it was tried it did not toggle the sidebar, although that app had loaded the binding from `keys.lua`; the cause is not known.

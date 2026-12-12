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

`Cmd+Shift+N` (**New Split** in the command palette) opens a pane to the right of the focused one and focuses it. It runs what the pane shows, new: OpenCode or agy with the flags the pane runs it with, or a shell for anything else.

`Cmd+Shift+F` (**Fork Session**) forks the OpenCode session the pane shows, including after an in-pane session switch, into a pane to the right, keeping the focus. It refuses agy, `opencode --standalone`, and a pane with no session, and then creates nothing.

Both are actions in [mux_split.lua](mux_split.lua). They run [`mux-split`](../bin/mux_split/README.md#rex) in the pane's Rex session, on the machine that session runs on, so a pane on another machine needs an up-to-date `mux-split` installed there. Rex starts it from that machine's login shell, whose PATH must find `mux-split`. The action passes the local Unix socket the session's server listens on first as `REX_SERVER`, which wins over a `REX_SERVER` that the login files set, so `mux-split` talks to that server.

A failure shows mux-split's message in Rex's error toast, followed by the session ID of a fork OpenCode already made. mux-split is stopped after 25 s, which keeps that ID; Rex itself ends an action after 30 s, and if that happens first the output, fork ID included, is lost. Run from the CLI, `rex do mux_split_fork --json` prints `{"placement": …, "forked": "<id>"}` (`mux_split_new` prints only the placement), decoded from [mux-split's JSON lines](../bin/mux_split/README.md#rex). With an older `mux-split` installed, the toast shows its text as it printed it, and `forked` is missing.

They have two version requirements:

- The Rex server that runs the action needs `1.0.2-preview.1` or later, the first with `rex.exec.session`. For a pane on another machine, the Mac's server runs the action. An older server shows an error naming this version and starts nothing.
- `mux-split` needs the Rex CLI and the pane's running Rex server on the pane's machine at stable `1.0.1`/API 31 or later.

The [mux-split README](../bin/mux_split/README.md#what-the-keys-do) lists what each key does for each kind of pane.

## Right sidebar

Each tab has one full-height column on the right, beside all of the tab's panes, which shows one app at a time:

| Key | Action | App |
| --- | --- | --- |
| `Cmd+E` | **Toggle Neovim** | Neovim, in the directory of the pane you pressed it in |
| `Cmd+R` | **Toggle rexdiff** | [rexdiff](https://github.com/rednafi/rexdiff), reviewing the agent in the pane you pressed it in. `Cmd+R` replaces the default shortcut for **Refresh Sessions**. |

| Current right column | `Cmd+R` — Toggle rexdiff | `Cmd+E` — Toggle Neovim |
| --- | --- | --- |
| Hidden | Show rexdiff | Show Neovim |
| Showing rexdiff | Hide the column | Switch to Neovim |
| Showing Neovim | Switch to rexdiff | Hide the column |

- Switching keeps the column's width. Hiding restores the same left pane tree and gives it the column's width back.
- Switching and hiding leave the app running, with its unsaved buffers or draft comments. The key shows the same app again until you quit it.
- From the sidebar, a key starts its app for the left pane you last pressed a sidebar key in. Right after a config reload that pane isn't known, so press the key in a left pane.
- Each tab has its own Neovim and rexdiff; a key never shows another tab's.
- Showing rexdiff again keeps its original agent and working directory, even if the key is pressed in a different left pane.
- rexdiff runs only in sessions on the Mac. mise installs it on macOS (see [`mise/config.toml`](../mise/config.toml)); to upgrade, change its version there.

The apps and their commands are in [sidebar_apps.lua](sidebar_apps.lua); [sidebar.lua](sidebar.lua) places them. `just --justfile rex/justfile test` checks the actions against a fake Rex session.

### Recovering an app from a closed tab

Closing a tab closes the app showing in its column, like any pane. A hidden app is not in the tab, so it keeps running. To get it back:

1. In any tab without that app, choose **Recover Sidebar App** in the command palette.
2. Pick the app. Each entry shows its terminal title, directory and original tab ("closed tab" once the tab is gone).

The app shows in the current tab's column and belongs to that tab from then on. To end a hidden app, recover it and quit it. An app recovered from another agent's tab is still bound to that agent.

Recovery of a newly launched rexdiff must wait until its startup rename finishes. If that rename fails, recovery can refuse the app rather than risk assigning it to the wrong tab.

### Ownership and limits

Exact sidebar labels keep existing Neovim panes reachable, including hidden panes after a config reload. Sidebar-launched rexdiff carries its original tab ID in its process argv0 when it renames its pane to `rexdiff`. An exact label assigned by recovery takes precedence over that original ID.

Ordinary rexdiff panes and leaked duplicates with only the generic `rexdiff` label are not adopted, closed or detached. There is no safe automatic migration for those unmarked panes; manage them manually. A pane moved to another tab or outside its tab's full-height right slot stays user-controlled while placed there. A later manual detachment cannot be distinguished from sidebar hiding.

rexdiff's in-app update can replace both ownership signals. Quit the updated pane, then press `Cmd+R` in a left pane to open a managed instance again.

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

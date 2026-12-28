# Rex

`just rex` links this directory to `~/.config/rex`. The key bindings are listed at the top of [keys.lua](keys.lua).

On the Mac, safely relaunch each running Rex.app instance to apply native app preferences set by `just rex`.

## Pair a remote Linux host

Rex for Mac can connect to a remote Linux host using Superlogical Networking. On the host, `rex-net-pair` must be in the same directory as the server's `rex` executable. Without it, `server.pairing.open` returns 409: `Pairing needs rex-net-pair, which is not installed`.

For a system package install, upgrade through its package manager: a server running `/usr/bin/rex` looks for `/usr/bin/rex-net-pair`. For a per-user install, use the preview installer to install `rex` and `rex-net-pair` in `~/.local/bin`:

```sh
curl -fsSL https://pkgs.superlogical.com/rex/install.sh | sh -s -- --user --channel preview
```

A running server keeps its old version until restarted. A compatible running server can use `rex-net-pair` once the helper is installed beside its executable, without a restart.

Before opening the pairing window, enable **Developer Mode** in Rex for Mac to reveal the **Developer** tab. Then turn on [**Use Superlogical Networking**](https://www.superlogical.com/rex/docs/reference/mac-settings#setting-experimental-features-use-superlogical-networking) under **Settings → Developer → Experimental Features**.

Run the pairing API commands below on the Linux host, connected to the Rex server's local Unix socket. Pairing commands sent over a remote connection return 403.

1. On Linux, open a pairing window. Replace `<host-label>` with the name the Mac app should save for the host. Pairing can take up to 30 seconds to start, so allow 35 seconds for the call.

   ```sh
   rex --timeout 35s api call server.pairing.open '{"name":"<host-label>"}'
   ```

   The response contains a one-time `rex://pair?...` link valid for five minutes, until `pairing.open_until`. Do not log or save the link.

2. In Rex for Mac, choose **Add Remote Host…** and paste the link. You can also run `open '<link>'` in a Mac terminal with shell history disabled. Keep the single quotes around the link so the shell doesn't interpret `&`. Rex shows a six-digit verification code.
3. On Linux, repeat `rex api call server.status` until `pairing.request` appears or `pairing.open_until` passes. If the window expires without a request, stop polling and run `server.pairing.open` again as in step 1. If a request appears, check that `pairing.request.code` matches the code in the Mac app. Only then confirm with `pairing.request.device_id`:

   ```sh
   rex api call server.pairing.confirm '{"device_id":"<device_id>"}'
   ```

Confirming pairs the Mac and closes the window. To cancel an open window, run `rex api call server.pairing.close` on Linux. To unpair a device, take its `id` from `pairing.devices` in `server.status` and run `rex api call server.pairing.remove '{"device_id":"<device_id>"}'` on Linux.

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

- Hiding keeps Neovim running, with its unsaved buffers and its hidden floats. Showing it restores the column's last share of the tab width. A Rex server restart ends Neovim. If the sidebar returns as a shell, close that pane and press `Cmd+E` to start Neovim again.
- Leaf and rexdiff run in Neovim's working directory, not in the directory of the pane you pressed the key in. After `:cd` in Neovim, the key starts a second instance for the new directory.
- rexdiff has no agent attached, so its send-to-agent key has nowhere to send.
- Neovim as a tab's only pane is not hidden, as that would close the tab; quit it instead.
- Moving the sidebar Neovim out of its tab's right column leaves it as an ordinary pane. The next sidebar shortcut in the original tab starts a new editor.
- Closing a tab closes its sidebar Neovim, hidden or shown. Transferring a tab to another session leaves a hidden Neovim in the source session until the tab closes. `Cmd+E` in the destination starts a sidebar there.

Click a local file link to open it in that tab's sidebar Neovim. The click starts the editor, reveals it, or focuses it if it is already shown. A relative path is relative to the clicked pane's working directory. Both `:LINE` and `#L<line>` select a line; `file:///…` and `file://localhost/…` also work. The sidebar ignores missing files, directories and links with other schemes or hosts.

Rex.app may briefly show its built-in toast for non-web links even when Neovim opens the file.

### Setup

The sidebar requires Rex server 1.1.0-preview.4 or later. Run `just rex` and `just nvim` on each machine that hosts the sidebar. For the diff tools' `e` key, `~/.local/bin` must be on the login shell's `PATH`.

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
rex-profile stop work     # stop its server, if running
rex-profile restart work  # start an existing profile's server, stopping it first if running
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
- Run `rex-profile restart <name>` from a terminal outside that profile. Stopping the server ends every program in its sessions before `restart` can start the replacement. Saved sessions return when the server starts again.
- `just rex` reloads only the main server. To reload a running profile, run `just --justfile rex/justfile reload <endpoint>`.

### Removing a profile

`remove` refuses while the server is running. Run `rex-profile stop <name>` first, then remove the profile to delete its saved sessions.

### Limitations

- All Rex app instances share one preferences domain, `com.superlogical.rex`: window frames, whether the sidebar is collapsed, the last focused session, and the cached address of the local server. A profile window writes its server's address there. In a check with a profile server running and its address cached, a normal launch of the main app attached only to the main server and wrote the main address back, but its log showed a brief connection to the cached address while it started.
- `Cmd+B` (show or hide the tab sidebar) has not been seen working in a profile window. In the one window where it was tried it did not toggle the sidebar, although that app had loaded the binding from `keys.lua`; the cause is not known.

# Rex

`just rex` links this directory to `~/.config/rex`. The main key bindings are listed at the top of [keys.lua](keys.lua).

## Fork OpenCode

Focus a reporting OpenCode TUI pane and press `Cmd+Shift+F`, or choose **Fork OpenCode** in the command palette. It forks the full session currently displayed, including after an in-pane session switch, and opens the fork immediately to the right on the pane's machine without moving focus.

If the pane has no usable current-session report, the action explains why and creates neither a fork nor a pane. It requires stable Rex `1.0.1`/API 31 and a route-reporting client; Mini `v2.4.5` does not supply that report. See the [helper's requirements and failure behavior](../bin/opencode_split/README.md#rex).

## Review agent changes

On macOS, `just rex` installs [rexdiff](https://github.com/rednafi/rexdiff) through mise and sets up its Rex action. Focus the agent pane and press `Cmd+R` to open a full-height review column on the right, keeping the tab's existing pane stack on the left. Press `Cmd+R` again to close rexdiff and restore that layout. Single-pane tabs use the same toggle. The command palette lists **Toggle rexdiff** and **Refresh Sessions**. `Cmd+R` replaces the default shortcut for **Refresh Sessions**.

To upgrade, change the rexdiff version in [`mise/config.toml`](../mise/config.toml) and run `just rex` so Rex picks up the installed binary's path. Setup generates the full-height action from upstream's installed module; if the expected upstream edit sites change, setup fails and the [adaptation](../bin/rexdiff/README.md) needs review.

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

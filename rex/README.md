# Rex

`just rex` links this directory to `~/.config/rex`. The main key bindings are listed at the top of [keys.lua](keys.lua).

## Terminal resume

[init.lua](init.lua) trusts Antigravity reports matching `agy --conversation <uuid>`, alongside Rex's built-in resume rules. It keeps the canonical persistent launch flags emitted by the [OSC 7577 wrapper](../bin/osc7577/README.md#antigravity), including inline boolean false, and drops initial conversation selectors, prompts, temporary settings and new-project flags. The wrapper normalizes Go dash/alias forms in its reporting process while preserving exact initial child argv. Unlisted launch flags are refused. The rule does not detect programs that send no report.

Check a checkout's config without applying it to a running server:

```sh
REX_CONFIG="$PWD/rex/init.lua" rex config check
```

Run this from the repository root. The report must include `agy --conversation <uuid>` without warnings. Config checking uses the installed Rex binary; a server running another version may interpret the file differently.

After linking the config, `rex config reload` applies its rules to running terminals. Reload only when ready to change the live configuration. To check a reporting pane:

```sh
rex block call -b <existing-block-id> program_resume_records
```

A valid signature does not establish trust. An untrusted record has `untrusted_reason`; `no_rule` means no loaded rule matches its command, and `program_differs` means the reporting process does not match the program. Config checking alone does not verify live acceptance. The [disposable runtime tests](../bin/osc7577/README.md#tests) exercise actual wrapper trust and restoration without touching existing sessions or installs. See Rex's [resume rules and diagnostics](https://www.superlogical.com/rex/docs/customize/resume-rules).

## Tab navigation

### Tab picker

Press `Option+Cmd+P`, or choose **Find Tab…** in the command palette (`Cmd+Shift+P`), to search the open tabs in the current session. Rows follow sidebar order, including never-visited tabs. Each row shows its tab number; the current tab is marked. Unnamed tabs use their focused terminal's title, or `Tab N` when no title is available.

Type to filter, use the arrow keys to choose a row, and press Return to switch. Escape leaves navigation and focus history unchanged. Confirmation selects the tab by ID, so renaming or reordering it cannot select another tab. A tab closed or moved to another session while the picker is open produces a native error without selecting a replacement. `Option+Tab` returns to the tab just left; `Cmd+P` opens **Go to Anything…**.

Rex's native prompts can appear on every compatible, nonbusy app connected to the action's server. The first answer wins; cancellation on one app cancels everywhere. Confirmation navigates the invoking app, not whichever app answered. See [native prompt scope](https://www.superlogical.com/rex/docs/customize/custom-ui.md#which-apps-are-asked).

### Last used tab

Press `Option+Tab`, or choose **Last Used Tab** in the command palette, to switch to the most recent different tab in Rex's live pane-focus history for the current session. Only open tabs with a live focused-pane history entry are selectable. Repeated presses switch between two eligible tabs, not backward through older tabs. Previous/next tab navigation remains on `Ctrl+Cmd+Shift+Up` / `Down`.

| State | Option+Tab result |
| --- | --- |
| Visited A → C → B; C's tracked pane is still open | Switch B → C |
| Immediately press again | Switch C → B; further presses alternate B and C |
| Manually select A from B, by click or ordinary tab navigation | Switch A → B; opening a focused tab also makes the tab just left its predecessor |
| Change panes inside the current tab | Switch to the same last used different tab; pane changes do not count as tab navigation |
| The prior tab closed | Skip it and switch to the most recent eligible open tab |
| The prior tab stays open, but its last tracked pane closes | Its latest visit may be lost: skip it for an older eligible tab, or leave focus unchanged if none remains |
| No other tab with a live focused-pane history entry in this session | Leave focus unchanged; never switch sessions |

History belongs to Rex's invoking principal, scoped to the current session, not a separate list in this config.

## Fork OpenCode

Focus a reporting OpenCode TUI pane and press `Cmd+Shift+F`, or choose **Fork OpenCode** in the command palette. It forks the full session currently displayed, including after an in-pane session switch, and opens the fork immediately to the right on the pane's machine without moving focus.

If the pane has no usable current-session report, the action explains why and creates neither a fork nor a pane. It requires stable Rex `1.0.1`/API 31 and a route-reporting client; Mini `v2.4.5` does not supply that report. See the [helper's requirements and failure behavior](../bin/opencode_split/README.md#rex).

## New OpenCode pane

Press `Cmd+Shift+N`, or choose **New OpenCode Pane** in the command palette, to open a new OpenCode session in a focused pane to the right of the current one. It starts on the pane's machine, in the directory of the pane's foreground program, or of its shell when that can't be read, and in the home directory when neither can.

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

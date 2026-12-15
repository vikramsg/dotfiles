# Herdr app

The Herdr app (`herdr-app`) is Herdr's desktop window. It runs on its own core, `hc`, separate from the archived `herdr` CLI and Sheprd setup in [`.archive/herdr/`](../.archive/herdr/README.md): it does not read `config.toml`, its plugins or its prefix keys, and it has its own spaces and terminals.

## Setup

```sh
just herdr-app
```

This links `settings.json`, `keys.json`, `themes/` and `mods/` into `~/.config/herdr-app/` and installs the [pinned mods](#pinned-mods). It does this on macOS only, with the app open.

The app creates `settings.json` and `keys.json` on its first start. On a machine where it has already run, move them aside first:

```sh
mv ~/.config/herdr-app/settings.json ~/.config/herdr-app/settings.json.before-dotfiles
mv ~/.config/herdr-app/keys.json ~/.config/herdr-app/keys.json.before-dotfiles
just herdr-app
```

Everything else in `~/.config/herdr-app/` is written by the app (its `AGENTS.md`, type files, shipped layouts and mods, window and view state) and stays out of this repository.

Edits apply live. An invalid file leaves the last good version running and writes the reason to `settings.error` or `keys.error`.

Where the next key goes across `main-copy`'s panes, app sidebar and explorer, and the known limitations, are in the [UX contract](UX-CONTRACT.md).

## Settings

`settings.json` carries over what maps directly from the archived `herdr/`:

| Herdr app | From |
| --- | --- |
| `sounds.enabled: false` | `[ui.sound] enabled = false` |
| `pane_scrollbars: false` | `[ui] pane_scrollbars = false` |
| `copy_on_select: true` | `[ui] copy_on_select = true` |
| `font_size: 12` | Sheprd's `[terminal] size = 12.0` |
| `theme: "tokyo-night"` | `[theme] name = "tokyo-night"`; the theme is `themes/tokyo-night.json` |
| `colors` | `[theme.custom]`: `accent`, `sidebar_bg` as `chrome`, `active_row_bg` as `selected`, `selection_bg` as `selection` |

The app saves choices made in its Settings window and zoom keys into this file, in its own field order, so they show up as changes to the repository copy. Commit the ones you want to keep.

## Keys

`keys.json` is the app's default key map plus the `Ctrl+Space` prefix keys from `herdr/config.toml`, two launchers and the mods' keys. App upgrades don't add new default shortcuts to an edited file: after an update, compare it with `herdr-app commands` and add them by hand.

Default navigation: `Cmd+T` new tab, `Cmd+1..9` tabs, `Ctrl+1..9` spaces, `Cmd+D` / `Cmd+Shift+D` split right / down, `Cmd+Alt+Arrows` move the keyboard across panes, the app sidebar and the panel ([zone-nav](#zone-nav)), `Cmd+Alt+H/J/K/L` move the focused pane's, app sidebar's or panel's border left / down / up / right by 40 px ([UX contract](UX-CONTRACT.md#moving-and-resizing)), `Cmd+Alt+Shift+Arrows` swap pane, `Cmd+Shift+Enter` zoom, `Cmd+]` / `Cmd+[` next / previous agent, `Cmd+/` help.

`Cmd+$` (`Cmd+Shift+4` on a US layout) renames the tab, in place of the default `F2` and `prefix+$`.

Closing:

| Keys | Action |
| --- | --- |
| `Cmd+W` / `Cmd+Shift+W` | Close the focused pane; on a tab's last pane, close the tab. In the app sidebar, `Cmd+W` hides it; in the panel, either key or `prefix+x` hides the panel ([zone-nav](#zone-nav)) |
| `Ctrl+Cmd+W` | Close the tab |

Either key asks first when it would close a space's last tab, since that closes the space.

Launchers:

| Keys | Action | Replaces |
| --- | --- | --- |
| `Cmd+Shift+O` | New OpenCode tab in the current folder | `prefix+Shift+O` |

Prefix keys are written as key sequences, such as `"ctrl-space %"`:

| Keys | Action |
| --- | --- |
| `prefix+c` / `prefix+1..9` / `prefix+p` | New tab / select tab / previous tab |
| `prefix+"` / `prefix+%` | Split down / right |
| `prefix+x` / `prefix+z` | Close / zoom pane |
| `prefix+Arrows` | Move the keyboard across panes, the app sidebar and the panel ([zone-nav](#zone-nav)) |
| `prefix+Shift+H/J/K/L` | Swap pane |
| `prefix+Shift+C` | New space |
| `prefix+n` / `prefix+w` | New worktree / open a worktree of the space's repo |
| `prefix+g` / `prefix+Shift+O` | Ziggity / OpenCode tab |
| `prefix+?` | Help |

Mods' keys:

| Keys | Action |
| --- | --- |
| `Cmd+P` | Go to a session ([session-picker](#session-picker)) |
| `Cmd+E` / `prefix+r` | Show or hide the tab's nvim / reviewr in the sidebar; on a leaf preview, `Cmd+E` opens the previewed file in nvim ([app-sidebar](#app-sidebar)) |
| `Cmd+Shift+E` | Show the Files panel with the keyboard in it, or hide it and give the keyboard back ([file-tree](#file-tree)); hiding it also hides a leaf preview |
| `Ctrl+Cmd+F` | Enter or leave full screen |
| `Cmd+Shift+R` | Reopen OpenCode sessions in terminals restored after a restart |
| `Cmd+Shift+N` | New copy of the focused pane's agent (`opencode-native` or agy), or a shell, in a pane to its right ([mux-split-new](#mux-split-new-and-mux-split-fork)) |
| `Cmd+Shift+F` | Fork the focused pane's OpenCode session into a pane to its right ([mux-split-fork](#mux-split-new-and-mux-split-fork)) |
| `Cmd+Shift+G` | Show the Changes panel with the keyboard in it, or hide it and give the keyboard back ([git-changes](#git-changes)); hiding it also hides a diff or leaf preview |
| `Cmd+O` | Search the project's files in the Files panel ([file-tree](#file-tree)) |

## Our mods

These are in `mods/`, and `just herdr-app` links them into the app. A mod is a folder with a `mod.json`; the app writes gitignored files into linked mods, which keep a deleted mod's folder in the checkout, and such a folder is not linked. Some are copies of a mod Herdr ships; each copy's `main.js` starts with what it changes, and says which file to compare it with after a Herdr update.

### app-sidebar

A full-height sidebar between the panes and the right panel, showing one terminal app at a time.

- Each tab has its own instance of each app, started on the tab's machine in its focused pane's folder.
- `Cmd+W` while the sidebar has the keyboard hides it and gives the keyboard back to the pane. A preview ends; nvim or reviewr keeps running, and its key shows it again as it was.
- Hiding the sidebar leaves nvim or reviewr running. Switching tabs shows that tab's app or preview, or hides the sidebar if the tab has none open.
- The apps are in `mods/app-sidebar/apps.js`. To add one, add it there and bind a key to `app-sidebar.toggle:<name>`.
- worktree-new shows reviewr in a new tab without taking the keyboard ([UX contract](UX-CONTRACT.md#showing-an-app)).
- reviewr comes from mise. `just reviewr` links its settings, [`reviewr/config.toml`](../reviewr/config.toml), on each machine.
- Quitting the app it shows (`:q` in nvim, `q` in leaf) hides the sidebar.
- Its edge turns the accent colour while it has the keyboard, as a focused pane's does.

Previews:

- A click on a file in [file-tree](#file-tree), or an arrow key that stops on one, previews it in [leaf](https://github.com/DeepanshuMishraa/leaf), installed by mise, on the tab's machine. The keyboard stays where it was.
- A file picked the same way in [git-changes](#git-changes) shows its changes in `leaf diff` instead, as the same preview. `just leaf` links [`leaf/config.toml`](../leaf/config.toml) on each machine, which opens diffs inline and wrapped.
- Each click replaces the tab's preview, so a tab runs at most one leaf. Switching to another tab and back shows the preview again.
- `Cmd+E` on a preview opens the previewed file in the tab's nvim. `prefix+r` shows reviewr. Either ends the preview, and so does hiding the panel with `Cmd+Shift+E` or `Cmd+Shift+G`, which also hides the sidebar.
- leaf runs with `KONSOLE_VERSION=1`, which turns off ratatui-image's kitty and Sixel probes, so images are drawn with half blocks. Without it, herdr-core sends leaf's kitty graphics query through the attached view, the replies come back out of order, and leaf reads them as keys: it starts reading aloud, changes speed and so on.

Width:

- The sidebar starts at 40% of the width beside the right panel (weight 0.6667 against the panes' 1).
- A width dragged by hand is kept per tab, across tab switches, hiding and showing, file opens and previews. It is kept in memory, so it goes back to 40% when the window or the mod restarts.

### file-tree

The panel's Files tab: the focused pane's folder as a tree, on this Mac or the VM, in place of Herdr's own Files. Its icons are Material Icon Theme's, which `just herdr-app` installs as `file-icons` (see [Herdr Power Tools](#herdr-power-tools)).

- A file's git status shows beside it: `A` added or untracked, `M` modified, `D` deleted, `U` in conflict. A folder with a change under it shows a dot, and what git ignores is faded.
- It follows the folder of the pane Herdr has focused, so going into the sidebar's nvim can switch it to nvim's folder.
- Its edge turns the accent colour while the tree or the search field has the keyboard, as a focused pane's does.
- It lists at most 500 entries a folder. On this Mac it refreshes when a file changes; on the VM, every 10 seconds, or less often in a repository where git is slow.

Mouse and keys in the tree:

| Input | File | Folder |
| --- | --- | --- |
| Click | Preview in the sidebar's leaf; the keyboard stays in the panel | Open or close |
| Double-click | Open in the sidebar's nvim, which takes the keyboard | |
| `Up` / `Down`, `k` / `j` | Preview once the selection rests for 150 ms | Select only |
| `Enter` | Open in nvim | Open or close |
| `Right`, `l` | `l` opens it in nvim | Open, or move to its first entry when open |
| `Left`, `h` | Move to the parent folder | Close when open, else move to the parent |
| `/` | Search | Search |
| `Esc` | Give the keyboard back to the pane or sidebar it came from | Give the keyboard back to the pane or sidebar it came from |

`?`, or a click on `?` in the bottom bar, lists these keys in any state. `Cmd+W` hides the panel.

File actions run on the machine the tree is on, and never replace an existing file or folder:

| Key | Menu item | Action |
| --- | --- | --- |
| `a` | New File, New Folder | Asks for a name, inside the selected folder or beside the selected file. A name ending in `/` makes a folder, and so does New Folder. `src/lib/` makes both folders; `src/lib/index.ts` makes the missing folders and the file. The new entry is selected and scrolled to. |
| `r` | Rename | Asks for a new name in the same folder. |
| `d` | Delete | Asks first: `y` or Delete deletes, `n`, `Esc` or Cancel keeps it. A folder goes with everything in it; a link goes as itself, never what it points to. |
| `y` | Copy Path | Copies the absolute path, on the tree's machine. |
| `Shift+F10` | | Opens the menu for the selected row. |

Right-click a row for its menu, or blank space for the top folder's (New File, New Folder, Copy Path). The menu leaves the selection and the preview alone, and its keys act on the row it was opened for: `Up` / `Down` or `k` / `j` move, `Enter` runs, the letters above run their item, `Esc` closes.

Search lists every file of the project the folder is in: the whole repository, or the folder outside one, on the project's machine. It lists the files nvim's Find Files (`Space + f`) does: dotfiles and git-ignored files too, but not `.git` or the names in [`nvim/file-excludes`](../nvim/file-excludes), read as `~/.config/nvim/file-excludes` on that machine. It needs ripgrep (`rg`) there, and looks at the first 20,000 files.

- `Cmd+O` shows the Files panel and starts a search; so does `/` in the tree, or a click in the search field.
- Type parts of the path, in any order. End with `:12` to go to a line, or `:12:5` to a line and column.
- The best match is selected. `Enter` opens the selected file in the sidebar's nvim and ends the search.
- `Up` / `Down` move through the results and preview the file once the selection rests for 150 ms; typing previews nothing. A click previews and a double-click opens.
- `Esc` ends the search and goes back to the tree, as it was.
- Letters are text, so a literal `?` is pasted: `?` shows the keys.

### git-changes

The panel's Changes tab, in place of Herdr's own Changes: the files changed in the focused pane's repository as a tree, on this Mac or the VM. Its [README](mods/git-changes/README.md) has every state and key.

- The header names the scope it lists. `u` shows `Uncommitted`: what changed against `HEAD`, staged or not, and untracked files. `b` picks a local branch and shows `vs <branch>`: what changed since `HEAD`'s merge base with it; each worktree keeps its choice. `g` picks one of the latest commits on `HEAD` and shows its changes.
- `w` picks another worktree of the repository and reviews it in the panel, with `⎇ <folder>` in the header, until the focused pane moves to another folder. It changes neither git nor the Herdr space.
- `?`, or a click on `?` in the bottom bar, lists the panel's keys, also over a picker. `Cmd+W` hides the panel.
- Picking a file shows its diff in the [app-sidebar](#app-sidebar) in `leaf diff`, as file-tree's previews do, and leaves the keyboard in the panel. Its keys are leaf's; `Cmd+Alt+Left` moves into it. `Enter` or a double-click opens the file in the sidebar's nvim.
- leaf's `y` copies the cursor's line or `V` selection as a quote for an agent: the file and lines, then the diff around them.
- `Cmd+Shift+G` (changes-panel) shows the panel on Changes with the keyboard in it, or hides it and the preview, as files-panel does for Files.
- It changes nothing in the repository: no staging, discarding or commits.

### files-panel

The Files panel on a key, as the tab bar's Files button opens it. Showing it gives Files the keyboard; hiding it gives the keyboard back to the pane or sidebar it came from, and ends the sidebar's leaf preview (see [app-sidebar](#app-sidebar)).

### fullscreen

macOS full screen on a key. The app's own commands only maximize the window.

### mux-split-new and mux-split-fork

`Cmd+Shift+N` opens a pane right of the focused one and focuses it, running what the pane shows, new: `opencode-native` with `--standalone` if it runs with it, agy with its persistent flags, or a shell for anything else. `Cmd+Shift+F` forks the OpenCode session the pane shows into a pane to its right, keeping the focus.

- Both run [`mux-split-go`](../bin/mux_split_go/README.md) on the pane's machine, so each machine needs it installed (`just mux-split-go`), and open what it prints with Herdr's `terminal.open`, right of the pane.
- If the pane closed while mux-split-go ran, nothing opens. A fork that fails after mux-split-go received the fork's session ID names it in the toast.
- The [mux-split-go README](../bin/mux_split_go/README.md#what-the-keys-do) lists what each key does for each kind of pane.
- When the pane's state does not allow the action, a toast says why and no pane opens.

### opencode-resume

After a reboot or a lost herdr-core, reopens the OpenCode session each restored terminal had open, on this Mac and every connected machine, through `opencode-resume resume` (see [`bin/opencode_resume/README.md`](../bin/opencode_resume/README.md)).

### pane-equalize

When a pane is added to a row or column of panes, or removed from it, the panes in that row or column get equal widths or heights. It works the same however the pane came or went: `Cmd+D`, `Cmd+Shift+N`, `Cmd+Shift+F`, Herdr's `terminal.open`, `Ctrl+D` or `exit`, the pane header's close button. It works in spaces on this Mac and on remote machines.

- Only that row or column changes. The row or column around it keeps its ratios, so worktree-new's 70/30 split between OpenCode and the shell stays when you split or close a pane in the top row.
- A split that makes a new row or column of two leaves it as Herdr made it, which is half and half. A mod can then resize it, as worktree-new does.
- Opening the window or connecting a machine changes nothing: ratios you set by hand stay until a pane is added to or removed from that row or column.
- Moving a pane by dragging it, swapping panes and resizing them change nothing.
- `just herdr-app` adds it to `main-copy` as a floating block that draws nothing, because Herdr runs a mod only while it is shown. To turn it off, remove the `pane-equalize` block from `main-copy`'s `floating` list.

### quiet-toast

Shows `main-copy`'s notifications in place of Herdr's `toast`, without the banners for an agent that needs you or finished.

- Every other notification, such as a mod's error or a machine that needs a login, shows as Herdr's does.
- The agent's tab and the agents list still mark it as needing you or done.
- Sounds are off separately, with `sounds.enabled: false` in `settings.json`.

### session-picker

`Cmd+P` opens Go to…, in place of Herdr's `picker`. It lists sessions on this Mac and the VM, each once, then the spaces with no session. A session is a tab with an agent in it. Each session row shows the session's space, its machine when that is not this Mac, and its tab.

The groups, top to bottom:

1. Active: an agent is working.
2. Needs you: an agent is waiting for you.
3. Recent spaces: the other sessions in the five spaces with a session that you opened last, as [space-history](#space-history) records them, except the space you are in. The spaces go newest first, and each row says when its space was opened. A space with only working or waiting sessions still takes one of the five.
4. Recent agents: every other session.
5. Spaces: every space with no session, such as one with only shells or one running `opencode mini`, which reports no status. The spaces you opened come first, newest first, then the rest in the spaces list's order. A row shows the space and its machine, and Enter goes to the space. ctrl+d does nothing on it.

Within a group, and within each recent space, sessions that finished while you weren't looking come first, then the one whose agent changed last.

Ziggity reports a status of its own, so Herdr counts it as an agent. It is not one here: a tab with only Ziggity in it is not a session, and its space is listed under Spaces when it has no session.

Typing filters sessions by space, tab or agent name, and Spaces by space or tab name. A space with a session is never listed under Spaces, even when typing leaves none of its sessions. The rows to start a new tab or a new space stay at the end.

### space-history

Records when you open each space, for session-picker's Recent spaces and the order of its Spaces, in the app's shared state under `space-history.opened`.

- Herdr keeps no such history, and runs a mod only while it is shown, so `just herdr-app` adds this mod to `main-copy` as a floating block that draws nothing.
- Each window (profile) keeps its own record, from when the block was added.

### spacer

Draws nothing. A layout block that only takes up room uses it, because the app requires every block to hold content.

### status-side

One end of the status bar, so usage-limits can sit between the two ends:

- `{"side": "left"}` shows the machine, branch and agents.
- `{"side": "right"}` shows the palette key, and opens the palette when clicked.

Herdr's `workspace-status` draws both ends in one block and cannot leave one out, so this draws each end the way it does.

### zone-nav

`Cmd+Alt+Arrows` and `prefix+Arrows` move the keyboard across what the window shows, left to right: the tab's panes, the [app-sidebar](#app-sidebar) and the panel (Files or Changes). A hidden sidebar or panel is skipped.

- Between panes, and up and down, they move as Herdr's own pane keys do.
- Right from the rightmost pane goes to the sidebar, and right again to the panel. Left goes back the same way, to the pane you left.
- From the panel, left goes to the sidebar, or to the pane when the sidebar is hidden.
- In `main-copy`, `Cmd+W` and `Cmd+Alt+H/J/K/L` go to zone-nav too (`keys.json`'s `layout:main-copy` section; other layouts have no zone-nav and keep `pane.close` and `pane.resize`). Herdr's pane commands do nothing while the sidebar has the keyboard, and act on the pane behind a panel, as Herdr still counts that pane as focused. So zone-nav acts on the area with the keyboard:
  - `Cmd+W` hides the sidebar through [app-sidebar](#app-sidebar), hides the panel and any preview, or closes the focused pane. The keyboard goes to an area that stays.
  - `Cmd+Alt+H/J/K/L` move the sidebar's or the panel's left border as the [UX contract](UX-CONTRACT.md#moving-and-resizing) describes, or resize the pane with Herdr's `pane.resize`.
- `keys.json` binds the same keys, ending in `:panel`, in `mod:file-tree` and `mod:git-changes`, which is how zone-nav knows that the panel has the keyboard. `Cmd+Shift+W` and `prefix+x` there hide the panel as `Cmd+W` does. zone-nav names no panel mod: it gives the keyboard to the mod the layout shows in the panel.
- `just herdr-app` adds it to `main-copy` as a floating block that draws nothing, so it hears its keys.

### worktree-new

The New worktree dialog on `prefix+n`, for the focused space, in the focused pane's folder.

- New branches start from `origin`'s default branch, fetched when the dialog opens, and the dialog shows that commit. Herdr's own dialog starts them from whatever the focused checkout has checked out.
- The new space's tab opens with OpenCode (`opencode-native`) on top at 70% of the height, a shell below it, and reviewr in the app-sidebar, with the keyboard on OpenCode. Moving the keyboard elsewhere while reviewr starts keeps it there; going to another tab first leaves the new tab without reviewr ([UX contract](UX-CONTRACT.md#showing-an-app)).
- If that layout can't be made, the worktree and space are kept and a warning says why. Terminals only take their new sizes while the window is drawn.
- The space menu's and the + menu's New worktree still open Herdr's dialog.

### worktree-open

Herdr's Open worktree dialog on `prefix+w`, for the focused space, as its space menu opens it.

## Pinned mods

`herdr-app/justfile` installs these at pinned versions.

### Space Ports

[Space Ports](https://github.com/teknologist/herdr-space-ports): Herdr's own spaces list (worktrees under their repository, branch and ahead/behind), with each space's listening ports under it, then, faded, the machine's other ports started from a terminal.

- Clicking a port opens `http://localhost:<port>/`.
- For a space on the VM, clicking a port first forwards it with `ssh -L`, in a herdr-core terminal that outlives the window. Right-click the port to stop the forward.
- Every 5 seconds it runs `ss` (Linux) or `lsof` (macOS) and `ps` on each machine with a space.

### Terminal IDs

[Terminal IDs](https://github.com/dendenlarin/herdr-terminal-ids): only its pane header is used, in place of Herdr's. The sidebar keeps Herdr's own agents list.

- The header has Herdr's program, folder, status and buttons, with the terminal's address beside the folder: `t51`, or `vm-us/t51` for a VM terminal.
- Clicking the address copies it and shows `Address copied`.
- The header follows Herdr 0.1.13's and always draws its border at the bottom, so it suits `main-copy`'s header at the top, not a header moved to the bottom.

### usage-limits

[usage-limits](https://github.com/nozikov/herdr-usage-limits): Claude Code's and Codex's 5-hour and weekly limits, centered in the status bar. `just herdr-app` splits the bar into thirds: Herdr's machine, branch and agents, the limits, and the palette key, with both ends drawn by [status-side](#status-side).

- Hover for every limit, the focused agent's session, OpenCode's tokens today and over 7 days, and links to [Claude Usage](https://claude.ai/settings/usage) and [Codex Usage](https://chatgpt.com/settings/usage?tab=overview). The links open in the Mac's browser, also from a `vm-us` space.
- ⚙ in the hover panel picks what the bar shows.
- With nothing to read, the bar shows `Usage` in place of its gauge icon, and the hover panel opens on Settings.
- Every 5 minutes it asks the `claude` and `codex` CLIs for their limits (no prompt, so no tokens), and reads OpenCode's database read-only.
- Readings use this Mac's sign-ins, and nothing is installed on the VM. If Codex's token expires, sign in again with `codex login`.

### Codex resets

[Codex resets](https://github.com/carlosYoko/herdr-mods/tree/main/packages/codex-usage): **Codex resets N** in usage-limits' hover panel opens a dialog listing the banked resets with their expiry.

- **Use…** picks one, and only **Confirm and use 1 reset** spends it, through `codex app-server`. A redeemed reset makes the bar read Codex again.
- Resets, like usage-limits' readings, use this Mac's Codex sign-in, also from a `vm-us` space: redeeming spends a reset of the account signed in on this Mac.
- The count comes with the bar's Codex reading.
- Only the dialog and its helper are installed, not the tab bar widget they ship with, and nothing runs the package's installer.
- Claude has no reset here; its usage page has any it offers.

The [patches](patches/) to usage-limits and Codex resets make the changes described in these two sections.

### Herdr Power Tools

Two mods from [Herdr Power Tools](https://github.com/stefanoginella/herdr-powertools), Git Diff and Back and Forward, and the icons of its File Explorer. Its other mods and its layout are not installed; `just herdr-app` removes File Explorer, Go to File, File Editor, its link handler `editor-links` and Project Search where a home has them.

`Cmd`-click on a file path in a terminal is Herdr's own.

#### File icons

The [Material Icon Theme](https://github.com/material-extensions/vscode-material-icon-theme) icons that File Explorer ships, at the same pin, copied into the app's `mods/file-icons/` for [file-tree](#file-tree), with their tables converted to `map.json`. They are not in this repository. `herdr-app check` refuses the folder, as it has no `main.js`; the icons in file-tree's rows show that it loads.

#### Git Diff

[Git Diff](https://github.com/stefanoginella/herdr-powertools/blob/main/docs/git-diff.md): a diff pane beside the terminals. Upstream opens it from File Explorer's Open Diff, which is not installed, so no key or menu here opens it. [git-changes](#git-changes) is the Changes panel.

#### Back and Forward

[Back and Forward](https://github.com/stefanoginella/herdr-powertools/blob/main/packages/back-and-forward/RECIPE.md): two arrows at the right end of the status bar that go back and forward through the tabs and spaces you visited, as a browser does through pages.

- `Cmd+Shift+Left` and `Cmd+Shift+Right` go back and forward, as the arrows and the palette's Go Back and Go Forward do.
- Each step brings back the pane that had focus and the panel that showed (Files, Changes or none). Closed tabs are skipped.
- Right-click an arrow for Recent workspaces, the spaces you visited, newest first.
- The history is kept across restarts: up to 100 tab visits and 100 spaces.
- Alt plus a mouse side button goes back or forward anywhere in the window. A side button without Alt does nothing over a terminal, since that needs Power Tools' `pane-names` header, which isn't installed.

## Install and upgrade

```sh
just --justfile herdr-app/justfile install    # reinstall the pinned versions
just --justfile herdr-app/justfile test       # test our mods, and the usage patches on the pinned sources (fetches them)
```

To upgrade a pinned mod, change its pin in `herdr-app/justfile` (`space_ports_commit`, `usage_limits_commit`, `codex_usage_commit`, `terminal_ids_commit` or `powertools_commit`) and run `just herdr-app`, with the app open.

Installed pinned mods stay in `~/.config/herdr-app/mods/`, outside this repository. Space Ports, usage-limits, codex-resets, Terminal IDs, the Power Tools mods and `file-icons` are copied, not linked: Herdr loads a linked mod's code but not its icons, and draws a linked usage-limits blank.

The installers all change `main-copy`, in this order:

1. `install` clones Herdr's `main` layout as `main-copy` where the home has none (`herdr-app do layout.clone`), since Herdr's own layouts are read-only.
2. git-changes' step puts it in the Changes tab and removes gitview's mods, which it replaced.
3. Space Ports' step puts it in place of `main-copy`'s spaces list.
4. The app sidebar's step adds its block, hidden, and the floating copy of the mod that takes its keys.
5. space-history's step adds its floating block.
6. zone-nav's step adds its floating block.
7. pane-equalize's step adds its floating block.
8. quiet-toast's step makes it the mod that shows notifications.
9. usage-limits' step makes the status bar's three blocks. It checks every mod before it changes `main-copy`, keeps a status bar it already made as it is, sizes and props included, and leaves a status bar it doesn't recognize untouched.
10. Terminal IDs' step puts its header on the panes.
11. file-tree's step copies `file-icons` and puts file-tree in the Files tab.
12. Power Tools' step adds Back and Forward's `back-forward` block at the status bar's right end as upstream's layout has them. It removes Project Search's `search` panel tab and `search-keys` block, and `editor-links` from the link handlers. usage-limits' step keeps the status bar it made with that block after it.

## Profiles

A profile is a second Herdr window whose spaces, tabs and terminals are kept apart from the main window's, with the same setup:

```sh
herdr-profile setup work --local   # set up without the main window's machines
herdr-profile setup work           # set up or refresh, with the machines
herdr-profile open work            # open (or bring forward) the "work" window; sets up a missing profile, with machines
herdr-profile list                 # show the profiles
herdr-profile refresh              # set up every profile again, with machines
herdr-profile remove work          # delete its home; close its window first
```

`herdr-profile` is in `bin/herdr_profile/`; install it with `just herdr-profile`.

- `--local` skips the machines on that run only; a later `setup` or `refresh` without it adds them.
- To add the VM to a local profile later, run `hc machine add vm-us --session <name>` in its window. Without `--session`, its VM terminals share the main window's session there.
- `remove` deletes `~/.config/herdr-app-<name>`. Its terminals keep running in its herdr-core session, and opening the name again picks them up.

`open` starts the app with two variables, as Herdr's own `scripts/sandbox` does to run a second app:

- `HC_SESSION=<name>`: the window's terminals run in a herdr-core session of their own. Spaces, tabs and panes are stored there, so they are per profile.
- `HERDR_APP_HOME=~/.config/herdr-app-<name>`: the window's own home, which the app allows one window each.

The profile's home gets the main home's setup:

| Item | In the profile's home |
| --- | --- |
| `settings.json`, `keys.json`, `themes/`, the mods in `herdr-app/mods/` | linked to this repository, so edits reach every window; `setup` and `refresh` remove the links to themes and mods deleted from it |
| Space Ports, usage-limits, codex-resets, Terminal IDs, the Power Tools mods and `file-icons` | copied from `~/.config/herdr-app/mods/`, as linked mods lose their icons; `setup` and `refresh` remove any other folder in the profile's `mods/` that is neither a link nor a mod Herdr ships, such as a mod gone from the main home or a test-only mod |
| `layouts/main-copy.json` | copied from the main home with the sidebar block hidden and empty, since the sidebar records which terminal it shows in the layout |
| `shared.json` (mod state and the window's layout), `view.json`, `window.json`, `data/` | the window's own; a new profile starts on `main-copy`, without Herdr's first-run welcome |
| Machines (`hc machine ls` in the profile's session) | the main session's machines, each reached in a session of the profile's name there, so the profile's VM spaces are apart from the main window's |

`just herdr-app` sets up only the main app; run `herdr-profile refresh` after it to update the profiles. A refresh copies `main-copy` again.

## Not carried over

- `prefix+;` (last pane), `prefix+Tab` (Navigator jump back), `prefix+[` (copy mode), `prefix+d` (detach) and `prefix+q` (reload): the app has no equivalent command; it reloads its files by itself.
- `Ctrl+H/J/K/L` across Neovim splits: the archived `dotfiles.nav-wrap` drove the `herdr` CLI. The app's `pane.go` does not know about Neovim, so binding these keys to it would break split movement inside Neovim.
- Navigator, and the tab bar's branch and host segments: these would need app mods. Reviewr runs in the app-sidebar instead of as a Herdr plugin.

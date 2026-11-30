# Herdr app

The Herdr app (`herdr-app`) is Herdr's desktop window. It runs on its own core,
`hc`, separate from the archived `herdr` CLI and Sheprd setup in [`.archive/herdr/`](../.archive/herdr/README.md):
it does not read `config.toml`, its plugins or its prefix keys, and it has its
own spaces and terminals.

## Setup

```sh
just herdr-app
```

This links `settings.json`, `keys.json`, `themes/` and `mods/` into `~/.config/herdr-app/` and
installs the [mods](#mods) (macOS only, with the app open). The app creates both
files on its first start, so on a machine where it has already run, move them
aside first:

```sh
mv ~/.config/herdr-app/settings.json ~/.config/herdr-app/settings.json.before-dotfiles
mv ~/.config/herdr-app/keys.json ~/.config/herdr-app/keys.json.before-dotfiles
just herdr-app
```

Everything else in `~/.config/herdr-app/` is written by the app (its
`AGENTS.md`, type files, shipped layouts and mods, window and view state) and
stays out of this repository. Edits apply live; an invalid file leaves the last
good version running and writes the reason to `settings.error` or `keys.error`.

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

The app saves choices made in its Settings window and zoom keys into this file,
in its own field order, so they show up as changes to the repository copy;
commit the ones you want to keep.

## Keys

`keys.json` is the app's default key map plus the `Ctrl+Space` prefix keys from
`herdr/config.toml`, two launchers and the mods' keys. Because the file
is edited, app upgrades no longer add new default shortcuts to it; compare with
`herdr-app commands` after an update and add them by hand.

| Keys | Action | Replaces |
| --- | --- | --- |
| `Cmd+Shift+O` | New OpenCode tab in the current folder | `prefix+Shift+O` |
| `Cmd+Shift+M` | New tab picking and watching a Markdown file with Leaf | `prefix+v` |

Prefix keys are written as key sequences, such as `"ctrl-space %"`:

| Keys | Action |
| --- | --- |
| `prefix+c` / `prefix+1..9` / `prefix+p` | New tab / select tab / previous tab |
| `prefix+$` | Rename the tab |
| `prefix+"` / `prefix+%` | Split down / right |
| `prefix+x` / `prefix+z` | Close / zoom pane |
| `prefix+Arrows` | Focus pane |
| `prefix+Shift+H/J/K/L` | Swap pane |
| `prefix+Shift+C` | New space |
| `prefix+n` / `prefix+w` | New worktree / open a worktree of the space's repo |
| `prefix+g` / `prefix+Shift+O` / `prefix+v` | Ziggity / OpenCode / Leaf tab |
| `prefix+?` | Help |

Default navigation: `Cmd+T` new tab, `Cmd+1..9` tabs, `Ctrl+1..9` spaces,
`Cmd+D` / `Cmd+Shift+D` split right / down, `Cmd+Alt+Arrows` focus pane,
`Cmd+Alt+Shift+Arrows` swap pane, `Cmd+Shift+Enter` zoom, `Cmd+]` / `Cmd+[`
next / previous agent, `Cmd+/` help.

## Mods

Mods of this repository, in `mods/`, linked into the app by `just herdr-app`:

- `app-sidebar`: a full-height sidebar between the panes and the right panel,
  showing one terminal app at a time. Each tab has its own instance of each app,
  started on the tab's machine in its focused pane's folder; hiding the sidebar
  leaves the app running, and switching tabs shows that tab's app or hides the
  sidebar. The apps are in `mods/app-sidebar/apps.js`: add one there and bind a
  key to `app-sidebar.toggle:<name>`. While the sidebar shows nvim on this Mac,
  gitview's Enter opens files in it; on the VM gitview opens its own nvim.
  reviewr comes from mise; `just reviewr` links its settings,
  [`reviewr/config.toml`](../reviewr/config.toml), on each machine.
- `spacer`: draws nothing, for a layout block that only takes up room (the app requires every block to hold content).
- `status-side`: one end of the status bar, so usage-limits can sit between them:
  `{"side": "left"}` shows the machine, branch and agents, `{"side": "right"}` the
  palette key, which opens the palette when clicked. Herdr's `workspace-status`
  draws both ends in one block and has no option to leave one out, so this draws
  each end as it does (`~/.config/herdr-app/mods/workspace-status/main.js` as
  installed on 2026-11-28, SHA-256 `bdc4e1b46865…`); compare after a Herdr update.
- `files-panel`: the Files panel on a key, as the tab bar's Files button does.
- `fullscreen`: macOS full screen on a key; the app's own commands only maximize the window.
- `session-picker`: Go to… on `Cmd+P`, in place of Herdr's `picker`, on this
  Mac and the VM. It lists agent sessions (tabs with an agent), each once with
  its space (and its machine, for a VM space): **Active** (an agent working),
  then **Needs you**; **Recent spaces**, the other sessions in the five spaces
  with a session you opened last (from `space-history`, leaving out the one you
  are in, whatever their sessions are doing), space by space with the one
  opened last first, each row with "opened 5m ago"; and **Recent agents**, the
  rest. Within each of those and within each recent space, finished while you
  weren't looking first, then newest agent change first.
  Ziggity reports a status of its own, so Herdr counts it as an agent; its tabs
  are left out, as are tabs with no agent. Typing filters by space, tab or
  agent name; the new tab and new space rows stay at the end. A copy of the
  shipped `picker` (`~/.config/herdr-app/mods/picker/main.js` as installed by
  Herdr 0.1.18). Ours: `sessions.js` (which sessions, in what order), the
  section heads and session rows in `rows()` and `render()`, and the selection
  kept by row
  (`key()`, `at()`, the key, wheel and submit handlers) so it stays on its
  session as sessions move; the "earlier" fold is dropped. The space colors,
  avatars, scrolling strip and new tab / new space rows are Herdr's; compare
  after a Herdr update.
- `space-history`: records when you open each space, for `session-picker`'s
  Recent spaces, in the shared state `space-history.opened`. Herdr keeps no such
  history and runs a mod only while it is shown, so `just herdr-app` adds it to
  `main-copy` as a floating block that draws nothing. Each window (profile) has
  its own record, starting from when the block was added.
- `opencode-resume`: after a reboot or a lost herdr-core, reopens the OpenCode session each restored terminal had open, on this Mac and every connected machine, through `opencode-resume resume` (see `bin/opencode_resume/README.md`).
- `worktree-new`: the New worktree dialog on `prefix+n`, for the focused space,
  in the focused pane's folder. Unlike Herdr's own, new branches start from
  `origin`'s default branch, fetched when the dialog opens, and the dialog shows
  that commit; Herdr's starts them from whatever the focused checkout has
  checked out. The new space's tab opens with OpenCode (`opencode2`) on top at
  70% of the height, a shell below it, and reviewr in the `app-sidebar`, with the
  keyboard on OpenCode. If that layout can't be made (the window must be drawn
  for terminals to take their new sizes), the worktree and space are kept and a
  warning says why. The space menu's and the + menu's New worktree still open
  Herdr's dialog.

  It is a copy of Herdr's shipped `worktree` mod
  (`~/.config/herdr-app/mods/worktree/main.js` as installed on 2026-11-19,
  SHA-256 `42af23c34956…`). When a Herdr update changes that file, compare it
  with this list:

  - Copied as is: `place`, `slug` (so both dialogs put a branch in the same
    folder), `git`, the `worktree add` call for a branch that exists, and the
    New dialog's layout.
  - Copied and trimmed: `root` (no Windows paths), `repoOf` (main checkout and
    name only), the remote home lookup (no PowerShell fallback), the
    `{ branch }` prop that creates at once.
  - Ours: `base()` fetches `origin`'s default branch into
    `refs/remotes/origin/<branch>` and new branches start from that exact commit
    with `--no-track`; the dialog shows the commit; a failed fetch blocks Enter;
    the space and folder come from the focus when the dialog opens; `space.new`
    starts `opencode2` and `arrange()` splits, sizes and opens reviewr.
  - Dropped: the Open and Remove actions, submodule checks, and the `tab` and
    `argv` props.
- `worktree-open`: Herdr's Open worktree dialog on a key, for the focused space,
  as its space menu opens it.

`herdr-app/justfile` installs these at pinned versions:

- [herdr-gitview](https://github.com/ChmaraX/herdr-gitview): diffs, staging,
  commits and review notes for agents in the Changes panel.
- [Space Ports](https://github.com/teknologist/herdr-space-ports): Herdr's own spaces list (worktrees under their repository, branch and ahead/behind) with each space's listening ports under it, then, faded, the machine's other ports started from a terminal. Clicking a port opens `http://localhost:<port>/`; for a space on the VM it first forwards the port with `ssh -L` (a herdr-core terminal that outlives the window; right-click the port to stop it). Every 5 seconds it runs `ss` (Linux) or `lsof` (macOS) and `ps` on each machine with a space.
- [filetree](https://github.com/cybertron288/herdr-mods/tree/main/filetree):
  the panel's Files tab, in place of Herdr's own tree. It follows the focused
  terminal's folder, also on the VM, and shows the branch, changed files with
  `+N −N`, a filter that searches unopened folders, and a preview. It runs
  read-only `git`, `ls` and `du`. Its optional Claude Code hook (`bridge.ts`,
  for the Recent tab) is left off. Enter or a double-click opens the file in
  the tab's sidebar nvim (`app-sidebar.open:<path>`, set as its config's
  `open`), starting it if needed, on this Mac or the VM. Upstream filetree only previews files in a VM space; `just herdr-app` patches that out. `p` still previews.
- [Terminal IDs](https://github.com/dendenlarin/herdr-terminal-ids): only its pane header, in place of Herdr's: the same program, folder, status and buttons, with the terminal's address (`t51`, or `vm-us/t51` for a VM terminal) beside the folder. Clicking the address copies it and shows `Address copied`. Its agents list is not used; the sidebar keeps Herdr's own. Its header follows Herdr 0.1.13's and always draws its border at the bottom, so it suits `main-copy`'s header at the top, not one moved to the bottom.
- [usage-limits](https://github.com/nozikov/herdr-usage-limits): Claude Code's
  and Codex's 5-hour and weekly limits, centered in the status bar, which `just
  herdr-app` splits into thirds: Herdr's machine, branch and agents, the limits,
  and the palette key (both ends drawn by `status-side`). Hover for every limit, the focused agent's
  session, OpenCode's tokens today and over 7 days, and links to
  [Claude Usage](https://claude.ai/settings/usage) and
  [Codex Usage](https://chatgpt.com/settings/usage?tab=overview), which open in
  the Mac's browser even from a `vm-us` space. Every 5 minutes it asks the
  `claude` and `codex` CLIs for their limits (no prompt, so no tokens), and
  reads OpenCode's database read-only. ⚙ in the hover panel picks what the bar
  shows.
- [Codex resets](https://github.com/carlosYoko/herdr-mods/tree/main/packages/codex-usage):
  **Codex resets N** in the hover panel opens a dialog listing the banked
  resets with their expiry. **Use…** picks one, and only **Confirm and use 1
  reset** spends it, through `codex app-server`; a redeemed reset makes the bar
  read Codex again. The count comes with the bar's Codex reading. Only the
  dialog and its helper are installed, not the tab bar widget they ship with,
  and nothing runs the package's installer. Claude has no reset here; its
  usage page has any it offers.

The [patches](patches/) center the bar, show `Usage` in place of its gauge
icon when there is nothing to read (the hover panel then opens on Settings),
add the links and resets below either panel, keep the helper beside the
dialog and signal a redeemed reset. Readings and
resets use this Mac's sign-ins, and nothing is installed on the VM; if Codex's
token expires, sign in again with `codex login`. The install checks every mod
before it changes `main-copy`, keeps a status bar it already made as it is,
sizes and props included, and leaves one it doesn't recognize untouched.

| Keys | Action |
| --- | --- |
| `Cmd+E` / `prefix+r` | Show or hide the tab's nvim / reviewr in the sidebar |
| `Cmd+Shift+E` | Show or hide the Files panel |
| `Ctrl+Cmd+F` | Enter or leave full screen |
| `Cmd+Shift+R` | Reopen OpenCode sessions in terminals restored after a restart |
| `Cmd+Shift+G` / `Cmd+G` | gitview in the Changes panel / in a tab of its own |

```sh
just --justfile herdr-app/justfile install    # reinstall the pinned versions
just --justfile herdr-app/justfile uninstall  # stock Changes panel again
just --justfile herdr-app/justfile test       # test the usage patches on the pinned sources (fetches them), and session-picker
```

`gitview.toml` is gitview's config, linked to
`~/.config/herdr/plugins/config/chmarax.gitview/config.toml`. It sets gitview
to 35% of the tab. The sidebar takes 40% of the width beside the right
panel (weight 0.6667 against the panes' 1). Showing the sidebar sets both weights again, since the app rewrites them when the panel or sidebar is shown or hidden; a width dragged by hand lasts until the sidebar is next shown.

To upgrade, change `gitview_version`, `space_ports_commit`, `filetree_commit`, `usage_limits_commit`, `codex_usage_commit` or `terminal_ids_commit`
in `herdr-app/justfile` and run `just herdr-app`, with the app open. Installed
mods stay in `~/.config/herdr-app/mods/`, outside this repository. Space
Ports, filetree, usage-limits, codex-resets and Terminal IDs are copied, not linked, because Herdr loads a linked mod's
code but not its icons, and draws a linked usage-limits blank. gitview's installer clones Herdr's `main` layout as
`main-copy`, Herdr's own layouts being read-only; Space Ports' step then
puts it in place of `main-copy`'s spaces list, filetree's puts filetree in the
Files tab, the app sidebar's adds its block and the hidden floating copy
that takes its keys, and Terminal IDs' puts its header on the panes.

gitview's installer adds its keys only where free, and replaces the `keys.json`
symlink with a file while doing so. `just herdr-app` copies that file back to
`herdr-app/keys.json` and relinks it, so its keys show up as a change to commit.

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
| `settings.json`, `keys.json`, `themes/`, the mods in `herdr-app/mods/` | linked to this repository, so edits reach every window |
| gitview, Space Ports, filetree, file-icons, usage-limits, codex-resets and Terminal IDs | copied from `~/.config/herdr-app/mods/`, as linked mods lose their icons |
| `layouts/main-copy.json` | copied from the main home with the sidebar block hidden and empty, since the sidebar records which terminal it shows in the layout |
| `shared.json` (mod state and the window's layout), `view.json`, `window.json`, `data/` | the window's own; a new profile starts on `main-copy` |
| Machines (`hc machine ls` in the profile's session) | the main session's machines, each reached in a session of the profile's name there, so the profile's VM spaces are apart from the main window's |

`just herdr-app` sets up only the main app; run `herdr-profile refresh` after it to update the profiles. A refresh copies `main-copy` again, so a sidebar width dragged in a profile's window goes back to the main window's.

## Not carried over

- `prefix+;` (last pane), `prefix+Tab` (Navigator jump back), `prefix+[`
  (copy mode), `prefix+d` (detach) and `prefix+q` (reload): the app has no
  equivalent command; it reloads its files by itself.
- `Ctrl+H/J/K/L` across Neovim splits: the archived `dotfiles.nav-wrap` drove
  the `herdr` CLI. The app's `pane.go` does not know about Neovim, so binding
  these keys to it would break split movement inside Neovim.
- Pane resize keys: the app has no pane resize command; drag the divider.
- Navigator, and the tab bar's branch and host segments: these would need app
  mods. Reviewr runs in the `app-sidebar` instead of as a Herdr plugin.

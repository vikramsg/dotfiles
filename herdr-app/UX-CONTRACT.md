# Herdr workspace UX contract

The expected behaviour of the keyboard and focus across `main-copy`'s working areas: the tab's panes, the app sidebar (nvim, reviewr and file previews) and the panel on the right (Files, Changes and any panel added later). The Spaces/Agents sidebar on the left is not one of them.

- **One edge.** Exactly one working area shows the accent edge: the one that receives the next key.
- **Shared shortcuts.** The panes, the app sidebar and both panels share the workspace shortcuts below, from lists, search fields, pickers, menus and help alike. A dialog keeps the keyboard until it closes.
- **Nothing behind.** A shortcut pressed in a panel never acts on the pane behind it. Moving, resizing and closing act on the panel; pane-only shortcuts, such as split, zoom, swap and the mux splits, do nothing there.

## Moving and resizing

- `Cmd+Alt+Arrows`, or `Ctrl+Space` then an arrow, moves the keyboard and the edge to the next visible area that way. A hidden sidebar or panel is skipped, and left out of the sidebar goes back to the pane you came from.
- `Cmd+Alt+H/J/K/L` moves the focused area's border left / down / up / right by 40 px, as dragging it does, and the keyboard stays. Where there is no border to move that way, nothing moves.
  - Panes move their own borders.
  - The app sidebar and the panel move their left border: `H` widens them, `L` narrows them, within their minimum and maximum widths. Moving the sidebar's border leaves the panel's width as it is.
  - The sidebar's width is kept per tab, whether set by keyboard or by dragging.

## In each area

| Area | Keys |
| --- | --- |
| Terminal pane | Everything but the workspace shortcuts goes to the program in it. |
| App sidebar | The app handles its own scrolling and ordinary keys; workspace shortcuts stay with Herdr. `Cmd+W` hides the sidebar. |
| Panel | Every action has a key, shown beside it in menus and in the panel's help. `?`, or a click on `?` in the bottom bar, shows the help in any state; `Up` and `Down` scroll it, and `?` or `Esc` closes it. `Esc` closes one thing at a time, leaving what was under it as it was: focus, selection, scroll position, typed text. From the list, `Esc` gives the keyboard back to the pane or sidebar. `Cmd+W` hides the panel. |
| Panel list | Plain arrows move the selection. Selecting a file previews it in the sidebar and leaves the keyboard in the list: a click at once, an arrow once it rests for 150 ms. Opening it, with `Enter` or a double-click, moves the keyboard to the editor. |
| Panel search field or picker | Letters are text. Typing filters and selects the best match without previewing it. `Up` and `Down` move through the results while the field keeps the keyboard. `Enter` picks, and `Esc` goes back to the list. A literal `?` is pasted, as `?` shows the help. |

## Files

The Files panel's [keys and actions](README.md#file-tree):

- Search lists the project's files on the tree's machine. Typing never opens or previews a match; `Enter` or a double-click opens it in the editor.
- New File, New Folder, Rename, Delete and Copy Path each have a key, and a menu on right-click or `Shift+F10` that shows those keys. The menu's keys act on the entry it was opened for.
- Adding makes any missing folders on the way, then selects the new entry and scrolls to it.
- An action runs on the machine the tree is on and never replaces an existing file or folder. Delete asks first, removes a folder with everything in it and a link as itself, and refuses when the entry changed since you confirmed.
- A menu, prompt or confirmation belongs to the folder it was opened in: moving to another folder closes it.

## Showing an app

- An app's own shortcut, such as `Cmd+E` for nvim or `Ctrl+Space r` for reviewr, shows the app and gives it the keyboard, or hides it when it is already showing.
- When the workspace shows an app by itself, such as reviewr in a new worktree's tab, the keyboard stays where you last put it. If you moved to another tab first, the app does not appear there. If the app cannot be shown, everything else is kept and one warning says why.

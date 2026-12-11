# Herdr workspace UX contract

- **One edge.** Exactly one working area shows the accent edge: the one that receives the next key.
- **One way to move.** `Cmd+Alt+Arrows`, or `Ctrl+Space` then an arrow, moves the keyboard and the edge between the tab's panes, the app sidebar (nvim, reviewr and file previews) and the explorer on the right (Files or Changes), including the explorer's search fields, pickers and menus.
- **Excluded:** the Spaces/Agents sidebar on the left.

## Moving

- A hidden sidebar or explorer is skipped.
- Left out of the sidebar goes back to the pane you came from.
- A dialog keeps the keyboard until you close it.

## In each area

| Area | Keys |
| --- | --- |
| Terminal pane | Everything but the workspace shortcuts goes to the program in it. |
| App sidebar | The app handles its own scrolling and ordinary keys; workspace shortcuts stay with Herdr. |
| Explorer list | Plain arrows move the selection. Selecting a file previews it in the sidebar and leaves the keyboard in the list; opening it, with `Enter` or a double-click, moves the keyboard to the editor. |
| Explorer search field | Typing filters. `Up` and `Down` select the previous and next result and scroll it into view while the query keeps the keyboard. `Enter` opens the selection, and `Esc` goes back to the list. |

## Showing an app

- An app's own shortcut, such as `Cmd+E` for nvim or `Ctrl+Space r` for reviewr, shows the app and gives it the keyboard, or hides it when it is already showing.
- When the workspace shows an app by itself, such as reviewr in a new worktree's tab, the keyboard stays where you last put it. If you moved to another tab first, the app does not appear there. If the app cannot be shown, everything else is kept and one warning says why.

## Current limitations

- **Files search keys (reported).** `Up` and `Down` in the Files search field were reported not to move the selection. Check them with real keys, also after `keys.json` reloads.
- **`Cmd+W` in Files.** While Files has the keyboard, Herdr still counts the pane behind it as focused, so `Cmd+W` closes that pane.
- **Changes' pickers and menu (unverified).** `Cmd+Alt+Arrows` out of a Changes picker's search field or its shortcuts menu has not been tried with real keys.

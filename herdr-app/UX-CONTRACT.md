# Herdr workspace UX contract

How the keyboard and the focus edge must behave across `main-copy`'s working areas, which mods keep it, and how to check it. A target behaviour that does not hold yet is listed under [Current limitations](#current-limitations), not described as working. `prefix` is `Ctrl+Space`.

## Requirement

- **One focus edge.** Exactly one working area shows the accent edge: the one that receives the next key.
- **One directional shortcut.** `Cmd+Alt+Arrows` (and `prefix+Arrows`) moves the keyboard and the edge between every working area: the tab's terminal panes, the app sidebar (nvim, reviewr and leaf previews) and the right explorer (Files or Changes), including the explorer's nested controls (search fields, pickers and the shortcuts menu).
- **Excluded:** the left Spaces/Agents sidebar.

## Working areas

| Area | Owner | Expected |
| --- | --- | --- |
| Terminal panes | Herdr, [zone-nav](README.md#zone-nav) | Unmodified keys go to the terminal. The directional shortcut moves to the visible neighbour; right from the rightmost pane goes to the sidebar, then the explorer. |
| App sidebar | [app-sidebar](README.md#app-sidebar) | The focused app or preview handles its own scrolling and ordinary keys; workspace shortcuts, the directional one included, stay with Herdr. Left returns to the pane it was entered from; right enters the visible explorer. |
| Explorer: Files tree and search | [file-tree](README.md#file-tree) | In the search field, Up and Down select the previous and next result and scroll it into view while the query keeps the keyboard; Enter opens the selected result; Esc returns to the tree. These work from real keystrokes, also after `keys.json` reloads. |
| Explorer: Changes tree, pickers and shortcuts menu | [git-changes](README.md#git-changes) | Plain arrows move within the list or menu that has the keyboard; the directional shortcut leaves it. |

A hidden sidebar or explorer is skipped. A modal dialog owns input until it is dismissed.

## Current limitations

- **Files search keys (reported).** Up and Down pressed in the Files search field were reported not to move the selection. Check it with real keys, also after `keys.json` reloads, before relying on the search row above.
- **`Cmd+W` in Files (documented).** While Files has the keyboard, Herdr still counts the pane behind it as focused, so `Cmd+W` closes that pane.
- **Changes' nested controls (unverified).** `keys.json` binds the directional shortcut for `mod:git-changes`; whether it reaches the picker's search field and the shortcuts menu has not been checked with real keys.

## Showing an app in the sidebar from another mod

Keys toggle the sidebar; other mods ask it to show an app. Only the sidebar knows its terminals, their labels and its layout block, so a caller never needs a terminal address or a block id.

| | Toggle (`Cmd+E`, `prefix+r`) | Show request (`app-sidebar.show`) |
| --- | --- | --- |
| App already shown in this tab | Hides it | Leaves the same terminal shown |
| App not shown | Shows it, starting it if needed, and gives it the keyboard | Shows it, starting it if needed; the keyboard stays where it is |
| Answer | None | `shown`, `superseded` or `failed` with a reason |

A show request:

- Answers `shown` only once the sidebar's block shows a live instance of the app in the requested tab.
- Is `superseded` when the requested tab is no longer the focused one, before the app starts or after it started. It then changes nothing on screen, ends an instance it started itself and keeps an instance the tab already had.
- Has a deadline: the time the caller stops waiting, 15 s after it is sent. A request the sidebar reaches later, for example behind slow commands queued ahead of it, or still starting at the deadline, does not change what the window shows.
- Is `failed` when the app does not start, Herdr does not list it within 5 s, it is not running, or the block does not show it running. An instance the request started is then ended; one the tab already had is kept. A caller that gets no answer by the deadline treats the request as failed.

### New worktree

After [worktree-new](README.md#worktree-new) creates the worktree and its space:

1. OpenCode on top at 70% of the height, a shell below.
2. If the new tab is still the focused one, OpenCode gets the keyboard, once.
3. reviewr is shown in the tab's sidebar through a show request. Its completion never moves the keyboard: a pane or area the user picked in the meantime keeps it.
4. On `failed`, the worktree and space are kept and one warning says why. On `superseded` (the user went to another tab first) there is no warning, and the new tab has no reviewr until `prefix+r`.

## Checks

`herdr-app do` runs commands without Herdr's key dispatch or real focus events, so it checks logic, layout and the answer of a show request, not where a real key goes. A screenshot shows the edge, not who receives the next key.

- **Logic:** `just --justfile herdr-app/justfile test`. `tests/sidebar-show-contract.test.js` runs the sender's request through the sidebar's parser and decisions, including a repeated request, a tab change during the start, a request delivered after its deadline and a sidebar that never answers.
- **Layout and answers:** in a disposable profile with `main-copy` and its full mod set (`git-changes`, `app-sidebar`, `file-tree`, `pane-equalize`, `zone-nav`), locally and on `vm-us`: compare terminal ids, pane sizes, the shown block and `herdr-app status`' focused pane before and after.
- **Real input**, before merging any change to keys, focus or an input: type into the area that should have the keyboard, move with `Cmd+Alt+Arrows` across every area and back, and repeat the change's own keys after `keys.json` reloads.

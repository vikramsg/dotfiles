# Herdr UX contract

General interaction principles for every working surface, panel, list, picker, and overlay in Herdr. New surfaces and mods follow these rules so the workspace feels like one keyboard-first tool.

## Focus

- **One visible focus.** Exactly one working surface shows the focus indicator at a time: the one that receives the next key.
- **Focus is never stolen.** Background or automatic actions never take focus from where you put it or intrude into another tab. Browsing or previewing keeps focus where you are; only an explicit open, toggle, or move transfers it.
- **Dialogs hold focus.** A dialog or confirmation keeps the keyboard until it closes.

## Surfaces

- **Same controls everywhere.** Every working surface—panes, sidebars, and panels—uses the same key combos to move between surfaces, resize borders, and close or hide. Hidden surfaces are skipped when moving.
- **No bleed-through.** Keys pressed in a surface never act on a surface behind it. Shortcuts that do not apply to the focused surface do nothing there.
- **Keyboard and pointer parity.** Resizing by keyboard moves the focused surface's border without moving focus, matching dragging.

## Keyboard and discoverability

- **Keyboard-first.** Every action has a keyboard path, not only a pointer path.
- **Discoverable in place.** Keys are shown beside their actions in menus and in a surface's help, and help is reachable from any state of that surface.

## Lists, pickers, and search

- **Keyboard navigation.** Every list, picker, and scrollable overlay (including help) navigates with arrow keys as well as `PageUp` and `PageDown`, keeping the selection in view.
- **Type to filter.** In any search field or picker, typing filters the results while the field keeps the keyboard. Arrow keys, `PageUp`, and `PageDown` move through matches without committing until you confirm (`Enter`).

## Escape and safety

- **Layered `Esc`.** `Esc` closes one layer at a time (menu or prompt → search → surface) without discarding what was underneath (focus, selection, scroll position, typed text). From a panel's base state, `Esc` returns focus to the previous working surface.
- **Scoped and non-destructive.** Menus, prompts, and confirmations belong to the context they were opened in and close when that context changes. Actions never silently overwrite existing work.

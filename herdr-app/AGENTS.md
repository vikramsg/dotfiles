Herdr drops `keys.json` bindings for mods missing from the home's `mods/` without an error, and reloads `keys.json` only when the file it links to gets a new mtime, so a refresh puts every mod in place before advancing that mtime and relinking `keys.json`.

## UX invariants

Use the [UX contract](UX-CONTRACT.md) as a design and verification doc, not for implementation notes.

Every mod and layout change in `herdr-app` keeps these. When a design or implementation cannot keep one, raise it before going on.

- **One focus at a time:** never leave two panes, blocks or panels looking focused, and never let GPUI keyboard focus sit in one zone while Herdr's pane focus sits in another.
- **Shortcut parity:** a mod that adds a zone outside the panes, such as `app-sidebar` or a right panel, checks up front what every global pane binding in `keys.json` does while that zone has the keyboard, such as `zone-nav.go`, `pane.close` and `pane.resize`.
- **Real input:** a searchable list handles arrow keys and Escape from real keystrokes, and still does after `keys.json` reloads. Every scrollable view, previews included, scrolls from the keyboard.
- **Full-stack check:** a layout, focus or key change is checked in `main-modded` with its full mod set active (`git-changes`, `app-sidebar`, `file-tree`, `pane-equalize`, `zone-nav`), not only beside blank terminal panes.

## Mod state

Keep non-trivial state and decisions in plain JS modules that import neither `herdr` nor `gpui-kit`, tested with `node --test` in `tests/`, as `zone-nav/zones.js`, `file-tree/tree.js` and `app-sidebar/state.js` are. The `View` in `main.js` then only wires them to the app.

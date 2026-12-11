Herdr drops `keys.json` bindings for mods missing from the home's `mods/` without an error, and reloads `keys.json` only when the file it links to gets a new mtime, so a refresh puts every mod in place before advancing that mtime and relinking `keys.json`.

## Designing mods

Mods are tested in a background window, where some focus events never fire (see the `herdr-app` skill), so design them to be checked there:

- Read focus at render time: a layout node's `focus` border for layout blocks, and `FocusHandle.is_focused()` and `focused()` in mods. Do not keep flags updated by `focus` and `blur` events.
- A text input (`InputState`, `TextareaState`, `EditorState`) has no `is_focused()`. When styling needs its focus, keep one boolean set by its `focus` and `blur` handlers, and hang nothing else off those events.
- Keep non-trivial state and decisions in plain JS modules that import neither `herdr` nor `gpui-kit`, tested with `node --test` in `tests/`, as `zone-nav/zones.js`, `file-tree/tree.js` and `app-sidebar/state.js` are. The `View` in `main.js` then only wires them to the app.

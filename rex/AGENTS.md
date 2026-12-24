# Rex

## UX invariants

Use the [UX contract](UX-CONTRACT.md) as a design and verification doc, not for implementation notes.

## Key bindings

Every key binding must show up in Rex's command palette, the menu that `Cmd+Shift+P` opens
(`client.palette.toggle`), so the palette lists each shortcut next to its action.

- Bind a key to a named action that has a title: one of Rex's own actions (`rex -C <client> actions`
  lists them) or one defined with `rex.action{ name = …, title = …, run = … }`.
- Never bind a key to a Lua function or any other anonymous action. It has no name, so the palette
  can't list it.

Examples in [keys.lua](keys.lua): the `ziggity` action bound to `shift+cmd+g`, the `pane_resize_*` actions bound to `alt+cmd+h/j/k/l`, and the `pane.focus.*` actions bound to `alt+cmd+<arrow>`.

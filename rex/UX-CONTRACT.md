# Rex UX contract

Interaction principles for designing and verifying panes, sidebars, and floats in Rex.

## Focus and input

- **One visible focus.** The surface that receives the next key or scroll gesture shows focus. Input belongs to that surface and never reaches a covered pane.
- **Focus follows intent.** Opening or selecting a surface explicitly can focus it. Background work keeps focus where the user left it.
- **Return focus on dismissal.** Hiding or closing the focused surface returns focus to the previous visible surface when available. Navigation skips hidden surfaces.

## Surfaces and geometry

- **Hide preserves work.** Revealing a pane, sidebar, or float brings back its state, including edits and scroll position.
- **Restore the user's size.** A revealed surface keeps its last size relative to the available space. Resizing it leaves focus and the internal proportions of neighboring panes intact.
- **Keep changes local.** Opening, hiding, or resizing a surface leaves other tabs alone. A float covers only its intended area and dismisses independently of the surface beneath it.

## Keyboard and discoverability

- **Keyboard-first.** Opening, navigating, scrolling, resizing, and dismissing surfaces all have a keyboard path.
- **Consistent controls.** Equivalent controls act on the focused surface across panes, sidebars, and floats. Keyboard resizing and dragging move the same border.
- **Discoverable actions.** The command palette lists actions beside their shortcuts. A surface with its own controls makes them available in its help.

## Errors

- **One readable message.** Name the operation that failed and give the most useful reason or next step. Keep diagnostics in logs.
- **Preserve context.** A stalled or failed action keeps existing work accessible and leaves focus in a usable place.

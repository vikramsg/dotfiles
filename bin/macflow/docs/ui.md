# Macflow UI workflows

`macflow ui` controls Macflow's own surfaces. Use `macflow window` to control an individual application window. Presentation settings and shortcuts are set in [Macflow's `config.json`](../../../macflow/config.json).

## Split divider

[Apply a split layout](actions.md#apply-a-configured-layout) and drag the divider between its windows to resize both panes.

```bash
macflow ui split status
macflow ui split resize 0.6
macflow ui split close
```

`status` reports the divider state. `resize` requests the left pane's share of the available width, from `0` to `1`; Macflow clamps both panes to their minimum widths. Dragging or resizing saves the ratio for the next time you apply the layout. `close` removes the divider and leaves both windows in place.

The divider hides when either window enters native full-screen, focus moves to another app, either split app is hidden, or you leave the split's Space. It returns when both original windows are visible in their split positions, neither is full-screen, and a split app is frontmost. Exit native full-screen before resizing the split.

Moving or resizing a window independently hides the divider. Apply the same layout to restore the split positions. Closing or minimizing a window, changing the display configuration, or applying a non-split layout ends the split.

## Image overlays

```bash
macflow ui overlay show /path/to/image.png 8
macflow ui overlay list
macflow ui overlay hide
```

An overlay is a nonactivating image preview. Left click opens the original;
right click reveals it in Finder. A new image replaces the current preview,
and the timeout dismisses it. `list` reports visibility and the image path.

Macflow also watches its screenshot directory: a newly added supported image
produces an automatic preview. Watching existing image files does not require
Screen Recording. Captures made through the CLI suppress that automatic preview
unless `screenshot capture --preview` is requested.

## Shelves

Macflow has a file shelf and a notes shelf. Only one is open at a time: opening one closes the other.

```bash
macflow ui shelf show /path/to/images
macflow ui shelf list
macflow ui shelf close <shelf-id>
```

`show` opens the file shelf for a **directory**, not a configured shelf name, and returns its ID.

`list` reports both shelves, each with its `kind` (`files` or `notes`), `id`, visibility and panel frame. The file shelf adds its file `paths`, the notes shelf its `note_ids`. `close` takes either shelf's ID.

The panel frame uses AppKit coordinates (bottom-origin); input commands use screen coordinates (top-origin), so do not pass the shelf frame directly to `input click/drag`.

### File shelves

Configured shelves expose source tabs and show the newest supported files up
to `max_items`. They refresh while visible. A thumbnail drag carries the original
file URL; Macflow does not maintain a separate copy. Escape and completed drags
close the shelf and restore prior focus according to its configuration.

Configured shelves open from their hotkeys; the checked-in configuration uses Cmd+Shift+H for the screenshot shelf. The CLI does not select a configured shelf by name.

### Notes shelf

The notes shelf opens only from its `show_notes_shelf` hotkey (Cmd+Shift+J in the checked-in configuration). It shows a `+` tile, then the `max_items` most recently modified notes from every Notes account and folder, leaving out Recently Deleted. The list is read once when the shelf opens; it does not refresh while open.

| Action | Result |
| --- | --- |
| Click `+` | Creates an empty note in the default folder, shows it in Notes and closes the shelf |
| Click a card | Shows that note in Notes and closes the shelf |
| Click a card's copy icon (top right) | Copies the note as plain text, title first, then closes the shelf, restoring the previous app when `restore_focus` is set. Press Cmd+V there to paste it |
| Drag a card | Drops the note, title first, then closes after `close_delay` when `close_after_drag` is set. See below for what the drop carries |
| Escape | Closes the shelf, restoring the previous app when `restore_focus` is set |

A dragged note carries the same text in two forms, and the app it is dropped on takes the one it accepts:

- Plain text, for apps that take text, such as TextEdit.
- A Markdown file, `~/Library/Caches/Macflow/notes/<note-id>/<title>.md`, for apps that take only files. Herdr accepts only files, so OpenCode in Herdr gets the note as a file; to paste the text there instead, use the copy icon. `<title>` is the note title with `/`, `:`, `\` and line breaks replaced by `-`, cut to 80 characters. `<note-id>` is the note's ID with everything but letters and digits replaced by `-`, so each note has its own file. Dragging a note again rewrites its file; Macflow never deletes these files.

The same note actions are available without the shelf:

```bash
macflow notes list --limit 5
macflow notes create
macflow notes open '<note-id>'
macflow notes copy '<note-id>'
```

`list` prints each note's `id`, `title`, `modified_at` and `text`. Note IDs look like `x-coredata://…/ICNote/p123`; quote them in the shell.

Macflow scripts Notes over Apple Events. The first notes action makes macOS ask whether Macflow may control Notes; until that is allowed, the shelf shows the error instead of notes. Run `macflow system doctor` to diagnose denied Notes access.

# macflow configuration

This directory contains the repo-managed configuration for the `macflow` tool.

## Source of truth

```text
repo: macflow/config.json
live: ${XDG_CONFIG_HOME:-~/.config}/macflow/config.json
```

Run `just macflow` to link the configuration and delegate build and installation
to `bin/macflow/justfile`. Run it from the checkout that should own your live
configuration, not a temporary worktree. On macOS it also links the Macflow skill
to `~/.config/opencode/skills/macflow`.

For first-time setup, follow [BOOTSTRAP.md](BOOTSTRAP.md). For command usage, see
the [action](../bin/macflow/docs/actions.md) and [UI](../bin/macflow/docs/ui.md) guides.

## What to configure

| Section | Responsibility |
| --- | --- |
| `server` | Local HTTP host and port used by the app and CLI |
| `applications` | Application aliases, bundle IDs, and optional dedicated Chrome data directories |
| `layouts` | Maximize/column participants, ratios, target screen, gap, and focus |
| `state` | File used to remember each split layout's divider position |
| `hotkeys` | Global shortcuts that invoke configured layouts or show UI |
| `screenshots` | Capture folder, supported images, debounce, and preview behavior |
| `shelves` | File shelf sources, size, limits, and dismissal/focus behavior |
| `notes_shelf` | Notes shelf size, number of notes, and dismissal/focus behavior |
| `appearance` | Built-in theme selection |

The format is JSON; see [config.json](config.json) for the complete working example. Layout and hotkey changes require restarting the app. Shelf configuration is reloaded when shown through configured actions; do not assume every setting is live-reloaded.

## Screenshot folders

`screenshots.directory` and each `shelves.*.sources[].directory` take either form:

```json
"directory": { "macos": "screenshot-location" }
"directory": "~/Pictures/Shots"
```

`{"macos": "screenshot-location"}` follows the folder macOS saves screenshots to (the `location` setting of `com.apple.screencapture`, `~/Desktop` when it is not set). Macflow reads the setting each time it uses the folder, so changing it applies without editing this file, except that the automatic preview keeps watching the folder it resolved when Macflow started. A path may start with `~`.

Macflow needs access to the folder it reads. For `~/Desktop`, macOS asks on first read; it can be changed later under **System Settings > Privacy & Security > Files and Folders**.

## Shelves

The screenshot shelf shows one tab per configured source. Each source has a stable ID, label, SF Symbol name, and directory. The checked-in configuration has one source, so the shelf shows no tabs.

Each tab shows the newest `max_items` supported images. The value defaults to five when omitted. Visible shelves watch their source directories and refresh when files change.

`height`, `thumbnail_width`, `spacing` and `margin` are in points. The shelf is always wide enough for `max_items` thumbnails, even when fewer are shown:

```text
width = 2 × margin + max_items × thumbnail_width + (max_items − 1) × spacing
```

The checked-in values give 2 × 12 + 5 × 220 + 4 × 8 = 1156. On a screen narrower than that plus 40, the shelf shrinks to fit and scrolls.

`appearance.theme` selects a theme built into Macflow. `system` and
`tokyo-night` are supported. Theme definitions are application resources, not
user configuration.

Every hotkey requires an explicit `scope`. The supported `global` scope reserves
that chord for Macflow across all applications and consumes the event before
macOS or the focused application receives it. Removing the binding and
restarting Macflow restores normal handling.

`cmd + shift + h` opens the screenshot shelf. `cmd + shift + j` opens the notes shelf.

## Notes shelf

`notes_shelf` is optional; a `show_notes_shelf` hotkey requires it. All keys are required:

| Key | Meaning |
| --- | --- |
| `max_items` | Number of notes shown, newest first |
| `card_width`, `height`, `spacing`, `margin` | Card width, panel height and gaps, in points |
| `close_after_drag`, `close_delay` | Close the shelf this many seconds after a note is dropped |
| `restore_focus` | Bring back the previous app after Escape, a drop or a copy |

The panel is as wide as a 44-point `+` tile and `max_items` cards: `2 × margin + 44 + spacing + max_items × card_width + (max_items − 1) × spacing`. See the [UI guide](../bin/macflow/docs/ui.md#notes-shelf) for what the shelf does.

## Configured layouts

The checked-in shortcuts are:

| Shortcut | Action |
| --- | --- |
| Cmd+Shift+1 | Put Rex on the left and the `vm-us` Chrome profile (`chrome-browse-vm`) on the right, with focus on Rex |
| Cmd+Shift+2 | Put Rex on the left and the Mac Chrome profile (`chrome-browse`) on the right, with focus on Rex |

Chrome's `user_data_dir` in [config.json](config.json) is a dedicated profile path, separate from the profile used by regular Chrome. Macflow expands a leading `~` to your home directory.

Press the same shortcut while its split is active to return Rex to native full-screen if it started there, or maximize it otherwise. Chrome stays open. Drag the [split divider](../bin/macflow/docs/ui.md#split-divider) to resize both windows.

`state.path` defaults to `~/Library/Application Support/Macflow/state.json`. Saved ratios take precedence over `layouts.*.ratios` for two-column layouts.

Cmd+Shift+3/4/5 stay macOS's native screenshot chords. Your bindings may differ; consult the
active JSON before sending a shortcut.

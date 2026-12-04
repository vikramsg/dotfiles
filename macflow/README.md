# macflow configuration

This directory contains the repo-managed configuration for the `macflow` tool.

## Source of truth

```text
repo: macflow/config.json
live: ${XDG_CONFIG_HOME:-~/.config}/macflow/config.json

repo: macflow/ui/
live: ${XDG_CONFIG_HOME:-~/.config}/macflow/ui/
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
| `applications` | Application aliases and their bundle IDs |
| `layouts` | Maximize/column participants, ratios, target screen, gap, and focus |
| `hotkeys` | Global shortcuts that invoke configured layouts or show UI |
| `screenshots` | Capture folder, supported images, debounce, and preview behavior |
| `shelves` | Native shelf sources, size, limits, and dismissal/focus behavior |
| `surfaces` | Local WebKit documents, panel behavior, and page configuration |
| `appearance` | Built-in theme selection |

The format is JSON; see [config.json](config.json) for the complete working
example. Layout and hotkey changes require restarting the app. Shelf/surface
configuration is reloaded when shown through configured actions; do not assume
every setting is live-reloaded.

## Screenshot folders

`screenshots.directory`, each `shelves.*.sources[].directory` and each source `directory` in a surface's `configuration` take either form:

```json
"directory": { "macos": "screenshot-location" }
"directory": "~/Pictures/Shots"
```

`{"macos": "screenshot-location"}` follows the folder macOS saves screenshots to (the `location` setting of `com.apple.screencapture`, `~/Desktop` when it is not set). Macflow reads the setting each time it uses the folder, so changing it applies without editing this file, except that the automatic preview keeps watching the folder it resolved when Macflow started. A path may start with `~`.

Macflow needs access to the folder it reads. For `~/Desktop`, macOS asks on first read; it can be changed later under **System Settings > Privacy & Security > Files and Folders**.

## Web surfaces

`config.json` can register a local WebKit surface by document path, panel size,
placement margin, activation behavior, drag-close behavior, and an opaque
`configuration` object. Macflow passes that object to the page without
interpreting its domain fields.

The checked-in `screenshots-web` surface loads
`ui/screenshot-shelf/index.html`. Its HTML, CSS, and JavaScript define the
entire shelf UI; changing those files does not require recompiling Macflow.
Macflow provides only the native panel lifecycle, semantic theme variables,
and generic file operations.

The screenshot shelf shows one tab per configured source. Each source has a stable ID, label, SF Symbol name, and directory. The checked-in configuration has one source, so the shelf shows no tabs.

Each tab shows the newest `max_items` supported images. The value defaults to
five when omitted. The fixed `width`, `height`, `thumbnail_width`, `spacing`,
and `margin` values control the shelf's compact layout. Visible shelves watch
their source directories and refresh when files change.

`appearance.theme` selects a theme built into Macflow. `system` and
`tokyo-night` are supported. Theme definitions are application resources, not
user configuration.

Every hotkey requires an explicit `scope`. The supported `global` scope reserves
that chord for Macflow across all applications and consumes the event before
macOS or the focused application receives it. Removing the binding and
restarting Macflow restores normal handling.

`cmd + shift + h` opens the native shelf. `cmd + shift + j` opens the WebKit
shelf so both implementations can be compared without replacing the existing
workflow.

## Configured layouts

The checked-in shortcuts are:

| Shortcut | Action |
| --- | --- |
| Cmd+Shift+1 | Maximize Ghostty |

Cmd+Shift+3/4/5 stay macOS's native screenshot chords. Your bindings may differ; consult the
active JSON before sending a shortcut.

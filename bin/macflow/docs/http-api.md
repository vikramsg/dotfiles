# HTTP Actions API

Base URL: `http://<server.host>:<server.port>/v1`

All routes except `GET /health` require:

```http
Authorization: Bearer <api-token>
```

Requests with a JSON body also require `Content-Type: application/json`.

The token is stored at `~/Library/Application Support/Macflow/api-token`.
Failures return `{"error":"message"}`.

## Service

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/health` | Report whether Macflow is running. | None |

## Permissions

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/permissions` | Report current macOS permission states, including `notes_automation`: `granted`, `denied`, `not_determined` or `notes_not_running`. | None |
| `POST` | `/permissions/request` | Ask macOS for the selected permission. | `{"permission":"accessibility\|screen_recording"}` |

## Hotkeys

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/hotkeys` | Report whether the global event tap is enabled and whether Secure Input is blocking keyboard events. | None |

Example response:

```json
{
  "event_tap_enabled": true,
  "secure_input_enabled": false
}
```

## Applications

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/applications` | List running applications. | None |
| `POST` | `/applications/launch` | Launch or activate an application. | `{"bundle_id":"..."}` |

## Windows

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/windows?bundle_id=...` | List windows for an application. | Bundle ID query parameter |
| `GET` | `/windows/<id>` | Read one window. | None |
| `PUT` | `/windows/<id>` | Move and resize a window. | `{"frame":{"x":0,"y":0,"width":800,"height":600}}` |
| `POST` | `/windows/<id>/focus` | Focus and raise a window. | None |
| `POST` | `/windows/<id>/unminimize` | Restore a minimized window. | None |

## Screens

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/screens` | List displays and their usable frames. | None |

## Layouts and split divider

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `POST` | `/layouts/<name>/apply` | Apply a configured layout. | Percent-encoded layout name in the path; no body |
| `GET` | `/split` | Report the current divider state. | None |
| `PUT` | `/split/ratio` | Resize both panes. | `{"ratio":0.6}` |
| `DELETE` | `/split` | Close the divider and leave the windows in place. | None |

Applying a layout returns `{"applied":true,"layout_id":"..."}`. An unknown layout name returns `404`.

Split routes return `{"state":"inactive"}` when there is no split (including after `DELETE`). Otherwise they return `state` (`active`, `dragging`, or `suspended`) and a `split` object with `layout_id`, `screen`, `left`, `right`, `ratio`, `gap`, and `min_pane_width`. The `left` and `right` objects each contain `alias`, `pid`, `window_id`, and `frame`. Each `window_id` uses `pid:index` from the current Accessibility window list. If an index cannot be read, the split status request returns `422`.

The ratio is the left pane's share of the width available to both panes. The API accepts a number from `0` to `1` inclusive and clamps the result to the minimum pane widths. An invalid ratio body returns `400`; resizing without a split or while dragging returns `422`.

If you close the divider while a layout is being applied, the layout still places the windows, but the divider stays closed.

## Overlays

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `POST` | `/overlays/image` | Show an image overlay. | `{"path":"...","timeout_seconds":8}` |
| `GET` | `/overlays` | Report the current overlay. | None |
| `DELETE` | `/overlays` | Hide the current overlay. | None |

## Shelves

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `POST` | `/shelves` | Show a file shelf for a directory and report it. | `{"directory":"..."}` plus optional sizing and behavior fields |
| `GET` | `/shelves` | Report the file shelf and the notes shelf, each with its `kind`. | None |
| `DELETE` | `/shelves/<id>` | Close the shelf with that ID, of either kind. | None |

## Notes

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `GET` | `/notes?limit=5` | List the newest notes, leaving out Recently Deleted. | Positive `limit` query parameter |
| `POST` | `/notes` | Create an empty note in the default folder, show it and bring Notes forward. | None |
| `POST` | `/notes/<id>/open` | Show a note and bring Notes forward. | Percent-encoded note ID, `/` and `:` included |
| `POST` | `/notes/<id>/copy` | Put the note's text, title first, on the clipboard as plain text. | Percent-encoded note ID, `/` and `:` included |

Example `GET /notes?limit=1` response:

```json
{
  "notes": [
    {
      "id": "x-coredata://1F0E…/ICNote/p123",
      "modified_at": "2026-12-05T14:02:11Z",
      "text": "Groceries\nmilk\neggs",
      "title": "Groceries"
    }
  ]
}
```

## Input

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `POST` | `/input/keystroke` | Send a keyboard shortcut. | `{"key":"h","modifiers":["cmd","shift"]}` |
| `POST` | `/input/click` | Click a screen coordinate. | `{"button":"left","x":100,"y":100}` |
| `POST` | `/input/drag` | Drag between screen coordinates. | `{"from":{"x":0,"y":0},"to":{"x":100,"y":100},"duration":0.5}` |

## Screenshots

| Method | Path | Action | Input |
| --- | --- | --- | --- |
| `POST` | `/screenshots` | Capture a display to a PNG file. | Optional `display_id`, `path`, and `show_preview` |

Responses are JSON descriptions of the affected resource or completed action.
Validation failures use `400`, missing resources use `404`, and actions that
cannot be completed use `422`.

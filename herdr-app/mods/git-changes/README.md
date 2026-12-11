# git-changes

The right panel's Changes tab: the files changed in the focused pane's repository, as a tree. A file's diff shows in the app sidebar in `leaf diff`. `Cmd+Shift+G` ([changes-panel](../changes-panel/main.js)) shows or hides the panel.

| State | Shown as | Actions |
| --- | --- | --- |
| Uncommitted scope | `Uncommitted` chip; files changed against `HEAD`, staged, unstaged and untracked | `w` or a click on `vs <base>`: branch scope |
| Branch scope | `vs <base>` chip; files changed since `HEAD`'s merge base with the base, untracked included | `w` or a click on `Uncommitted`: uncommitted scope; `b` or a click on `vs <base>`: base picker |
| Base: Automatic | `vs <branch>`, the branch `leaf diff --branch` picks: `origin/HEAD`, else `origin/main`, `origin/master`, `main`, `master` | `b`: choose a local branch |
| Base: chosen | `vs <branch>`, kept per worktree across restarts | `b`, then Automatic: forget it |
| Base picker | Filter field over Automatic and the local branches (`refs/heads/`) on the repository's machine | Type to filter; `Up`/`Down` or `Ctrl+P`/`Ctrl+N` move; `Enter` chooses and shows the branch scope; `Esc` cancels |
| Folder selected | Row highlight | `Left`/`Right` close or open it; `Enter` or a click toggles it |
| File selected | Row highlight, status `A`/`M`/`D`/`U` | Click, or `Up`/`Down` resting 150 ms: its diff in the sidebar, keyboard stays here; `Enter` or double-click: open in the sidebar's nvim, which takes the keyboard (a deleted file has nothing to open) |
| Panel focused | Accent edge | `Esc`: keyboard back to the pane or sidebar; `Cmd+Alt+Left`: [zone-nav](../zone-nav/main.js) |
| No folder, not a repository, no changes, git error | One line in place of the tree | — |

The diff in the sidebar is leaf's: its keys, `Cmd+E` (open the file in nvim) and `Cmd+W` (hide it) are [app-sidebar](../app-sidebar/main.js)'s. A deleted file's diff is git's patch, so leaf cannot reload it.

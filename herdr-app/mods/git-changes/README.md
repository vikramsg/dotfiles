# git-changes

The right panel's Changes tab: the files changed in the focused pane's repository, as a tree. A file's diff shows in the app sidebar in `leaf diff`. `Cmd+Shift+G` ([changes-panel](../changes-panel/main.js)) shows or hides the panel.

| State | Shown as | Actions |
| --- | --- | --- |
| Uncommitted scope | Header `Uncommitted`; files changed against `HEAD`, staged, unstaged and untracked | `u` from any scope |
| Branch scope | Header `vs <base>`; files changed since `HEAD`'s merge base with the base, untracked included | `w`: base picker |
| Commit scope | Header `<short hash> <subject>`; the commit's files, a merge's against its first parent. A commit never changes, so the panel does not watch or poll it. It goes back to Uncommitted when the focused pane leaves that repository | `g`: commit picker |
| Base: Automatic | `vs <branch>`, the branch `leaf diff --branch` picks: `origin/HEAD`, else `origin/main`, `origin/master`, `main`, `master` | `w`, then a local branch |
| Base: chosen | `vs <branch>`, kept per worktree across restarts | `w`, then Automatic: forget it |
| Base picker (`w`) | Filter field over Automatic and the local branches (`refs/heads/`) on the repository's machine | Type to filter; `Up`/`Down` or `Ctrl+P`/`Ctrl+N` move; `Enter` or a click shows the branch scope against it; `Esc` cancels and keeps the scope |
| Commit picker (`g`) | Filter field over the latest 200 commits on `HEAD`, by short hash and subject | As the base picker; `Enter` or a click shows that commit |
| Shortcuts menu | `?` in the bottom bar, highlighted; the panel's keys in place of the tree | `?`, `Esc` or a click on `?` closes it; `Up`/`Down` scroll it; `u`, `w` and `g` close it and act |
| Folder selected | Row highlight | `Left`/`Right` close or open it; `Enter` or a click toggles it |
| File selected | Row highlight, status `A`/`M`/`D`/`U` | Click, or `Up`/`Down` resting 150 ms: its diff in the sidebar, keyboard stays here; `Enter` or double-click: open in the sidebar's nvim, which takes the keyboard (a file deleted from the working tree has nothing to open) |
| Panel focused | Accent edge | `Esc`: keyboard back to the pane or sidebar; `?` or a click on `?` in the bottom bar: shortcuts menu; `Cmd+Alt+Left`: [zone-nav](../zone-nav/main.js) |
| No folder, not a repository, no changes, git error | One line in place of the tree | — |

The diff in the sidebar is leaf's: its keys, `Cmd+E` (open the file in nvim) and `Cmd+W` (hide it) are [app-sidebar](../app-sidebar/main.js)'s. A deleted file's diff, and every file's diff in the commit scope, is git's patch, so leaf cannot reload it or show lines beyond the patch. `Enter` in the commit scope opens the file as it is in the working tree, whatever the commit did to it.

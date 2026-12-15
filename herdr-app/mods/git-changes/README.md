# git-changes

The right panel's Changes tab: the files changed in the focused pane's repository, or in another worktree of it picked with `w`, as a tree. A file's diff shows in the app sidebar in `leaf diff`. `Cmd+Shift+G` ([changes-panel](../changes-panel/main.js)) shows or hides the panel.

| State | Shown as | Actions |
| --- | --- | --- |
| Uncommitted scope | Header `Uncommitted`; files changed against `HEAD`, staged, unstaged and untracked | `u` from any scope |
| Branch scope | Header `vs <base>`; files changed since `HEAD`'s merge base with the base, untracked included | `b`: base picker |
| Commit scope | Header `<short hash> <subject>`; the commit's files, a merge's against its first parent. A commit never changes, so the panel does not watch or poll it. It goes back to Uncommitted when the panel shows another repository or worktree | `g`: commit picker |
| Base: Automatic | `vs <branch>`, the branch `leaf diff --branch` picks: `origin/HEAD`, else `origin/main`, `origin/master`, `main`, `master` | `b`, then a local branch |
| Base: chosen | `vs <branch>`, kept per worktree across restarts | `b`, then Automatic: forget it |
| Another worktree | Header `⎇ <folder>` between the scope and the file count; the scope, diffs and `Enter` are that worktree's. It lasts until the focused pane moves to another folder or machine, which shows the new pane's own | `w`, then the row marked `(pane)`: back to the pane's own |
| Base picker (`b`) | Filter field over Automatic and the local branches (`refs/heads/`) on the repository's machine | Type to filter; `Up`/`Down` or `Ctrl+P`/`Ctrl+N` move; `Enter` or a click shows the branch scope against it; `Esc` cancels and keeps the scope |
| Commit picker (`g`) | Filter field over the latest 200 commits on `HEAD`, by short hash and subject | As the base picker; `Enter` or a click shows that commit |
| Worktree picker (`w`) | Filter field over the repository's worktrees (`git worktree list`, bare and prunable ones left out) on its machine, as `<folder> · <branch>`, the focused pane's own marked `(pane)` | As the base picker; `Enter` or a click reviews that worktree in the panel, without changing git or the Herdr space |
| Shortcuts menu | `?` in the bottom bar, highlighted; the panel's keys over the tree or a picker, which is as it was when the menu closes | `?`, `Esc` or a click on `?` closes it; `Up`/`Down` scroll it; over the tree, `u`, `b`, `g` and `w` close it and act. In a picker's field `?` shows the menu too, so a literal `?` is pasted |
| Folder selected | Row highlight | `Left`/`Right` close or open it; `Enter` or a click toggles it |
| File selected | Row highlight, status `A`/`M`/`D`/`U` | Click, or `Up`/`Down` resting 150 ms: its diff in the sidebar, keyboard stays here; `Enter` or double-click: open in the sidebar's nvim, which takes the keyboard (a file deleted from the working tree has nothing to open) |
| Panel focused | Accent edge | `Esc`: keyboard back to the pane or sidebar; `?` or a click on `?` in the bottom bar: shortcuts menu; `Cmd+W`: hide the panel and its diff; `Cmd+Alt+Left` and `Cmd+Alt+H/L`: move to and resize with [zone-nav](../zone-nav/main.js) |
| No folder, not a repository, no changes, git error | One line in place of the tree | — |

The diff in the sidebar is leaf's: its keys, `Cmd+E` (open the file in nvim) and `Cmd+W` (hide it) are [app-sidebar](../app-sidebar/main.js)'s. A deleted file's diff, and every file's diff in the commit scope, is git's patch, so leaf cannot reload it or show lines beyond the patch. `Enter` in the commit scope opens the file as it is in the working tree, whatever the commit did to it.

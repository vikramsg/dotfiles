This conversation was compacted. Summary of what happened before:

- You are the coordinator in this checkout of https://github.com/vikramsg/dotfiles, on `main` at `4f00676`, in Herdr, working with the handoff skill (`.agents/skills/handoff/SKILL.md`).
- The user asked:

  > This repo has moved forward on github, update the repo to latest commit and do all associated deploys

  You updated the Mac and the VM to `4f00676` and ran the deploy steps.
- The user asked:

  > create pr to make herdr also use mux split go

  You found Herdr already calls `mux-split-go` (https://github.com/vikramsg/dotfiles/pull/676), so you opened no PR.
- The user asked:

  > ok then create pr to remove opencode handling in osc7577

- You ran `handoff.py open osc7577-drop-opencode --recipe new-change --title "osc7577: drop OpenCode"`: an OpenCode worker, session `ses_d86e5d736ffeTTEV4GPfsoNGil`, Herdr terminal `t9k`, worktree `~/.herdr/worktrees/dotfiles/osc7577-drop-opencode`, branch `osc7577-drop-opencode` from origin/main `4f00676`. Your brief asked it to remove the OpenCode wrapper and plugin from `bin/osc7577/` (`plugins/opencode/`, its tests, the install, migrate and retire code, the `opencode/cli.json` entry), remove the root `just opencode` step that installs them, fix docs that describe the wrapper, keep the agy plugin and the shared `core/` with no compatibility code, and send its design before editing. You ran `watch`.
- You told the user:

  > I've handed the PR to an OpenCode worker. It sends its design first, and nothing gets edited until I've reviewed and approved that design.

- The worker's design arrived:

<background-result kind="subagent" sessionID="ses_d86e5d736ffeTTEV4GPfsoNGil" state="completed" description="osc7577: drop OpenCode">
The design is in `.agents/plans/osc7577-drop-opencode.md`.

- **What goes:** `plugins/opencode/`, its three tests, and every legacy `opencode-osc7577` path in `install.js`. Because the old PATH bridge only exists under the `opencode-osc7577` name, `migrate-cleanup` and `cleanup-old-path` go too. `verify` and `retire` lose their plugin argument, and `cli.json` loses its `plugins` key.
- **`core/`:** I'd also remove the parts only OpenCode used: `takeHandedToken`, the `Reporter` frame wait (`beforeWrite`) and `detach()`. The tests for them go too. Say if you want `core/` left exactly as it is.
- **Non-interactive `opencode`:** Herdr's `Cmd+Shift+O`, `prefix+Shift+O` and `worktree-new` start `opencode` directly. A test pane confirmed they get the TypeScript `opencode` through the wrapper on PATH, not the alias. After this PR those panes won't report anything. They get no resume record, `Cmd+Shift+N` opens a bare `opencode`, and `Cmd+Shift+F` refuses to fork. **I recommend switching those three to `opencode-native` in this PR, but I'll only do it if you approve.**
- **Not affected:**
  - mux-split and mux-split-go: only panes still running the TypeScript `opencode` are affected. Their code stays and only the docs change.
  - opencode-resume: it types into an interactive shell, so the alias applies.
  - handoff workers: they already launch `opencode-native`.
- **Left out:**
  - Cleaning up the installed links on the machines; that happens at deploy.
  - Removing mux-split's parsing of the old `opencode … --session` reports; that can be a follow-up.
  - opencode-resume not recognising `opencode-native`. That started with https://github.com/vikramsg/dotfiles/pull/679, not this PR.

Should I switch the Herdr keys and `worktree-new` to `opencode-native`, and is trimming `core/` OK?
</background-result>

- You read the design file in the worker's worktree. Its parts that bear on those two questions:

  > `core/tty.js`: remove what only the OpenCode TUI plugin used. That is the `beforeWrite` frame wait (`pending`/`flush`) and `detach()`, the plugin-disable path. agy constructs `Reporter` without `beforeWrite` and never calls `detach`. `show`, `refresh`, `write`, `preserve`, `quit` and `arm` stay. This goes beyond "keep `core/`" in the task. I count it as "what only existed for OpenCode"; tell me if you want `core/` untouched.
  >
  > ## Non-interactive `opencode` launches
  >
  > These launches do not read `.zshrc`, so they run the TypeScript `opencode`, today through the osc7577 wrapper on PATH. A `hc run` test confirmed that `~/.local/share/osc7577/bin` comes first and no alias applies. After this PR that `opencode` reports nothing.
  >
  > | Launcher | Affected? | Proposal |
  > | --- | --- | --- |
  > | Herdr app `Cmd+Shift+O` and `prefix+Shift+O` (`herdr-app/keys.json` `tab.new` argv `["opencode"]`), and `worktree-new`'s `space.new` argv `["opencode"]` (`herdr-app/mods/worktree-new/main.js:229`) | **Yes.** These are the main ways an OpenCode pane starts in Herdr. Afterwards such a pane has no herdr-core resume record. `Cmd+Shift+N` opens a bare `opencode`, and `Cmd+Shift+F` refuses because it has no session to fork. | Change the three argv to `["opencode-native"]` in this PR. That changes launch behaviour, so I do it only if you approve; otherwise I leave them and list them under "left out". |
  > | mux-split / mux-split-go `new`/`fork` | Only from a pane already running TypeScript `opencode`. | No code change; docs updated. If the Herdr keys switch, TypeScript panes become rare. |
  > | `opencode-resume resume` | No. It types into an interactive shell, so the alias applies. | No change. |
  > | handoff workers | No. They already launch `opencode-native` (https://github.com/vikramsg/dotfiles/pull/679). | None. |
  >
  > ## Left out
  >
  > - opencode-resume does not recognise `opencode-native` (`OPENCODE` regex in `bin/opencode_resume/opencode_resume/terminals.py:14`). This predates this PR (since https://github.com/vikramsg/dotfiles/pull/679).

- You checked that Rex does not start `opencode` by name; only `herdr-app/keys.json` and `worktree-new` do.

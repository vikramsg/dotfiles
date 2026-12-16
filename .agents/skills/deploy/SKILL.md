---
name: deploy
description: Use when the user says "deploy" after a PR in this repository is merged. Makes the merged main live on the Mac and vm-us, then cleans up what the change left behind.
---

# Deploy

Deploy makes the merged `main` live on both machines. Config is symlinked into each machine's checkout, so updating the checkout applies most changes; anything mise, uv, lch or npm installs also needs its recipe run.

When the user names a command to run, such as "do herdr profile refresh", run it. Read its help or list output only when it fails.

1. On each machine (the Mac, and `ssh vm-us`), find the live checkout with `readlink ~/.config/mise/config.toml`. The VM's is `~/personal/dotfiles`.
2. Stop if `git status --short` shows changes.
3. Note the deployed commit with `OLD=$(git rev-parse HEAD)`, then `git fetch origin && git switch --detach origin/main`. A machine counts as deployed only once steps 4 to 6 succeed; when retrying a deploy that failed after this step, reuse its `OLD`, since `HEAD` has already moved.
4. For each file in `git diff --name-status "$OLD" HEAD`, run what makes it live. The diff covers every PR since this machine's last deploy, not only the one just merged:
    - Only symlinked config: nothing.
    - `lch/config.toml`: `lch install <job>` for each added or changed service that runs on this machine; a running service keeps its old command until it is reinstalled. Application services run on the Mac only, and a removed service goes to cleanup.
    - `mise/config.toml`: `just mise`.
    - A new recipe in the root `justfile` that links config, such as `leaf`: run it on each machine.
    - `bin/<tool>/`: that tool's install recipe.
    - New or removed skill links: the matching `ln -sfn` or `rm` from the `opencode` recipe. Do not run all of `just opencode`; it reinstalls the OpenCode CLI.
    - Any file under `herdr-app/`, on the Mac: `herdr-profile refresh`, once, after the steps below that apply. A refresh runs setup again for every profile: it relinks the repo's mods, themes, `keys.json` and settings, copies the third-party mods and `main-modded` again, and advances `keys.json`'s mtime once the mods are in place, so open profile windows reload their bindings.
        - A new or removed mod folder in `herdr-app/mods/` or theme in `herdr-app/themes/`: first the matching `ln -s` or `rm` in `~/.config/herdr-app/` from the `herdr-app` recipe. Do not run all of `just herdr-app`; it reinstalls every pinned mod and needs the app open.
        - `herdr-app/justfile` or `herdr-app/patches/`: first `just herdr-app` with the Herdr app open.
    - `rex/`: `just --justfile rex/justfile reload` on each machine that has Rex, which reloads only the main server; then `rex --autostart=false -S <endpoint> config reload` for each running profile server's endpoint in `rex-profile list`.
        - The `app-settings` recipe in `rex/justfile`, on the Mac: first `just --justfile rex/justfile app-settings`, which writes the Rex app's preferences, then ask the user to relaunch the running Rex apps, which read them only at launch.
5. Clean up, below, then delete the merged PR's local branch if cleanup has not already deleted it. Git refuses to delete a branch that a worktree has checked out, so the branch goes after cleanup has removed its worktree.
6. Check the running program, not just the file: `mise which`, `lch list` with `launchctl print`, OpenCode's `/api/config` or `/api/skill`. If OpenCode still has the old config, `POST /api/location/reload`.
7. If something fails because of the repo, fix it in a new PR.

## Cleanup

Updating the checkout never removes what an earlier version installed. When a PR moves or removes something, find what it left on each machine and remove it there.

| Leftover | Find it | Remove it |
| --- | --- | --- |
| Links to moved or deleted files | `find -P ~ ~/.config ~/.local/bin -maxdepth 3 -type l ! -exec test -e {} \; -print 2>/dev/null` | `rm` each link that points into the checkout. |
| A removed or renamed mod folder `herdr-app/mods/<name>/`, which the app's gitignored files keep in the checkout, so the links to it still resolve | `ls -A herdr-app/mods/<name>` in the checkout; `ls -l ~/.config/herdr-app/mods/<name> ~/.config/herdr-app-*/mods/<name>` | Once `git status --ignored herdr-app/mods/<name>` lists only ignored files, `rm` those files and `rmdir` the folder. `rm` the link in `~/.config/herdr-app/mods/`; `herdr-profile refresh` removes the profiles' links. |
| Links a removed recipe created, whose target still exists | the removed recipe in `git show <commit>^:justfile` | `rm` the link only if `readlink` gives exactly the path the recipe linked. |
| Links into a worktree instead of the main checkout | `find -P ~ ~/.config ~/.local/bin -maxdepth 3 -type l \( -lname '*/.herdr/worktrees/*' -o -lname '*/opencode/worktree/*' \) -print 2>/dev/null`, which also lists links that still resolve | Rerun the tool's recipe from the main checkout. |
| A launchd or systemd job that nothing installs any more | `ls ~/Library/LaunchAgents/com.vikramsg.dotfiles.*` on the Mac, `systemctl --user list-unit-files 'com.vikramsg.dotfiles.*'` on the VM. Keep the services in `lch/config.toml` and the watchers a recipe still installs with `lch install-watcher`; `lch list` misses a removed Linux service. | `lch uninstall <job>`, which works without the config entry. |
| Binaries and folders a removed recipe built | the removed recipe | `rm` the binary; `rmdir` a folder only once it is empty. |
| Packages a removed recipe installed with brew, apt, mise, uv or gem | the removed recipe | Uninstall only what that recipe installed, and only once nothing runs it: no tmux sessions for tmux, no Herdr servers for the Herdr CLI. |
| Plugins and integrations a removed recipe registered with another app | the app's own list, such as `herdr plugin list --json` | Unregister with the app's CLI, such as `herdr plugin uninstall <id>`. |
| A second install of a tool that mise now provides | `which -a <tool>` | Uninstall the brew or apt copy only once `mise which <tool>` runs. For apt, also remove the vendor's source list and key so apt does not reinstall it. |
| A process the old version of a service started, such as a tmux session | the old service's code | Stop it only after the new version is installed, so the old service does not start it again. |
| A tool installed from older code | a config or code error in `lch logs` | Rerun the tool's install recipe, such as `just opener-tunnel`. |
| Worktrees, branches, panes, sessions and files that the handoff skill or a similar skill created for the merged PR | `git worktree list` shows the PR's branch, or the skill's own records | That skill's cleanup; `git worktree remove` for a worktree that no skill created. |
| Git worktree entries whose directory is gone | `git worktree list --porcelain` shows `prunable` | `git worktree prune` |
| OpenCode worktree records whose directory is gone | `GET /api/worktree?projectID=…` | `POST /api/worktree/refresh` for the project; `DELETE` refuses a missing directory. |
| Skill links that other tools' setup commands put in `~/.agents/skills/` | `/api/skill` lists them outside this repository | `rm` the link, and record how that tool's upgrade skips its setup step. |

Leave in place: links that still resolve and that no removed recipe created, links outside the checkout, data the user keeps such as `~/.tmux/resurrect`, `~/.config/herdr` and credentials, and runtime files such as Chrome's `Singleton*` links.

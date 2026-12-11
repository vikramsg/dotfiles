---
name: herdr-app
description: "Work on the Herdr desktop app's setup in this repo: herdr-app/ settings, keys, themes, mods and the main-copy layout. Use when adding, changing or end-to-end testing a mod or layout, or driving the app with herdr-app do / shot / status."
---

# Herdr app

The Herdr desktop app (`herdr-app`) is set up from `herdr-app/` in this repo; `herdr-app/README.md` describes what each file and mod does and how `just herdr-app` installs it. The app's API reference is `~/.config/herdr-app/AGENTS.md` and `~/.config/herdr-app/herdr.d.ts`.

## Terms

- **Main window**: the user's window, with its **main home** `~/.config/herdr-app` and herdr-core session `default`.
- **Test profile**: a disposable profile made by `herdr-profile`, named in kebab-case for the task, such as `agent-<task>`. It has a **profile home** `~/.config/herdr-app-<name>`, a **profile session** `HC_SESSION=<name>` (with a matching session on `vm-us` unless set up with `--local`) and a **profile window**.
- **Profile-only copy**: a real file or folder, not a symlink, put in the profile home in place of a linked mod or config file, so that edits and installers there cannot write through the link into the checkout.
- **Check script**: a short script, such as `/tmp/herdr-test-<name>.sh`, that runs one batched end-to-end pass against the test profile.
- **Floating mod**: a mod mounted in `main-copy.json`'s `floating` array.

## Unit tests

While iterating on one of the repo's mods, run its suite directly: `node --test herdr-app/tests/<name>.test.js`. `usage-limits.test.js` needs the upstream sources that `just --justfile herdr-app/justfile test` stages, and the gitview suites need `just --justfile herdr-app/justfile test-gitview`. Run `just --justfile herdr-app/justfile test` for the full check.

## Test in a test profile, never the main window

Opening tabs, spaces, overlays or panels in the main window, switching its layout, or editing the main home's `layouts/main-copy.json` takes over the user's screen and can move or close what they are working in. End-to-end tests of mods and layouts go in a test profile, whose spaces and terminals live in the profile session on this Mac and, unless `--local`, on `vm-us`. Leave `~/.config/herdr-app` and `~/.local/bin` untouched.

1. Create or refresh the test profile. It copies the main home's third-party mods and `main-copy`, links the repo's settings, keys, themes and own mods, and, without `--local`, points `vm-us` at the profile session. Use `--local` when the test needs no VM:

   ```sh
   herdr-profile setup agent-<task> [--local]
   ```

2. Before patching a linked mod or `keys.json` in the profile home, or running an installer that rewrites one, replace it with a profile-only copy:

   ```sh
   p="$HOME/.config/herdr-app-agent-<task>/mods/<mod>"   # or …/keys.json
   cp -RL "$p" "$p.tmp" && rm "$p" && mv "$p.tmp" "$p"
   ```

   `herdr-profile setup` then refuses to run on that profile (`exists and is not a link; move it first`) until the copy is removed.

3. Open the profile window in the background. `herdr-profile open` brings it to the front, and the user's typing then goes into the test window:

   ```sh
   open -g -n -a /Applications/Herdr.app --env HERDR_APP_HOME="$HOME/.config/herdr-app-agent-<task>" --env HC_SESSION=agent-<task>
   ```

4. Write one check script per cohesive verification pass and run it. The script exports `HERDR_APP_HOME` and `HC_SESSION` for the test profile, drives the window with `herdr-app do` and `herdr-core` (also installed as `hc`), asserts state through `herdr-app status`, `herdr-core` (including the `doc.get` RPC over `hc connect` for the `herdr-app` layout document), or `herdr-app shot`, and exits non-zero with the state it saw when an assertion fails. A failing check gets single interactive commands only to diagnose it; fold the fixed check back into the script and rerun the whole pass. The commands a script builds on:

   ```sh
   export HERDR_APP_HOME="$HOME/.config/herdr-app-agent-<task>" HC_SESSION=agent-<task>
   herdr-app status
   herdr-app do space.new '{"name":"t","machine":"vm-us","folder":"/home/vikram_orbio_earth/personal/dotfiles"}'
   herdr-app shot /tmp/agent-<task>.png
   herdr-core ls --json
   ```

   Install a mod or change a layout under test in the profile home (`mods/`, `layouts/main-copy.json`). Only once it works there, put it in the repo and the `just herdr-app` steps.

5. After editing a mod, reload it before rerunning the check script:
   - Re-create a linked mod's symlink (`rm` it, then `ln -s` it again) and run `herdr-app check <mod folder>`.
   - A floating mod, or another already-running copy that keeps its old code, needs the profile window restarted: quit it with `HERDR_APP_HOME="$HOME/.config/herdr-app-agent-<task>" HC_SESSION=agent-<task> herdr-app do app.quit` (without them, `app.quit` quits the main window) and reopen it as in step 3. `app.restart` quits a profile window without opening it again.

6. Clean up when done:

   ```sh
   for a in $(HC_SESSION=agent-<task> herdr-core ls --json --all | jq -r '.terminals[].address'); do HC_SESSION=agent-<task> herdr-core kill "$a"; done
   HERDR_APP_HOME="$HOME/.config/herdr-app-agent-<task>" HC_SESSION=agent-<task> herdr-app do app.quit
   HC_SESSION=agent-<task> herdr-core server stop
   ssh vm-us 'HC_SESSION=agent-<task> ~/.local/bin/herdr-core server stop; rm -rf ~/.local/state/herdr-core/agent-<task>'
   herdr-profile remove agent-<task>
   rm -rf ~/.local/state/herdr-core/agent-<task> /tmp/herdr-test-agent-<task>.sh /tmp/agent-<task>.png
   ```

   With `--local`, skip the `ssh vm-us` line. `herdr-profile remove` deletes the profile home, profile-only copies included.

Mods in `herdr-app/mods/` are linked into every home, the main one included, so editing them changes the main window as well; keep such edits small and reload them in the test profile.

## Things that are easy to get wrong

- Mods that ship icons, or that draw blank when linked, are copied, not linked (see the README).
- Installers such as gitview's replace the `keys.json` symlink with a plain file; `just herdr-app` copies it back into the repo and relinks it.
- `herdr-app status` lists errors, but a mod's toast is only visible in `herdr-app shot`.
- A background window on another macOS Space doesn't redraw, and terminals only take a new pane size on a redraw (`hc get <t> --json` rows stay put). While a test depends on sizes, keep the window drawing with `herdr-app shot` every 250 ms.
- In a background window, a text input's `focus` and `blur` events did not fire, so state set by them could not be checked. In the same window, `FocusHandle.is_focused()`, layout `focus` borders, `focused()`, `herdr-app do`, `herdr-app status` and `herdr-app shot` all worked. Run every check that works in the background first. When a behaviour that needs the front window matters, ask the user once for one short pass with the test window in front, or report that check as unverified.
- Synthetic mouse and key events are dropped (no Accessibility permission). Drive the window with `herdr-app do`; a dialog that needs input gets it through its props, from a test-only launcher mod in the profile's `mods/`.
- The app runs with a bare `PATH` (`/usr/bin:/bin:/usr/sbin:/sbin`): commands it runs need full paths or `zsh -lc`.

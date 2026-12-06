# OSC 7577 plugins

`osc7577` tells a supporting terminal how to reopen the active OpenCode session or Antigravity conversation. The two plugins share [OSC 7577 encoding/signing](core/protocol.js) and [terminal reporting](core/tty.js), but use different integration mechanisms. The package requires Node.js 22.15 or later and has no npm dependencies or build step.

## Installation

From this repository, `just opencode` installs the OpenCode plugin and `just agy` installs the Antigravity plugin alongside its [statusline configuration](../../agy/README.md). The package-local `install-opencode` and `install-agy` recipes link only their selected plugin; they do not install the real tools.

Wrappers are individual symlinks in `~/.local/share/osc7577/bin`. The shared directory precedes real tools on PATH through [`zsh/.zshenv`](../../zsh/.zshenv), [`zsh/.zshrc`](../../zsh/.zshrc), and managed lines at the end of existing `~/.profile` and `${ZDOTDIR:-$HOME}/.zprofile`. Interactive Zsh restores wrapper precedence after mise's prompt and directory-change hooks. A later login-file PATH edit can undo the initial precedence.

New shells use the updated PATH. Running programs and terminal servers retain their launch environment; this installer does not restart them. Starting a real tool by absolute path bypasses its wrapper.

## OpenCode

The [shell wrapper](plugins/opencode/bin/opencode) removes `OSC7577_TOKEN` from OpenCode's environment and hands it to the [TUI plugin](plugins/opencode/tui.js) on FD 3. The PID-qualified handoff prevents an inherited marker from consuming an unrelated descriptor. OpenCode's agent shell commands do not inherit the token.

The plugin follows the displayed session, including idle switches, and reports `opencode --session <id>` in that session's directory. It retains approval and connection flags. An explicit `--server` uses the launch directory, since the session directory may be on another machine; a server password supplied through the environment disables reporting because the resume command cannot carry it.

Reports wait for OpenTUI's current frame to finish. Plugin reloads, including migration from the OpenCode-only package, reuse the process-owned reporter and its consumed token. Home, an unknown session directory, plugin disable, and clean exit clear the record. SIGHUP, SIGTERM, and non-zero exit preserve it.

[`opencode/cli.json`](../../opencode/cli.json) loads `./osc7577-opencode`, linked to `plugins/opencode/` in the OpenCode config directory. It is outside `plugins/`, which OpenCode's server also scans. The plugin needs the host OpenCode runtime's `solid-js`; no dependency is installed by this package. OpenCode Mini does not load this full-TUI plugin.

## Antigravity

The [shell executable](plugins/agy/bin/agy) finds real `agy` on PATH, skipping wrapper symlinks. Without a token, or for headless/help/version/subcommand invocations, it directly executes the real tool without starting Node. All original arguments reach the real tool unchanged.

For interactive invocations, the [Node runtime](plugins/agy/runtime/agy) runs under the script name `agy`, which Rex uses to recognize the reporting process. It removes the token before starting real `agy` with inherited terminal descriptors. There is no PTY proxy or output parser. A private per-process state file is passed as `AGY_OSC7577_STATE`; the [statusline script](../../agy/statusline.sh) atomically publishes only `conversation_id` and `cwd`. The wrapper watches the directory so file replacement remains observable.

Reports name `agy --conversation <id> ...`, with the selector before persistent flags. Persistent launch flags use canonical double-dash names, separate values, and inline boolean values such as `--sandbox=false`. A bare boolean consumes no separate value: `--sandbox false` means sandbox true followed by positional `false`. The reporting process frames Go's first positional tail with `--`, preventing Rex from treating later flag-shaped data as launch options. An existing separator is preserved; no separator is added without a positional tail. Temporary `--settings`, initial prompts, continue/resume selectors, and `--new-project` do not survive resume.

Initial child arguments remain exactly as supplied. When the reporting process needs canonical argv, it uses POSIX `process.execve` to replace itself without changing its PID or parent. Private `AGY_OSC7577_REAL` and PID-qualified `AGY_OSC7577_ORIGINAL_ARGV` metadata retain the executable and original arguments across that transition. Both variables and the token are removed before spawning the child; no original-argv file or shell evaluation is used. This requires the experimental Node API introduced in 22.15 and adds one Node startup for a noncanonical interactive launch. The handoff increases the native argv/environment budget; an OS exec-limit error fails explicitly rather than reporting an incorrectly trusted command.

`--settings` does not disable reporting. The managed statusline must remain selected and enabled, including in temporary settings, for conversation changes to be reported.

Rex also requires the custom [Antigravity resume rule](../../rex/README.md#terminal-resume) to trust these reports. Signing a report and loading a valid config do not verify live acceptance or restoration.

Empty conversation ID clears the record. Clean exit clears; SIGHUP, SIGTERM, and non-zero exit preserve. SIGCONT rereads state and refreshes the report. The wrapper owns the record and removes its transient state directory on completion; SIGKILL cannot run cleanup. State files contain no token and are not referenced by resume commands.

## Migration and cleanup

Per-plugin installation also migrates a managed `opencode-osc7577` installation. To run migration separately:

```sh
just osc7577-migrate-cleanup
```

The installer preflights saved herdr-core state, managed links, directory contents, and login-file edits before mutation. It establishes new OpenCode links, removes the old config plugin link, and replaces only the exact managed login lines. Unmanaged artifacts or unreadable/malformed terminal state stop cleanup; unrelated login lines remain untouched.

An existing `~/.local/share/opencode-osc7577/bin` becomes a compatibility bridge to the shared wrapper directory. Running terminal servers retain their captured PATH; this bridge keeps subsequent `opencode` and `agy` launches wrapped even before those environments are refreshed. The installer does not query or refresh server environments.

After all running launcher environments, including terminal servers and shells, have been refreshed through authorized operations, remove the bridge with:

```sh
just osc7577-cleanup-old-path
```

This explicit cleanup confirms that no launcher still depends on the old PATH. It also requires the invoking shell to resolve installed wrappers through the new PATH before removing the bridge. It cannot verify other processes' environments. A managed bridge passes installation verification with a pending-cleanup notice; it is not an unmanaged leftover.

`~/.local/bin/opencode-osc7577` remains a working compatibility alias while any saved herdr-core resume record names that command. The recipe lists those terminals without opening them or rewriting their state. After they naturally reopen and report `opencode`, rerun cleanup to remove the alias. Config and state roots honor `XDG_CONFIG_HOME` and `XDG_STATE_HOME`; the shared wrapper PATH uses `~/.local/share/osc7577/bin`.

## Verification

```sh
just osc7577-verify
just osc7577-verify opencode
just osc7577-verify agy
```

This read-only check validates symlinks, the named agy runtime and Node capability, current PATH precedence, login-file placement, and migration leftovers. It does not execute user startup files or verify live terminal acceptance.

In existing Rex panes, inspect each tool's records:

```sh
rex block call -b <existing-block-id> program_resume_records
```

For herdr-core, inspect `${XDG_STATE_HOME:-$HOME/.local/state}/herdr-core/<existing-session>/terminals.json`:

```sh
jq '(.terminals // .) | .. | objects | select(has("resume")) | {address, resume}' \
  "${XDG_STATE_HOME:-$HOME/.local/state}/herdr-core/<existing-session>/terminals.json"
```

For both tools, check an idle session/conversation switch, cwd and persistent flags, home or `/clear`, and clean quit. Antigravity records must omit temporary settings and initial prompts. Check terminal-loss preservation and restoration only during an authorized restart. Do not print tokens or full environments. Terminal support and record selection remain the terminal's decision; see the [protocol](https://www.superlogical.com/rex/docs/build/program-resume).

## Independent retirement

Once a tool reports OSC 7577 natively, verify the same switch/home/quit/terminal-loss behavior before removing its plugin.

```sh
just osc7577-retire opencode
just osc7577-retire agy
```

These commands print plugin-specific repository and host cleanup guidance without modifying anything. Keep the shared core, PATH directory, and login/shell setup while the other plugin remains. A legacy PATH bridge does not reinstall a retired plugin; keep it until server environments are refreshed. Remove shared setup only after the last plugin retires. Modern resume commands name the real tools, so they remain usable without wrappers.

## Tests

```sh
just --justfile bin/osc7577/justfile test
just --justfile bin/agy/justfile test
```

The Node suite checks protocol fixtures/limits, reporter lifecycle and frame scheduling, launch parsing, token isolation, directory watching, and preflighted migration/verification. Stand-in children and explicit report sinks avoid the live tools and tty. Installer tests use disposable homes and exercise the managed Zsh startup files with PATH-prepending prompt/directory hooks. The Python suite covers settings merging and statusline rendering/publication.

With Rex installed, explicitly run real terminal trust/restoration tests:

```sh
just --justfile bin/osc7577/justfile test-rex
```

This creates and removes isolated Rex servers, sessions and fixtures under a disposable home. It uses dedicated endpoints and state, the actual wrapper, and a stand-in agy; it does not touch existing servers/sessions or live installs. The runtime gate verifies that inline boolean false remains one token through trust and restoration. The suite also checks exact initial child argv, canonical OS argv, private metadata isolation, idle switching, home/clean clearing, refusal of unlisted flags/non-UUID reports, and restoration without one-shot launch options.

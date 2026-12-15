# OSC 7577 plugins

`osc7577` tells a supporting terminal how to reopen the active Antigravity conversation. Its agy plugin builds on shared [OSC 7577 encoding/signing](core/protocol.js) and [terminal reporting](core/tty.js). The package requires Node.js 22.15 or later and has no npm dependencies or build step.

## Installation

From this repository, `just agy` installs the plugin alongside its [statusline configuration](../../agy/README.md). The package-local `install-agy` recipe links only the wrapper; it does not install the real tool.

The wrapper is a symlink in `~/.local/share/osc7577/bin`. That directory precedes real tools on PATH through [`zsh/.zshenv`](../../zsh/.zshenv), [`zsh/.zshrc`](../../zsh/.zshrc), and managed lines at the end of existing `~/.profile` and `${ZDOTDIR:-$HOME}/.zprofile`. Interactive Zsh restores wrapper precedence after mise's prompt and directory-change hooks. A later login-file PATH edit can undo the initial precedence.

New shells use the updated PATH. Running programs and terminal servers retain their launch environment; this installer does not restart them. Starting the real tool by absolute path bypasses its wrapper.

## Antigravity

The [shell executable](plugins/agy/bin/agy) finds real `agy` on PATH, skipping wrapper symlinks. Without a token, or for headless/help/version/subcommand invocations, it directly executes the real tool without starting Node.

Interactive launches use the [runtime](plugins/agy/runtime/agy) (Node 22.15+) so Rex recognizes `agy`; initial child arguments stay unchanged.

Reports emit `agy --conversation <id> ...` with canonical persistent flags, including `--sandbox=false`. They omit `--settings`, initial prompts, continue/resume selectors and `--new-project`. Rex requires the [resume rule](../../rex/README.md#terminal-resume).

The [managed statusline](../../agy/statusline.sh) must stay selected and enabled, including with temporary settings, for conversation changes to be reported.

Empty conversation ID and clean exit clear the record; SIGHUP, SIGTERM and non-zero exit preserve it. SIGCONT refreshes the report.

## Verification

```sh
just osc7577-verify
```

This read-only check validates the wrapper symlink, the named agy runtime and Node capability, current PATH precedence, and login-file placement. It does not execute user startup files or verify live terminal acceptance.

In existing Rex panes, inspect agy's records:

```sh
rex block call -b <existing-block-id> program_resume_records
```

For herdr-core, inspect `${XDG_STATE_HOME:-$HOME/.local/state}/herdr-core/<existing-session>/terminals.json`:

```sh
jq '(.terminals // .) | .. | objects | select(has("resume")) | {address, resume}' \
  "${XDG_STATE_HOME:-$HOME/.local/state}/herdr-core/<existing-session>/terminals.json"
```

Check an idle conversation switch, cwd and persistent flags, `/clear`, and clean quit. Records must omit temporary settings and initial prompts. Check terminal-loss preservation and restoration only during an authorized restart. Do not print tokens or full environments. Terminal support and record selection remain the terminal's decision; see the [protocol](https://www.superlogical.com/rex/docs/build/program-resume).

## Retirement

Once agy reports OSC 7577 natively, verify the same switch/clear/quit/terminal-loss behavior, then run:

```sh
just osc7577-retire
```

It prints what to remove from the repository and the host, and changes nothing.

## Tests

```sh
just --justfile bin/osc7577/justfile test
just --justfile bin/agy/justfile test
```

The Node suite checks protocol fixtures/limits, reporter lifecycle, launch parsing, token isolation, directory watching, and installation/verification. Stand-in children and explicit report sinks avoid the live tool and tty. Installer tests use disposable homes and exercise the managed Zsh startup files with PATH-prepending prompt/directory hooks. The Python suite covers settings merging and statusline rendering/publication.

With Rex installed:

```sh
just --justfile bin/osc7577/justfile test-rex
```

This runs end-to-end wrapper trust and restoration checks with a stand-in agy against isolated disposable Rex servers. Existing sessions and live installs are untouched.

# Antigravity CLI (`agy`)

[Antigravity CLI](https://antigravity.google/docs/cli/reference) is installed by `mise` from [mise/config.toml](../mise/config.toml). Configure it on a machine with:

```sh
just agy
```

That runs `just mise`, symlinks [statusline.sh](statusline.sh) to `~/.gemini/antigravity-cli/statusline.sh`, merges [settings.json](settings.json) into `~/.gemini/antigravity-cli/settings.json`, and installs the [OSC 7577 Antigravity wrapper](../bin/osc7577/README.md#antigravity).

## Terminal resume

Start `agy` by name. The wrapper in `~/.local/share/osc7577/bin` reports the active conversation to supporting terminals as `agy --conversation <id> ...`, keeping persistent launch flags in canonical form, including explicit false booleans. Initial child arguments remain unchanged. Headless commands and subcommands execute the real tool without starting the Node wrapper.

Rex requires the [Antigravity resume rule](../rex/README.md#terminal-resume) as well as a signed report; that section covers config checking, application and trust diagnostics.

Interactive reporting requires Node 22.15+ with `process.execve`; see the [runtime and private handoff](../bin/osc7577/README.md#antigravity).

`--settings` remains usable for the initial launch, but the temporary settings path is omitted from resume commands. Initial prompts, continue/resume selectors, and `--new-project` are also omitted. The selected, enabled statusline must be this managed script for conversation changes to be reported; temporary settings that replace or disable it cannot publish state.

The token stays in the wrapper, outside the real tool's environment. Empty conversation ID and clean quit clear the record; terminal-loss signals and non-zero exit preserve it. See [verification](../bin/osc7577/README.md#verification) for live record checks and `just osc7577-verify agy` for read-only installation checks.

When the installed Antigravity CLI reports OSC 7577 natively, `just osc7577-retire agy` prints Antigravity-only removal guidance. Keep OpenCode's plugin and shared PATH setup if they are still needed.

## Settings merge

`~/.gemini/antigravity-cli/settings.json` holds both user preferences and host-local state such as `trustedWorkspaces`, and `agy` atomically rewrites the file with mode `0600` at startup and after interactive changes. Linking it directly into this repository would either break the symlink or commit machine-specific paths.

`just agy` instead deep-merges [settings.json](settings.json) onto `~/.gemini/antigravity-cli/settings.json` (preserving host-local keys and `0600` permissions) via [bin/agy/merge_settings.py](../bin/agy/merge_settings.py). Rerun `just agy` after editing [settings.json](settings.json).

### Global permissions

The allow rules in [settings.json](settings.json) grant recursive read-write access to `~/.herdr/worktrees` and recursive read-only access to `~/.config` and `~/.local`, for both the terminal sandbox and file tools. Write access implies read access.

The global command rules allow all commands inside and outside the sandbox with `command(*)`, except the prefixes blocked by `command(rm -rf)` and `command(sudo)`. Antigravity's [precedence](https://antigravity.google/docs/permissions#cli-fine-grained-permissions) is `deny > ask > allow`, so these denials override the wildcard allow and host-local `deny` and `ask` rules remain effective.

Keep managed path rules home-relative (`~/...`). The merger expands these targets to the installing machine's `$HOME` on macOS and Linux (`vm-us`), because the [terminal sandbox](https://antigravity.google/docs/sandbox#cli-permissions-integration) requires absolute paths. It does not expand command rules, statusline commands or host-local rules.

When the source manages `permissions`, each `allow`, `deny` and `ask` list keeps host-local entries first, appends managed entries, and removes exact-string duplicates. Interactive “always allow” approvals survive repeated installs. Other lists retain the usual replacement behavior. If the source omits `permissions`, host-local permissions stay untouched. Invalid permission objects or lists stop the merge without changing the target.

Command allow rules do not grant additional filesystem or network access inside the sandbox, and business or enterprise accounts use separate `unsandboxed` rules for sandbox bypass.

Removing a managed rule does not revoke its installed entry, because the merger cannot distinguish it from a host-local approval. To revoke it, remove it from [settings.json](settings.json) and remove the global rule through `/permissions` on each host.

## Status line

[statusline.sh](statusline.sh) is customized from Google's starter [statusline example](https://github.com/google-antigravity/antigravity-cli/blob/main/examples/statusline/statusline.sh) and requires `jq` (installed via [Brewfile](../Brewfile)). It shows agent state, model, branch, context usage, the active model family's 5-hour remaining quota (`gemini-5h` for Gemini models, `3p-5h` for Claude/GPT models) with its reset countdown, and subagent count. Because `~/.gemini/antigravity-cli/statusline.sh` is a symlink to [statusline.sh](statusline.sh), edits take effect without rerunning `just agy`.

## Tests

Run settings-merge and statusline tests with:

```sh
just --justfile bin/agy/justfile test
```

# Antigravity CLI (`agy`)

[Antigravity CLI](https://antigravity.google/docs/cli/reference) is installed by `mise` from [mise/config.toml](../mise/config.toml). Configure it on a machine with:

```sh
just agy
```

That runs `just mise`, symlinks [statusline.sh](statusline.sh) to `~/.gemini/antigravity-cli/statusline.sh`, merges [settings.json](settings.json) into `~/.gemini/antigravity-cli/settings.json`, and installs the [OSC 7577 Antigravity wrapper](../bin/osc7577/README.md#antigravity).

## Terminal resume

Start `agy` by name. The wrapper in `~/.local/share/osc7577/bin` reports the active conversation to supporting terminals as `agy --conversation <id> ...`, keeping persistent launch flags. Headless commands and subcommands execute the real tool without starting the Node wrapper.

Rex needs its [trust rule](../rex/README.md#terminal-resume), and interactive reporting requires [Node 22.15+](../bin/osc7577/README.md#antigravity).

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

The status line is one row below the prompt divider, printed by [statusline.sh](statusline.sh) in place of `agy`'s built-in row:

```text
─────────────────────────────────────────────── ctx 191.3k/1M ──
Gemini 4 Neon (High) · wk 46%(2d) · 5h ██████████▒···· 70% 4h5m
```

[settings.json](settings.json) keeps one built-in `usageIndicators` entry, `context`, which shows context usage at the end of the divider and stays visible when the command replaces the built-in row. The built-in `quota` and `reset` indicators appear only on the built-in row, so they are not enabled.

The row has up to three parts, joined by ` · `:

1. Model: the model's display name, or its ID when the name is empty.
2. Weekly quota: `wk`, the remaining percentage and, in parentheses, the time until it resets in whole days, hours or minutes (`2d`, `5h`, `45m`, `<1m`).
3. 5-hour quota: `5h`, a 15-segment bar, the remaining percentage and the time until it resets (`4h5m`, `4h`, `45m`, `<1m`).

Each quota part shows the active model family's bucket: `3p-weekly` and `3p-5h` for Claude and GPT models, otherwise `gemini-weekly` and `gemini-5h`, otherwise the first `*-weekly` or `*-5h` bucket. A part the payload lacks is left out, and the reset time is left out at 100% or when the payload has none. Run `agy usage` to see every bucket. When none of the three parts is present, the script prints nothing.

The script also publishes the conversation for [terminal resume](#terminal-resume). It requires `jq` (installed via [Brewfile](../Brewfile)). Because `~/.gemini/antigravity-cli/statusline.sh` is a symlink to [statusline.sh](statusline.sh), edits to it take effect without rerunning `just agy`.

[settings.json](settings.json) sets `stack_with_default: false` explicitly rather than omitting it: the merge never deletes installed keys, so an omitted key would leave an installed `true` in place, which stacks the command's output below the built-in row. Rerun `just agy` after changing it.

`--settings` replaces the whole `statusLine` object, so a temporary settings file that sets `statusLine` must repeat `command`.

## Tests

Run settings-merge and statusline tests with:

```sh
just --justfile bin/agy/justfile test
```

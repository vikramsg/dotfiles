# Antigravity CLI (`agy`)

[Antigravity CLI](https://antigravity.google/docs/cli/reference) is installed by `mise` from [mise/config.toml](../mise/config.toml). Configure it on a machine with:

```sh
just agy
```

That runs `just mise`, symlinks [statusline.sh](statusline.sh) to `~/.gemini/antigravity-cli/statusline.sh`, and merges [settings.json](settings.json) into `~/.gemini/antigravity-cli/settings.json`.

## Settings merge

`~/.gemini/antigravity-cli/settings.json` holds both user preferences and host-local state such as `trustedWorkspaces`, and `agy` atomically rewrites the file with mode `0600` at startup and after interactive changes. Linking it directly into this repository would either break the symlink or commit machine-specific paths.

`just agy` instead deep-merges [settings.json](settings.json) onto `~/.gemini/antigravity-cli/settings.json` (preserving host-local keys and `0600` permissions) via [bin/agy/merge_settings.py](../bin/agy/merge_settings.py). Rerun `just agy` after editing [settings.json](settings.json).

## Status line

[statusline.sh](statusline.sh) is customized from Google's starter [statusline example](https://github.com/google-antigravity/antigravity-cli/blob/main/examples/statusline/statusline.sh) and requires `jq` (installed via [Brewfile](../Brewfile)). It shows agent state, model, branch, context usage, the active model family's 5-hour remaining quota (`gemini-5h` for Gemini models, `3p-5h` for Claude/GPT models) with its reset countdown, and subagent count. Because `~/.gemini/antigravity-cli/statusline.sh` is a symlink to [statusline.sh](statusline.sh), edits take effect without rerunning `just agy`.

## Tests

Run the merge script tests with:

```sh
just --justfile bin/agy/justfile test
```

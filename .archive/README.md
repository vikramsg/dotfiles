# Archived tools

These tools are retained as inactive source snapshots. They are not installed or linked by the root Just recipes.

- `bin/zwm/`: ZWM implementation; its user configuration is not retained. An installed VM executable, when present, is saved as ignored `installed-zwm`.
- `bin/ocint/`: OCINT implementation.
- `bin/ghostty_workspace/` and `ghostty/workspaces/`: Ghostty Workspace implementation and workspace definitions.
- `bin/lc`: archived launcher.
- `router-battery-check/`: router battery monitor.
- `opencode/`: legacy OpenCode configuration, sandbox harnesses, package manifests, MCP configuration, and plugin tests.
- `herdr/`: Herdr CLI and Sheprd configuration, plugin declarations and the `dotfiles.nav-wrap` plugin. The Herdr app (`herdr-app/`) and herdr-core (`herdr-core/`) stay active; reviewr's settings moved to `reviewr/`.
- `bin/herdr_sidebar/`: Herdr CLI plugin that docked reviewr as a sidebar.
- `tmux/`: tmux configuration, theme and the tmux terminal-testing skill.
- `harlequin/`: Harlequin configuration example; a local `harlequin/config.toml` with credentials is ignored in both places.
- `vscode/`: VS Code keybindings, and in `vscode/workspace/` the repository's former `.vscode/` workspace settings.
- `zed/`: Zed settings, keymap and notes.
- `bin/screenshot/` and `screenshot/`: the screenshot tool, which set the macOS save location to `/Users/Shared/Screenshots`, synced new screenshots to `vm-us` through LCH watchers and kept a clipboard history behind the `ss` zsh helper. `bin/screenshot/docs/lch-integration.md` describes its LCH watchers.

Paths in archived tool documentation and build files describe their former active layout. Review them before reactivating a tool; do not run archived installation recipes against the current configuration.

// The apps the sidebar can show. Bind a key to `app-sidebar.toggle:<name>` in
// keys.json. Each is a command for `zsh -lc` (so Homebrew and mise are on its
// PATH), run on the tab's machine in its focused pane's folder.

export const APPS = {
  // Listens where `app-sidebar.open:<path>` sends files (a stale socket of the tab's is removed).
  nvim: 'rm -f "$APP_SIDEBAR_SOCK"; exec nvim --listen "$APP_SIDEBAR_SOCK"',
  // reviewr from mise, with the config `just reviewr` links into ~/.config/reviewr.
  reviewr: 'HERDR_PLUGIN_CONFIG_DIR="$HOME/.config/reviewr" exec herdr-reviewr',
};

// The command that previews `path` in leaf (`app-sidebar.preview:<path>`), for `zsh -lc`.
// KONSOLE_VERSION=1 turns off ratatui-image's kitty and Sixel probes, so leaf draws images
// with half blocks: herdr-core sends the kitty graphics query through the attached view, the
// replies come back out of order, and leaf reads them as keys (it starts reading aloud).
export function previewCommand(path) {
  return `KONSOLE_VERSION=1 exec leaf '${path.replaceAll("'", "'\\''")}'`;
}

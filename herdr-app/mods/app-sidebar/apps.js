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
  return `KONSOLE_VERSION=1 exec leaf ${quote(path)}`;
}

// The command that shows `path`'s changes in `leaf diff` (`app-sidebar.diff:[<base>:]<path>`),
// for `zsh -lc`: against HEAD, or, with `base`, against HEAD's merge base with it. leaf takes
// only a path that exists, so a deleted file's diff is git's, given to leaf as a patch in a
// temporary file that zsh removes when leaf quits. leaf's own diff of a path follows edits.
export function diffCommand(path, base) {
  const p = quote(path);
  const rev = base === null ? "rev=HEAD" : `rev=$(git -C "$d" merge-base ${quote(base)} HEAD) || exit`;
  return [
    "export KONSOLE_VERSION=1",
    `if [ -e ${p} ]; then exec leaf diff ${base === null ? "" : `--base ${quote(base)} `}-- ${p}; fi`,
    // The nearest folder that still exists, for git to find the repository from.
    `d=${p}; ` + 'd=${d:h}; while [ ! -d "$d" ]; do d=${d:h}; done',
    rev,
    `leaf diff --patch =(git -C "$d" diff --no-ext-diff --no-textconv --no-color "$rev" -- ${p})`,
  ].join("\n");
}

// The command that shows a commit's changes to `path` (`app-sidebar.commit:<sha>:<path>`), for
// `zsh -lc`: git's patch of the commit, a merge's against its first parent, given to leaf as a
// temporary file that zsh removes when leaf quits. A patch, not leaf's own diff of the path:
// the path may be gone from the working tree, and the commit may be a root or a merge.
export function commitDiffCommand(path, sha) {
  const p = quote(path);
  return [
    "export KONSOLE_VERSION=1",
    // The nearest folder that still exists, for git to find the repository from.
    `d=${p}; ` + 'd=${d:h}; while [ ! -d "$d" ]; do d=${d:h}; done',
    `leaf diff --patch =(git --no-optional-locks -C "$d" show --first-parent -m --format= --no-ext-diff --no-textconv --no-color ${quote(sha)} -- ${p})`,
  ].join("\n");
}

const quote = (s) => `'${s.replaceAll("'", "'\\''")}'`;

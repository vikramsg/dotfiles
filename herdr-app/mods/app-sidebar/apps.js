// The commands the sidebar runs: the apps it can show, its leaf previews, and
// opening a file in its nvim. Bind a key to `app-sidebar.toggle:<name>` in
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

// Run in the sidebar's nvim by nvim_exec_lua with path, line and column as `...`, line and
// column 1-based or vim.NIL (truthy in Lua, hence the type checks): picks a window holding a
// file (not the explorer's, a nofile buffer), opens the path there and puts the cursor at the
// line and column, each clamped to the file.
const OPEN_LUA = `
local p, l, c = ...
for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
  local b = vim.api.nvim_win_get_buf(w)
  if vim.bo[b].buftype == "" and vim.api.nvim_win_get_config(w).relative == "" then vim.api.nvim_set_current_win(w) break end
end
vim.cmd.drop(vim.fn.fnameescape(p))
if type(l) == "number" then
  local n = math.min(math.max(l, 1), vim.api.nvim_buf_line_count(0))
  local text = vim.api.nvim_buf_get_lines(0, n - 1, n, false)[1] or ""
  local col = type(c) == "number" and math.min(math.max(c - 1, 0), math.max(#text - 1, 0)) or 0
  vim.api.nvim_win_set_cursor(0, { n, col })
  vim.cmd("normal! zz")
end`;

// The exit code of openCommand when nvim waits for keys it would take literally.
export const OPEN_WAITING = 2;

// Run by a headless nvim with the socket, OPEN_LUA, path, line and column as `arg`, line and
// column "" when absent. An nvim waiting for more keys handles no request but nvim_get_mode
// until a key comes. In normal, operator-pending or visual mode (`g`, a count, Ctrl+W, `di`)
// the half-typed command is cancelled first, and so is a hit-enter prompt (mode `r`). In
// insert, replace or command-line mode the keys it waits for (after Ctrl+V, Ctrl+K, or a
// pending `r`, which reports replace mode) would be typed into the buffer, and a `-- More --`
// prompt (`rm`) ignores the cancel keys, so the client exits OPEN_WAITING instead; `r` then
// Ctrl+V reports normal mode and still gets the cancel keys as its character. A failed connect
// or request raises, so the client exits 1 with the error on stderr.
const OPEN_CLIENT_LUA = `
local ch = vim.fn.sockconnect("pipe", arg[1], { rpc = true })
local m = vim.rpcrequest(ch, "nvim_get_mode")
if m.blocking then
  if not (m.mode:match("^[nvV\\22]") or m.mode == "r") then
    io.stderr:write("nvim is waiting for more keys: finish or cancel them, then open the file again.")
    os.exit(${OPEN_WAITING})
  end
  vim.rpcrequest(ch, "nvim_input", "<C-\\\\><C-N>")
end
local n = function(s) return tonumber(s) or vim.NIL end
vim.rpcrequest(ch, "nvim_exec_lua", arg[2], { arg[3], n(arg[4]), n(arg[5]) })`;

// The command that opens `target` ({path, line, column}) in the nvim listening on `socket`
// (`app-sidebar.open:...`), for `zsh -lc`. The client's code goes in on stdin, as the mod's
// files are not on a remote tab's machine.
export function openCommand(socket, target) {
  const args = [socket, OPEN_LUA, target.path, String(target.line ?? ""), String(target.column ?? "")].map(quote).join(" ");
  return `exec nvim --clean --headless -l - ${args} <<<${quote(OPEN_CLIENT_LUA)}`;
}

const quote = (s) => `'${s.replaceAll("'", "'\\''")}'`;

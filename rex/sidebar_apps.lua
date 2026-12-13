-- The apps the right sidebar (sidebar.lua) shows, one toggle action each; keys.lua binds them.
-- `command(file)` gives the app's argv, started in the directory of the left block the key
-- was pressed in, on its machine; `file` is set only when an `open` action starts the app.
-- `check(ctx, cwd)` runs before anything in the tab changes and raises to refuse the start.
-- `open` defines an action that opens a file in the tab's instance: `run(block_id, file)`
-- opens it in a running one and raises if it can't.
local owning_endpoint = require("owning_endpoint")

-- Each sidebar Neovim listens on a socket named after its own block, B, so the socket
-- follows the block across tabs and goes away when Neovim exits.
local SOCKET = '"${TMPDIR:-/tmp}/nvim-${B#block:}.sock"'

-- Run in Neovim with { path, line } as _A. Refuses an unreadable file before changing
-- anything. Moves to a window holding a file, not a Snacks explorer or picker (a nofile or
-- floating window), if there is one, and shows the file's buffer there: a buffer already
-- open, modified or not, is shown as it is, and the argument list is left alone. Then puts
-- the cursor on the line, opening any fold around it.
local OPEN_LUA = table.concat({
  "(function(a)",
  "if vim.fn.filereadable(a[1]) == 0 then error('Cannot read ' .. a[1], 0) end",
  "local function editable(w) return vim.bo[vim.api.nvim_win_get_buf(w)].buftype == ''",
  "and vim.api.nvim_win_get_config(w).relative == '' end",
  "if not editable(0) then",
  "for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do",
  "if editable(w) then vim.api.nvim_set_current_win(w) break end",
  "end",
  "end",
  "local b = vim.fn.bufadd(a[1])",
  "vim.bo[b].buflisted = true",
  "vim.api.nvim_win_set_buf(0, b)",
  "local n = math.min(math.max(a[2], 1), vim.api.nvim_buf_line_count(0))",
  "vim.api.nvim_win_set_cursor(0, { n, 0 })",
  "vim.cmd('normal! zvzz')",
  "return 1",
  "end)(_A)",
}, " ")

-- A Vim string literal: inside single quotes only a quote is special, written twice.
local function vim_string(text)
  return "'" .. text:gsub("'", "''") .. "'"
end

-- Leaf diff and rexdiff run without Rex's, Herdr's and tmux's variables, so their `e` runs
-- the editor in their own terminal instead of splitting a pane for it. That editor is
-- sidebar-edit (bin/sidebar_edit), which asks nvim_open_file on the owning server to open
-- the file in this tab's Neovim, for the review's own pane.
local function review(tool, ...)
  return {
    "/bin/zsh", "-lc",
    'bin=$(mise which "$1") || exit; exec env'
      .. " -u REX_BLOCK -u REX_SESSION -u HERDR_ENV -u HERDR_PANE_ID -u TMUX -u TMUX_PANE"
      .. ' SIDEBAR_EDIT_BLOCK="$REX_BLOCK" SIDEBAR_EDIT_SERVER="$2"'
      .. ' EDITOR=sidebar-edit VISUAL=sidebar-edit "$bin" "${@:3}"',
    "zsh", tool, owning_endpoint(), ...,
  }
end

require("sidebar")({
  {
    name = "nvim_toggle",
    title = "Toggle Neovim",
    description = "Show or hide this tab's Neovim in the right sidebar",
    app = "nvim",
    -- A login zsh puts Homebrew and mise on PATH.
    command = function(file)
      local argv = { "/bin/zsh", "-lc", "B=$REX_BLOCK; exec nvim --listen " .. SOCKET .. ' "$@"', "zsh" }
      if file then
        -- As OPEN_LUA does for a running Neovim: the line, shown even inside a closed fold.
        for _, arg in ipairs({ "+" .. file.line, "+normal! zvzz", "--", file.path }) do
          argv[#argv + 1] = arg
        end
      end
      return argv
    end,
    open = {
      name = "nvim_open_file",
      title = "Open File in Sidebar Neovim",
      description = "Open a file at a line in this tab's Neovim in the right sidebar",
      run = function(block_id, file)
        -- A newline would end the Vim string literal.
        if file.path:find("%c") then error("Can't open a path with control characters.", 0) end
        local expr = "luaeval(" .. vim_string(OPEN_LUA) .. ", ["
          .. vim_string(file.path) .. ", " .. string.format("%d", file.line) .. "])"
        -- On the session's host, where the Neovim and its socket are.
        local result, err = rex.exec.session({
          "/bin/sh", "-c", "B=$1; exec nvim --server " .. SOCKET .. ' --remote-expr "$2"',
          "sh", block_id, expr,
        })
        if not result then error(err, 0) end
        if not result.ok then
          -- Neovim follows a Lua error with its stack traceback, which says nothing about the file.
          local output = result.output:gsub("%s+", " ")
          error("Neovim didn't open the file: " .. (output:match("^(.-)%s*stack traceback:") or output), 0)
        end
      end,
    },
  },
  {
    name = "leaf_diff_toggle",
    title = "Toggle Leaf Diff",
    description = "Show or hide this tab's Leaf diff of the branch, untracked files included, against its merge base",
    app = "leaf_diff",
    -- mise's Leaf, not an unrelated `leaf` earlier on PATH, such as Homebrew's leaf-markdown-viewer.
    command = function() return review("leaf", "diff", "--branch") end,
  },
  {
    name = "rexdiff_toggle",
    title = "Toggle rexdiff",
    description = "Show or hide this tab's rexdiff of the changes in the left pane's directory",
    app = "rexdiff",
    command = function() return review("rexdiff") end,
    -- A rexdiff that fails at once closes its pane before its error shows.
    check = function(ctx, cwd)
      if ctx.server then error("rexdiff is installed on the Mac only.", 0) end
      local result, err = rex.exec({
        "/bin/zsh", "-lc", 'bin=$(mise which rexdiff) && exec "$bin" -check',
      }, { cwd = cwd })
      if not result then error(err, 0) end
      if not result.ok then
        error("rexdiff can't start: " .. (result.stderr:gsub("%s+$", "")), 0)
      end
    end,
  },
})

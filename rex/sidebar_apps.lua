-- The apps the right sidebar (sidebar.lua) shows, one toggle action each; keys.lua binds them.
-- `command(origin)` gets the left block the app starts from; the app starts in
-- that block's directory, on its machine. `check(ctx, cwd)` runs before
-- anything in the tab changes and raises to refuse the start.
require("sidebar")({
  {
    name = "nvim_toggle",
    title = "Toggle Neovim",
    description = "Show or hide this tab's Neovim in the right sidebar",
    app = "nvim",
    -- A login zsh puts Homebrew and mise on PATH.
    command = function() return { "/bin/zsh", "-lc", "exec nvim" } end,
  },
  {
    name = "rexdiff_toggle",
    title = "Toggle rexdiff",
    description = "Review the left agent's changes in the right sidebar and send comments back",
    app = "rexdiff",
    -- rexdiff reviews and comments on the agent in the block it is given.
    command = function(origin)
      return { "/bin/zsh", "-lc", 'exec rexdiff --agent "$1"', "zsh", origin }
    end,
    -- A rexdiff that fails at once closes its pane before its error shows.
    check = function(ctx, cwd)
      if ctx.server then error("rexdiff is installed on the Mac only.", 0) end
      local result, err = rex.exec({ "/bin/zsh", "-lc", "exec rexdiff -check" }, { cwd = cwd })
      if not result then error(err, 0) end
      if not result.ok then
        error("rexdiff can't start: " .. (result.stderr:gsub("%s+$", "")), 0)
      end
    end,
  },
})

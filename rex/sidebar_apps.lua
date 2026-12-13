-- The apps the right sidebar (sidebar.lua) shows, one toggle action each; keys.lua binds them.
-- `command(origin, owner_label)` gets the left block and its sidebar owner; the app starts in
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
    name = "leaf_diff_toggle",
    title = "Toggle Leaf Diff",
    description = "Show or hide this tab's Leaf diff of the branch, untracked files included, against its merge base",
    app = "leaf_diff",
    -- mise's Leaf, not an unrelated `leaf` earlier on PATH, such as Homebrew's leaf-markdown-viewer.
    command = function()
      return { "/bin/zsh", "-lc", 'bin=$(mise which leaf) && exec "$bin" diff --branch' }
    end,
  },
  {
    name = "rexdiff_toggle",
    title = "Toggle rexdiff",
    description = "Review the left agent's changes in the right sidebar and send comments back",
    app = "rexdiff",
    -- Override argv0 on the real binary, not the mise shim which dispatches by argv0.
    command = function(origin, owner_label)
      return {
        "/bin/zsh", "-lc", 'bin=$(mise which rexdiff) && exec -a "$1" "$bin" --agent "$2"',
        "zsh", owner_label, origin,
      }
    end,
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

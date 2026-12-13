-- The right sidebar: one Neovim per tab, in a full-height column right of all of the tab's
-- panes; keys.lua binds its actions. Hiding detaches Neovim's block, so Neovim keeps
-- running and showing it puts the same block back. Leaf and rexdiff open in a float inside
-- that Neovim through `rex-sidebar tool` (bin/rex_sidebar), run on the session's host.
--
-- Each press reads everything from Rex, so nothing is lost on a config reload. The tab's
-- Neovim is the block labelled sidebar:nvim:<window_id> that is detached or in the tab's
-- right slot; one moved anywhere else is left to the user. One detached sidebar:reaper
-- block per session closes the hidden Neovims of closed tabs.

local TERM = "com.superlogical.terminal"
-- The left tree's share when the column opens.
local RATIO = 0.45

local owning_endpoint = require("owning_endpoint")

local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

local function right_slot(root)
  local split = root.split
  return split and split.direction == "horizontal" and split.after.block_id or root.block_id
end

-- The tab around ctx's block: window_id, root (its tiled layout), root_id, label (its
-- Neovim's), nvim (that block from list_blocks, or nil) and reaper (whether the session
-- has one).
local function read(ctx)
  local window
  for _, w in ipairs(must(rex.session.view{}).windows or {}) do
    for _, layer in ipairs(w.layers or {}) do
      for _, block in ipairs(layer.blocks or {}) do
        if block.block_id == ctx.block_id then window = w end
      end
    end
  end
  if not window then error("Focus a pane in a tab first.", 0) end
  local tab = { window_id = window.window_id, label = "sidebar:nvim:" .. window.window_id }
  for _, layer in ipairs(window.layers or {}) do
    if layer.kind == "tiled" then tab.root = layer.layout end
  end
  if not tab.root then error("This tab has no tiled panes.", 0) end
  tab.root_id = tab.root.split and tab.root.split.split_id or tab.root.block_id

  -- The block in the right slot wins, else the lowest detached ID: list_blocks sorts by ID.
  local slot = right_slot(tab.root)
  for _, block in ipairs(must(rex.session.list_blocks{}).blocks or {}) do
    if block.label == "sidebar:reaper" then tab.reaper = true end
    if block.label == tab.label then
      if block.block_id == slot then
        tab.nvim = block
      elseif block.placement ~= "placed" and not tab.nvim then
        tab.nvim = block
      end
    end
  end
  return tab
end

local function ensure_reaper(ctx, tab)
  if tab.reaper then return end
  must(rex.session.new_block{
    flavor = TERM .. ".shell",
    label = "sidebar:reaper",
    options = {
      -- The login shell puts rex-sidebar on PATH. Its files may replace PATH or set
      -- REX_SERVER, so Rex's own bin directory goes first and the server is named.
      command = {
        "/bin/zsh", "-lc",
        'PATH="${REX_BIN_DIR:+$REX_BIN_DIR:}$PATH" exec rex-sidebar reap -S "$1" -s "$2"',
        "zsh", owning_endpoint(), ctx.session_id,
      },
      -- Rex keeps a terminal whose program fails quickly; a reaper that failed to start,
      -- such as before rex-sidebar is installed, must go so the next press starts another.
      exit = { quick_exit_threshold_ms = 0 },
    },
  })
end

-- Starts Neovim in the directory of ctx's terminal; Rex's default for any other block.
local function start(ctx, tab)
  local process = rex.block.call(TERM, "process", { block_id = ctx.block_id }) or {}
  return must(rex.session.new_split{
    anchor_id = tab.root_id, direction = "horizontal", side = "after", ratio = RATIO, focus = true,
    layout = rex.layout.block{
      flavor = TERM .. ".shell",
      label = tab.label,
      options = {
        -- A login zsh puts Homebrew, mise and rex-sidebar on PATH.
        command = { "/bin/zsh", "-lc", "exec rex-sidebar nvim" },
        cwd = (process.foreground or {}).cwd or (process.child or {}).cwd,
      },
    },
  }).block_ids[1]
end

local function show(ctx, tab, block_id)
  -- move_block takes only a block as anchor, so a full-height block holds the column
  -- while Neovim moves in beside it.
  local placeholder = must(rex.session.new_split{
    anchor_id = tab.root_id, direction = "horizontal", side = "after", ratio = RATIO,
    layout = rex.layout.block{
      flavor = TERM .. ".shell", label = "sidebar",
      options = { command = { "/bin/cat" }, shell = "none" },
    },
  }).block_ids[1]
  local ok, err = pcall(function()
    must(rex.session.move_block{
      block_id = block_id, anchor_block_id = placeholder, direction = "horizontal", side = "after",
    })
  end)
  must(rex.call("block.close", { session_id = ctx.session_id, block_id = placeholder }))
  if not ok then error(err, 0) end
  must(rex.session.focus_block{ block_id = block_id })
end

-- Rex focuses the block focused before Neovim.
local function hide(tab)
  if tab.root.block_id == tab.nvim.block_id then
    error("Neovim is this tab's only pane; quit it instead.", 0)
  end
  must(rex.session.detach_block{ block_id = tab.nvim.block_id })
  return { hidden = tab.nvim.block_id }
end

rex.action{
  name = "nvim_toggle",
  title = "Toggle Neovim",
  description = "Show or hide this tab's Neovim in the right sidebar",
  category = "Sidebar",
  run = function(ctx)
    local tab = read(ctx)
    ensure_reaper(ctx, tab)
    if not tab.nvim then return { block_id = start(ctx, tab) } end
    if tab.nvim.placement == "placed" then return hide(tab) end
    show(ctx, tab, tab.nvim.block_id)
    return { block_id = tab.nvim.block_id }
  end,
}

-- Shows this tab's Neovim, focused, and the tool's float in it. Pressed in Neovim, the key
-- hides a float that has the cursor instead.
local function tool_action(name, title, description, tool)
  rex.action{
    name = name,
    title = title,
    description = description,
    category = "Sidebar",
    run = function(ctx)
      local tab = read(ctx)
      ensure_reaper(ctx, tab)
      local nvim = tab.nvim
      local argv = { "rex-sidebar", "tool" }
      if nvim and nvim.block_id == ctx.block_id then argv[#argv + 1] = "--toggle" end
      local block_id = nvim and nvim.block_id or start(ctx, tab)
      if nvim and nvim.placement == "placed" then
        must(rex.session.focus_block{ block_id = block_id })
      elseif nvim then
        show(ctx, tab, block_id)
      end
      argv[#argv + 1] = block_id
      argv[#argv + 1] = tool
      local result = must(rex.exec.session(argv))
      if not result.ok then error((result.output:gsub("%s+$", "")), 0) end
      return { block_id = block_id }
    end,
  }
end

tool_action("leaf_diff_toggle", "Toggle Leaf Diff",
  "Show this tab's Neovim with a Leaf diff of the branch, untracked files included, against its merge base",
  "leaf")
tool_action("rexdiff_toggle", "Toggle rexdiff",
  "Show this tab's Neovim with rexdiff reviewing its directory's changes",
  "rexdiff")

-- The right sidebar: one Neovim per tab, in a full-height column right of all of the tab's
-- panes; keys.lua binds its actions. Hiding detaches Neovim's block, so Neovim keeps
-- running and showing it puts the same block back. Leaf and rexdiff open in a float covering
-- that Neovim through `rex-sidebar tool` (bin/rex_sidebar), run on the session's host.
--
-- Each press reads everything from Rex, so nothing is lost on a config reload. A shown
-- Neovim keeps Rex's default label, so its pane header shows the app and path like any
-- shell pane; it is the block in the tab's right slot whose terminal runs nvim directly.
-- A hidden Neovim is the detached block labelled sidebar:nvim:<window_id>, the label the
-- session's detached sidebar:reaper block reads to close the hidden Neovims of closed tabs.
-- A Neovim moved anywhere else is left to the user.

local TERM = "com.superlogical.terminal"
-- The label Rex gives a new terminal block; Rex.app shows such a pane's app and path.
local SHOWN_LABEL = "shell"

local owning_endpoint = require("owning_endpoint")

local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

local function right_slot(root)
  local split = root.split
  return split and split.direction == "horizontal" and split.after.block_id or root.block_id
end

-- Whether block, in the tab's right slot, is the sidebar's Neovim. One started before
-- shown Neovims kept the default label still has hidden_label.
local function is_sidebar_nvim(block, hidden_label)
  if block.label == hidden_label then return true end
  if block.label ~= SHOWN_LABEL or block.creator_name ~= TERM then return false end
  -- `rex-sidebar nvim` execs nvim, so it is the terminal's own child; a shell running nvim
  -- has the shell there instead.
  local process = rex.block.call(TERM, "process", { block_id = block.block_id }) or {}
  return (process.child or {}).name == "nvim"
end

-- The tab around ctx's block: window_id, root (its tiled layout), root_id, hidden_label
-- (its Neovim's label while hidden), reaper (whether the session has one) and sidebar, one of
-- { kind = "absent" }, { kind = "hidden", block_id = … } and { kind = "shown", block_id = … }.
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
  local tab = { window_id = window.window_id, hidden_label = "sidebar:nvim:" .. window.window_id }
  for _, layer in ipairs(window.layers or {}) do
    if layer.kind == "tiled" then tab.root = layer.layout end
  end
  if not tab.root then error("This tab has no tiled panes.", 0) end
  tab.root_id = tab.root.split and tab.root.split.split_id or tab.root.block_id

  -- The block in the right slot wins, else the lowest detached ID: list_blocks sorts by ID.
  local slot, shown, hidden = right_slot(tab.root), nil, nil
  for _, block in ipairs(must(rex.session.list_blocks{}).blocks or {}) do
    if block.label == "sidebar:reaper" then tab.reaper = true end
    if block.block_id == slot then
      if is_sidebar_nvim(block, tab.hidden_label) then shown = block.block_id end
    elseif block.label == tab.hidden_label and block.placement ~= "placed" and not hidden then
      hidden = block.block_id
    end
  end
  if shown then
    tab.sidebar = { kind = "shown", block_id = shown }
  elseif hidden then
    tab.sidebar = { kind = "hidden", block_id = hidden }
  else
    tab.sidebar = { kind = "absent" }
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
    anchor_id = tab.root_id, direction = "horizontal", side = "after", focus = true,
    layout = rex.layout.block{
      flavor = TERM .. ".shell",
      options = {
        -- A login zsh puts Homebrew, mise and rex-sidebar on PATH.
        command = { "/bin/zsh", "-lc", "exec rex-sidebar nvim" },
        cwd = (process.foreground or {}).cwd or (process.child or {}).cwd,
      },
    },
  }).block_ids[1]
end

-- Puts the hidden Neovim back in the column. A failure leaves it hidden with its label.
local function show(ctx, tab, block_id)
  -- move_block takes only a block as anchor, so a full-height block holds the column
  -- while Neovim moves in beside it.
  local placeholder = must(rex.session.new_split{
    anchor_id = tab.root_id, direction = "horizontal", side = "after",
    layout = rex.layout.block{
      flavor = TERM .. ".shell", label = "sidebar",
      options = { command = { "/bin/cat" }, shell = "none" },
    },
  }).block_ids[1]
  local ok, err = pcall(function()
    -- Relabelled while detached, so the hidden label never shows in the pane header.
    must(rex.session.set_block_label{ block_id = block_id, label = SHOWN_LABEL })
    must(rex.session.move_block{
      block_id = block_id, anchor_block_id = placeholder, direction = "horizontal", side = "after",
    })
  end)
  if not ok then rex.session.set_block_label{ block_id = block_id, label = tab.hidden_label } end
  must(rex.call("block.close", { session_id = ctx.session_id, block_id = placeholder }))
  if not ok then error(err, 0) end
  must(rex.session.focus_block{ block_id = block_id })
end

-- Rex focuses the block focused before Neovim. Labelled after detaching, so the hidden
-- label never shows in the pane header.
local function hide(tab, block_id)
  if tab.root.block_id == block_id then
    error("Neovim is this tab's only pane; quit it instead.", 0)
  end
  must(rex.session.detach_block{ block_id = block_id })
  must(rex.session.set_block_label{ block_id = block_id, label = tab.hidden_label })
end

local TOGGLE = {
  absent = function(ctx, tab) return { block_id = start(ctx, tab) } end,
  hidden = function(ctx, tab)
    show(ctx, tab, tab.sidebar.block_id)
    return { block_id = tab.sidebar.block_id }
  end,
  shown = function(_, tab)
    hide(tab, tab.sidebar.block_id)
    return { hidden = tab.sidebar.block_id }
  end,
}

rex.action{
  name = "nvim_toggle",
  title = "Toggle Neovim",
  description = "Show or hide this tab's Neovim in the right sidebar",
  category = "Sidebar",
  run = function(ctx)
    local tab = read(ctx)
    ensure_reaper(ctx, tab)
    return TOGGLE[tab.sidebar.kind](ctx, tab)
  end,
}

-- Shows this tab's Neovim, focused, and returns its block ID.
local ENSURE_SHOWN = {
  absent = start,
  hidden = function(ctx, tab)
    show(ctx, tab, tab.sidebar.block_id)
    return tab.sidebar.block_id
  end,
  shown = function(_, tab)
    must(rex.session.focus_block{ block_id = tab.sidebar.block_id })
    return tab.sidebar.block_id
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
      local argv = { "rex-sidebar", "tool" }
      if tab.sidebar.block_id == ctx.block_id then argv[#argv + 1] = "--toggle" end
      local block_id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab)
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

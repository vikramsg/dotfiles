-- The right sidebar: one Neovim per tab, in a full-height column right of all of the tab's
-- panes; keys.lua binds its actions. Hiding detaches Neovim's block, so Neovim keeps
-- running and showing it puts the same block back. Leaf and rexdiff open in a float covering
-- that Neovim through `rex-sidebar tool` (bin/rex_sidebar), run on the session's host.
--
-- Each press reads everything from Rex, so nothing is lost on a config reload. A shown
-- Neovim keeps Rex's default label, so its pane header shows the app and path like any
-- shell pane; it is the block in the tab's right slot whose terminal runs nvim directly.
-- A hidden Neovim's label stores its tab and split ratio so the sidebar can restore
-- its width and the server-wide watcher can find it when its tab closes.
-- A Neovim moved anywhere else is left to the user.

local TERM = "com.superlogical.terminal"
-- The label Rex gives a new terminal block; Rex.app shows such a pane's app and path.
local SHOWN_LABEL = "shell"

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

-- The tab around ctx's block: root (its tiled layout), root_id, label_stem
-- (its Neovim's label without a ratio) and sidebar, one of
-- absent, hidden (with its original label and optional ratio), or shown.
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
  local tab = { label_stem = "sidebar:nvim:" .. window.window_id }
  for _, layer in ipairs(window.layers or {}) do
    if layer.kind == "tiled" then tab.root = layer.layout end
  end
  if not tab.root then error("This tab has no tiled panes.", 0) end
  tab.root_id = tab.root.split and tab.root.split.split_id or tab.root.block_id

  -- The block in the right slot wins, else the lowest detached ID: list_blocks sorts by ID.
  local slot, shown, hidden = right_slot(tab.root), nil, nil
  for _, block in ipairs(must(rex.session.list_blocks{}).blocks or {}) do
    if block.block_id == slot then
      if is_sidebar_nvim(block, tab.label_stem) then shown = block.block_id end
    elseif block.placement ~= "placed" and not hidden then
      local label = block.label or ""
      local window_id, ratio = label:match("^sidebar:nvim:(window:%S+) (%S+)$")
      if window_id == window.window_id then
        hidden = {
          kind = "hidden", block_id = block.block_id, label = label,
          ratio = tonumber(ratio),
        }
      end
    end
  end
  if shown then
    tab.sidebar = { kind = "shown", block_id = shown }
  elseif hidden then
    tab.sidebar = hidden
  else
    tab.sidebar = { kind = "absent" }
  end
  return tab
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

local function first_block(node)
  while node.split do node = node.split.before end
  return node.block_id
end

-- Puts the hidden Neovim back in the column. A failed move leaves it hidden with its label.
local function show(ctx, tab)
  local sidebar = tab.sidebar
  local block_id = sidebar.block_id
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
  if not ok then rex.session.set_block_label{ block_id = block_id, label = sidebar.label } end
  must(rex.call("block.close", { session_id = ctx.session_id, block_id = placeholder }))
  if not ok then error(err, 0) end
  -- An explicit ratio on new_split interferes with Rex.app's Autobalance.
  must(rex.session.resize_pane{
    direction = "horizontal", before_block_id = first_block(tab.root),
    after_block_id = block_id, ratio = sidebar.ratio,
  })
  must(rex.session.focus_block{ block_id = block_id })
  return block_id
end

-- Rex focuses the block focused before Neovim. Labelled after detaching, so the hidden
-- label never shows in the pane header.
local function hide(tab, block_id)
  if tab.root.block_id == block_id then
    error("Neovim is this tab's only pane; quit it instead.", 0)
  end
  -- The space keeps a watcher still running the old parser from mistaking the ratio for part of the window ID.
  local label = string.format("%s %.17g", tab.label_stem, tab.root.split.ratio)
  must(rex.session.detach_block{ block_id = block_id })
  must(rex.session.set_block_label{ block_id = block_id, label = label })
end

local TOGGLE = {
  absent = function(ctx, tab) return { block_id = start(ctx, tab) } end,
  hidden = function(ctx, tab) return { block_id = show(ctx, tab) } end,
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
    return TOGGLE[tab.sidebar.kind](ctx, tab)
  end,
}

-- Shows this tab's Neovim, focused, and returns its block ID.
local ENSURE_SHOWN = {
  absent = start,
  hidden = show,
  shown = function(_, tab)
    must(rex.session.focus_block{ block_id = tab.sidebar.block_id })
    return tab.sidebar.block_id
  end,
}

local function run_sidebar(argv, action, title, block_id, tool)
  local result, exec_error = rex.exec.session(argv)
  local timed_out = result and result.timed_out
  if result and result.ok and not timed_out then return end

  local breadcrumb, helper_error_index
  local diagnostics = {}
  local output = result and result.output or exec_error or ""
  for raw in output:gmatch("[^\r\n]+") do
    local line = raw:match("^%s*(.-)%s*$")
    local progress = line:match("^rex%-sidebar progress: (.+)$")
    if progress then
      breadcrumb = progress
    elseif line ~= "" then
      diagnostics[#diagnostics + 1] = line
      if not helper_error_index and line:match("^rex%-sidebar: ") then
        helper_error_index = #diagnostics
      end
    end
  end
  rex.log("error", string.format(
    "rex-sidebar action=%s tool=%s block_id=%s exit_status=%s timed_out=%s last_breadcrumb=%s",
    action, tool or "-", block_id, tostring(result and result.code or "unavailable"),
    tostring(timed_out == true), breadcrumb or "none"))

  local popup_line = helper_error_index or 1
  for i, line in ipairs(diagnostics) do
    if timed_out or i ~= popup_line then
      rex.log("error", string.format("rex-sidebar action=%s block_id=%s: %s", action, block_id, line))
    end
  end
  if timed_out then
    local reason = ({
      ["mise started"] = "waiting for mise to resolve the tool",
      ["socket started"] = "waiting for the Neovim socket",
      ["rpc started"] = "waiting for Neovim to reply",
    })[breadcrumb]
    if not breadcrumb then
      error(title .. ": the helper timed out before reporting progress.", 0)
    end
    error(title .. " timed out" .. (reason and " " .. reason or "") .. ".", 0)
  end
  error(diagnostics[popup_line] or (title .. " failed without an error message."), 0)
end

rex.action{
  name = "nvim_open",
  title = "Open File in Sidebar Neovim",
  category = "Sidebar",
  args = { path = "string", line = "integer?" },
  run = function(ctx, args)
    local tab = read(ctx)
    local block_id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab)
    local argv = { "rex-sidebar", "open", block_id }
    if args.line then
      argv[#argv + 1] = "--line"
      argv[#argv + 1] = tostring(args.line)
    end
    argv[#argv + 1] = "--"
    argv[#argv + 1] = args.path
    run_sidebar(argv, "nvim_open", "Open file in sidebar Neovim", block_id)
    return { block_id = block_id }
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
      local argv = { "rex-sidebar", "tool" }
      if tab.sidebar.block_id == ctx.block_id then argv[#argv + 1] = "--toggle" end
      local block_id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab)
      argv[#argv + 1] = block_id
      argv[#argv + 1] = tool
      run_sidebar(argv, name, title, block_id, tool)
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

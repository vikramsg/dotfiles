-- Runs the right sidebar's actions against a fake Rex session that keeps a
-- layout tree and floating layers. The fake follows `rex api describe` for
-- new_split, move_block, float_block, set_layer_state and block.close, and what
-- a disposable Rex 1.0.2 server did: closing a tab's last visible block while it
-- has minimized layers keeps the tab and returns one of them to normal. It
-- assumes what the docs don't state: a removed block's sibling takes its parent
-- split's place, keeping the sibling's own splits and ratios. It checks this
-- config's decisions, not Rex.
local dir = assert(arg[1], "usage: luajit sidebar.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path

local SESSION = "session:test"

-- A session with one tab: OpenCode above a shell, both in /repo.
local function new_session()
  local s = {
    blocks = {}, windows = {}, count = 0, fail = {}, execs = {}, actions = {},
    process_calls = {}, launches = {}, opens = {}, endpoint = "unix:///server.sock",
  }

  function s.id(kind)
    s.count = s.count + 1
    return string.format("%s:%03d", kind, s.count)
  end

  function s.add_block(label, window_id, cwd)
    local id = s.id("block")
    s.blocks[id] = {
      block_id = id, label = label, window_id = window_id, cwd = cwd or "/repo",
      creator_name = "com.superlogical.terminal",
    }
    return id
  end

  function s.window_of(id)
    for _, w in ipairs(s.windows) do
      local function has(node)
        if not node then return false end
        if node.block_id == id or (node.split and node.split.split_id == id) then return true end
        return node.split and (has(node.split.before) or has(node.split.after))
      end
      if has(w.root) then return w end
    end
  end

  local function rewrite(node, id, fn)
    if node.block_id == id or (node.split and node.split.split_id == id) then return fn(node) end
    if node.split then
      node.split.before = rewrite(node.split.before, id, fn)
      node.split.after = rewrite(node.split.after, id, fn)
    end
    return node
  end

  local function prune(node, id)
    if not node.split then return node end
    if node.split.before.block_id == id then return node.split.after end
    if node.split.after.block_id == id then return node.split.before end
    node.split.before = prune(node.split.before, id)
    node.split.after = prune(node.split.after, id)
    return node
  end

  local function window_by_id(window_id)
    for _, w in ipairs(s.windows) do
      if w.window_id == window_id then return w end
    end
  end

  local function floating_in(window_id)
    local ids = {}
    for id, b in pairs(s.blocks) do
      if b.window_id == window_id and b.layer then ids[#ids + 1] = id end
    end
    table.sort(ids)
    return ids
  end

  -- Takes a placed block out of its tree or floating layer. A window left with no
  -- blocks closes; one left with only minimized layers returns one of them to normal.
  function s.unplace(id)
    local b = s.blocks[id]
    local window_id = b.window_id
    if b.layer then
      b.layer = nil
    else
      local w = s.window_of(id)
      if not w then return end
      if w.root.block_id == id then w.root = nil else w.root = prune(w.root, id) end
    end
    b.window_id = nil
    local w = window_by_id(window_id)
    if w and not w.root then
      local floating = floating_in(window_id)
      if #floating == 0 then
        for i, other in ipairs(s.windows) do
          if other == w then table.remove(s.windows, i) end
        end
      else
        local visible = false
        for _, other in ipairs(floating) do
          if s.blocks[other].layer.state ~= "minimized" then visible = true end
        end
        if not visible then s.blocks[floating[#floating]].layer.state = nil end
      end
    end
  end

  -- Puts a block alone in a new floating layer of a window, in the given state.
  function s.float(id, window_id, state)
    s.blocks[id].window_id = window_id
    s.blocks[id].layer = { layer_id = s.id("layer"), state = state, bounds = { 0.1, 0.1, 0.8, 0.8 } }
  end

  -- Closes a tab and every block in it, its floating layers included.
  function s.close_tab(w)
    for id, b in pairs(s.blocks) do
      if b.window_id == w.window_id then s.blocks[id] = nil end
    end
    for i, other in ipairs(s.windows) do
      if other == w then table.remove(s.windows, i) end
    end
  end

  local function beside(anchor, new_node, args)
    local w = s.window_of(anchor)
    if not w then return nil, "not_found" end
    local split_id = s.id("split")
    w.root = rewrite(w.root, anchor, function(old)
      return { split = {
        split_id = split_id, direction = args.direction or "horizontal",
        ratio = args.ratio or 0.5, before = old, after = new_node,
      } }
    end)
    return w, split_id
  end

  local function failing(method)
    local err = s.fail[method]
    s.fail[method] = nil
    return err
  end

  local function copy(node)
    if not node then return nil end
    if node.block_id then return { block_id = node.block_id } end
    local sp = node.split
    return { split = {
      split_id = sp.split_id, direction = sp.direction, ratio = sp.ratio,
      before = copy(sp.before), after = copy(sp.after),
    } }
  end

  s.rex = {
    action = function(a) s.actions[a.name] = a end,
    layout = { block = function(spec) return { block = spec } end },
    call = function(method, args)
      if method == "server.status" then
        return { listeners = { { primary = true, transport = "unix", endpoint = s.endpoint } } }
      end
      assert(method == "block.close" and args.session_id == SESSION)
      if not s.blocks[args.block_id] then return nil, "not_found" end
      s.unplace(args.block_id)
      s.blocks[args.block_id] = nil
      return {}
    end,
    block = {
      call = function(creator, method, args)
        local b = s.blocks[args.block_id]
        if not b then return nil, "not_found" end
        if method == "process" then
          s.process_calls[#s.process_calls + 1] = args.block_id
          local err = failing("process:" .. args.block_id)
          if err then return nil, err end
          return b.process or {
            foreground = { cwd = b.cwd, argv0 = b.argv0, pid = b.pid },
            child = { cwd = b.cwd, argv0 = b.argv0, pid = b.pid },
          }
        end
        if method == "title" then return { title = b.title } end
        error("unexpected terminal method " .. method)
      end,
    },
    -- rex.exec on the config's machine; rex.exec.session on the session's host, where
    -- the fake records each Neovim open on the block its socket is named after.
    exec = setmetatable({
      session = function(argv, opts)
        local open = { block_id = argv[5], expr = argv[6], argv = argv, opts = opts }
        s.opens[#s.opens + 1] = open
        local result = s.open_result or { ok = true, code = 0, output = "1" }
        if result.ok and s.blocks[open.block_id] then s.blocks[open.block_id].opened = open.expr end
        return result
      end,
    }, {
      __call = function(_, argv, opts)
        s.execs[#s.execs + 1] = { argv = argv, opts = opts }
        return s.exec_result or { ok = true, stdout = "", stderr = "" }
      end,
    }),
    session = {
      view = function()
        local windows = {}
        for _, w in ipairs(s.windows) do
          local blocks = {}
          for id, b in pairs(s.blocks) do
            if b.window_id == w.window_id and not b.layer then
              blocks[#blocks + 1] = { block_id = id, label = b.label }
            end
          end
          local layers = { { kind = "tiled", layout = copy(w.root), blocks = blocks } }
          local by_id = {}
          for _, id in ipairs(floating_in(w.window_id)) do
            local b = s.blocks[id]
            local layer = by_id[b.layer.layer_id]
            if not layer then
              layer = {
                kind = "floating", layer_id = b.layer.layer_id, state = b.layer.state,
                bounds = b.layer.bounds, blocks = {},
              }
              by_id[b.layer.layer_id] = layer
              layers[#layers + 1] = layer
            end
            layer.blocks[#layer.blocks + 1] = { block_id = id, label = b.label }
          end
          windows[#windows + 1] = {
            window_id = w.window_id, label = w.label,
            layers = layers,
          }
        end
        return { session_id = SESSION, windows = windows }
      end,
      new_split = function(args)
        local err = failing("new_split")
        if err then return nil, err end
        local spec = args.layout.block
        local id = s.id("block")
        s.blocks[id] = {
          block_id = id, label = spec.label, cwd = spec.options.cwd, command = spec.options.command,
          shell = spec.options.shell, creator_name = "com.superlogical.terminal", pid = s.count,
        }
        local w, split_id = beside(args.anchor_id, { block_id = id }, args)
        if not w then s.blocks[id] = nil; return nil, split_id end
        s.blocks[id].window_id = w.window_id
        local app = (spec.label or ""):match("^sidebar:([%w_]+):")
        if app then s.launches[app] = (s.launches[app] or 0) + 1 end
        if args.focus then s.focused = id end
        if s.on_new_split then s.on_new_split() end
        return { anchor_id = args.anchor_id, block_ids = { id }, split_ids = { split_id } }
      end,
      move_block = function(args)
        local err = failing("move_block")
        if err then return nil, err end
        if not s.blocks[args.block_id] or not s.window_of(args.anchor_block_id) then
          return nil, "not_found"
        end
        s.unplace(args.block_id)
        local w, split_id = beside(args.anchor_block_id, { block_id = args.block_id }, args)
        s.blocks[args.block_id].window_id = w.window_id
        return { created_split_id = split_id }
      end,
      -- A block of a tiled layout leaves it for a new floating layer; a layout left
      -- empty stays, and focus doesn't change.
      float_block = function(args)
        local err = failing("float_block")
        if err then return nil, err end
        local w = s.window_of(args.block_id)
        if not w then return nil, "not_found" end
        if w.root.block_id == args.block_id then w.root = nil else w.root = prune(w.root, args.block_id) end
        local layer_id = s.id("layer")
        s.blocks[args.block_id].layer = { layer_id = layer_id, bounds = args.bounds }
        return { layer_id = layer_id }
      end,
      -- Refuses to minimize a window's last visible panes. Minimizing the focused
      -- block moves focus elsewhere in its window.
      set_layer_state = function(args)
        local err = failing("set_layer_state")
        if err then return nil, err end
        local members, window_id = {}, nil
        for id, b in pairs(s.blocks) do
          if b.layer and b.layer.layer_id == args.layer_id then
            members[#members + 1] = id
            window_id = b.window_id
          end
        end
        if #members == 0 then return nil, "not_found" end
        if args.state == "minimized" then
          local visible = window_by_id(window_id).root ~= nil
          for _, id in ipairs(floating_in(window_id)) do
            local layer = s.blocks[id].layer
            if layer.layer_id ~= args.layer_id and layer.state ~= "minimized" then visible = true end
          end
          if not visible then return nil, "bad_request: it has the window's last visible panes" end
        end
        for _, id in ipairs(members) do
          s.blocks[id].layer.state = args.state == "minimized" and "minimized" or nil
          if args.state == "minimized" and s.focused == id then s.focused = nil end
        end
        return {}
      end,
      focus_block = function(args)
        local b = s.blocks[args.block_id]
        if not b or not b.window_id then return nil, "not_found" end
        s.focused = args.block_id
        return {}
      end,
    },
  }

  -- Runs an open action as sidebar-edit does, from the review app's block.
  function s.open(block_id, path, line)
    return pcall(s.actions.nvim_open_file.run, { session_id = SESSION, block_id = block_id },
      { path = path, line = line })
  end

  -- Loads the config's sidebar as a config reload would: fresh Lua state.
  function s.load()
    rex = s.rex
    s.actions = {}
    package.loaded.sidebar = nil
    dofile(dir .. "/sidebar_apps.lua")
  end

  function s.add_tab(label)
    local id = s.id("window")
    local w = { window_id = id, label = label }
    s.windows[#s.windows + 1] = w
    return w
  end

  function s.press(name, block_id, extra)
    local ctx = { session_id = SESSION, block_id = block_id }
    for k, v in pairs(extra or {}) do ctx[k] = v end
    return pcall(s.actions[name].run, ctx, {})
  end

  local tab = s.add_tab("work")
  s.opencode = s.add_block("opencode", tab.window_id, "/repo")
  s.shell = s.add_block("shell", tab.window_id, "/repo/sub")
  tab.root = { split = {
    split_id = s.id("split"), direction = "vertical", ratio = 0.7,
    before = { block_id = s.opencode }, after = { block_id = s.shell },
  } }
  s.tab = tab
  s.load()
  return s
end

-- The tree as text, so trees compare by structure, IDs and ratios.
local function shape(node)
  if not node then return "-" end
  if node.block_id then return node.block_id end
  local sp = node.split
  return string.format("(%s %s %.2f %s %s)", sp.split_id, sp.direction, sp.ratio,
    shape(sp.before), shape(sp.after))
end

-- The left tree and the column's block, asserting the column is full height.
local function column(tab)
  local sp = tab.root.split
  assert(sp and sp.direction == "horizontal" and sp.after.block_id, "no column: " .. shape(tab.root))
  return shape(sp.before), sp.after.block_id
end

local function count_blocks(s)
  local n = 0
  for _ in pairs(s.blocks) do n = n + 1 end
  return n
end

local function ok_press(s, name, block_id, extra)
  local ok, result = s.press(name, block_id, extra)
  assert(ok, tostring(result))
  return result
end

local function failed_press(s, name, block_id, message, extra)
  local ok, err = s.press(name, block_id, extra)
  assert(not ok, name .. " should have failed")
  assert(tostring(err):find(message, 1, true), tostring(err))
end

-- Whether a block is running alone in a minimized floating layer of the tab, placed
-- where the column is.
local function hidden(s, id, tab)
  local b = s.blocks[id]
  if not (b and b.window_id == tab.window_id and b.layer and b.layer.state == "minimized") then
    return false
  end
  local bounds = b.layer.bounds
  if not (bounds[1] == 0.45 and bounds[2] == 0 and math.abs(bounds[3] - 0.55) < 1e-9 and bounds[4] == 1) then
    return false
  end
  for other, ob in pairs(s.blocks) do
    if other ~= id and ob.layer and ob.layer.layer_id == b.layer.layer_id then return false end
  end
  return true
end

local function no_placeholder(s)
  for _, b in pairs(s.blocks) do assert(b.label ~= "sidebar", "placeholder left behind") end
end

-- Open, switch, switch back, hide, reopen: same blocks, same left tree.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(s.tab.root.split.ratio == 0.45)
  local root_split = s.tab.root.split.split_id
  assert(s.blocks[nvim].label == "sidebar:nvim:" .. s.tab.window_id)
  -- Neovim from the key takes no file arguments.
  assert(s.blocks[nvim].cwd == "/repo" and #s.blocks[nvim].command == 4)

  -- From the focused sidebar, rexdiff starts in the last left pane's directory, told the
  -- server that owns it for its editor.
  local rexdiff = ok_press(s, "rexdiff_toggle", nvim).block_id
  before, shown = column(s.tab)
  assert(before == left and shown == rexdiff and s.tab.root.split.split_id == root_split)
  assert(s.blocks[rexdiff].label == "sidebar:rexdiff:" .. s.tab.window_id)
  assert(s.blocks[rexdiff].cwd == "/repo" and s.blocks[rexdiff].command[5] == "rexdiff")
  assert(s.blocks[rexdiff].command[6] == s.endpoint and #s.blocks[rexdiff].command == 6)
  assert(s.execs[1].opts.cwd == "/repo")
  assert(hidden(s, nvim, s.tab), "nvim should be hidden and alive")

  ok_press(s, "nvim_toggle", rexdiff)
  before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(s.tab.root.split.split_id == root_split)
  assert(hidden(s, rexdiff, s.tab))

  ok_press(s, "nvim_toggle", nvim)
  assert(shape(s.tab.root) == left and s.focused == s.opencode)
  assert(hidden(s, nvim, s.tab))

  -- Nothing visible, app hidden: back at full height through a placeholder.
  ok_press(s, "nvim_toggle", s.shell)
  before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  no_placeholder(s)
  ok_press(s, "nvim_toggle", nvim)
  assert(s.focused == s.shell, "hiding returns to the last left pane")

  -- Leaf diff starts in the pressed pane's directory and switches like the others.
  assert(s.actions.leaf_diff_toggle.title == "Toggle Leaf Diff")
  local leaf = ok_press(s, "leaf_diff_toggle", s.shell).block_id
  before, shown = column(s.tab)
  assert(before == left and shown == leaf and s.focused == leaf)
  assert(s.blocks[leaf].label == "sidebar:leaf_diff:" .. s.tab.window_id)
  local command = s.blocks[leaf].command
  assert(s.blocks[leaf].cwd == "/repo/sub" and command[5] == "leaf" and command[6] == s.endpoint)
  assert(command[7] == "diff" and command[8] == "--branch" and #command == 8)
  ok_press(s, "nvim_toggle", leaf)
  assert(select(2, column(s.tab)) == nvim and hidden(s, leaf, s.tab))
  ok_press(s, "leaf_diff_toggle", nvim)
  assert(select(2, column(s.tab)) == leaf)
  ok_press(s, "leaf_diff_toggle", leaf)
  assert(shape(s.tab.root) == left and s.focused == s.shell)
  assert(s.launches.nvim == 1 and s.launches.rexdiff == 1 and s.launches.leaf_diff == 1)
end

-- A rexdiff keeps its exact label, and so its tab, through every toggle and reload.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local process = s.blocks[rexdiff]
  process.draft = "unsent review"
  local nvim = ok_press(s, "nvim_toggle", rexdiff).block_id
  s.blocks[nvim].buffer = "unsaved buffer"
  for _ = 1, 3 do
    s.load()
    assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == rexdiff)
    assert(select(2, column(s.tab)) == rexdiff)
    assert(ok_press(s, "rexdiff_toggle", rexdiff).hidden == rexdiff)
    assert(shape(s.tab.root) == left and hidden(s, rexdiff, s.tab))
    s.load()
    assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == rexdiff)
    assert(ok_press(s, "nvim_toggle", rexdiff).block_id == nvim)
    assert(select(2, column(s.tab)) == nvim)
  end
  assert(s.blocks[rexdiff] == process and process.draft == "unsent review")
  assert(process.label == "sidebar:rexdiff:" .. s.tab.window_id and process.cwd == "/repo")
  assert(s.blocks[nvim].buffer == "unsaved buffer")
  assert(s.launches.rexdiff == 1 and s.launches.nvim == 1 and #s.execs == 1)
  assert(count_blocks(s) == 4)
  no_placeholder(s)
end

-- A Neovim in a minimized layer of its tab is found by its exact label, without any
-- process probe.
do
  local s = new_session()
  local nvim = s.add_block("sidebar:nvim:" .. s.tab.window_id)
  s.float(nvim, s.tab.window_id, "minimized")
  s.blocks[nvim].buffer = "unsaved edits"
  s.load()
  assert(ok_press(s, "nvim_toggle", s.opencode).block_id == nvim)
  s.process_calls = {}
  ok_press(s, "nvim_toggle", nvim)
  s.load()
  assert(ok_press(s, "nvim_toggle", s.shell).block_id == nvim)
  assert(#s.process_calls == 0 and not s.launches.nvim)
  assert(s.blocks[nvim].buffer == "unsaved edits")
end

-- Tabs keep their own apps.
do
  local s = new_session()
  local other = s.add_tab("other")
  local pane = s.add_block("shell", other.window_id, "/other")
  other.root = { block_id = pane }
  local first = shape(s.tab.root)
  local nvim2 = ok_press(s, "nvim_toggle", pane).block_id
  assert(shape(s.tab.root) == first and s.blocks[nvim2].cwd == "/other")
  local nvim1 = ok_press(s, "nvim_toggle", s.opencode).block_id
  assert(nvim1 ~= nvim2 and select(2, column(other)) == nvim2)
  ok_press(s, "nvim_toggle", nvim1)
  assert(shape(s.tab.root) == first and select(2, column(other)) == nvim2)
end

-- Each tab keeps its own rexdiff, including when both are hidden.
do
  local s = new_session()
  local other = s.add_tab("other")
  local pane = s.add_block("opencode", other.window_id, "/other")
  other.root = { block_id = pane }
  local first_left = shape(s.tab.root)
  local first = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local second = ok_press(s, "rexdiff_toggle", pane).block_id
  assert(first ~= second)
  ok_press(s, "rexdiff_toggle", first)
  assert(shape(s.tab.root) == first_left and select(2, column(other)) == second)
  ok_press(s, "rexdiff_toggle", second)
  s.load()
  assert(ok_press(s, "rexdiff_toggle", pane).block_id == second)
  assert(shape(s.tab.root) == first_left)
  assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == first)
  assert(s.blocks[first].cwd == "/repo" and s.blocks[second].cwd == "/other")
  assert(s.launches.rexdiff == 2)
end

-- A floating-only tab has no right slot and cannot break actions in other tabs.
do
  local s = new_session()
  local other = s.add_tab("floating only")
  local floating = s.add_block("shell", other.window_id)
  s.float(floating, other.window_id)
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.load()
  assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == rexdiff)
  failed_press(s, "nvim_toggle", floating, "This tab has no tiled panes")
  assert(other.root == nil and s.blocks[floating].window_id == other.window_id)
end

-- Native moves leave the moved pane user-controlled, even as another tab's only pane.
for _, name in ipairs({ "nvim_toggle", "rexdiff_toggle", "leaf_diff_toggle" }) do
  local s = new_session()
  local left = shape(s.tab.root)
  local moved = ok_press(s, name, s.opencode).block_id
  local label = s.blocks[moved].label
  local other = s.add_tab("moved app")
  local pane = s.add_block("shell", other.window_id, "/other")
  other.root = { block_id = pane }
  assert(s.rex.session.move_block{
    block_id = moved, anchor_block_id = pane, direction = "horizontal", side = "after",
  })
  s.rex.call("block.close", { session_id = SESSION, block_id = pane })
  assert(other.root.block_id == moved and shape(s.tab.root) == left)

  local own = ok_press(s, name, s.opencode).block_id
  assert(own ~= moved and select(2, column(s.tab)) == own)
  assert(s.blocks[moved].window_id == other.window_id and s.blocks[moved].label == label)
  assert(other.root.block_id == moved and s.window_of(moved) == other and #s.windows == 2)

  ok_press(s, name, own)
  assert(shape(s.tab.root) == left and hidden(s, own, s.tab))
  assert(ok_press(s, name, s.opencode).block_id == own)
  assert(select(2, column(s.tab)) == own)
  assert(s.blocks[moved].window_id == other.window_id and s.blocks[moved].label == label)
  assert(other.root.block_id == moved and s.window_of(moved) == other and #s.windows == 2)
end

-- After a reload, hidden apps are found by exact label; a start needs a left origin.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local rexdiff = ok_press(s, "rexdiff_toggle", nvim).block_id
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.load()
  ok_press(s, "nvim_toggle", s.opencode)
  assert(select(2, column(s.tab)) == nvim)
  ok_press(s, "rexdiff_toggle", nvim)
  assert(select(2, column(s.tab)) == rexdiff, "the hidden rexdiff comes back")

  ok_press(s, "rexdiff_toggle", rexdiff)
  s.blocks[rexdiff] = nil -- rexdiff exited while hidden
  ok_press(s, "nvim_toggle", s.opencode)
  s.load()
  local tree, blocks = shape(s.tab.root), count_blocks(s)
  failed_press(s, "rexdiff_toggle", nvim, "Focus a pane on the left first")
  assert(shape(s.tab.root) == tree and count_blocks(s) == blocks)
end

-- Same-tab moves into the left tree, and floating layers shared with another pane,
-- remain user-controlled.
for _, name in ipairs({ "nvim_toggle", "rexdiff_toggle", "leaf_diff_toggle" }) do
  for _, placement in ipairs({ "left", "shared floating layer" }) do
    local s = new_session()
    local moved = ok_press(s, name, s.opencode).block_id
    if placement == "left" then
      assert(s.rex.session.move_block{
        block_id = moved, anchor_block_id = s.opencode, direction = "vertical", side = "after",
      })
    else
      local layer = assert(s.rex.session.float_block{ block_id = moved, bounds = { 0.1, 0.1, 0.8, 0.8 } }).layer_id
      local other = s.add_block("shell", s.tab.window_id)
      s.blocks[other].layer = s.blocks[moved].layer
      assert(s.blocks[other].layer.layer_id == layer)
    end
    local tree, block = shape(s.tab.root), s.blocks[moved]
    local layer = block.layer
    s.load()
    local own = ok_press(s, name, s.shell).block_id
    assert(own ~= moved and select(1, column(s.tab)) == tree)
    ok_press(s, name, own)
    assert(shape(s.tab.root) == tree and s.blocks[moved] == block and hidden(s, own, s.tab))
    assert(block.window_id == s.tab.window_id and block.layer == layer)
  end
end

-- A sidebar app alone in a floating layer of its tab, minimized or restored by the user,
-- is the tab's instance: its key moves it into the column, then hides it again.
for _, state in ipairs({ "minimized", "normal" }) do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  ok_press(s, "nvim_toggle", nvim)
  if state == "normal" then
    assert(s.rex.session.set_layer_state{ layer_id = s.blocks[nvim].layer.layer_id, state = "normal" })
  end
  s.load()
  assert(ok_press(s, "nvim_toggle", s.shell).block_id == nvim)
  assert(select(2, column(s.tab)) == nvim and not s.blocks[nvim].layer and s.focused == nvim)
  ok_press(s, "nvim_toggle", nvim)
  assert(shape(s.tab.root) == left and hidden(s, nvim, s.tab))
  assert(s.launches.nvim == 1)
end

-- Closing a tab ends its hidden apps with it; nothing of it reaches another tab.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local leaf = ok_press(s, "leaf_diff_toggle", nvim).block_id
  ok_press(s, "leaf_diff_toggle", leaf)
  assert(hidden(s, nvim, s.tab) and hidden(s, leaf, s.tab))
  local tab = s.add_tab("next")
  local pane = s.add_block("shell", tab.window_id, "/next")
  tab.root = { block_id = pane }
  s.close_tab(s.tab)
  assert(not s.blocks[nvim] and not s.blocks[leaf] and count_blocks(s) == 1)
  local own = ok_press(s, "nvim_toggle", pane).block_id
  assert(own ~= nvim and s.blocks[own].cwd == "/next" and s.launches.nvim == 2)
end

-- Closing the tab's last tiled pane keeps the tab while it has hidden apps: Rex shows
-- one at a time floating over it. The keys refuse there and change nothing; closing the
-- last app closes the tab.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local leaf = ok_press(s, "leaf_diff_toggle", nvim).block_id
  ok_press(s, "leaf_diff_toggle", leaf)
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  local function visible()
    local ids = {}
    for _, id in ipairs({ nvim, leaf }) do
      if s.blocks[id] and s.blocks[id].layer.state == nil then ids[#ids + 1] = id end
    end
    return ids
  end
  assert(#s.windows == 1 and s.tab.root == nil and #visible() == 1)
  local shown = visible()[1]
  failed_press(s, "nvim_toggle", shown, "This tab has no tiled panes")
  failed_press(s, "rexdiff_toggle", shown, "This tab has no tiled panes")
  assert(s.tab.root == nil and count_blocks(s) == 2 and visible()[1] == shown and #visible() == 1)
  s.rex.call("block.close", { session_id = SESSION, block_id = shown })
  assert(#s.windows == 1 and #visible() == 1)
  s.rex.call("block.close", { session_id = SESSION, block_id = visible()[1] })
  assert(#s.windows == 0 and count_blocks(s) == 0)
end

-- Another floating layer, such as Ziggity's, is left alone by hiding and showing.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local zig = s.add_block("ziggity", s.tab.window_id)
  s.float(zig, s.tab.window_id)
  local zig_layer = s.blocks[zig].layer
  ok_press(s, "nvim_toggle", nvim)
  assert(hidden(s, nvim, s.tab) and s.blocks[zig].layer == zig_layer and zig_layer.state == nil)
  assert(ok_press(s, "nvim_toggle", zig).block_id == nvim)
  assert(select(2, column(s.tab)) == nvim and s.blocks[zig].layer == zig_layer and zig_layer.state == nil)
end

-- Quitting the app ends it; the next press starts a new one.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.rex.call("block.close", { session_id = SESSION, block_id = nvim })
  assert(shape(s.tab.root) == left)
  local again = ok_press(s, "nvim_toggle", s.opencode).block_id
  assert(again ~= nvim and select(2, column(s.tab)) == again)
end

-- A failed switch keeps the current app in the column and leaves nothing behind.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local blocks = count_blocks(s)

  s.exec_result = { ok = false, stdout = "", stderr = "bad settings\n" }
  failed_press(s, "rexdiff_toggle", s.opencode, "rexdiff can't start: bad settings")
  s.exec_result = { ok = false, stdout = "", stderr = "mise: rexdiff is not configured\n" }
  failed_press(s, "rexdiff_toggle", s.opencode, "rexdiff can't start: mise: rexdiff is not configured")
  assert(select(2, column(s.tab)) == nvim and count_blocks(s) == blocks and not s.launches.rexdiff)
  s.exec_result = nil
  s.fail.new_split = "conflict"
  failed_press(s, "rexdiff_toggle", s.opencode, "conflict")
  assert(select(2, column(s.tab)) == nvim and count_blocks(s) == blocks)
  failed_press(s, "rexdiff_toggle", s.opencode, "Mac only", { server = "vm-us" })
  assert(select(2, column(s.tab)) == nvim and count_blocks(s) == blocks)

  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  s.fail.move_block = "conflict"
  failed_press(s, "nvim_toggle", rexdiff, "conflict")
  assert(select(2, column(s.tab)) == rexdiff and hidden(s, nvim, s.tab))

  ok_press(s, "rexdiff_toggle", rexdiff)
  s.fail.move_block = "conflict"
  failed_press(s, "nvim_toggle", s.opencode, "conflict")
  assert(shape(s.tab.root) == left and hidden(s, nvim, s.tab))
  no_placeholder(s)
end

-- Hiding the tab's only pane is refused before anything floats: Rex would leave it floating.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  failed_press(s, "nvim_toggle", nvim, "only pane")
  assert(s.tab.root.block_id == nvim and not s.blocks[nvim].layer)
end

-- With every left pane closed, switching still replaces the app.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local rexdiff = ok_press(s, "rexdiff_toggle", nvim).block_id
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  ok_press(s, "nvim_toggle", rexdiff)
  assert(s.tab.root.block_id == nvim and hidden(s, rexdiff, s.tab))
  ok_press(s, "rexdiff_toggle", nvim)
  assert(s.tab.root.block_id == rexdiff and hidden(s, nvim, s.tab))
end

-- A press while another sidebar change runs changes nothing.
do
  local s = new_session()
  local nested
  s.on_new_split = function()
    s.on_new_split = nil
    nested = ok_press(s, "nvim_toggle", s.opencode)
  end
  ok_press(s, "nvim_toggle", s.opencode)
  assert(nested.busy and count_blocks(s) == 3)
end

-- With no Neovim in the tab, opening a file from a review starts one at the file in the
-- column, focused, and keeps the review running hidden.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local leaf = ok_press(s, "leaf_diff_toggle", s.shell).block_id
  local ok, result = s.open(leaf, "/repo/a.txt", 12)
  assert(ok, tostring(result))
  local nvim = result.block_id
  local before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(s.blocks[nvim].label == "sidebar:nvim:" .. s.tab.window_id and s.blocks[nvim].cwd == "/repo/sub")
  local command = s.blocks[nvim].command
  assert(command[5] == "+12" and command[6] == "--" and command[7] == "/repo/a.txt")
  assert(hidden(s, leaf, s.tab) and #s.opens == 0)

  -- The key then toggles that same Neovim, and the review's key brings the review back.
  assert(ok_press(s, "leaf_diff_toggle", nvim).block_id == leaf)
  assert(ok_press(s, "nvim_toggle", leaf).block_id == nvim)
  assert(s.launches.nvim == 1 and s.launches.leaf_diff == 1)
end

-- A Neovim started from the key opens the file, replaces the review in the column and takes
-- focus; it, its edits and the review stay the same blocks through switches and reloads.
for _, review in ipairs({ "leaf_diff_toggle", "rexdiff_toggle" }) do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.blocks[nvim].buffer = "unsaved edits"
  local app = ok_press(s, review, nvim).block_id
  s.blocks[app].draft = "review state"
  s.load()
  local ok, result = s.open(app, "/repo/it's a b.txt", 7)
  assert(ok, tostring(result))
  assert(result.block_id == nvim and s.opens[1].block_id == nvim)
  local before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(hidden(s, app, s.tab))
  -- The path reaches Neovim as data in a Vim string, quote doubled, never as code.
  assert(s.blocks[nvim].opened:find(", ['/repo/it''s a b.txt', 7])", 1, true))

  assert(ok_press(s, review, nvim).block_id == app and select(2, column(s.tab)) == app)
  assert(s.open(app, "/repo/b.txt", 1))
  assert(select(2, column(s.tab)) == nvim and #s.opens == 2)
  assert(s.blocks[nvim].buffer == "unsaved edits" and s.blocks[app].draft == "review state")
  assert(s.launches.nvim == 1 and s.launches[review:gsub("_toggle$", "")] == 1)
  no_placeholder(s)
end

-- A shown Neovim opens the file and takes focus without a layout change.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.focused = s.opencode
  local tree = shape(s.tab.root)
  assert(s.open(s.opencode, "/repo/a.txt", 3))
  assert(shape(s.tab.root) == tree and s.focused == nvim and #s.opens == 1)
end

-- A failed open in a running Neovim changes nothing in the tab.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local leaf = ok_press(s, "leaf_diff_toggle", nvim).block_id
  local tree, blocks = shape(s.tab.root), count_blocks(s)
  s.open_result = { ok = false, code = 2, output = "E5108: Cannot read /repo/a.txt\n" }
  assert(not s.open(leaf, "/repo/a.txt", 3))
  assert(shape(s.tab.root) == tree and count_blocks(s) == blocks and s.focused == leaf)
  assert(hidden(s, nvim, s.tab) and not s.blocks[nvim].opened)

  -- A path that would end the Vim string never reaches Neovim.
  s.open_result = nil
  assert(not s.open(leaf, "/repo/a\nb.txt", 3))
  assert(#s.opens == 1 and shape(s.tab.root) == tree)
end

-- Each tab opens files in its own Neovim.
do
  local s = new_session()
  local nvim1 = ok_press(s, "nvim_toggle", s.opencode).block_id
  ok_press(s, "nvim_toggle", nvim1)
  local other = s.add_tab("other")
  local pane = s.add_block("shell", other.window_id, "/other")
  other.root = { block_id = pane }
  local leaf2 = ok_press(s, "leaf_diff_toggle", pane).block_id
  local ok, result = s.open(leaf2, "/other/a.txt", 1)
  assert(ok, tostring(result))
  assert(result.block_id ~= nvim1 and select(2, column(other)) == result.block_id)
  assert(#s.opens == 0 and hidden(s, nvim1, s.tab) and s.blocks[result.block_id].cwd == "/other")
end

print("passed: sidebar exact labels, focused lookup, tabs, labeled Neovim, moves, floating instance, reload, tab close, launch/check failures, only pane, overlap, open file")

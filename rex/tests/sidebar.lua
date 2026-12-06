-- Runs the right sidebar's actions against a fake Rex session that keeps a
-- layout tree. The fake follows `rex api describe` for new_split, move_block,
-- detach_block and block.close, and assumes what the docs don't state: a
-- removed block's sibling takes its parent split's place, keeping the
-- sibling's own splits and ratios. It checks this config's decisions, not Rex.
local dir = assert(arg[1], "usage: luajit sidebar.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path

local SESSION = "session:test"

-- A session with one tab: OpenCode above a shell, both in /repo.
local function new_session()
  local s = { blocks = {}, windows = {}, count = 0, fail = {}, execs = {}, actions = {} }

  function s.id(kind)
    s.count = s.count + 1
    return string.format("%s:%03d", kind, s.count)
  end

  function s.add_block(label, window_id, cwd)
    local id = s.id("block")
    s.blocks[id] = { block_id = id, label = label, window_id = window_id, cwd = cwd or "/repo" }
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

  -- Takes a placed block out of its tree; a window left empty closes.
  function s.unplace(id)
    local w = s.window_of(id)
    if not w then return end
    if w.root.block_id == id then
      for i, other in ipairs(s.windows) do
        if other == w then table.remove(s.windows, i) end
      end
    else
      w.root = prune(w.root, id)
    end
    s.blocks[id].window_id = nil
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
        if method == "process" then return { foreground = { cwd = b.cwd } } end
        if method == "title" then return { title = b.title } end
        error("unexpected terminal method " .. method)
      end,
    },
    exec = function(argv, opts)
      s.execs[#s.execs + 1] = { argv = argv, opts = opts }
      return s.exec_result or { ok = true, stdout = "", stderr = "" }
    end,
    ui = { pick = function(args) return s.pick(args.items) end },
    session = {
      view = function()
        local windows = {}
        for _, w in ipairs(s.windows) do
          local blocks = {}
          for id, b in pairs(s.blocks) do
            if b.window_id == w.window_id then blocks[#blocks + 1] = { block_id = id, label = b.label } end
          end
          windows[#windows + 1] = {
            window_id = w.window_id, label = w.label,
            layers = { { kind = "tiled", layout = copy(w.root), blocks = blocks } },
          }
        end
        return { session_id = SESSION, windows = windows }
      end,
      list_blocks = function()
        local ids = {}
        for id in pairs(s.blocks) do ids[#ids + 1] = id end
        table.sort(ids)
        local blocks = {}
        for _, id in ipairs(ids) do
          local b = s.blocks[id]
          blocks[#blocks + 1] = {
            block_id = id, label = b.label, window_id = b.window_id,
            placement = b.window_id and "placed" or "detached",
          }
        end
        return { blocks = blocks }
      end,
      new_split = function(args)
        local err = failing("new_split")
        if err then return nil, err end
        local spec = args.layout.block
        local id = s.id("block")
        s.blocks[id] = {
          block_id = id, label = spec.label, cwd = spec.options.cwd, command = spec.options.command,
          shell = spec.options.shell,
        }
        local w, split_id = beside(args.anchor_id, { block_id = id }, args)
        if not w then s.blocks[id] = nil; return nil, split_id end
        s.blocks[id].window_id = w.window_id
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
      detach_block = function(args)
        if not s.blocks[args.block_id] then return nil, "not_found" end
        s.unplace(args.block_id)
        return {}
      end,
      focus_block = function(args)
        local b = s.blocks[args.block_id]
        if not b or not b.window_id then return nil, "not_found" end
        s.focused = args.block_id
        return {}
      end,
      set_block_label = function(args)
        s.blocks[args.block_id].label = args.label
        return {}
      end,
    },
  }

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
  assert(s.blocks[nvim].cwd == "/repo" and s.blocks[nvim].command[3] == "exec nvim")

  -- From the focused sidebar, rexdiff takes the last left pane as its agent.
  local rexdiff = ok_press(s, "rexdiff_toggle", nvim).block_id
  before, shown = column(s.tab)
  assert(before == left and shown == rexdiff and s.tab.root.split.split_id == root_split)
  assert(s.blocks[rexdiff].command[5] == s.opencode and s.blocks[rexdiff].cwd == "/repo")
  assert(s.execs[1].opts.cwd == "/repo" and s.execs[1].argv[3] == "exec rexdiff -check")
  assert(s.blocks[nvim] and not s.blocks[nvim].window_id, "nvim should be hidden and alive")

  ok_press(s, "nvim_toggle", rexdiff)
  before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(s.tab.root.split.split_id == root_split)
  assert(s.blocks[rexdiff] and not s.blocks[rexdiff].window_id)

  ok_press(s, "nvim_toggle", nvim)
  assert(shape(s.tab.root) == left and s.focused == s.opencode)
  assert(s.blocks[nvim] and not s.blocks[nvim].window_id)

  -- Nothing visible, app hidden: back at full height through a placeholder.
  ok_press(s, "nvim_toggle", s.shell)
  before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  no_placeholder(s)
  ok_press(s, "nvim_toggle", nvim)
  assert(s.focused == s.shell, "hiding returns to the last left pane")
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

-- Native moves leave the moved pane user-controlled, even as another tab's only pane.
for _, name in ipairs({ "nvim_toggle", "rexdiff_toggle" }) do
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
  assert(shape(s.tab.root) == left and not s.blocks[own].window_id)
  assert(ok_press(s, name, s.opencode).block_id == own)
  assert(select(2, column(s.tab)) == own)
  assert(s.blocks[moved].window_id == other.window_id and s.blocks[moved].label == label)
  assert(other.root.block_id == moved and s.window_of(moved) == other and #s.windows == 2)
end

-- After a reload, hidden apps are found by label; a start needs a left origin.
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

-- A closed tab's hidden app stays alive; only the recover action shows it.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  ok_press(s, "nvim_toggle", nvim)
  s.blocks[nvim].title = "notes.md"
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  assert(#s.windows == 0 and s.blocks[nvim])

  local tab = s.add_tab("next")
  local pane = s.add_block("shell", tab.window_id, "/next")
  tab.root = { block_id = pane }
  local own = ok_press(s, "nvim_toggle", pane).block_id
  assert(own ~= nvim and s.blocks[own].cwd == "/next" and not s.blocks[nvim].window_id)

  local offered
  s.pick = function(items) offered = items; return items[1].id end
  failed_press(s, "sidebar_recover", pane, "already has nvim")
  assert(#offered == 1 and offered[1].id == nvim and offered[1].detail == "closed tab")
  assert(offered[1].subtitle == "/repo" and offered[1].title == "nvim: notes.md")
  assert(not s.blocks[nvim].window_id)

  s.rex.call("block.close", { session_id = SESSION, block_id = own })
  ok_press(s, "sidebar_recover", pane)
  assert(select(2, column(tab)) == nvim and s.focused == nvim)
  assert(s.blocks[nvim].label == "sidebar:nvim:" .. tab.window_id)
  ok_press(s, "nvim_toggle", nvim)
  assert(shape(tab.root) == pane and s.blocks[nvim])
end

-- A failed switch keeps the current app in the column and leaves nothing behind.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local blocks = count_blocks(s)

  s.exec_result = { ok = false, stdout = "", stderr = "bad settings\n" }
  failed_press(s, "rexdiff_toggle", s.opencode, "rexdiff can't start: bad settings")
  s.exec_result = nil
  s.fail.new_split = "conflict"
  failed_press(s, "rexdiff_toggle", s.opencode, "conflict")
  assert(select(2, column(s.tab)) == nvim and count_blocks(s) == blocks)
  failed_press(s, "rexdiff_toggle", s.opencode, "Mac only", { server = "vm-us" })
  assert(select(2, column(s.tab)) == nvim and count_blocks(s) == blocks)

  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  s.fail.move_block = "conflict"
  failed_press(s, "nvim_toggle", rexdiff, "conflict")
  assert(select(2, column(s.tab)) == rexdiff and not s.blocks[nvim].window_id)

  ok_press(s, "rexdiff_toggle", rexdiff)
  s.fail.move_block = "conflict"
  failed_press(s, "nvim_toggle", s.opencode, "conflict")
  assert(shape(s.tab.root) == left and not s.blocks[nvim].window_id)
  no_placeholder(s)
end

-- Hiding the tab's only pane would close the tab.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  failed_press(s, "nvim_toggle", nvim, "only pane")
  assert(s.tab.root.block_id == nvim)
end

-- With every left pane closed, switching still replaces the app.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  local rexdiff = ok_press(s, "rexdiff_toggle", nvim).block_id
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  ok_press(s, "nvim_toggle", rexdiff)
  assert(s.tab.root.block_id == nvim and not s.blocks[rexdiff].window_id)
  ok_press(s, "rexdiff_toggle", nvim)
  assert(s.tab.root.block_id == rexdiff and not s.blocks[nvim].window_id)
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

print("passed: sidebar open/switch/hide/reopen, tabs, reload, exit, recovery, failed switches, only pane, overlap")

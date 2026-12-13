-- Runs the right sidebar's actions against a fake Rex session that keeps a
-- layout tree. The fake follows `rex api describe` for new_split, move_block,
-- detach_block, block.close and client.list, and assumes what the docs don't
-- state: a removed block's sibling takes its parent split's place, keeping the
-- sibling's own splits and ratios. A started watcher labels its client at once.
-- It checks this config's decisions, not Rex.
local dir = assert(arg[1], "usage: luajit sidebar.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path

local SESSION = "session:test"
local REX = os.getenv("HOME")
  .. "/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"

-- A session with one tab: OpenCode above a shell, both in /repo.
local function new_session()
  local s = {
    blocks = {}, windows = {}, count = 0, fail = {}, execs = {}, actions = {},
    process_calls = {}, launches = {}, opens = {}, watchers = {}, clients = {},
    endpoint = "unix:///server.sock",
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
      if method == "server.status" then
        return { listeners = { { primary = true, transport = "unix", endpoint = s.endpoint } } }
      end
      if method == "client.list" then return { clients = s.clients } end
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
          return {
            foreground = { cwd = b.cwd, pid = b.pid },
            child = { cwd = b.cwd, pid = b.pid },
          }
        end
        error("unexpected terminal method " .. method)
      end,
    },
    -- rex.exec and rex.exec.start on the config's machine; rex.exec.session on the session's
    -- host, where the fake records each Neovim open on the block its socket is named after.
    exec = setmetatable({
      session = function(argv, opts)
        local open = { block_id = argv[5], expr = argv[6], argv = argv, opts = opts }
        s.opens[#s.opens + 1] = open
        local result = s.open_result or { ok = true, code = 0, output = "1" }
        if result.ok and s.blocks[open.block_id] then s.blocks[open.block_id].opened = open.expr end
        return result
      end,
      start = function(argv, opts)
        local err = failing("exec.start")
        if err then return nil, err end
        s.watchers[#s.watchers + 1] = { argv = argv, opts = opts }
        local window_id = argv[#argv]:match("^window=(.*)$")
        s.clients[#s.clients + 1] = { client_id = s.id("client"), info = { label = "sidebar-watch:" .. window_id } }
        return { pid = s.count }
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
            if b.window_id == w.window_id and not b.floating then
              blocks[#blocks + 1] = { block_id = id, label = b.label }
            end
          end
          local layers = { { kind = "tiled", layout = copy(w.root), blocks = blocks } }
          for id, b in pairs(s.blocks) do
            if b.window_id == w.window_id and b.floating then
              layers[#layers + 1] = { kind = "floating", blocks = { { block_id = id, label = b.label } } }
            end
          end
          windows[#windows + 1] = {
            window_id = w.window_id, label = w.label,
            layers = layers,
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
            creator_name = b.creator_name,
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

local function no_placeholder(s)
  for _, b in pairs(s.blocks) do assert(b.label ~= "sidebar", "placeholder left behind") end
end

-- Whether a block is running and outside every tab, as a hidden app is.
local function hidden(s, id)
  return s.blocks[id] ~= nil and not s.blocks[id].window_id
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
  assert(s.blocks[nvim].cwd == "/repo" and s.blocks[nvim].command[3]:find("exec nvim --listen", 1, true))

  -- From the focused sidebar, rexdiff starts in the last left pane's directory.
  local rexdiff = ok_press(s, "rexdiff_toggle", nvim).block_id
  before, shown = column(s.tab)
  assert(before == left and shown == rexdiff and s.tab.root.split.split_id == root_split)
  assert(s.blocks[rexdiff].label == "sidebar:rexdiff:" .. s.tab.window_id)
  local command = s.blocks[rexdiff].command
  assert(s.blocks[rexdiff].cwd == "/repo" and command[5] == "rexdiff" and command[6] == s.endpoint)
  assert(#command == 6, "rexdiff gets no agent")
  assert(s.execs[1].opts.cwd == "/repo" and s.execs[1].argv[3] ==
    'bin=$(mise which rexdiff) && exec "$bin" -check')
  assert(hidden(s, nvim), "nvim should be hidden and alive")

  ok_press(s, "nvim_toggle", rexdiff)
  before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(s.tab.root.split.split_id == root_split)
  assert(hidden(s, rexdiff))

  ok_press(s, "nvim_toggle", nvim)
  assert(shape(s.tab.root) == left and s.focused == s.opencode)
  assert(hidden(s, nvim))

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
  command = s.blocks[leaf].command
  assert(s.blocks[leaf].cwd == "/repo/sub" and command[5] == "leaf" and command[6] == s.endpoint)
  assert(command[7] == "diff" and command[8] == "--branch")
  ok_press(s, "nvim_toggle", leaf)
  assert(select(2, column(s.tab)) == nvim and hidden(s, leaf))
  ok_press(s, "leaf_diff_toggle", nvim)
  assert(select(2, column(s.tab)) == leaf)
  ok_press(s, "leaf_diff_toggle", leaf)
  assert(shape(s.tab.root) == left and s.focused == s.shell)
  assert(s.launches.nvim == 1 and s.launches.rexdiff == 1 and s.launches.leaf_diff == 1)
end

-- Hidden apps keep their state through every toggle and reload.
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
    assert(shape(s.tab.root) == left and not process.window_id)
    s.load()
    assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == rexdiff)
    assert(ok_press(s, "nvim_toggle", rexdiff).block_id == nvim)
    assert(select(2, column(s.tab)) == nvim)
  end
  assert(s.blocks[rexdiff] == process and process.draft == "unsent review" and process.cwd == "/repo")
  assert(s.blocks[nvim].buffer == "unsaved buffer")
  assert(s.launches.rexdiff == 1 and s.launches.nvim == 1 and #s.execs == 1)
  assert(count_blocks(s) == 4)
  no_placeholder(s)
end

-- A labelled Neovim the sidebar didn't start this run is reached without a process probe.
do
  local s = new_session()
  local nvim = s.add_block("sidebar:nvim:" .. s.tab.window_id)
  s.blocks[nvim].buffer = "earlier edits"
  s.load()
  assert(ok_press(s, "nvim_toggle", s.opencode).block_id == nvim)
  s.process_calls = {}
  ok_press(s, "nvim_toggle", nvim)
  s.load()
  assert(ok_press(s, "nvim_toggle", s.shell).block_id == nvim)
  assert(#s.process_calls == 0 and not s.launches.nvim)
  assert(s.blocks[nvim].buffer == "earlier edits")
end

-- Tabs keep their own apps, shown or hidden, through a reload.
for _, name in ipairs({ "nvim_toggle", "rexdiff_toggle", "leaf_diff_toggle" }) do
  local s = new_session()
  local other = s.add_tab("other")
  local pane = s.add_block("opencode", other.window_id, "/other")
  other.root = { block_id = pane }
  local first_left = shape(s.tab.root)
  local first = ok_press(s, name, s.opencode).block_id
  local second = ok_press(s, name, pane).block_id
  assert(first ~= second and select(2, column(other)) == second)
  ok_press(s, name, first)
  assert(shape(s.tab.root) == first_left and select(2, column(other)) == second)
  ok_press(s, name, second)
  s.load()
  assert(ok_press(s, name, pane).block_id == second)
  assert(shape(s.tab.root) == first_left)
  assert(ok_press(s, name, s.shell).block_id == first)
  assert(s.blocks[first].cwd == "/repo" and s.blocks[second].cwd == "/other")
end

-- A floating-only tab has no right slot and cannot break actions in other tabs.
do
  local s = new_session()
  local other = s.add_tab("floating only")
  local floating = s.add_block("shell", other.window_id)
  s.blocks[floating].floating = true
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
  assert(shape(s.tab.root) == left and hidden(s, own))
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

-- Same-tab moves into the left tree, and floating panes, remain user-controlled.
for _, name in ipairs({ "nvim_toggle", "rexdiff_toggle", "leaf_diff_toggle" }) do
  for _, placement in ipairs({ "left", "floating" }) do
    local s = new_session()
    local moved = ok_press(s, name, s.opencode).block_id
    if placement == "left" then
      assert(s.rex.session.move_block{
        block_id = moved, anchor_block_id = s.opencode, direction = "vertical", side = "after",
      })
    else
      s.unplace(moved)
      s.blocks[moved].window_id = s.tab.window_id
      s.blocks[moved].floating = true
    end
    local tree, block = shape(s.tab.root), s.blocks[moved]
    s.load()
    local own = ok_press(s, name, s.shell).block_id
    assert(own ~= moved and select(1, column(s.tab)) == tree)
    ok_press(s, name, own)
    assert(shape(s.tab.root) == tree and s.blocks[moved] == block)
    assert(block.window_id == s.tab.window_id)
    assert((placement == "floating") == not not block.floating)
  end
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

-- A closed tab's hidden app, if its watcher missed the close, never shows in another tab.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  ok_press(s, "nvim_toggle", nvim)
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  assert(#s.windows == 0 and hidden(s, nvim))
  local tab = s.add_tab("next")
  local pane = s.add_block("shell", tab.window_id, "/next")
  tab.root = { block_id = pane }
  local own = ok_press(s, "nvim_toggle", pane).block_id
  assert(own ~= nvim and s.blocks[own].cwd == "/next" and hidden(s, nvim))
  ok_press(s, "nvim_toggle", own)
  assert(shape(tab.root) == pane and hidden(s, nvim) and hidden(s, own))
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
  assert(select(2, column(s.tab)) == rexdiff and hidden(s, nvim))

  ok_press(s, "rexdiff_toggle", rexdiff)
  s.fail.move_block = "conflict"
  failed_press(s, "nvim_toggle", s.opencode, "conflict")
  assert(shape(s.tab.root) == left and hidden(s, nvim))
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
  assert(s.tab.root.block_id == nvim and hidden(s, rexdiff))
  ok_press(s, "rexdiff_toggle", nvim)
  assert(s.tab.root.block_id == rexdiff and hidden(s, nvim))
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

-- The first press in a tab starts its watcher, detached, on the owning server; later
-- presses and opens in that tab, including after a reload, find it and start none.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  assert(#s.watchers == 1)
  local watcher = s.watchers[1]
  local argv = watcher.argv
  assert(#argv == 9 and argv[1] == REX and argv[2] == "--autostart=false")
  assert(argv[3] == "-S" and argv[4] == s.endpoint and argv[5] == "do")
  assert(argv[6] == dir .. "/sidebar_watch.lua")
  assert(argv[7] == "-s" and argv[8] == SESSION and argv[9] == "window=" .. s.tab.window_id)
  assert(watcher.opts.detach == true)

  ok_press(s, "nvim_toggle", nvim)
  ok_press(s, "leaf_diff_toggle", s.shell)
  s.load()
  assert(s.open(s.shell, "/repo/a.txt", 1))
  assert(#s.watchers == 1)

  -- Another tab gets its own.
  local other = s.add_tab("other")
  local pane = s.add_block("shell", other.window_id, "/other")
  other.root = { block_id = pane }
  ok_press(s, "nvim_toggle", pane)
  assert(#s.watchers == 2 and s.watchers[2].argv[9] == "window=" .. other.window_id)
end

-- A watcher that ended, as on a server restart, is started again by the next press, even
-- one that only shows a hidden app.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  ok_press(s, "nvim_toggle", nvim)
  s.clients = {}
  assert(ok_press(s, "nvim_toggle", s.opencode).block_id == nvim)
  assert(#s.watchers == 2 and s.launches.nvim == 1)
end

-- For a session on another host, the watcher runs here and reaches that host's server.
do
  local s = new_session()
  ok_press(s, "nvim_toggle", s.opencode, { server = "vm-us" })
  assert(#s.watchers == 1 and s.watchers[1].argv[4] == "vm-us")
end

-- Without a watcher, a press changes nothing: a hidden app would outlive its tab.
do
  local s = new_session()
  local tree, blocks = shape(s.tab.root), count_blocks(s)
  s.fail["exec.start"] = "no such file or directory"
  failed_press(s, "nvim_toggle", s.opencode, "Can't start the sidebar's tab watcher: no such file")
  assert(shape(s.tab.root) == tree and count_blocks(s) == blocks and not s.launches.nvim)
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
  assert(command[5] == "+12" and command[6] == "+normal! zvzz")
  assert(command[7] == "--" and command[8] == "/repo/a.txt")
  assert(hidden(s, leaf) and #s.opens == 0)

  -- The key then toggles that same Neovim, and the review's key brings the review back.
  assert(ok_press(s, "leaf_diff_toggle", nvim).block_id == leaf)
  assert(ok_press(s, "nvim_toggle", leaf).block_id == nvim)
  assert(s.launches.nvim == 1 and s.launches.leaf_diff == 1)
end

-- A running Neovim opens the file, replaces the review in the column and takes focus; it,
-- its edits and the review stay the same blocks through switches and reloads.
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
  assert(hidden(s, app))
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
  assert(hidden(s, nvim) and not s.blocks[nvim].opened)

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
  assert(#s.opens == 0 and hidden(s, nvim1) and s.blocks[result.block_id].cwd == "/other")
end

print("passed: sidebar exact labels, focused lookup, tabs, labelled Neovim, moves, reload, closed tab, launch/check failures, only pane, overlap, tab watcher, open file")

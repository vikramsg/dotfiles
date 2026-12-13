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
  local s = {
    blocks = {}, windows = {}, count = 0, fail = {}, execs = {}, actions = {},
    process_calls = {}, launches = {},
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
        if app == "rexdiff" then
          s.blocks[id].argv0 = spec.options.command[5]
          if not s.delay_rexdiff_start then s.start_rexdiff(id) end
        end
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
        local err = failing("set_block_label")
        if err then return nil, err end
        s.blocks[args.block_id].label = args.label
        return {}
      end,
    },
  }

  -- rexdiff v0.5.3 changes its own block label during startModel.
  function s.start_rexdiff(id)
    s.blocks[id].argv0 = s.blocks[id].command[5]
    assert(s.rex.session.set_block_label{ block_id = id, label = "rexdiff" })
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
  assert(s.blocks[rexdiff].label == "rexdiff")
  assert(s.blocks[rexdiff].command[5] == "sidebar:rexdiff:" .. s.tab.window_id)
  assert(s.blocks[rexdiff].command[6] == s.opencode and s.blocks[rexdiff].cwd == "/repo")
  assert(s.blocks[rexdiff].command[3] ==
    'bin=$(mise which rexdiff) && exec -a "$1" "$bin" --agent "$2"')
  assert(s.execs[1].opts.cwd == "/repo" and s.execs[1].argv[3] ==
    'bin=$(mise which rexdiff) && exec "$bin" -check')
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

  -- Leaf diff starts in the pressed pane's directory and switches like the others.
  assert(s.actions.leaf_diff_toggle.title == "Toggle Leaf Diff")
  local leaf = ok_press(s, "leaf_diff_toggle", s.shell).block_id
  before, shown = column(s.tab)
  assert(before == left and shown == leaf and s.focused == leaf)
  assert(s.blocks[leaf].label == "sidebar:leaf_diff:" .. s.tab.window_id)
  assert(s.blocks[leaf].cwd == "/repo/sub" and s.blocks[leaf].command[3] ==
    'bin=$(mise which leaf) && exec "$bin" diff --branch')
  ok_press(s, "nvim_toggle", leaf)
  assert(select(2, column(s.tab)) == nvim and not s.blocks[leaf].window_id)
  ok_press(s, "leaf_diff_toggle", nvim)
  assert(select(2, column(s.tab)) == leaf)
  ok_press(s, "leaf_diff_toggle", leaf)
  assert(shape(s.tab.root) == left and s.focused == s.shell)
  assert(s.launches.nvim == 1 and s.launches.rexdiff == 1 and s.launches.leaf_diff == 1)
end

-- The renamed process, not its generic label, survives every toggle and reload.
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
  assert(s.blocks[rexdiff] == process and process.draft == "unsent review")
  assert(process.command[6] == s.opencode and process.cwd == "/repo")
  assert(s.blocks[nvim].buffer == "unsaved buffer")
  assert(s.launches.rexdiff == 1 and s.launches.nvim == 1 and #s.execs == 1)
  assert(count_blocks(s) == 4)
  no_placeholder(s)
end

-- Startup can rename an app after it was already hidden using its initial label.
do
  local s = new_session()
  s.delay_rexdiff_start = true
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  assert(s.blocks[rexdiff].label == "sidebar:rexdiff:" .. s.tab.window_id)
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.start_rexdiff(rexdiff)
  s.load()
  assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == rexdiff)
  assert(s.launches.rexdiff == 1)
end

-- Legacy exactly labeled Neovim stays reachable without any process probe.
do
  local s = new_session()
  local nvim = s.add_block("sidebar:nvim:" .. s.tab.window_id)
  s.blocks[nvim].buffer = "legacy edits"
  s.load()
  assert(ok_press(s, "nvim_toggle", s.opencode).block_id == nvim)
  s.process_calls = {}
  ok_press(s, "nvim_toggle", nvim)
  s.load()
  assert(ok_press(s, "nvim_toggle", s.shell).block_id == nvim)
  assert(#s.process_calls == 0 and not s.launches.nvim)
  assert(s.blocks[nvim].buffer == "legacy edits")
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

-- Each tab keeps its own renamed rexdiff, including when both are hidden.
do
  local s = new_session()
  local other = s.add_tab("other")
  local pane = s.add_block("opencode", other.window_id, "/other")
  other.root = { block_id = pane }
  local first_left = shape(s.tab.root)
  local first = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local second = ok_press(s, "rexdiff_toggle", pane).block_id
  assert(first ~= second and s.blocks[first].label == "rexdiff" and s.blocks[second].label == "rexdiff")
  ok_press(s, "rexdiff_toggle", first)
  assert(shape(s.tab.root) == first_left and select(2, column(other)) == second)
  ok_press(s, "rexdiff_toggle", second)
  s.load()
  assert(ok_press(s, "rexdiff_toggle", pane).block_id == second)
  assert(shape(s.tab.root) == first_left)
  assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == first)
  assert(s.blocks[first].command[6] == s.opencode and s.blocks[first].cwd == "/repo")
  assert(s.blocks[second].command[6] == pane and s.blocks[second].cwd == "/other")
  assert(s.launches.rexdiff == 2)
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
  assert(shape(s.tab.root) == left and not s.blocks[own].window_id)
  assert(ok_press(s, name, s.opencode).block_id == own)
  assert(select(2, column(s.tab)) == own)
  assert(s.blocks[moved].window_id == other.window_id and s.blocks[moved].label == label)
  assert(other.root.block_id == moved and s.window_of(moved) == other and #s.windows == 2)
end

-- After a reload, hidden apps are found by exact label or argv0; a start needs a left origin.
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

-- Only plausible relabeled terminals are probed; generic panes are not adopted.
do
  local s = new_session()
  local ordinary = s.add_block("rexdiff")
  s.blocks[ordinary].argv0 = "rexdiff"
  assert(s.rex.session.move_block{
    block_id = ordinary, anchor_block_id = s.opencode, direction = "vertical", side = "after",
  })
  local leaked = s.add_block("rexdiff")
  s.blocks[leaked].argv0 = "/mise/installs/rexdiff"
  local unrelated = s.add_block("notes")
  s.blocks[unrelated].argv0 = "sidebar:rexdiff:" .. s.tab.window_id
  local nonterminal = s.add_block("rexdiff")
  s.blocks[nonterminal].creator_name = "com.superlogical.fs"
  local wrong_app = s.add_block("rexdiff")
  s.blocks[wrong_app].argv0 = "sidebar:nvim:" .. s.tab.window_id
  local marked = ok_press(s, "rexdiff_toggle", s.shell).block_id
  local before = shape(s.tab.root.split.before)
  s.process_calls = {}
  ok_press(s, "rexdiff_toggle", marked)
  assert(shape(s.tab.root) == before)
  local probed = {}
  for _, id in ipairs(s.process_calls) do probed[id] = true end
  assert(probed[ordinary] and probed[leaked] and probed[marked] and probed[wrong_app])
  assert(not probed[s.opencode] and not probed[s.shell] and not probed[unrelated] and not probed[nonterminal])
  assert(s.blocks[ordinary].window_id == s.tab.window_id and s.blocks[ordinary].label == "rexdiff")
  assert(not s.blocks[leaked].window_id and s.blocks[leaked].argv0 == "/mise/installs/rexdiff")
  s.pick = function() error("no unmarked pane should be offered") end
  failed_press(s, "sidebar_recover", s.shell, "No hidden sidebar app")
  assert(s.launches.rexdiff == 1)
end

-- An in-pane editor can move rexdiff out of foreground without losing its owner.
for _, field in ipairs({ "child", "ancestors" }) do
  local s = new_session()
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local marker = { argv0 = s.blocks[rexdiff].argv0, cwd = "/repo" }
  s.blocks[rexdiff].process = { foreground = { argv0 = "nvim", cwd = "/repo" } }
  s.blocks[rexdiff].process[field] = field == "ancestors" and { marker } or marker
  assert(ok_press(s, "rexdiff_toggle", rexdiff).hidden == rexdiff)
  s.load()
  assert(ok_press(s, "rexdiff_toggle", s.shell).block_id == rexdiff)
  assert(s.launches.rexdiff == 1)
end

-- Failure to read a relabeled process cannot silently launch a duplicate.
do
  local s = new_session()
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local tree, blocks = shape(s.tab.root), count_blocks(s)
  s.fail["process:" .. rexdiff] = "process unavailable"
  failed_press(s, "rexdiff_toggle", rexdiff, "process unavailable")
  assert(shape(s.tab.root) == tree and count_blocks(s) == blocks and s.launches.rexdiff == 1)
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

-- Rehoming a renamed hidden rexdiff overrides its immutable original argv0.
do
  local s = new_session()
  local original_window = s.tab.window_id
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local process = s.blocks[rexdiff]
  process.draft = "keep review"
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  local next_tab = s.add_tab("next")
  local pane = s.add_block("opencode", next_tab.window_id, "/next")
  next_tab.root = { block_id = pane }
  s.load()
  local own = ok_press(s, "rexdiff_toggle", pane).block_id
  local offered
  s.pick = function(items) offered = items; return items[1].id end
  failed_press(s, "sidebar_recover", pane, "already has rexdiff")
  assert(#offered == 1 and offered[1].id == rexdiff and offered[1].detail == "closed tab")
  s.rex.call("block.close", { session_id = SESSION, block_id = own })
  s.fail.set_block_label = "label unavailable"
  failed_press(s, "sidebar_recover", pane, "label unavailable")
  assert(not process.window_id and next_tab.root.block_id == pane)
  assert(ok_press(s, "sidebar_recover", pane).block_id == rexdiff)
  assert(process.label == "sidebar:rexdiff:" .. next_tab.window_id)
  assert(process.argv0 == "sidebar:rexdiff:" .. original_window)
  assert(process.command[6] == s.opencode and process.cwd == "/repo" and process.draft == "keep review")
  s.load()
  s.process_calls = {}
  assert(ok_press(s, "rexdiff_toggle", rexdiff).hidden == rexdiff)
  assert(ok_press(s, "rexdiff_toggle", pane).block_id == rexdiff)
  assert(#s.process_calls == 0 and s.launches.rexdiff == 2)

  -- Moving it to a third tab must not fall back to the original argv0 owner.
  local third = s.add_tab("moved")
  local third_pane = s.add_block("shell", third.window_id)
  third.root = { block_id = third_pane }
  assert(s.rex.session.move_block{
    block_id = rexdiff, anchor_block_id = third_pane, direction = "horizontal", side = "after",
  })
  s.load()
  assert(ok_press(s, "rexdiff_toggle", pane).block_id ~= rexdiff)
  assert(select(2, column(third)) == rexdiff and process.label == "sidebar:rexdiff:" .. next_tab.window_id)
end

-- Recovery must not race startup, whether the shell has exec'd rexdiff yet or not.
for _, exec_completed in ipairs({ false, true }) do
  local s = new_session()
  s.delay_rexdiff_start = true
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  if not exec_completed then s.blocks[rexdiff].argv0 = "/bin/zsh" end
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  local tab = s.add_tab("next")
  local pane = s.add_block("shell", tab.window_id)
  tab.root = { block_id = pane }
  s.pick = function(items) return items[1].id end
  failed_press(s, "sidebar_recover", pane, "startup rename")
  assert(tab.root.block_id == pane and not s.blocks[rexdiff].window_id)
  s.start_rexdiff(rexdiff)
  assert(ok_press(s, "sidebar_recover", pane).block_id == rexdiff)
  s.load()
  assert(ok_press(s, "rexdiff_toggle", rexdiff).hidden == rexdiff)
  assert(ok_press(s, "rexdiff_toggle", pane).block_id == rexdiff)
  assert(s.launches.rexdiff == 1)
end

-- Recovery back to the launch tab must not recreate an ambiguous startup label.
do
  local s = new_session()
  local rexdiff = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  local original_window = s.tab.window_id
  local second = s.add_tab("second")
  local second_pane = s.add_block("shell", second.window_id)
  second.root = { block_id = second_pane }
  assert(s.rex.session.move_block{
    block_id = rexdiff, anchor_block_id = second_pane, direction = "horizontal", side = "after",
  })
  local replacement = ok_press(s, "rexdiff_toggle", s.opencode).block_id
  assert(replacement ~= rexdiff)
  s.rex.session.detach_block{ block_id = rexdiff }
  s.pick = function(items) return items[1].id end
  assert(ok_press(s, "sidebar_recover", second_pane).block_id == rexdiff)
  assert(s.blocks[rexdiff].label == "sidebar:rexdiff:" .. second.window_id)
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.rex.call("block.close", { session_id = SESSION, block_id = second_pane })
  s.rex.call("block.close", { session_id = SESSION, block_id = replacement })
  assert(ok_press(s, "sidebar_recover", s.opencode).block_id == rexdiff)
  assert(s.blocks[rexdiff].label == "rexdiff")
  assert(s.blocks[rexdiff].argv0 == "sidebar:rexdiff:" .. original_window)
  s.load()
  ok_press(s, "rexdiff_toggle", rexdiff)
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  local third = s.add_tab("third")
  local pane = s.add_block("shell", third.window_id)
  third.root = { block_id = pane }
  s.load()
  assert(ok_press(s, "sidebar_recover", pane).block_id == rexdiff)
  assert(s.blocks[rexdiff].label == "sidebar:rexdiff:" .. third.window_id)
  assert(s.launches.rexdiff == 2)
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

print("passed: sidebar label mutation, argv0 reuse, focused lookup, tabs, legacy Neovim, moves, reload, recovery, launch/check failures, only pane, overlap")

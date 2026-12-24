-- Runs the right sidebar's actions against a fake Rex session that keeps a
-- layout tree. The fake follows `rex api describe` for new_split,
-- move_block, detach_block, set_block_label and block.close, and assumes what the docs don't state: a
-- removed block's sibling takes its parent split's place, keeping the
-- sibling's own splits and ratios. It checks this config's decisions, not Rex.
local dir = assert(arg[1], "usage: luajit sidebar.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path

local SESSION = "session:test"
-- A session with one tab: OpenCode above a shell, both in /repo.
local function new_session()
  local s = { blocks = {}, windows = {}, count = 0, fail = {}, execs = {}, logs = {}, actions = {}, starts = 0 }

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

  local function create(spec)
    local id = s.id("block")
    s.blocks[id] = {
      -- Rex labels a terminal block without one by its flavor.
      block_id = id, label = spec.label or "shell", cwd = spec.options.cwd, command = spec.options.command,
      shell = spec.options.shell, creator_name = "com.superlogical.terminal",
    }
    return id
  end

  s.rex = {
    action = function(a) s.actions[a.name] = a end,
    log = function(level, text) s.logs[#s.logs + 1] = { level = level, text = text } end,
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
        assert(method == "process", "unexpected terminal method " .. method)
        if b.creator_name ~= "com.superlogical.terminal" then return nil, "not_found" end
        -- `rex-sidebar nvim` execs nvim in place of the login shell.
        local child = b.command and b.command[3] == "exec rex-sidebar nvim" and "nvim" or "zsh"
        return { foreground = { cwd = b.cwd }, child = { cwd = b.cwd, name = child } }
      end,
    },
    exec = {
      session = function(argv, opts)
        s.execs[#s.execs + 1] = { argv = argv, opts = opts }
        return s.exec_result or { ok = true, output = "" }
      end,
    },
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
          if not w.root then layers = {} end
          for id, b in pairs(s.blocks) do
            if b.window_id == w.window_id and b.floating then
              layers[#layers + 1] = { kind = "floating", blocks = { { block_id = id, label = b.label } } }
            end
          end
          windows[#windows + 1] = { window_id = w.window_id, label = w.label, layers = layers }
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
        -- A split that asks for a ratio makes Rex.app's autobalance show a toast.
        assert(args.ratio == nil, "the column's width is left to Rex when created")
        local id = create(args.layout.block)
        local w, split_id = beside(args.anchor_id, { block_id = id }, args)
        if not w then s.blocks[id] = nil; return nil, split_id end
        s.blocks[id].window_id = w.window_id
        local command = args.layout.block.options.command
        if command and command[3] == "exec rex-sidebar nvim" then s.starts = s.starts + 1 end
        if args.focus then s.focused = id end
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
      resize_pane = function(args)
        local w = assert(s.window_of(args.before_block_id))
        local split = w.root.split
        -- The placeholder must already be gone so the sidebar is the direct right leaf.
        assert(args.direction == "horizontal" and split.direction == args.direction)
        assert(split.after.block_id == args.after_block_id)
        local before = split.before
        while before.split do before = before.split.before end
        assert(before.block_id == args.before_block_id)
        split.ratio = args.ratio
        return {}
      end,
      detach_block = function(args)
        if not s.blocks[args.block_id] then return nil, "not_found" end
        s.unplace(args.block_id)
        return {}
      end,
      set_block_label = function(args)
        local err = failing("set_block_label")
        if err then return nil, err end
        local b = s.blocks[args.block_id]
        if not b then return nil, "not_found" end
        -- A pane header shows a placed block's label, and the hidden label must never show.
        assert(not (b.window_id and args.label:match("^sidebar:nvim:")), "hidden label on a placed block")
        b.label = args.label
        return { revision = 1 }
      end,
      focus_block = function(args)
        local b = s.blocks[args.block_id]
        if not b or not b.window_id then return nil, "not_found" end
        s.focused = args.block_id
        return {}
      end,
    },
  }

  -- Loads the sidebar as a config reload would: fresh Lua state.
  function s.load()
    rex = s.rex
    s.actions = {}
    package.loaded.sidebar = nil
    require("sidebar")
  end

  function s.add_tab(label)
    local id = s.id("window")
    local w = { window_id = id, label = label }
    s.windows[#s.windows + 1] = w
    return w
  end

  function s.press(name, block_id, args)
    return pcall(s.actions[name].run, { session_id = SESSION, block_id = block_id }, args or {})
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

local function labelled(s, label)
  local found = {}
  for id, b in pairs(s.blocks) do if b.label == label then found[#found + 1] = id end end
  return found
end

local function ok_press(s, name, block_id, args)
  local ok, result = s.press(name, block_id, args)
  assert(ok, tostring(result))
  return result
end

local function failed_press(s, name, block_id, message, args)
  local ok, err = s.press(name, block_id, args)
  assert(not ok, name .. " should have failed")
  assert(tostring(err):find(message, 1, true), tostring(err))
end

local function no_placeholder(s)
  assert(#labelled(s, "sidebar") == 0, "placeholder left behind")
end

local function last_exec(s)
  return table.concat(s.execs[#s.execs].argv, " ")
end

-- Start, hide, show again: one Neovim and the same left tree.
do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.shell).block_id
  local before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  local b = s.blocks[nvim]
  assert(b.cwd == "/repo/sub")
  assert(b.command[1] == "/bin/zsh" and b.command[3] == "exec rex-sidebar nvim")

  local ratio = 0.7312345678901234
  s.tab.root.split.ratio = ratio
  assert(ok_press(s, "nvim_toggle", nvim).hidden == nvim)
  assert(shape(s.tab.root) == left and s.blocks[nvim] and not s.blocks[nvim].window_id)

  s.load() -- a config reload keeps nothing in Lua
  assert(ok_press(s, "nvim_toggle", s.opencode).block_id == nvim)
  before, shown = column(s.tab)
  assert(before == left and shown == nvim and s.focused == nvim)
  assert(s.tab.root.split.ratio == ratio)
  no_placeholder(s)
  s.load() -- shown, it is still found after a reload
  ok_press(s, "nvim_toggle", s.opencode) -- pressed in a left pane, it hides too
  assert(shape(s.tab.root) == left and not s.blocks[nvim].window_id)
  assert(s.starts == 1 and #s.execs == 0 and count_blocks(s) == 3)
end

-- The tool keys start, show or focus Neovim, then run rex-sidebar tool in it.
for _, case in ipairs({ { "leaf_diff_toggle", "leaf" }, { "rexdiff_toggle", "rexdiff" } }) do
  local name, tool = case[1], case[2]
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, name, s.shell).block_id
  assert(select(2, column(s.tab)) == nvim and s.focused == nvim)
  assert(s.blocks[nvim].cwd == "/repo/sub")
  assert(last_exec(s) == "rex-sidebar tool " .. nvim .. " " .. tool)

  ok_press(s, name, nvim) -- pressed in Neovim: toggles the float
  assert(last_exec(s) == "rex-sidebar tool --toggle " .. nvim .. " " .. tool)
  assert(select(2, column(s.tab)) == nvim, "the key never hides Neovim")

  s.focused = s.opencode
  ok_press(s, name, s.opencode) -- shown, pressed on the left: focus and show
  assert(s.focused == nvim and last_exec(s) == "rex-sidebar tool " .. nvim .. " " .. tool)

  s.tab.root.split.ratio = 0.73
  ok_press(s, "nvim_toggle", nvim)
  ok_press(s, name, s.opencode) -- hidden: show it again
  assert(select(2, column(s.tab)) == nvim and s.focused == nvim)
  assert(select(1, column(s.tab)) == left)
  assert(s.tab.root.split.ratio == 0.73)
  assert(last_exec(s) == "rex-sidebar tool " .. nvim .. " " .. tool)
  assert(s.starts == 1)
  no_placeholder(s)
end

-- A failed tool shows its diagnostic and logs the last breadcrumb; Neovim stays shown.
do
  local s = new_session()
  local error_line = "rex-sidebar: rexdiff is not installed on this machine"
  s.exec_result = {
    ok = false, code = 1,
    output = "rex-sidebar progress: mise started\r\nrex-sidebar progress: mise finished in 0.010s\r\n"
      .. error_line .. "\r\nmore details\r\n",
  }
  local ok, err = s.press("rexdiff_toggle", s.opencode)
  local _, shown = column(s.tab)
  assert(not ok and err == error_line)
  assert(s.blocks[shown].command[3] == "exec rex-sidebar nvim")
  local log = assert(s.logs[1])
  assert(log.level == "error")
  for _, field in ipairs({
    "action=rexdiff_toggle", "tool=rexdiff", "block_id=" .. shown, "exit_status=1",
    "last_breadcrumb=mise finished in 0.010s",
  }) do
    assert(log.text:find(field, 1, true), log.text)
  end
  local detail = assert(s.logs[2])
  assert(detail.level == "error" and detail.text:find("more details", 1, true), detail.text)
end

-- A timeout reports what it was waiting for, or that no progress was available.
for _, case in ipairs({
  { "rex-sidebar progress: mise finished in 0.010s\r\nrex-sidebar progress: rpc started\r\n",
    "Toggle rexdiff timed out waiting for Neovim to reply.", "rpc started" },
  { "", "Toggle rexdiff: the helper timed out before reporting progress.", "none" },
}) do
  local s = new_session()
  s.exec_result = { ok = false, timed_out = true, code = -1, output = case[1] }
  local ok, err = s.press("rexdiff_toggle", s.opencode)
  assert(not ok and err == case[2], tostring(err))
  assert(s.focused == select(2, column(s.tab)))
  local log = assert(s.logs[1])
  assert(log.level == "error" and log.text:find("exit_status=-1 timed_out=true", 1, true))
  assert(log.text:find("last_breadcrumb=" .. case[3], 1, true), log.text)
end

-- A Neovim shown before it kept the default label is still the tab's: hidden, not started again.
do
  local s = new_session()
  local hidden_label = "sidebar:nvim:" .. s.tab.window_id
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.blocks[nvim].label = hidden_label
  assert(ok_press(s, "nvim_toggle", s.opencode).hidden == nvim)
  assert(ok_press(s, "leaf_diff_toggle", s.opencode).block_id == nvim)
  assert(select(2, column(s.tab)) == nvim and s.starts == 1)
end

-- A shell pane in the right slot is not the tab's Neovim.
do
  local s = new_session()
  local pane = s.add_block("shell", s.tab.window_id)
  s.tab.root = { split = {
    split_id = s.id("split"), direction = "horizontal", ratio = 0.7,
    before = s.tab.root, after = { block_id = pane },
  } }
  local tree = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", pane).block_id
  assert(nvim ~= pane and select(1, column(s.tab)) == tree and s.starts == 1)
end

-- A failed hide label reports the error; the column is already empty.
do
  local s = new_session()
  local left = shape(s.tab.root)
  ok_press(s, "nvim_toggle", s.opencode)
  s.fail.set_block_label = "bad_request"
  failed_press(s, "nvim_toggle", s.opencode, "bad_request")
  assert(shape(s.tab.root) == left)
end

-- Opening from another tab focuses its Neovim in all three sidebar states.
do
  local s = new_session()
  local other = s.add_tab("other")
  local pane = s.add_block("shell", other.window_id, "/other")
  other.root = { block_id = pane }
  local first = shape(s.tab.root)
  s.focused = s.opencode
  local path = "/other/it's a file.txt"
  local nvim = ok_press(s, "nvim_open", pane, { path = path, line = 17 }).block_id
  assert(shape(s.tab.root) == first and select(2, column(other)) == nvim and s.focused == nvim)
  assert(s.blocks[nvim].cwd == "/other")
  local argv = s.execs[1].argv
  assert(argv[3] == nvim and argv[4] == "--line" and argv[5] == "17" and argv[7] == path)

  other.root.split.ratio = 0.67
  ok_press(s, "nvim_toggle", nvim)
  assert(other.root.block_id == pane)
  assert(ok_press(s, "nvim_open", pane, { path = path }).block_id == nvim)
  assert(select(2, column(other)) == nvim and s.focused == nvim)
  assert(other.root.split.ratio == 0.67)
  argv = s.execs[2].argv
  assert(argv[3] == nvim and argv[4] == "--" and argv[5] == path)

  s.focused = pane
  assert(ok_press(s, "nvim_open", pane, { path = path }).block_id == nvim)
  assert(s.focused == nvim and s.starts == 1)
  s.exec_result = { ok = false, output = "can't read file\r\n" }
  failed_press(s, "nvim_open", pane, "can't read file", { path = path })
  assert(select(2, column(other)) == nvim)
end

-- Tabs keep their own Neovim.
do
  local s = new_session()
  local other = s.add_tab("other")
  local pane = s.add_block("shell", other.window_id, "/other")
  other.root = { block_id = pane }
  local first = shape(s.tab.root)
  local nvim2 = ok_press(s, "nvim_toggle", pane).block_id
  assert(shape(s.tab.root) == first and s.blocks[nvim2].cwd == "/other")
  local nvim1 = ok_press(s, "leaf_diff_toggle", s.opencode).block_id
  assert(nvim1 ~= nvim2 and select(2, column(other)) == nvim2)
  ok_press(s, "nvim_toggle", nvim1)
  assert(shape(s.tab.root) == first and select(2, column(other)) == nvim2)
  ok_press(s, "nvim_toggle", nvim2)
  assert(ok_press(s, "nvim_toggle", pane).block_id == nvim2)
end

-- A Neovim moved into the left tree, a float or another tab is left to the user.
for _, placement in ipairs({ "left", "floating", "other tab" }) do
  local s = new_session()
  local moved = ok_press(s, "nvim_toggle", s.opencode).block_id
  local other
  if placement == "left" then
    assert(s.rex.session.move_block{
      block_id = moved, anchor_block_id = s.opencode, direction = "vertical", side = "after",
    })
  elseif placement == "floating" then
    s.unplace(moved)
    s.blocks[moved].window_id = s.tab.window_id
    s.blocks[moved].floating = true
  else
    other = s.add_tab("other")
    local pane = s.add_block("shell", other.window_id)
    other.root = { block_id = pane }
    assert(s.rex.session.move_block{
      block_id = moved, anchor_block_id = pane, direction = "horizontal", side = "after",
    })
  end
  local tree = shape(s.tab.root)
  local own = ok_press(s, "leaf_diff_toggle", s.shell).block_id
  assert(own ~= moved and select(1, column(s.tab)) == tree)
  ok_press(s, "nvim_toggle", own)
  assert(shape(s.tab.root) == tree and s.blocks[moved].window_id)
  assert(ok_press(s, "nvim_toggle", s.shell).block_id == own)
end

-- Neovim as the tab's only pane is not hidden, which would close the tab.
do
  local s = new_session()
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.rex.call("block.close", { session_id = SESSION, block_id = s.shell })
  s.rex.call("block.close", { session_id = SESSION, block_id = s.opencode })
  failed_press(s, "nvim_toggle", nvim, "only pane")
  assert(s.tab.root.block_id == nvim)
  ok_press(s, "leaf_diff_toggle", nvim)
  assert(last_exec(s) == "rex-sidebar tool --toggle " .. nvim .. " leaf")
end

-- A tab with only floating panes has no column.
do
  local s = new_session()
  local other = s.add_tab("floating only")
  local floating = s.add_block("shell", other.window_id)
  s.blocks[floating].floating = true
  local blocks = count_blocks(s)
  failed_press(s, "nvim_toggle", floating, "This tab has no tiled panes")
  assert(count_blocks(s) == blocks)
end

-- A non-terminal pane starts Neovim in Rex's default directory.
do
  local s = new_session()
  s.blocks[s.shell].creator_name = "com.superlogical.fs"
  local nvim = ok_press(s, "nvim_toggle", s.shell).block_id
  assert(s.blocks[nvim].cwd == nil)
end

-- A failed show leaves the left tree and no placeholder; Neovim stays hidden and the next
-- press shows it.
for _, method in ipairs({ "new_split", "set_block_label", "move_block" }) do
  local s = new_session()
  local left = shape(s.tab.root)
  local nvim = ok_press(s, "nvim_toggle", s.opencode).block_id
  s.tab.root.split.ratio = 0.73
  ok_press(s, "nvim_toggle", nvim)
  local label = s.blocks[nvim].label
  s.fail[method] = "conflict"
  failed_press(s, "leaf_diff_toggle", s.opencode, "conflict")
  assert(shape(s.tab.root) == left and not s.blocks[nvim].window_id and #s.execs == 0)
  assert(s.blocks[nvim].label == label)
  no_placeholder(s)
  assert(ok_press(s, "nvim_toggle", s.opencode).block_id == nvim and s.starts == 1)
  assert(s.tab.root.split.ratio == 0.73)
end

print("passed: start/hide/show, width restore, reload, tool keys, tool failures and timeouts, shell in slot, failed hide label, file opening, tabs, moves, only pane, floating tab, non-terminal, failed show")

local dir = assert(arg[1], "usage: luajit sidebar.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path
local sidebar = require("sidebar")

local actions, methods = {}, nil
local handlers, timers, sweeps = {}, {}, 0
local sid, wid = "session:test", "window:test"
local left = { split = {
  split_id = "split:left", direction = "vertical", ratio = 0.7,
  before = { block_id = "block:shell" }, after = { block_id = "block:agent" },
} }
local root, entry_state, focused, move_error = left, { state = {} }, nil, nil
local blocks = {
  { block_id = "block:shell", placement = "placed", flavor = "com.superlogical.terminal.shell" },
}
local nvim = { block_id = "block:nvim", placement = "placed" }
local browser = { block_id = "block:browser", placement = "placed" }
local state = { block_id = "block:state", placement = "detached", flavor = sidebar.state_flavor }
local placeholder = "block:placeholder"
local splits, resizes, last_move, effects = 0, 0, nil, {}
local function horizontal(before, after, ratio)
  return { split = {
    split_id = "split:sidebar", direction = "horizontal", ratio = ratio or 0.5,
    before = before, after = after,
  } }
end
local function column(id, before)
  return horizontal(before, { block_id = id })
end
local function remove_pane(node, id)
  if node.block_id == id then return nil end
  if not node.split then return node end
  local split = node.split
  split.before = remove_pane(split.before, id)
  split.after = remove_pane(split.after, id)
  if not split.before or not split.after then return split.before or split.after end
  return node
end
local function split_pane(node, anchor, pane, side, ratio)
  if (node.block_id or node.split.split_id) == anchor then
    if side == "before" then return horizontal(pane, node, ratio) end
    return horizontal(node, pane, ratio)
  end
  if node.split then
    node.split.before = split_pane(node.split.before, anchor, pane, side, ratio)
    node.split.after = split_pane(node.split.after, anchor, pane, side, ratio)
  end
  return node
end
local function measure(node, width, height, placed)
  node.rect = { 0, 0, width, height }
  local split = node.split
  if not split then
    placed[#placed + 1] = { block_id = node.block_id }
  elseif split.direction == "horizontal" then
    measure(split.before, width * split.ratio, height, placed)
    measure(split.after, width * (1 - split.ratio), height, placed)
  else
    measure(split.before, width, height * split.ratio, placed)
    measure(split.after, width, height * (1 - split.ratio), placed)
  end
end
local function contains(node, id)
  if node.block_id then return node.block_id == id end
  return contains(node.split.before, id) or contains(node.split.after, id)
end
rex = {
  action = function(action) actions[action.name] = action end,
  block_type = function(spec) methods = spec.methods end,
  on = function(event, handler) handlers[event] = handler end,
  after = function(seconds, callback)
    assert(seconds == 1)
    timers[#timers + 1] = callback
  end,
  call = function(method)
    assert(method == "session.list")
    sweeps = sweeps + 1
    return { sessions = {} }
  end,
  block = function(id)
    if id == state.block_id then
      local handle = {}
      for name, method in pairs(methods) do
        handle[name] = function(_, args)
          assert(args.session_id == sid)
          if name == "set_tab" then effects[#effects + 1] = name end
          return method.run(entry_state, args)
        end
      end
      return handle
    end
    if id == placeholder then
      return { close = function()
        root = remove_pane(root, id)
        return {}
      end }
    end
    assert(id == "block:shell")
    return { process = function() return { foreground = { cwd = "/repo" } } end }
  end,
  layout = { block = function(spec) return spec end },
  session = {
    view = function()
      local placed = {}
      measure(root, 1, 1, placed)
      return { active_window_id = "window:other", windows = {
        { window_id = "window:other", layers = { { kind = "tiled", blocks = { { block_id = "block:other" } } } } },
        { window_id = wid, focused_block_id = focused, layers = {
          { kind = "tiled", layout = root, blocks = placed },
          { kind = "floating", blocks = { { block_id = "block:float" } } },
        } },
      } }
    end,
    list_blocks = function() return { blocks = blocks } end,
    new_block = function(args)
      assert(args.session_id == sid and args.flavor == state.flavor)
      blocks[#blocks + 1] = state
      return state
    end,
    new_split = function(args)
      splits = splits + 1
      assert(args.direction == "horizontal" and args.ratio == nil)
      if args.focus then
        assert(args.layout.options.cwd == "/repo")
        blocks[#blocks + 1] = nvim
        focused = nvim.block_id
      end
      local id = args.focus and nvim.block_id or placeholder
      root = split_pane(root, args.anchor_id, { block_id = id }, args.side)
      return { block_ids = { id } }
    end,
    detach_block = function(args)
      effects[#effects + 1] = "detach_block"
      local block = args.block_id == nvim.block_id and nvim or browser
      assert(args.block_id == block.block_id)
      root, block.placement, focused = remove_pane(root, args.block_id), "detached", "block:shell"
      return {}
    end,
    move_block = function(args)
      last_move = args
      if move_error then return nil, move_error end
      local block = args.block_id == nvim.block_id and nvim or browser
      assert(args.block_id == block.block_id and contains(root, args.anchor_block_id))
      block.placement = "placed"
      root = split_pane(root, args.anchor_block_id, { block_id = args.block_id }, args.side, args.ratio)
      return {}
    end,
    resize_pane = function(args)
      assert(contains(root.split.after, args.after_block_id) and contains(root.split.before, args.before_block_id))
      resizes = resizes + 1
      root.split.ratio = args.ratio
      return {}
    end,
    focus_block = function(args)
      focused = args.block_id
      return {}
    end,
  },
}

local plugin = require("sidebar_plugin")
sidebar.register_actions()
local ctx = { session_id = sid, block_id = "block:shell" }
local function toggle() return actions.nvim_toggle.run(ctx) end
assert(actions.browser_toggle.title ~= "" and actions.browser_toggle.category == "Sidebar")
assert(sidebar.classify_sidebar(left, blocks, nil).kind == "absent")
assert(toggle().block_id == nvim.block_id and root.split.before == left and focused == nvim.block_id)
assert(#blocks == 3)
root.split.ratio = 0.73123456789
local ratio = root.split.ratio
effects = {}
assert(toggle().hidden == nvim.block_id and root == left and focused == ctx.block_id)
assert(table.concat(effects, ",") == "detach_block,set_tab")
assert(sidebar.classify_sidebar(root, blocks, entry_state.state.tabs[wid].nvim).kind == "hidden")

-- Reload keeps the state block, not the Lua action instance.
entry_state.state.tabs[wid] = entry_state.state.tabs[wid].nvim
package.loaded.sidebar = nil
require("sidebar").register_actions()
move_error = "conflict"
local ok, err = pcall(toggle)
assert(not ok and err == move_error and root == left and nvim.placement == "detached")
move_error = nil
local preceding_splits = splits
assert(toggle().block_id == nvim.block_id and #blocks == 3)
assert(splits == preceding_splits + 1 and last_move.anchor_block_id == placeholder)
assert(root.split.before == left and root.split.after.block_id == nvim.block_id and root.split.ratio == ratio)
assert(focused == nvim.block_id and left.split.ratio == 0.7)

local vertical = { split = {
  split_id = "split:vertical", direction = "vertical", ratio = 0.25,
  before = { block_id = nvim.block_id }, after = { block_id = "block:below" },
} }
root.split.after = vertical
assert(toggle().hidden == nvim.block_id and root.split.after.block_id == "block:below")
assert(entry_state.state.tabs[wid].nvim.ratio == ratio)
assert(toggle().block_id == nvim.block_id and root.split.ratio == ratio)

vertical.split.before = left
vertical.split.after = { block_id = nvim.block_id }
root = vertical
assert(toggle().hidden == nvim.block_id and root == left)
local hidden = entry_state.state.tabs[wid].nvim
assert(hidden.hidden and hidden.ratio == nil)
assert(toggle().block_id == nvim.block_id and root.split.ratio == 0.5)

local entry = entry_state.state.tabs[wid].nvim
assert(entry.ratio == nil)
assert(sidebar.classify_sidebar(left, blocks, entry).kind == "absent") -- moved outside this tab
assert(sidebar.classify_sidebar({ block_id = nvim.block_id }, blocks, entry).kind == "shown")
local nested = sidebar.classify_sidebar(column("block:browser", root), blocks, entry)
assert(nested.kind == "shown" and nested.ratio == root.split.ratio)
local with_only_editor = root
root = { block_id = nvim.block_id }
local lone_ok = pcall(actions.nvim_toggle.run, { session_id = sid, block_id = nvim.block_id })
assert(not lone_ok and nvim.placement == "placed" and entry_state.state.tabs[wid].nvim.ratio == nil)
root = with_only_editor
rex.session.detach_block{ block_id = nvim.block_id }
assert(nvim.placement == "detached" and sidebar.classify_sidebar(root, blocks, entry).kind == "absent")
rex.block(state.block_id):clear_tab{ session_id = sid, window_id = wid }
assert(next(rex.block(state.block_id):list_tabs{ session_id = sid }.tabs) == nil)

local main = { block_id = ctx.block_id }
local editor = { block_id = nvim.block_id }
local web = { block_id = browser.block_id }
local function remember(block, kind, hidden, saved_ratio)
  rex.block(state.block_id):set_tab{
    session_id = sid, window_id = wid, kind = kind, block_id = block.block_id, hidden = hidden, ratio = saved_ratio,
  }
end
root = main
remember(nvim, "nvim", true, 0.73)
preceding_splits = splits
local preceding_resizes = resizes
assert(actions.nvim_toggle.run{ session_id = sid, block_id = "block:float" }.block_id == nvim.block_id)
assert(last_move.anchor_block_id == main.block_id and last_move.side == "after" and last_move.ratio == 0.73)
assert(splits == preceding_splits and resizes == preceding_resizes)

blocks[#blocks + 1] = browser
remember(browser, "browser")
local function check_sibling_anchor(kind, id, sibling, side, resize_count)
  root = horizontal(horizontal(main, editor, 0.68), web, 0.61)
  local action = actions[kind .. "_toggle"].run
  preceding_resizes = resizes
  assert(action(ctx).hidden == id)
  assert(action(ctx).block_id == id)
  assert(splits == preceding_splits and last_move.anchor_block_id == sibling and last_move.side == side)
  assert(resizes == preceding_resizes + resize_count)
  assert(root.split.before == main and root.split.after.split.before.block_id == editor.block_id)
  assert(root.split.after.split.after.block_id == web.block_id)
  measure(root, 1, 1, {})
  assert(math.abs(editor.rect[3] - 0.1952) < 1e-12 and math.abs(web.rect[3] - 0.39) < 1e-12)
  assert(action(ctx).hidden == id)
  preceding_resizes = resizes
  assert(action(ctx).block_id == id)
  assert(splits == preceding_splits and resizes == preceding_resizes)
end
check_sibling_anchor("nvim", nvim.block_id, browser.block_id, "before", 1)
check_sibling_anchor("browser", browser.block_id, nvim.block_id, "after", 1)

local parse = plugin.parse_local_url
local target = parse("file://localhost/tmp/a%20file#L3")[1]
assert(target.path == "/tmp/a file" and target.line == 3)
target = parse("src/a.lua:12")[1]
assert(target.path == "src/a.lua" and target.line == 12)
local ambiguous = parse("file:///tmp/a:2")
assert(ambiguous[1].path == "/tmp/a:2" and not ambiguous[1].line)
assert(ambiguous[2].path == "/tmp/a" and ambiguous[2].line == 2)
for _, rejected in ipairs({ "", "file://other/tmp/a", "https://example.org/a:2", "file:///tmp/a%00", "a#L0" }) do
  assert(not parse(rejected), rejected)
end
local orphans = plugin.plan_reap({
  closed = { nvim = { block_id = "hidden", ratio = ratio }, browser = { block_id = "browser", hidden = true } },
  transferred = { block_id = "moved", ratio = ratio },
  placed = { block_id = "elsewhere", ratio = ratio },
  manual = { block_id = "manually-detached" },
}, {
  { block_id = "hidden", placement = "detached" }, { block_id = "moved", placement = "detached" },
  { block_id = "elsewhere", placement = "placed" },
  { block_id = "manually-detached", placement = "detached" },
  { block_id = "browser", placement = "detached" },
}, {
  { query = "closed", status = "not_found" }, { query = "transferred", status = "resolved" },
  { query = "placed", status = "not_found" },
  { query = "manual", status = "not_found" },
})
assert(#orphans == 3 and orphans[1].window_id == "closed")
table.sort(orphans[1].close)
assert(table.concat(orphans[1].close, ",") == "browser,hidden")
assert(orphans[2].window_id == "placed" and #orphans[2].close == 0)
assert(orphans[3].window_id == "manual" and #orphans[3].close == 0)
handlers.window_closed()
handlers.window_closed()
timers[1]()
assert(sweeps == 0)
timers[2]()
assert(sweeps == 1)
local rpc = sidebar.build_nvim_rpc("edit", [[{"path":"/a 'b'\n","line":2}]])
assert(rpc:find([[json_decode('{"path":"/a ''b''\n","line":2}')]], 1, true))
print("sidebar: layout, reload, failed move, state, URL parsing, reaping and RPC quoting passed")

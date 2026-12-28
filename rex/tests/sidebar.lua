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
local state = { block_id = "block:state", placement = "detached", flavor = sidebar.state_flavor }
local placeholder = "block:placeholder"
local function column(id, before)
  return { split = {
    split_id = "split:sidebar", direction = "horizontal", ratio = 0.5,
    before = before, after = { block_id = id },
  } }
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
          return method.run(entry_state, args)
        end
      end
      return handle
    end
    if id == placeholder then
      return { close = function()
        root = root.split.before
        return {}
      end }
    end
    assert(id == "block:shell")
    return { process = function() return { foreground = { cwd = "/repo" } } end }
  end,
  layout = { block = function(spec) return spec end },
  session = {
    describe_block = function() return { block = { window_id = wid } } end,
    view = function() return { windows = { { window_id = wid, layers = { { kind = "tiled", layout = root } } } } } end,
    list_blocks = function() return { blocks = blocks } end,
    new_block = function(args)
      assert(args.session_id == sid and args.flavor == state.flavor)
      blocks[#blocks + 1] = state
      return state
    end,
    new_split = function(args)
      assert(args.anchor_id == root.split.split_id and args.direction == "horizontal" and args.side == "after")
      assert(args.ratio == nil)
      if args.focus then
        assert(args.layout.options.cwd == "/repo")
        blocks[#blocks + 1] = nvim
        focused = nvim.block_id
      end
      local id = args.focus and nvim.block_id or placeholder
      root = column(id, root)
      return { block_ids = { id } }
    end,
    detach_block = function(args)
      assert(args.block_id == nvim.block_id)
      root, nvim.placement, focused = remove_pane(root, args.block_id), "detached", "block:shell"
      return {}
    end,
    move_block = function(args)
      assert(args.block_id == nvim.block_id and args.anchor_block_id == placeholder)
      if move_error then return nil, move_error end
      nvim.placement = "placed"
      -- Closing the placeholder promotes the surviving column.
      root = column(placeholder, column(args.block_id, root.split.before))
      return {}
    end,
    resize_pane = function(args)
      assert(root.split.after.block_id == args.after_block_id and args.before_block_id == "block:shell")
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
assert(toggle().hidden == nvim.block_id and root == left and focused == ctx.block_id)
assert(sidebar.classify_sidebar(root, blocks, entry_state.state.tabs[wid].nvim).kind == "hidden")

-- Reload keeps the state block, not the Lua action instance.
entry_state.state.tabs[wid] = entry_state.state.tabs[wid].nvim
package.loaded.sidebar = nil
require("sidebar").register_actions()
move_error = "conflict"
local ok, err = pcall(toggle)
assert(not ok and err == move_error and root == left and nvim.placement == "detached")
move_error = nil
assert(toggle().block_id == nvim.block_id and #blocks == 3)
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
local lone_ok = pcall(toggle)
assert(not lone_ok and nvim.placement == "placed" and entry_state.state.tabs[wid].nvim.ratio == nil)
root = with_only_editor
rex.session.detach_block{ block_id = nvim.block_id }
assert(nvim.placement == "detached" and sidebar.classify_sidebar(root, blocks, entry).kind == "absent")
rex.block(state.block_id):clear_tab{ session_id = sid, window_id = wid }
assert(next(rex.block(state.block_id):list_tabs{ session_id = sid }.tabs) == nil)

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

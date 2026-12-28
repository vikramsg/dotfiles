local dir = assert(arg[1], "usage: luajit sidebar.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path
local sidebar = require("sidebar")

do
  local pure = sidebar._pure
  local work, editor, browser = "block:work", "block:nvim", "block:browser"
  local root = { split = {
    split_id = "split:root", direction = "horizontal", ratio = 0.75,
    before = { split = {
      split_id = "split:work", direction = "horizontal", ratio = 0.625,
      before = { block_id = work }, after = { block_id = editor },
    } },
    after = { split = {
      split_id = "split:web", direction = "vertical", ratio = 0.5,
      before = { block_id = "block:above" }, after = { block_id = browser },
    } },
  } }
  local layout = pure.index_panes(root)
  local entries = { nvim = { block_id = editor, ratio = 0.625 }, browser = { block_id = browser } }
  local shown = pure.plan_sidebar(layout, {}, entries, "nvim", editor)
  assert(shown.kind == "shown" and shown.block_id == editor and shown.focused and not shown.only_pane)
  assert(shown.ratio == 0.625)
  assert(pure.plan_sidebar(layout, {}, { nvim = { block_id = work } }, "nvim").ratio == 0.375)
  assert(pure.plan_sidebar(layout, {}, entries, "browser").ratio == 0.75)
  local vertical = pure.plan_sidebar(pure.index_panes(root.split.after), {}, entries, "browser")
  assert(vertical.kind == "shown" and vertical.ratio == nil)

  local saved = "block:saved-nvim"
  local saved_entries = { nvim = { block_id = saved, ratio = 0.625 }, browser = entries.browser }
  local beside_browser = pure.plan_sidebar(layout, { [saved] = true }, saved_entries, "nvim")
  assert(beside_browser.kind == "hidden" and beside_browser.block_id == saved)
  local placement = beside_browser.placement
  assert(placement.mode == "placeholder" and placement.anchor_id == "split:work")
  assert(placement.side == "after" and placement.resize.before == work and placement.resize.ratio == 0.625)
  local browser_on_left = pure.plan_sidebar(layout, {}, { browser = { block_id = work } }, "nvim")
  assert(browser_on_left.kind == "absent" and browser_on_left.anchor_id == "split:root" and browser_on_left.side == "after")

  local lone_browser = pure.index_panes({ block_id = browser })
  local detached = { [editor] = true }
  local only = pure.plan_sidebar(lone_browser, detached, entries, "browser")
  assert(only.kind == "shown" and only.only_pane and not only.focused and only.ratio == nil)
  local hidden = pure.plan_sidebar(lone_browser, detached, entries, "nvim")
  assert(hidden.kind == "hidden" and hidden.block_id == editor)
  placement = hidden.placement
  assert(placement.mode == "direct" and placement.anchor_id == browser)
  assert(placement.side == "before" and placement.resize.after == browser and placement.resize.ratio == 0.375)
  local stale = pure.plan_sidebar(lone_browser, {}, entries, "nvim")
  assert(stale.kind == "absent" and stale.anchor_id == browser and stale.side == "before")
  local manual = pure.plan_sidebar(lone_browser, detached, { nvim = { block_id = editor } }, "nvim")
  assert(manual.kind == "absent" and manual.anchor_id == browser and manual.side == "after")
end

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
local splits, last_move, effects = 0, nil, {}
local next_split = 0
local function horizontal(before, after, ratio)
  next_split = next_split + 1
  return { split = {
    split_id = "split:" .. next_split, direction = "horizontal", ratio = ratio or 0.5,
    before = before, after = after,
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
local function split_pane(node, anchor, pane, side)
  if (node.block_id or node.split.split_id) == anchor then
    if side == "before" then return horizontal(pane, node) end
    return horizontal(node, pane)
  end
  if node.split then
    node.split.before = split_pane(node.split.before, anchor, pane, side)
    node.split.after = split_pane(node.split.after, anchor, pane, side)
  end
  return node
end
local function collect_blocks(node, placed)
  if node.block_id then
    placed[#placed + 1] = { block_id = node.block_id }
  else
    collect_blocks(node.split.before, placed)
    collect_blocks(node.split.after, placed)
  end
end
local function contains(node, id)
  if node.block_id then return node.block_id == id end
  return contains(node.split.before, id) or contains(node.split.after, id)
end
local function resize_split(node, args)
  local split = assert(node.split)
  if contains(split.before, args.before_block_id) and contains(split.after, args.after_block_id) then
    assert(split.direction == args.direction)
    split.ratio = args.ratio
  else
    resize_split(contains(split.before, args.before_block_id) and split.before or split.after, args)
  end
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
        effects[#effects + 1] = "close_placeholder"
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
      collect_blocks(root, placed)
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
      assert(args.ratio == nil, "Autobalance can override a ratio sent to move_block")
      effects[#effects + 1] = "move_block"
      last_move = args
      if move_error then return nil, move_error end
      local block = args.block_id == nvim.block_id and nvim or browser
      assert(args.block_id == block.block_id and contains(root, args.anchor_block_id))
      block.placement = "placed"
      root = split_pane(root, args.anchor_block_id, { block_id = args.block_id }, args.side)
      return {}
    end,
    resize_pane = function(args)
      effects[#effects + 1] = "resize_pane"
      resize_split(root, args)
      return {}
    end,
    focus_block = function(args)
      effects[#effects + 1] = "focus_block"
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
assert(toggle().block_id == nvim.block_id and root.split.before == left and focused == nvim.block_id)
assert(#blocks == 3)
root.split.ratio = 0.73123456789
local ratio = root.split.ratio
effects = {}
assert(toggle().hidden == nvim.block_id and root == left and focused == ctx.block_id)
assert(table.concat(effects, ",") == "detach_block,set_tab")
assert(entry_state.state.tabs[wid].nvim.hidden and entry_state.state.tabs[wid].nvim.ratio == ratio)

-- Reload keeps the state block, not the Lua action instance.
entry_state.state.tabs[wid] = entry_state.state.tabs[wid].nvim
package.loaded.sidebar = nil
require("sidebar").register_actions()
move_error = "conflict"
local ok, err = pcall(toggle)
assert(not ok and err == move_error and root == left and nvim.placement == "detached")
move_error = nil
local preceding_splits = splits
effects = {}
assert(toggle().block_id == nvim.block_id and #blocks == 3)
assert(table.concat(effects, ",") == "move_block,close_placeholder,set_tab,resize_pane,focus_block")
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
effects = {}
assert(toggle().block_id == nvim.block_id and root.split.ratio == 0.5)
assert(table.concat(effects, ",") == "move_block,close_placeholder,set_tab,focus_block")

local entry = entry_state.state.tabs[wid].nvim
assert(entry.ratio == nil)
local with_only_editor = root
root = { block_id = nvim.block_id }
local lone_ok = pcall(actions.nvim_toggle.run, { session_id = sid, block_id = nvim.block_id })
assert(not lone_ok and nvim.placement == "placed" and entry_state.state.tabs[wid].nvim.ratio == nil)
root = with_only_editor
rex.session.detach_block{ block_id = nvim.block_id }
local preceding_move = last_move
assert(toggle().block_id == nvim.block_id and last_move == preceding_move) -- a manual detach is not a sidebar hide
table.remove(blocks)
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
effects = {}
assert(actions.nvim_toggle.run{ session_id = sid, block_id = "block:float" }.block_id == nvim.block_id)
assert(table.concat(effects, ",") == "move_block,set_tab,resize_pane,focus_block")
assert(last_move.anchor_block_id == main.block_id and last_move.side == "after")
assert(splits == preceding_splits and root.split.ratio == 0.73)

blocks[#blocks + 1] = browser
remember(browser, "browser")
local toggle_browser = actions.browser_toggle.run
local function check_layout(browser_ratio)
  assert(root.split.after.block_id == browser.block_id and root.split.ratio == browser_ratio)
  assert(root.split.before.split.before == main and root.split.before.split.after.block_id == editor.block_id)
  assert(root.split.before.split.ratio == 0.68)
end
root = horizontal(horizontal(main, editor, 0.68), web, 0.61)
for _ = 1, 2 do
  assert(toggle().hidden == nvim.block_id and root.split.before == main and root.split.ratio == 0.61)
  assert(toggle().block_id == nvim.block_id)
  check_layout(0.61)
end
assert(splits == preceding_splits and last_move.anchor_block_id == main.block_id and last_move.side == "after")

assert(toggle().hidden == nvim.block_id)
root.split.ratio = 0.57
assert(toggle().block_id == nvim.block_id)
check_layout(0.57)

assert(toggle().hidden == nvim.block_id)
assert(toggle_browser(ctx).hidden == browser.block_id and root == main)
assert(toggle().block_id == nvim.block_id)
assert(toggle_browser(ctx).block_id == browser.block_id)
assert(splits == preceding_splits + 1 and last_move.anchor_block_id == placeholder)
check_layout(0.57)

local browser_column = { split = {
  split_id = "split:browser", direction = "vertical", ratio = 0.4,
  before = { block_id = "block:above-browser" }, after = web,
} }
root.split.after = browser_column
preceding_splits = splits
assert(toggle().hidden == nvim.block_id)
assert(toggle().block_id == nvim.block_id)
assert(splits == preceding_splits and last_move.anchor_block_id == main.block_id and last_move.side == "after")
assert(root.split.before.split.after.block_id == nvim.block_id and root.split.before.split.ratio == 0.68)
assert(root.split.after == browser_column and root.split.ratio == 0.57 and browser_column.split.ratio == 0.4)

root = web
nvim.placement = "detached"
remember(nvim, "nvim", true, 0.68)
preceding_splits = splits
effects = {}
assert(actions.nvim_toggle.run{ session_id = sid, block_id = browser.block_id }.block_id == nvim.block_id)
assert(table.concat(effects, ",") == "move_block,set_tab,resize_pane,focus_block")
assert(splits == preceding_splits and last_move.anchor_block_id == browser.block_id and last_move.side == "before")
assert(root.split.before.block_id == nvim.block_id and root.split.after == web and root.split.ratio == 1 - 0.68)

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
  hidden = true, moved = true, ["manually-detached"] = true, browser = true,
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
print("sidebar: pure planning, layout, reload, failed move, state, URL parsing, reaping and RPC quoting passed")

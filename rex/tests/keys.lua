-- Checks action requests and failures, not native history insertion or bouncing.
-- The real-server suite in last_used_tab.lua verifies those behaviors.
local dir = assert(arg[1], "usage: luajit keys.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path
local actions, bindings, calls = {}, {}, {}
local queued, layers = {}, {}
local reply, failure, placement = { reversed = false }, nil, "window:current"
local host
local process = { foreground = { cwd = "/repo" } }
rex = {
  action = function(action) actions[action.name] = action end,
  bind = function(key, name, args) bindings[key] = { name = name, args = args } end,
  client = {
    queue = function(action, args)
      queued[#queued + 1] = { action = action, args = args }
    end,
  },
  block = {
    call = function(creator, method, args)
      assert(creator == "com.superlogical.terminal" and method == "process")
      assert(args.block_id == "block:invoking")
      if args.session_id then assert(args.session_id == "session:invoking") end
      return process
    end,
  },
  layout = { block = function(spec) return { block = spec } end },
  session = {
    new_layer = function(args)
      calls[#calls + 1] = "layer"
      if failure == "layer" then return nil, "layer failed" end
      layers[#layers + 1] = args
      return { layer_id = "layer:new", block_ids = { "block:new" } }
    end,
    describe_block = function(args)
      assert(args.session_id == "session:invoking")
      assert(args.block_id == "block:invoking")
      calls[#calls + 1] = "describe"
      if failure == "describe" then return nil, "describe failed" end
      return { block = { window_id = placement, host = host, host_id = "machine-identity" } }
    end,
  },
  call = function(method, args)
    if method == "server.status" then
      return { listeners = { { primary = true, transport = "unix", endpoint = "unix:///owner.sock" } } }
    end
    assert(method == "focus_history.reverse")
    assert(args.session_id == "session:invoking")
    assert(args.not_window_id == "window:current")
    local count = 0
    for _ in pairs(args) do count = count + 1 end
    assert(count == 2, "only session and tab exclusion; no cursor or client override")
    calls[#calls + 1] = "reverse"
    if failure == "reverse" then return nil, "reverse failed" end
    return reply
  end,
}
dofile(dir .. "/keys.lua")

local action = assert(actions[assert(bindings["alt+tab"]).name])
assert(action.title == "Last Used Tab" and action.category == "Tab")
assert(bindings["ctrl+cmd+shift+up"].name == "client.tab.previous")
assert(bindings["ctrl+cmd+shift+down"].name == "client.tab.next")
local ctx = {
  session_id = "session:invoking", block_id = "block:invoking",
  client_id = "client:invoking", server = "remote-owner",
}
for _, context in ipairs({ {}, { session_id = ctx.session_id }, { block_id = ctx.block_id } }) do
  action.run(context)
end
assert(#calls == 0, "missing invocation context must not query global focus")

assert(action.run(ctx) == reply)
assert(#calls == 2 and calls[1] == "describe" and calls[2] == "reverse")
assert(#queued == 0, "no eligible previous tab must leave the app's selection alone")
reply = { reversed = true, session_id = ctx.session_id, window_id = "window:previous", cursor = 17 }
assert(action.run(ctx) == reply)
assert(action.run(ctx) == reply, "returned cursor must not be reused")
assert(#queued == 2)
for _, selection in ipairs(queued) do
  assert(selection.action == "session.select")
  assert(selection.args.session_id == ctx.session_id)
  assert(selection.args.window_id == "window:previous")
end

placement = nil
local before = #calls
assert(action.run(ctx) == nil)
assert(#calls == before + 1, "detached invoking pane must not reverse history")
placement = "window:current"
for _, method in ipairs({ "describe", "reverse" }) do
  failure = method
  local ok, err = pcall(action.run, ctx)
  assert(not ok and err:find(method .. " failed", 1, true), "API failure must surface")
end
-- Open Ziggity floats over the invoking pane's tab and, after a clean exit, refocuses that
-- pane through the owning server.
assert(bindings["cmd+g"].name == "leaf_diff_toggle")
local ziggity = actions[assert(bindings["shift+cmd+g"]).name]
assert(ziggity.title == "Open Ziggity" and ziggity.category == "Pane")
failure, placement = nil, "window:current"
ziggity.run(ctx)
local layer = assert(layers[1])
local options = layer.layout.block.options
assert(#layers == 1 and layer.window_id == "window:current" and layer.focus == true)
assert(options.cwd == "/repo" and options.command[3] == 'ziggity && rex -S "$2" focus "$1"')
assert(options.command[5] == ctx.block_id and options.command[6] == "unix:///owner.sock")
placement = nil
ziggity.run(ctx)
ziggity.run({})
assert(#layers == 1, "a detached or missing invoking pane opens nothing")
print("keys: action scope, queued tab selection, no cursor, missing context, detached pane and failures passed")

local browser_binding = assert(bindings["shift+cmd+e"])
assert(browser_binding.name == "file_browser" and bindings["cmd+e"].name == "nvim_toggle")
local browser = assert(actions[browser_binding.name])
assert(type(browser.title) == "string" and browser.title ~= "", "the action must be discoverable in the palette")
layers = {}
placement, host = "window:current", "host:remote"
browser.run(ctx)
local popup = assert(layers[1])
local spec = popup.layout.block
assert(#layers == 1 and popup.session_id == ctx.session_id and popup.window_id == "window:current")
assert(popup.focus and table.concat(popup.bounds, ",") == "0.05,0.05,0.9,0.9")
assert(spec.flavor == "com.superlogical.fs.browser")
assert(spec.host == host and spec.host_id == nil and spec.options.working_dir == "/repo")

process = nil
browser.run(ctx)
spec = assert(layers[2]).layout.block
assert(spec.host == host and spec.options == nil, "no foreground directory uses the remote host's home")
host = nil
browser.run(ctx)
spec = assert(layers[3]).layout.block
assert(spec.host == nil and spec.options == nil, "a local pane without a foreground directory uses local home")
local before_missing_context = #calls
browser.run({ session_id = ctx.session_id })
browser.run({ block_id = ctx.block_id })
assert(#calls == before_missing_context, "missing invocation context must not query global focus")
placement = nil
browser.run(ctx)
assert(#layers == 3, "a detached pane opens nothing")
placement = "window:current"
for _, method in ipairs({ "describe", "layer" }) do
  failure = method
  local ok, err = pcall(browser.run, ctx)
  assert(not ok and err:find(method .. " failed", 1, true), "API failure must surface")
  assert(#layers == 3)
end
print("keys: file browser shortcut, focused layer, host routing, directory fallback and failures passed")

local function tab(id, label, block, creator)
  return {
    window_id = id, label = label, focused_block_id = block,
    layers = { { blocks = { { block_id = block, creator_name = creator or "com.superlogical.terminal" } } } },
  }
end
local windows = {
  tab("window:duplicate-one", "Logs", "block:invoking"),
  tab("window:duplicate-two", "Logs", "block:split"),
  tab("window:12345678", "Window 12345678", "block:title"),
  tab("window:blank", "  ", "block:blank"),
  tab("window:nonterminal", "", "block:other", "other.creator"),
  tab("window:explicit", "Window 12345678", "block:explicit"),
}
windows[2].layers[1].blocks[2] = { block_id = "block:never-focused", creator_name = "com.superlogical.terminal" }
local snapshot = { active_window_id = windows[2].window_id, windows = windows }
local picks, reads, focused, events = {}, {}, {}, {}
local answer, reason, prompt_detail, focus_error, read_error, title_error, during_pick
local titles = { ["block:title"] = "Build output", ["block:blank"] = " " }
rex.session.view = function(args)
  assert(args.session_id == ctx.session_id)
  events[#events + 1] = "read"
  if read_error then return nil, read_error end
  return snapshot
end
rex.block = {
  call = function(creator, method, args)
    assert(creator == "com.superlogical.terminal" and method == "title")
    assert(args.session_id == ctx.session_id)
    reads[#reads + 1] = args.block_id
    if title_error then return nil, title_error end
    return { title = assert(titles[args.block_id], "read only the unnamed tab's focused terminal") }
  end,
}
rex.ui = {
  pick = function(prompt)
    picks[#picks + 1] = prompt
    events[#events + 1] = "pick"
    if during_pick then during_pick(prompt) end
    return answer, reason, prompt_detail
  end,
}
rex.session.focus_window = function(args)
  assert(args.session_id == ctx.session_id)
  focused[#focused + 1] = args.window_id
  events[#events + 1] = "focus"
  if focus_error then return nil, focus_error end
  for _, window in ipairs(windows) do
    if window.window_id == args.window_id then return { revision = 1 } end
  end
  return nil, "window not found in session"
end
rex.client.queue = function(name, args)
  events[#events + 1] = "queue"
  queued[#queued + 1] = { action = name, args = args }
end
local picker = assert(actions[assert(bindings["alt+cmd+p"]).name])

queued = {}
reason = "cancelled"
picker.run(ctx)
local rows = picks[1].items
assert(#rows == #windows, "one row per window, not per pane or history entry")
for i, row in ipairs(rows) do assert(row.id == windows[i].window_id, "preserve sidebar order and full IDs") end
assert(rows[1].title == rows[2].title and rows[1].detail ~= rows[2].detail, "duplicate names need distinct numbers")
assert(rows[1].detail:find("Current", 1, true) and not rows[2].detail:find("Current", 1, true),
  "mark the invoking tab, not differing server focus")
assert(rows[3].title == titles["block:title"], "use the focused terminal's title for a generated label")
assert(rows[4].title == "Tab 4" and rows[5].title == "Tab 5", "blank titles and nonterminals use actual ordinal")
assert(rows[6].title == windows[6].label, "an explicit label resembling another tab's generated name is meaningful")
assert(#reads == 2 and #focused == 0 and #queued == 0, "cancellation reads titles but never navigates")

answer, reason = windows[2].window_id, nil
during_pick = function()
  windows[2].label = "Renamed"
  windows[1], windows[2] = windows[2], windows[1]
end
events = {}
picker.run(ctx)
assert(table.concat(events, ",") == "read,pick,focus,queue", "focus must succeed before app selection")
assert(focused[1] == answer and #queued == 1)
assert(queued[1].action == "session.select")
assert(queued[1].args.session_id == ctx.session_id and queued[1].args.window_id == answer,
  "rename/reorder cannot redirect the queued selection")

queued, focused = {}, {}
during_pick = function() table.remove(windows, 1) end
local ok, err = pcall(picker.run, ctx)
assert(not ok and err:find("window not found in session", 1, true))
assert(#focused == 1 and focused[1] == answer and #queued == 0, "stale ID cannot select a replacement")
during_pick = nil
for _, message in ipairs({ "window not found in session", "owning server disconnected" }) do
  focus_error = message
  ok, err = pcall(picker.run, ctx)
  assert(not ok and err:find(message, 1, true), "preserve membership and unrelated focus failures")
  assert(#queued == 0)
end
focus_error, answer = nil, nil
for _, why in ipairs({ "unsupported", "busy", "no_client", "timeout", "failed" }) do
  reason, prompt_detail = why, why == "failed" and "prompt transport failed" or nil
  local count = #focused
  ok, err = pcall(picker.run, ctx)
  assert(not ok and err:find(prompt_detail or why, 1, true))
  assert(#focused == count and #queued == 0, "prompt failure must not navigate")
end
read_error = "session disconnected"
ok, err = pcall(picker.run, ctx)
assert(not ok and err:find(read_error, 1, true))
read_error, title_error = nil, "title unavailable"
reason, prompt_detail = "cancelled", nil
local before_focus = #focused
picker.run(ctx)
local fallback_rows = picks[#picks].items
assert(fallback_rows[2].title == "Tab 2" and fallback_rows[3].title == "Tab 3",
  "optional title failure uses the existing ordinal fallback without aborting the picker")
assert(#focused == before_focus and #queued == 0)
title_error = nil
local before_picks = #picks
picker.run({ session_id = ctx.session_id, block_id = "block:detached" })
picker.run({})
assert(#picks == before_picks and #queued == 0, "unplaced/missing invocation must not prompt or navigate")
print("keys: picker order, tab rows, title fallback, cancellation, stable IDs, queued target and failures passed")

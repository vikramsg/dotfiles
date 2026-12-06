-- Checks action requests and failures, not native history insertion or bouncing.
-- The real-server suite in last_used_tab.lua verifies those behaviors.
local dir = assert(arg[1], "usage: luajit keys.lua REX_CONFIG_DIR")
local actions, bindings, calls = {}, {}, {}
local reply, failure, placement = { reversed = false }, nil, "window:current"
rex = {
  action = function(action) actions[action.name] = action end,
  bind = function(key, name, args) bindings[key] = { name = name, args = args } end,
  session = {
    describe_block = function(args)
      assert(args.session_id == "session:invoking")
      assert(args.block_id == "block:invoking")
      calls[#calls + 1] = "describe"
      if failure == "describe" then return nil, "describe failed" end
      return { block = { window_id = placement } }
    end,
  },
  call = function(method, args)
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
reply = { reversed = true, window_id = "window:previous", cursor = 17 }
assert(action.run(ctx) == reply)
assert(action.run(ctx) == reply, "returned cursor must not be reused")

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
print("keys: action scope, no cursor, missing context, detached pane and failures passed")

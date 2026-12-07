-- Loads rex/keys.lua against a fake `rex` and checks the two mux-split actions.
-- `rex_action.lua <keys.lua>` runs the checks; `rex_action.lua <keys.lua> argv <key> <block>`
-- prints, one word per line, the command the key's action would run locally.
local actions, bindings = {}, {}
local calls, fail, redirected = {}, nil, false
local exec_result = { ok = true, stdout = "Placed block:new", stderr = "" }

rex = {
  action = function(action) actions[action.name] = action end,
  bind = function(key, name) bindings[key] = name end,
  call = function(method, args)
    calls[#calls + 1] = { method = method, args = args }
    if fail then return nil, fail end
    assert(method == "client.action")
    assert(args.server == nil and args.servers == nil)
    redirected = true
    return {
      result = actions[args.action].run({
        session_id = args.session_id, block_id = args.block_id,
      }),
      client_actions = {},
    }
  end,
  exec = function(argv, opts)
    calls[#calls + 1] = { argv = argv, opts = opts }
    if fail then return nil, fail end
    return exec_result
  end,
  block = { call = function() error("the actions read panes through mux-split") end },
  session = { new_split = function() error("mux-split places the new pane") end },
  layout = { block = function(spec) return { block = spec } end },
}
dofile(arg[1])

if arg[2] == "argv" then
  actions[bindings[arg[3]]].run({ session_id = "session:captured", block_id = arg[4] })
  for _, word in ipairs(calls[1].argv) do io.write(word, "\n") end
  return
end

local function ctx(server)
  return {
    session_id = "session:captured", block_id = "block:captured", server = server,
  }
end

for key, expected in pairs({
  ["shift+cmd+n"] = { title = "New Split", verb = "new" },
  ["shift+cmd+f"] = { title = "Fork Session", verb = "fork" },
}) do
  local action = actions[bindings[key]]
  assert(action and action.title == expected.title and action.category == "Pane")

  local function run(context)
    calls, redirected = {}, false
    return pcall(action.run, context)
  end

  -- argv: /bin/sh -c <script> mux-split <verb> <block> <session>
  local ok, result = run(ctx())
  assert(ok and result == "Placed block:new")
  assert(#calls == 1 and calls[1].argv[4] == "mux-split")
  assert(calls[1].argv[5] == expected.verb and calls[1].argv[6] == "block:captured")
  assert(calls[1].argv[7] == "session:captured")
  assert(calls[1].opts.env.REX_BLOCK == "block:captured")
  assert(calls[1].opts.env.REX_SERVER == false and calls[1].opts.env.REX_HOME == false)

  -- A remote pane's action runs again on its owning server, then executes there.
  ok, result = run(ctx("vm-us"))
  assert(ok and result == "Placed block:new" and redirected)
  assert(#calls == 2 and calls[1].args.action == bindings[key])
  assert(calls[1].args.block_id == "block:captured")
  assert(calls[1].args.session_id == "session:captured")
  assert(calls[2].argv[5] == expected.verb and calls[2].argv[6] == "block:captured")

  -- Errors are exactly the message: Rex's one-line toast shows them after its own prefix.
  ok, result = run({})
  assert(not ok and result == "Focus a Rex pane." and #calls == 0)

  fail = "owning server unavailable"
  ok, result = run(ctx("vm-us"))
  assert(not ok and result == fail and #calls == 1)
  ok, result = run(ctx())
  assert(not ok and result == fail and #calls == 1)
  fail = nil

  -- mux-split's error comes first, with what it printed before failing, such as a fork made
  -- before placement failed.
  for _, case in ipairs({
    {
      stdout = "Forked OpenCode session: ses_fork\n", stderr = "mux-split: could not place the fork\n",
      error = "could not place the fork (Forked OpenCode session: ses_fork)",
    },
    { stdout = "", stderr = "/bin/sh: mux-split: not found\n", error = "/bin/sh: mux-split: not found" },
    { stdout = "Forked OpenCode session: ses_fork\n", stderr = "", error = "Forked OpenCode session: ses_fork" },
    { stdout = " \n", stderr = "", error = "mux-split failed with no output" },
  }) do
    exec_result = { ok = false, stdout = case.stdout, stderr = case.stderr }
    ok, result = run(ctx())
    assert(not ok and result == case.error, result)
  end
  exec_result = { ok = true, stdout = "Placed block:new", stderr = "" }
end
print("Rex actions: bindings, local/remote capture, environment and failure behavior passed")

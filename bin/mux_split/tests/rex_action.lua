-- Loads rex/keys.lua against a fake `rex` and checks the two mux-split actions.
-- Usage: rex_action.lua <keys.lua>
local actions, bindings = {}, {}
local runs, calls, fail = {}, {}, nil
local exec_result = { ok = true, code = 0, output = "Placed block:new" }

local function session_exec(argv, opts)
  runs[#runs + 1] = { argv = argv, opts = opts }
  if fail then return nil, fail end
  return exec_result
end

rex = {
  action = function(action) actions[action.name] = action end,
  bind = function(key, name) bindings[key] = name end,
  call = function(method) calls[#calls + 1] = method end,
  -- Rex 1.0.2-preview.1 and later: a callable table with .session.
  exec = setmetatable({ session = session_exec }, {
    __call = function() error("the actions run mux-split in the pane's session") end,
  }),
  block = { call = function() error("the actions read panes through mux-split") end },
  session = { new_split = function() error("mux-split places the new pane") end },
  layout = { block = function(spec) return { block = spec } end },
}
dofile(arg[1])
local new_runtime = rex.exec

local function ctx(server)
  return { session_id = "session:captured", block_id = "block:captured", server = server }
end

for key, expected in pairs({
  ["shift+cmd+n"] = { title = "New Split", verb = "new" },
  ["shift+cmd+f"] = { title = "Fork Session", verb = "fork" },
}) do
  local action = actions[bindings[key]]
  assert(action and action.title == expected.title and action.category == "Pane")

  local function run(context)
    runs, calls = {}, {}
    return pcall(action.run, context)
  end

  -- Local and remote panes alike run mux-split once in the captured session; Rex picks the host.
  for _, server in ipairs({ false, "vm-us" }) do
    local ok, result = run(ctx(server or nil))
    assert(ok and result == "Placed block:new", result)
    assert(#runs == 1 and #calls == 0, "one run in the pane's session, no re-entry")
    local argv = runs[1].argv
    assert(table.concat(argv, " ")
      == "mux-split " .. expected.verb .. " --rex-block block:captured --rex-session session:captured")
    assert(runs[1].opts.timeout > 10, "a fork must not be cut off at Rex's 10 s default")
  end

  -- Errors are exactly the message: Rex's one-line toast shows them after its own prefix.
  local ok, result = run({})
  assert(not ok and result == "Focus a Rex pane." and #runs == 0)

  -- Older runtimes have no rex.exec.session: say what is needed and run nothing.
  for _, old in ipairs({ function() error("legacy rex.exec must not run") end, {} }) do
    rex.exec = old
    ok, result = run(ctx())
    assert(not ok and result:find(expected.title, 1, true) and result:find("1.0.2-preview.1", 1, true), result)
    assert(#runs == 0)
  end
  rex.exec = new_runtime

  fail = "no session to run the command in"
  ok, result = run(ctx())
  assert(not ok and result == fail)
  fail = nil

  -- The diagnostic comes first, on one line, in its order; a fork made before the failure
  -- follows so it can still be opened.
  for _, case in ipairs({
    {
      output = "Forked OpenCode session: ses_fork\nmux-split: could not place the fork\n",
      error = "could not place the fork (Forked OpenCode session: ses_fork)",
    },
    {
      output = "Forked OpenCode session: ses_fork\nmux-split: 1 validation error for RexSplit\nnew\n  Field required\n",
      error = "1 validation error for RexSplit new Field required (Forked OpenCode session: ses_fork)",
    },
    {
      output = "mux-split: Error: session not found\n  at api post\n",
      error = "Error: session not found at api post",
    },
    { output = "rex-run: line 0: exec: mux-split: not found", error = "rex-run: line 0: exec: mux-split: not found" },
    {
      output = "Forked OpenCode session: ses_fork\n",
      error = "mux-split failed after forking (Forked OpenCode session: ses_fork)",
    },
    {
      output = "Forked OpenCode session: ses_fork\n", timed_out = true,
      error = "mux-split did not finish in time (Forked OpenCode session: ses_fork)",
    },
    {
      output = "mux-split: still placing", timed_out = true,
      error = "mux-split did not finish in time: still placing",
    },
    {
      output = "mux-split: a report says Forked OpenCode session: ses_x\n",
      error = "a report says Forked OpenCode session: ses_x",
    },
    { output = " \n", error = "mux-split failed with no output" },
  }) do
    exec_result = { ok = false, code = case.timed_out and -1 or 1, output = case.output, timed_out = case.timed_out }
    ok, result = run(ctx())
    assert(not ok and result == case.error, result)
  end
  exec_result = { ok = true, code = 0, output = "Placed block:new" }
end
print("Rex actions: bindings, session execution, old runtime and failure messages passed")

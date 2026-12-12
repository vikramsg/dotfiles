-- Loads rex/keys.lua against a fake `rex` and checks the two mux-split actions.
-- Usage: rex_action.lua <keys.lua>
local actions, bindings = {}, {}
local runs, calls, fail = {}, {}, nil
local exec_result = { ok = true, code = 0, output = "Placed block:new" }

local owner = "unix:///owner%20runtime/server.sock"
-- server.status as the owning server answers it: the primary listener need not come first.
local status = {
  listeners = {
    { endpoint = "127.0.0.1:7297", transport = "tcp" },
    { endpoint = owner, transport = "unix", primary = true },
  },
}
local status_error

-- What the host's login shell exports: a .zprofile pointing at another, or a stale, server.
local login_env = {
  REX_SERVER = "unix:///decoy/server.sock",
  REX_HOME = "/bogus/home",
  REX_RUNTIME_DIR = "/bogus/runtime",
  PATH = "/host/bin:/usr/bin:/bin",
}

-- Rex applies opts.env after the login shell's startup files; false removes a variable.
local function session_env(env)
  local effective = {}
  for name, value in pairs(login_env) do effective[name] = value end
  for name, value in pairs(env or {}) do
    if value == false then effective[name] = nil else effective[name] = value end
  end
  return effective
end

local function session_exec(argv, opts)
  runs[#runs + 1] = { argv = argv, opts = opts, env = session_env(opts and opts.env) }
  if fail then return nil, fail end
  return exec_result
end

rex = {
  action = function(action) actions[action.name] = action end,
  bind = function(key, name) bindings[key] = name end,
  call = function(method, args)
    calls[#calls + 1] = method
    assert(method == "server.status" and args == nil, "only the owning server's status is read")
    if status_error then return nil, status_error end
    return status
  end,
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

local captured_block = "block:with space 'quote' \"double\" $HOME ; not-a-command"
local function ctx(server)
  return { session_id = "session:captured", block_id = captured_block, server = server }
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

  -- Local and remote panes alike run mux-split once in the captured session, pinned to the
  -- owning server's primary socket over the login shell's selectors.
  for _, server in ipairs({ false, "vm-us" }) do
    local ok, result = run(ctx(server or nil))
    assert(ok and result == "Placed block:new", result)
    assert(#runs == 1 and #calls == 1, "one status read and one run in the pane's session")
    local argv = runs[1].argv
    assert(#argv == 6)
    assert(argv[1] == "mux-split")
    assert(argv[2] == expected.verb)
    assert(argv[3] == "--rex-block")
    assert(argv[4] == captured_block)
    assert(argv[5] == "--rex-session")
    assert(argv[6] == "session:captured")
    local env = runs[1].env
    assert(env.REX_SERVER == owner, env.REX_SERVER)
    assert(env.PATH == login_env.PATH, "the login shell's PATH still finds mux-split")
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

  -- An owning server that cannot be pinned to a local socket runs nothing.
  status_error = "server.status failed"
  ok, result = run(ctx())
  assert(not ok and result == status_error and #runs == 0, result)
  status_error = nil
  for _, listeners in ipairs({
    {},
    { { endpoint = "127.0.0.1:7297", transport = "tcp" } },
    { { endpoint = "127.0.0.1:7297", transport = "tcp", primary = true } },
  }) do
    status = { listeners = listeners }
    ok, result = run(ctx())
    assert(not ok and #runs == 0, "no unusable endpoint is passed on")
    assert(result:find("primary endpoint", 1, true) or result:find("not a local Unix socket", 1, true), result)
  end
  status = { listeners = { { endpoint = owner, transport = "unix", primary = true } } }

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
print("Rex actions: bindings, owning-server pin, session execution, old runtime and failure messages passed")

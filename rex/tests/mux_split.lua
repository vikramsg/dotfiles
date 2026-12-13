-- Loads mux_split.lua and keys.lua against a fake `rex` and checks the two mux-split actions.
-- Usage: luajit mux_split.lua REX_CONFIG_DIR
local dir = assert(arg[1], "usage: luajit mux_split.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path
local actions, bindings = {}, {}
local runs, calls, fail = {}, {}, nil
local placement = '{"new":"block:new","anchor":"block:captured","where":"case / Agents"}'
local exec_result = { ok = true, code = 0, output = placement }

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
  -- The JSON lines these checks feed mux-split's output through; anything else is not JSON.
  json = {
    decode = function(text)
      local values = {
        [placement] = { new = "block:new", anchor = "block:captured", where = "case / Agents" },
        ['{"forked": "ses_fork"}'] = { forked = "ses_fork" },
        ['{"error": "could not place the fork"}'] = { error = "could not place the fork" },
        ['{"error": "1 validation error for RexSplit\\nnew\\n  Field required"}'] = {
          error = "1 validation error for RexSplit\nnew\n  Field required",
        },
        ['{"error": "zsh is not opencode or agy; there is no session to fork"}'] = {
          error = "zsh is not opencode or agy; there is no session to fork",
        },
        ["7"] = 7,
        ['"forked"'] = "forked",
        ['{"forked": 7}'] = { forked = 7 },
        ['["block:x"]'] = { "block:x" },
        ['{"new": "block:other"}'] = { new = "block:other" },
      }
      if values[text] ~= nil then return values[text] end
      return nil, "not JSON"
    end,
  },
}
dofile(dir .. "/mux_split.lua")
dofile(dir .. "/keys.lua")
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
    assert(ok and result.placement.new == "block:new" and result.forked == nil, tostring(result))
    assert(#runs == 1 and #calls == 1, "one status read and one run in the pane's session")
    local argv = runs[1].argv
    assert(#argv == 7)
    assert(argv[1] == "mux-split")
    assert(argv[2] == expected.verb)
    assert(argv[3] == "--json")
    assert(argv[4] == "--rex-block")
    assert(argv[5] == captured_block)
    assert(argv[6] == "--rex-session")
    assert(argv[7] == "session:captured")
    local env = runs[1].env
    assert(env.REX_SERVER == owner, env.REX_SERVER)
    assert(env.PATH == login_env.PATH, "the login shell's PATH still finds mux-split")
    local limit = runs[1].opts.timeout
    assert(limit > 10 and limit < 30, "past Rex's 10 s default, inside its 30 s action deadline")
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

  -- A fork's success returns the fork with its placement; an object without the placement's
  -- shape does not replace it.
  exec_result = {
    ok = true, code = 0,
    output = '{"forked": "ses_fork"}\n' .. placement .. '\n{"new": "block:other"}\n["block:x"]\n',
  }
  ok, result = run(ctx())
  assert(ok and result.forked == "ses_fork" and result.placement.new == "block:new")
  assert(result.placement.where == "case / Agents")

  -- The diagnostic comes first, on one line, in its order; a fork made before the failure
  -- follows so it can still be opened. Lines that are not mux-split's JSON objects are text.
  local forked = " (forked OpenCode session ses_fork)"
  for _, case in ipairs({
    {
      output = '{"forked": "ses_fork"}\n{"error": "could not place the fork"}\n',
      error = "could not place the fork" .. forked,
    },
    {
      output = '{"forked": "ses_fork"}\n{"error": "1 validation error for RexSplit\\nnew\\n  Field required"}\n',
      error = "1 validation error for RexSplit new Field required" .. forked,
    },
    {
      output = '{"error": "zsh is not opencode or agy; there is no session to fork"}\n',
      error = "zsh is not opencode or agy; there is no session to fork",
    },
    -- An uncaught failure after the fork: the traceback is kept as text.
    {
      output = '{"forked": "ses_fork"}\nTraceback (most recent call last):\n  KeyError: \'data\'\n',
      error = "Traceback (most recent call last): KeyError: 'data'" .. forked,
    },
    { output = "rex-run: line 0: exec: mux-split: not found", error = "rex-run: line 0: exec: mux-split: not found" },
    -- An older installed mux-split without the JSON lines: its text is shown as it is.
    {
      output = "Forked OpenCode session: ses_old\nmux-split: could not place the fork\n",
      error = "Forked OpenCode session: ses_old mux-split: could not place the fork",
    },
    -- JSON that is not one of mux-split's objects is text, not a fork or an error.
    { output = '7\n"forked"\n', error = '7 "forked"' },
    { output = '{"forked": 7}\n', error = '{"forked": 7}' },
    { output = '["block:x"]\n{"new": "block:other"}\n', error = '["block:x"] {"new": "block:other"}' },
    { output = '{"forked": "ses_fork"}\n', error = "mux-split failed after forking" .. forked },
    {
      output = '{"forked": "ses_fork"}\n', timed_out = true,
      error = "mux-split did not finish in 25 s" .. forked,
    },
    {
      output = "still placing", timed_out = true,
      error = "mux-split did not finish in 25 s: still placing",
    },
    { output = " \n", error = "mux-split failed with no output" },
  }) do
    exec_result = { ok = false, code = case.timed_out and -1 or 1, output = case.output, timed_out = case.timed_out }
    ok, result = run(ctx())
    assert(not ok and result == case.error, result)
  end
  exec_result = { ok = true, code = 0, output = placement }
end
print("mux_split: bindings, owning-server pin, argv, old runtime, JSON lines and failure messages passed")

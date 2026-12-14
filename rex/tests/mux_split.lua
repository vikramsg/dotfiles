-- Loads mux_split.lua and keys.lua against a fake `rex` and checks the two mux-split-go actions.
-- Usage: luajit mux_split.lua REX_CONFIG_DIR
local dir = assert(arg[1], "usage: luajit mux_split.lua REX_CONFIG_DIR")
package.path = dir .. "/?.lua;" .. package.path
local actions, bindings = {}, {}
-- events is every Rex call and run, in order; splits holds new_split's arguments.
local events, runs, splits = {}, {}, {}
local fail, block_errors, split_reply = nil, {}, nil
local new_launch = '{"cwd":"/work","argv":["opencode","--auto"]}'
local exec_result = { ok = true, code = 0, output = new_launch }

local records = { records = { { owner = { pid = 1, name = "opencode" }, command = { "opencode" } } } }
local process = { foreground = { pid = 1, name = "opencode" } }

local function session_exec(argv, opts)
  events[#events + 1] = "exec"
  runs[#runs + 1] = { argv = argv, opts = opts }
  if fail then return nil, fail end
  return exec_result
end

rex = {
  action = function(action) actions[action.name] = action end,
  bind = function(key, name) bindings[key] = name end,
  call = function() error("the actions call no server method by name") end,
  -- Rex 1.0.2-preview.1 and later: a callable table with .session.
  exec = setmetatable({ session = session_exec }, {
    __call = function() error("the actions run mux-split-go in the pane's session") end,
  }),
  block = {
    call = function(creator, method, args)
      assert(creator == "com.superlogical.terminal", creator)
      events[#events + 1] = method .. " " .. args.block_id
      if block_errors[method] then return nil, block_errors[method] end
      if method == "program_resume_records" then return records end
      if method == "process" then return process end
      error("unexpected block method " .. method)
    end,
  },
  session = {
    new_split = function(args)
      events[#events + 1] = "new_split"
      splits[#splits + 1] = args
      if split_reply then return split_reply() end
      return { block_ids = { "block:new" } }
    end,
  },
  layout = { block = function(spec) return { block = spec } end },
  json = {
    -- Encoding keeps the table, so the checks can look at what mux-split-go was given.
    encode = function(value) return { encoded = value } end,
    -- The JSON lines these checks feed mux-split-go's output through; anything else is not JSON.
    decode = function(text)
      local values = {
        [new_launch] = { cwd = "/work", argv = { "opencode", "--auto" } },
        ['{"cwd":null,"argv":[]}'] = { argv = {} },
        ['{"cwd":"/work with spaces","argv":["opencode","--session","ses_fork"]}'] = {
          cwd = "/work with spaces", argv = { "opencode", "--session", "ses_fork" },
        },
        ['{"forked": "ses_fork"}'] = { forked = "ses_fork" },
        ['{"error": "could not fork"}'] = { error = "could not fork" },
        ['{"error": "two\\nlines"}'] = { error = "two\nlines" },
        ['{"error": "zsh is not opencode or agy; there is no session to fork"}'] = {
          error = "zsh is not opencode or agy; there is no session to fork",
        },
        ["7"] = 7,
        ['"forked"'] = "forked",
        ['{"forked": 7}'] = { forked = 7 },
        ['{"argv": "x"}'] = { argv = "x" },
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

local function same(a, b)
  if type(a) ~= "table" or type(b) ~= "table" then return a == b end
  for k, v in pairs(a) do if not same(v, b[k]) then return false end end
  for k in pairs(b) do if a[k] == nil then return false end end
  return true
end

for key, expected in pairs({
  ["shift+cmd+n"] = { title = "New Split", verb = "new" },
  ["shift+cmd+f"] = { title = "Fork Session", verb = "fork" },
}) do
  local fork = expected.verb == "fork"
  local action = actions[bindings[key]]
  assert(action and action.title == expected.title and action.category == "Pane")

  local function run(context)
    events, runs, splits = {}, {}, {}
    return pcall(action.run, context)
  end

  -- Local and remote panes alike: the report, then the foreground, then one mux-split-go run in
  -- the captured session with both replies, then the split.
  for _, server in ipairs({ false, "vm-us" }) do
    local ok, result = run(ctx(server or nil))
    assert(ok and same(result.placement, { new = "block:new", anchor = captured_block }) and result.forked == nil, tostring(result))
    assert(same(events, {
      "program_resume_records " .. captured_block, "process " .. captured_block, "exec", "new_split",
    }), table.concat(events, ", "))
    assert(same(runs[1].argv, { "mux-split-go", expected.verb, "--json", "--rex-block", captured_block }))
    local env = runs[1].opts.env
    assert(same(env, { MUX_SPLIT_REX_PANE = { encoded = { program_resume_records = records, process = process } } }))
    local limit = runs[1].opts.timeout
    assert(limit > 10 and limit < 30, "past Rex's 10 s default, inside its 30 s action deadline")
    local options = { command = { "opencode", "--auto" }, cwd = "/work" }
    if fork then options.exit = { on_completion = false } end
    assert(same(splits[1], {
      session_id = "session:captured", anchor_id = captured_block, direction = "horizontal", side = "after",
      focus = not fork,
      layout = { block = { flavor = "com.superlogical.terminal.shell", options = options } },
    }))
  end

  -- A shell with no directory: the split gets neither a command nor a directory.
  exec_result = { ok = true, code = 0, output = '{"cwd":null,"argv":[]}\n' }
  local ok, result = run(ctx())
  assert(ok, result)
  local options = splits[1].layout.block.options
  assert(options.command == nil and options.cwd == nil and same(options.exit, fork and { on_completion = false } or nil))
  exec_result = { ok = true, code = 0, output = new_launch }

  -- Errors are exactly the message: Rex's one-line toast shows them after its own prefix.
  ok, result = run({})
  assert(not ok and result == "Focus a Rex pane." and #events == 0)

  -- Older runtimes have no rex.exec.session: say what is needed and run nothing.
  for _, old in ipairs({ function() error("legacy rex.exec must not run") end, {} }) do
    rex.exec = old
    ok, result = run(ctx())
    assert(not ok and result:find(expected.title, 1, true) and result:find("1.0.2-preview.1", 1, true), result)
    assert(#events == 0)
  end
  rex.exec = new_runtime

  -- A block that cannot be read runs nothing after it.
  for _, method in ipairs({ "program_resume_records", "process" }) do
    block_errors[method] = "block not found"
    ok, result = run(ctx())
    assert(not ok and result == "block not found" and #runs == 0 and #splits == 0, result)
    block_errors[method] = nil
  end

  fail = "no session to run the command in"
  ok, result = run(ctx())
  assert(not ok and result == fail and #splits == 0)
  fail = nil

  -- A fork's success returns the fork with its placement; a fork opens its own directory.
  exec_result = {
    ok = true, code = 0,
    output = '{"forked": "ses_fork"}\n{"cwd":"/work with spaces","argv":["opencode","--session","ses_fork"]}\n',
  }
  ok, result = run(ctx())
  assert(ok and result.forked == "ses_fork" and result.placement.new == "block:new", tostring(result))
  assert(splits[1].layout.block.options.cwd == "/work with spaces")

  -- A split that fails after the fork names the fork, so it can still be opened.
  local forked = " (forked OpenCode session ses_fork)"
  for _, case in ipairs({
    { reply = function() return nil, "anchor not found" end, error = "could not open the split: anchor not found" },
    { reply = function() return { block_ids = {} } end, error = "could not open the split: Rex's split named no new block" },
  }) do
    split_reply = case.reply
    ok, result = run(ctx())
    assert(not ok and result == case.error .. forked, result)
  end
  split_reply = nil

  -- The diagnostic comes first, on one line, in its order; a fork made before the failure
  -- follows so it can still be opened. Lines that are not mux-split-go's JSON objects are text.
  for _, case in ipairs({
    { output = '{"forked": "ses_fork"}\n{"error": "could not fork"}\n', error = "could not fork" .. forked },
    { output = '{"forked": "ses_fork"}\n{"error": "two\\nlines"}\n', error = "two lines" .. forked },
    {
      output = '{"error": "zsh is not opencode or agy; there is no session to fork"}\n',
      error = "zsh is not opencode or agy; there is no session to fork",
    },
    { output = "rex-run: line 0: exec: mux-split-go: not found", error = "rex-run: line 0: exec: mux-split-go: not found" },
    -- JSON that is not one of mux-split-go's objects is text, not a fork, launch or error.
    { output = '7\n"forked"\n', error = '7 "forked"' },
    { output = '{"forked": 7}\n{"argv": "x"}\n', error = '{"forked": 7} {"argv": "x"}' },
    { output = '{"forked": "ses_fork"}\n', error = "mux-split-go failed after forking" .. forked },
    {
      output = '{"forked": "ses_fork"}\n', timed_out = true,
      error = "mux-split-go did not finish in 25 s" .. forked,
    },
    {
      output = "still forking", timed_out = true,
      error = "mux-split-go did not finish in 25 s: still forking",
    },
    { output = " \n", error = "mux-split-go failed with no output" },
  }) do
    exec_result = { ok = false, code = case.timed_out and -1 or 1, output = case.output, timed_out = case.timed_out }
    ok, result = run(ctx())
    assert(not ok and result == case.error and #splits == 0, result)
  end

  -- A successful run without a launch opens nothing.
  exec_result = { ok = true, code = 0, output = '{"forked": "ses_fork"}\n' }
  ok, result = run(ctx())
  assert(not ok and result == "mux-split-go printed no launch" .. forked and #splits == 0, result)
  exec_result = { ok = true, code = 0, output = new_launch }
end
print("mux_split: bindings, read order, payload, argv, splits, old runtime, JSON lines and failure messages passed")

local actions, bindings = {}, {}
local calls, fail, redirected = {}, nil, false
local exec_result = { ok = true, stdout = "Placed fork", stderr = "" }
local process = {
  foreground = { cwd = "/work/foreground" }, child = { cwd = "/work/shell" },
}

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
  block = {
    call = function(creator, method, args)
      calls[#calls + 1] = { creator = creator, method = method, args = args }
      return process
    end,
  },
  session = {
    new_split = function(args)
      calls[#calls + 1] = { method = "new_split", args = args }
      if fail then return nil, fail end
      return { block_ids = { "block:new" } }
    end,
  },
  layout = { block = function(spec) return { block = spec } end },
}
dofile(arg[1])

local action = actions[bindings["shift+cmd+f"]]
assert(action and action.title == "Fork OpenCode" and action.category == "Pane")

if arg[2] == "argv" then
  action.run({ session_id = "session:captured", block_id = arg[3] })
  for _, word in ipairs(calls[1].argv) do io.write(word, "\n") end
  return
end

local function run(ctx)
  calls, redirected = {}, false
  return pcall(action.run, ctx)
end

local function ctx(server)
  return {
    session_id = "session:captured", block_id = "block:captured", server = server,
  }
end

local ok, result = run(ctx())
assert(ok and result == "Placed fork")
assert(#calls == 1 and calls[1].argv[5] == "block:captured")
assert(calls[1].argv[6] == "session:captured")
assert(calls[1].opts.env.REX_BLOCK == "block:captured")
assert(calls[1].opts.env.REX_SERVER == false and calls[1].opts.env.REX_HOME == false)

ok, result = run(ctx("vm-us"))
assert(ok and result == "Placed fork" and redirected)
assert(#calls == 2 and calls[1].args.block_id == "block:captured")
assert(calls[1].args.session_id == "session:captured")
assert(calls[2].argv[5] == "block:captured")

ok = run({})
assert(not ok and #calls == 0)

fail = "owning server unavailable"
ok, result = run(ctx("vm-us"))
assert(not ok and result:find(fail, 1, true) and #calls == 1)
ok, result = run(ctx())
assert(not ok and result:find(fail, 1, true) and #calls == 1)
fail = nil

exec_result = {
  ok = false, stdout = "Forked OpenCode session: ses_fork\n",
  stderr = "could not place the fork",
}
ok, result = run(ctx())
assert(not ok and result:find("ses_fork", 1, true))
assert(result:find("could not place", 1, true) and #calls == 1)

local new = actions[bindings["shift+cmd+n"]]
assert(new and new.title == "New OpenCode Pane" and new.category == "Pane")

local function open(ctx)
  calls = {}
  return pcall(new.run, ctx)
end

-- A fresh OpenCode right of the captured pane, focused, in its foreground's directory.
ok = open(ctx("vm-us"))
assert(ok and #calls == 2)
assert(calls[1].method == "process" and calls[1].args.block_id == "block:captured")
local split = calls[2].args
assert(split.session_id == "session:captured" and split.anchor_id == "block:captured")
assert(split.direction == "horizontal" and split.side == "after" and split.focus == true)
local terminal = split.layout.block
assert(terminal.flavor == "com.superlogical.terminal.shell")
assert(terminal.options.cwd == "/work/foreground" and terminal.options.shell == nil)
assert(#terminal.options.command == 1 and terminal.options.command[1] == "opencode")

process = { child = { cwd = "/work/shell" } }
ok = open(ctx())
assert(ok and calls[2].args.layout.block.options.cwd == "/work/shell")

process = { foreground = {}, child = { cwd = "/work/shell" } }
ok = open(ctx())
assert(ok and calls[2].args.layout.block.options.cwd == "/work/shell")

process = {}
ok = open(ctx())
assert(ok and calls[2].args.layout.block.options.cwd == nil)

ok = open({})
assert(not ok and #calls == 0)

fail = "split refused"
ok, result = open(ctx())
assert(not ok and result:find(fail, 1, true))
fail = nil
print("Rex action: binding, local/remote capture, environment and failure behavior passed")

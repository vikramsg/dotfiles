local script = assert(arg[1], "usage: luajit watch.lua WATCH_SCRIPT")
local handlers, dispatched = {}, {}
local closed = {}
local process = { foreground = { cwd = "/foreground" }, child = { cwd = "/child" } }
local files = {
  ["/foreground/main.lua"] = true,
  ["/child/main.lua"] = true,
  ["/repo/it's a file#L5"] = true,
  ["/repo/main.lua"] = true,
  ["/repo/main.lua:23"] = true,
}

rex = {
  on = function(event, handler) handlers[event] = handler end,
  call = function(method, args)
    if method == "session.attach_all" then return { sessions = { { session_id = "session:test" } } } end
    if method == "target.resolve" then
      assert(table.concat(args.queries, ",") == "window:missing,window:closed,window:open")
      return { results = {
        { query = "window:missing", status = "not_found" },
        { query = "window:closed", status = "not_found" },
        { query = "window:open", status = "resolved" },
      } }
    end
    if method == "block.close" then
      assert(args.session_id == "session:test")
      closed[#closed + 1] = args.block_id
      return {}
    end
    assert(method == "client.action")
    dispatched[#dispatched + 1] = args
    return {}
  end,
  session = { list_blocks = function()
    return { blocks = {
      { block_id = "legacy", label = "sidebar:nvim:window:missing", placement = "detached" },
      { block_id = "sized", label = "sidebar:nvim:window:closed:0.73", placement = "detached" },
      { block_id = "open", label = "sidebar:nvim:window:open:0.61", placement = "detached" },
      { block_id = "placed", label = "sidebar:nvim:window:closed:0.73", placement = "placed" },
      { block_id = "unrelated", label = "shell", placement = "detached" },
    } }
  end },
  block = { call = function(creator, method, args)
    assert(creator == "com.superlogical.terminal" and method == "process" and args.block_id == "block:clicked")
    return process
  end },
  exec = function(argv)
    assert(argv[1] == "/bin/test" and argv[2] == "-f")
    return { ok = files[argv[3]] == true }
  end,
}

dofile(script)
assert(table.concat(closed, ",") == "legacy,sized", "only orphaned detached sidebars are reaped")
local ctx = { session_id = "session:clicked", block_id = "block:clicked" }
local click = assert(handlers["terminal.url_clicked"])

for _, url in ipairs({
  "http://example.test", "https://example.test", "mailto:example@test", "vscode://editor/repo/main.lua",
  "file://otherhost/repo/main.lua", "/repo/missing", "/repo/directory", "/repo/main.lua:0",
  "file:///repo/main.lua%00",
}) do
  click(ctx, { url = url })
end
assert(#dispatched == 0, "unsupported links and paths that are not files must leave the sidebar alone")

click(ctx, { url = "main.lua:7" })
local first = assert(dispatched[1])
assert(first.action == "nvim_open" and first.session_id == ctx.session_id and first.block_id == ctx.block_id)
assert(first.args.path == "/foreground/main.lua" and first.args.line == 7)

process.foreground = nil
click(ctx, { url = "main.lua#L3" })
assert(dispatched[2].args.path == "/child/main.lua" and dispatched[2].args.line == 3)

process.child = nil
click(ctx, { url = "main.lua" })
assert(#dispatched == 2, "a relative link requires a pane cwd")
click(ctx, { url = "file://localhost/repo/it%27s%20a%20file%23L5#L2" })
assert(dispatched[3].args.path == "/repo/it's a file#L5" and dispatched[3].args.line == 2)
click(ctx, { url = "file:///repo/main.lua" })
assert(dispatched[4].args.path == "/repo/main.lua" and dispatched[4].args.line == nil)
click(ctx, { url = "file:///repo/main.lua:23" })
assert(dispatched[5].args.path == "/repo/main.lua:23" and dispatched[5].args.line == nil)
click(ctx, { url = "file:///repo/main.lua:24" })
assert(dispatched[6].args.path == "/repo/main.lua" and dispatched[6].args.line == 24)
print("watch: orphan cleanup, link filtering, URI decoding, line suffixes, pane cwd and action target passed")

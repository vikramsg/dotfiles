-- Run against an adapted, pinned upstream module stored outside the repository.
local module = assert(arg[1], "usage: luajit action.lua GENERATED_MODULE")

local function exercise(root, expected_anchor, foreground)
  local ctx = { session_id = "session:test", block_id = "block:agent" }
  local split, registered, binding, process_target, closed, check_command
  local reviewer_open = false
  local view_calls = 0
  local api = {
    block = {
      call = function(creator, method, args)
        assert(creator == "com.superlogical.terminal")
        if method == "process" then
          if args.block_id == "block:review" then return { foreground = { pid = 42 } } end
          process_target = args.block_id
          return {
            foreground = foreground,
            child = { cwd = "/agent child" },
          }
        end
        assert(method == "program_status")
        if reviewer_open and args.block_id == "block:review" then
          return { records = { { app = "rexdiff", owner = { pid = 42 } } } }
        end
        return { records = {} }
      end,
    },
    session = {
      list_blocks = function()
        return { blocks = {
          { block_id = "block:agent", creator_name = "com.superlogical.terminal" },
          { block_id = "block:shell", creator_name = "com.superlogical.terminal" },
          { block_id = "block:review", creator_name = "com.superlogical.terminal" },
        } }
      end,
      view = function(args)
        assert(args.session_id == ctx.session_id)
        view_calls = view_calls + 1
        return {
          active_window_id = "window:other",
          windows = {
            { window_id = "window:other", layers = { {
              kind = "tiled", layout = { block_id = "block:other" },
              blocks = { { block_id = "block:other" } },
            } } },
            { window_id = "window:agent", focused_block_id = "block:shell", layers = {
              { kind = "tiled", layout = root, blocks = { { block_id = "block:agent" } } },
              { kind = "floating", layout = { block_id = "block:float" },
                blocks = { { block_id = "block:float" } } },
            } },
          },
        }
      end,
      new_split = function(args)
        assert(not reviewer_open)
        split = args
        reviewer_open = true
        return { block_ids = { "block:review" } }
      end,
    },
    layout = { block = function(args) return { block = args } end },
    json = { encode = function() return "{}" end },
    exec = function(command)
      check_command = command
      return { ok = true }
    end,
    action = function(args) registered = args end,
    bind = function(key, action) binding = { key, action } end,
    call = function(method, args)
      assert(method == "block.close")
      assert(args.session_id == ctx.session_id)
      assert(args.block_id == "block:review")
      closed = args.block_id
      reviewer_open = false
      return {}
    end,
  }

  local environment = setmetatable({ rex = api }, { __index = _G })
  local configure = setfenv(assert(loadfile(module)), environment)()
  configure({ key = "cmd+r" })
  assert(registered.name == "rexdiff_toggle" and registered.title == "Toggle rexdiff")
  assert(binding[1] == "cmd+r" and binding[2] == registered.name)
  local result = registered.run(ctx, {})
  assert(result.block_ids[1] == "block:review")
  assert(split.anchor_id == expected_anchor)
  assert(split.direction == "horizontal" and split.side == "after")
  assert(split.ratio == 0.45 and split.focus)
  assert(process_target == ctx.block_id)
  local options = split.layout.block.options
  assert(split.layout.block.flavor == "com.superlogical.terminal.shell")
  assert(options.command[2] == "--agent" and options.command[3] == ctx.block_id)
  assert(options.command[4] == "--config" and options.command[5] == "{}")
  assert(options.cwd == (foreground and foreground.cwd or "/agent child"))
  local binary = options.command[1]
  assert(type(binary) == "string" and #binary > 0)
  assert(check_command[1] == binary and check_command[2] == "--check")
  assert(check_command[3] == "--config" and check_command[4] == "{}")
  for _, target in ipairs({ "block:agent", "block:review" }) do
    local requests_before_close = view_calls
    local close_result = registered.run({ session_id = ctx.session_id, block_id = target }, {})
    assert(closed == "block:review" and close_result.closed[1] == closed)
    assert(view_calls == requests_before_close and not reviewer_open)
    registered.run(ctx, {})
    assert(split.anchor_id == expected_anchor)
    assert(split.layout.block.options.command[1] == binary)
  end
end

exercise({
  split = {
    split_id = "split:stack", direction = "vertical", ratio = 0.8,
    before = { block_id = "block:agent" }, after = { block_id = "block:shell" },
  },
}, "split:stack", { cwd = "/agent foreground" })
exercise({ block_id = "block:agent" }, "block:agent", nil)
print("passed: stacked and single-pane anchors, agent/cwd, named action, toggle close and reopen")

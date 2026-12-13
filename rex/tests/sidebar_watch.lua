-- Runs the sidebar's tab watcher, sidebar_watch.lua, against a fake `rex do` runtime: two
-- sessions with windows, blocks with labels and placements, and event delivery by name.
-- rex.stop ends the script, as in Rex. It checks which blocks the watcher closes and when it
-- exits, not Rex.
local dir = assert(arg[1], "usage: luajit sidebar_watch.lua REX_CONFIG_DIR")

local SESSION = "session:test"
local STOPPED = {}

-- The watched tab, open here, in another session, or gone; another tab; and their blocks.
local function new_runtime(watched)
  local r = { closed = {}, handlers = {}, stopped = false, label = nil }
  r.windows = { [SESSION] = { { window_id = "window:other" } }, ["session:else"] = {} }
  if watched == "here" then table.insert(r.windows[SESSION], 1, { window_id = "window:watched" }) end
  if watched == "moved" then r.windows["session:else"][1] = { window_id = "window:watched" } end
  r.blocks = {
    { block_id = "block:nvim", label = "sidebar:nvim:window:watched", placement = "detached" },
    { block_id = "block:rexdiff", label = "sidebar:rexdiff:window:watched", placement = "detached" },
    { block_id = "block:moved", label = "sidebar:leaf_diff:window:watched", placement = "placed" },
    { block_id = "block:other_nvim", label = "sidebar:nvim:window:other", placement = "detached" },
    { block_id = "block:shell", label = "shell", placement = "placed" },
    { block_id = "block:near", label = "sidebar:nvim:window:watched2", placement = "detached" },
    { block_id = "block:plain", label = "window:watched", placement = "detached" },
  }
  local function view(session_id)
    return { session_id = session_id, windows = r.windows[session_id] }
  end
  r.rex = {
    args = { window = "window:watched" },
    session_id = SESSION,
    call = function(method, args)
      if method == "client.set_label" then
        r.label = args.label
        return {}
      end
      if method == "session.list" then
        return { sessions = { { session_id = SESSION }, { session_id = "session:else" } } }
      end
      if method == "session.view" then return view(args.session_id) end
      assert(method == "block.close" and args.session_id == SESSION)
      r.closed[#r.closed + 1] = args.block_id
      return {}
    end,
    session = {
      list_blocks = function(args)
        assert(args.session_id == SESSION)
        return { blocks = r.blocks }
      end,
      view = function() return view(SESSION) end,
    },
    on = function(event, fn) r.handlers[event] = fn end,
    sleep = function() if r.on_sleep then r.on_sleep() end end,
    stop = function()
      r.stopped = true
      error(STOPPED)
    end,
  }

  -- Runs the script's top level, as `rex do` does.
  function r.run()
    rex = r.rex
    local ok, err = pcall(dofile, dir .. "/sidebar_watch.lua")
    assert(ok or err == STOPPED, tostring(err))
  end

  -- Delivers an event to the script's handler, as `rex do` does.
  function r.deliver(event, ev)
    local handler = r.handlers[event]
    if not handler then return end
    local ok, err = pcall(handler, { session_id = SESSION }, ev)
    assert(ok or err == STOPPED, tostring(err))
  end

  -- The tab closes, or moves to another session.
  function r.close(moved)
    table.remove(r.windows[SESSION], 1)
    if moved then r.windows["session:else"][1] = { window_id = "window:watched" } end
    r.deliver("window_closed", { window_id = "window:watched" })
  end

  return r
end

local function set(list)
  local out = {}
  for _, v in ipairs(list) do out[v] = true end
  return out
end

-- Only its tab's hidden apps: not another tab's, not a labelled pane the user moved out.
local function closed_hidden_apps(r)
  local closed = set(r.closed)
  return #r.closed == 2 and closed["block:nvim"] and closed["block:rexdiff"]
end

-- It labels its client for the tab and waits; another tab's close changes nothing.
do
  local r = new_runtime("here")
  r.run()
  assert(r.label == "sidebar-watch:window:watched")
  assert(#r.closed == 0 and not r.stopped)
  r.deliver("window_closed", { window_id = "window:other" })
  assert(#r.closed == 0 and not r.stopped)

  -- Its tab's close ends that tab's hidden apps, then the script.
  r.close(false)
  assert(closed_hidden_apps(r) and r.stopped)
end

-- A tab moved to another session keeps its hidden apps running; the script ends.
do
  local r = new_runtime("here")
  r.run()
  r.close(true)
  assert(#r.closed == 0 and r.stopped)
end

-- A moved tab that shows in the other session only after its close event is still moved.
do
  local r = new_runtime("here")
  r.run()
  r.on_sleep = function() r.windows["session:else"][1] = { window_id = "window:watched" } end
  r.close(false)
  assert(#r.closed == 0 and r.stopped)
end

-- A tab already closed when it starts is cleaned at once; one already moved is left alone.
do
  local r = new_runtime("gone")
  r.run()
  assert(closed_hidden_apps(r) and r.stopped)
  r = new_runtime("moved")
  r.run()
  assert(#r.closed == 0 and r.stopped)
end

print("passed: sidebar watcher labels itself, ignores other tabs and moved tabs, closes its closed tab's hidden apps and exits")

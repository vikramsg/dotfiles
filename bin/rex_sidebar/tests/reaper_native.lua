-- Run with `just --justfile bin/rex_sidebar/justfile test-native ENDPOINT`, against a
-- disposable server only. Creates two test sessions, runs reaper.lua in one of them as
-- `rex-sidebar reap` would, checks which hidden Neovims it closes, and destroys both.
local reaper = assert(rex.args.reaper, "provide reaper=PATH")
local endpoint = assert(rex.args.endpoint, "provide endpoint=ENDPOINT")
local sessions = {}

local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

local function terminal(command, label)
  return rex.layout.block{
    flavor = "com.superlogical.terminal.shell", label = label,
    options = { command = command, shell = "none" },
  }
end

local function session(label, tabs)
  local windows = {}
  for i = 1, tabs do windows[i] = { layout = terminal({ "/bin/cat" }) } end
  local created = must(rex.call("session.create", { label = label, initial_windows = windows }))
  sessions[#sessions + 1] = created.session_id
  -- Creating blocks needs the session attached.
  must(rex.call("session.attach", { session_id = created.session_id }))
  local ids = {}
  for i, window in ipairs(created.initial_windows) do ids[i] = window.window_id end
  return created.session_id, ids
end

-- A hidden sidebar Neovim stand-in for a tab.
local function hidden(session_id, window_id)
  return must(rex.session.new_block{
    session_id = session_id, flavor = "com.superlogical.terminal.shell",
    label = "sidebar:nvim:" .. window_id, options = { command = { "/bin/cat" }, shell = "none" },
  }).block_id
end

local function alive(session_id, block_id)
  for _, block in ipairs(must(rex.session.list_blocks{ session_id = session_id }).blocks) do
    if block.block_id == block_id then return true end
  end
  return false
end

local function eventually(message, predicate)
  for _ = 1, 100 do
    if predicate() then return end
    rex.sleep(0.1)
  end
  error(message, 0)
end

local ok, err = pcall(function()
  local a, tabs = session("reaper-test-a", 3)
  local b = session("reaper-test-b", 1)
  local orphan = hidden(a, "window:00000000-0000-0000-0000-000000000000")
  local closing, staying, moving = hidden(a, tabs[1]), hidden(a, tabs[2]), hidden(a, tabs[3])

  must(rex.session.new_block{
    session_id = a, flavor = "com.superlogical.terminal.shell", label = "sidebar:reaper",
    options = {
      command = {
        "/bin/zsh", "-lc",
        'PATH="${REX_BIN_DIR:+$REX_BIN_DIR:}$PATH" exec rex --autostart=false -S "$1" do -s "$2" "$3"',
        "zsh", endpoint, a, reaper,
      },
    },
  })
  eventually("the reaper should close a hidden Neovim whose tab is gone at start", function()
    return not alive(a, orphan)
  end)
  assert(alive(a, closing) and alive(a, staying) and alive(a, moving), "open tabs keep their Neovims")

  must(rex.session.close_window{ session_id = a, window_id = tabs[1] })
  eventually("closing a tab should close its hidden Neovim", function() return not alive(a, closing) end)
  assert(alive(a, staying), "another tab's Neovim stays")

  must(rex.call("session.transfer_window", { session_id = a, window_id = tabs[3], to_session_id = b }))
  rex.sleep(2.5)
  assert(alive(a, moving), "a tab moved to another session keeps its hidden Neovim")
  assert(alive(a, staying), "another tab's Neovim stays")
end)

for _, id in ipairs(sessions) do rex.call("session.destroy", { session_id = id }) end
if not ok then error(err, 0) end
return "reaper: start sweep, closed tab, other tab and transferred tab passed"

-- Run with rex --autostart=false -S TEST_ENDPOINT do ./sidebar_lifetime.lua cwd=DIR.
-- Creates and destroys a disposable test session on that server. Uses its loaded
-- nvim_toggle action, so the server's login shell must find nvim, and the real watcher,
-- so Rex.app's rex must be installed (see sidebar.lua).
local cwd = assert(rex.args.cwd, "provide a test terminal working directory")
local passed = 0

local function call(method, args)
  local result, err = rex.call(method, args)
  assert(result, err)
  return result
end

-- Waits up to five seconds for check() to hold.
local function eventually(check, what)
  for _ = 1, 50 do
    if check() then return end
    rex.sleep(0.1)
  end
  error("timed out waiting for " .. what, 0)
end

local function watchers(window_id)
  local n = 0
  for _, client in ipairs(call("client.list", {}).clients or {}) do
    if (client.info or {}).label == "sidebar-watch:" .. window_id then n = n + 1 end
  end
  return n
end

local function exists(session_id, block_id)
  for _, block in ipairs(call("session.list_blocks", { session_id = session_id }).blocks or {}) do
    if block.block_id == block_id then return block end
  end
end

local layout = rex.layout.block{
  flavor = "com.superlogical.terminal.shell",
  options = { command = { "/bin/cat" }, shell = "none", cwd = cwd },
}
local created = call("session.create", {
  label = "sidebar-lifetime-test",
  initial_windows = { { window_label = "closed", layout = layout }, { window_label = "kept", layout = layout } },
})
local session = created.session_id
local other
local ok, err = pcall(function()
  call("session.attach", { session_id = session })
  local tabs = {}
  for i, w in ipairs(created.initial_windows) do tabs[i] = { window_id = w.window_id, left = w.block_ids[1] } end

  local function press(block_id)
    return call("client.action", {
      action = "nvim_toggle", session_id = session, block_id = block_id, origin = "key",
    }).result
  end

  -- Start and hide Neovim in each tab; repeated presses keep one watcher per tab.
  for _, tab in ipairs(tabs) do
    tab.nvim = press(tab.left).block_id
    eventually(function() return watchers(tab.window_id) == 1 end, "the tab's watcher")
    assert(press(tab.left).hidden == tab.nvim)
    assert(press(tab.left).block_id == tab.nvim)
    assert(press(tab.left).hidden == tab.nvim)
    assert(exists(session, tab.nvim).placement == "detached")
    assert(watchers(tab.window_id) == 1, "a second press started another watcher")
  end
  passed = passed + 1

  -- Closing a tab ends its hidden Neovim and its watcher; the other tab keeps both, and a
  -- sidebar pane the user moved from the closed tab into it stays.
  local moved = call("client.action", {
    action = "leaf_diff_toggle", session_id = session, block_id = tabs[1].left, origin = "key",
  }).result.block_id
  call("session.move_block", {
    session_id = session, block_id = moved, anchor_block_id = tabs[2].left,
    direction = "vertical", side = "after",
  })
  call("session.close_window", { session_id = session, window_id = tabs[1].window_id })
  eventually(function()
    return not exists(session, tabs[1].nvim) and watchers(tabs[1].window_id) == 0
  end, "the closed tab's Neovim and watcher to end")
  assert(exists(session, tabs[2].nvim) and watchers(tabs[2].window_id) == 1)
  assert(exists(session, moved), "the moved pane was closed")
  passed = passed + 1

  -- A tab moved to another session leaves its hidden Neovim running; its watcher ends.
  other = call("session.create", { label = "sidebar-lifetime-test-2", initial_windows = { { layout = layout } } })
  call("session.transfer_window", {
    session_id = session, window_id = tabs[2].window_id, to_session_id = other.session_id,
  })
  eventually(function() return watchers(tabs[2].window_id) == 0 end, "the moved tab's watcher to end")
  assert(exists(session, tabs[2].nvim), "the moved tab's hidden Neovim was closed")
  passed = passed + 1
end)

if other then call("session.destroy", { session_id = other.session_id }) end
call("session.destroy", { session_id = session })
if not ok then error(err, 0) end
return { passed = passed }

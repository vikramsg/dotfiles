-- Closes a tab's hidden sidebar apps when the tab closes, then exits. sidebar.lua starts it in
-- the background for each tab it changes:
--
--   rex -S ENDPOINT do sidebar_watch.lua -s SESSION window=WINDOW_ID
--
-- A hidden app's block is detached, outside every tab, so Rex doesn't close it with the tab.
-- This closes every detached block labelled exactly sidebar:<app>:WINDOW_ID; Rex closes the
-- tab's own panes, and a labelled pane the user moved elsewhere stays theirs. It labels its
-- own client sidebar-watch:WINDOW_ID, which sidebar.lua looks for so that a tab has one
-- watcher. It also exits when the session ends. It ends with the server, without closing
-- anything.
local window_id = assert(rex.args.window, "usage: rex do sidebar_watch.lua -s SESSION window=WINDOW_ID")
local session_id = rex.session_id

local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

must(rex.call("client.set_label", { label = "sidebar-watch:" .. window_id }))

-- Whether the window is in a session, this one or another one it was moved to.
local function window_exists()
  for _, session in ipairs(must(rex.call("session.list", {})).sessions or {}) do
    local view = must(rex.call("session.view", { session_id = session.session_id }))
    for _, window in ipairs(view.windows or {}) do
      if window.window_id == window_id then return true end
    end
  end
  return false
end

-- Rex reports a tab moved to another session as closed here. Its hidden apps can't follow it,
-- so they keep running in this session rather than lose their work. The event can arrive
-- before the other session shows the tab (seen in 1 of 6 moves), so look twice.
local function window_closed()
  if window_exists() then rex.stop() end
  rex.sleep(1)
  if window_exists() then rex.stop() end
  for _, block in ipairs(must(rex.session.list_blocks{ session_id = session_id }).blocks or {}) do
    local owner = (block.label or ""):match("^sidebar:[%w_]+:(window:%S+)$")
    if owner == window_id and block.placement ~= "placed" then
      -- An app that exits on its own meanwhile is already gone; the rest still close.
      rex.call("block.close", { session_id = session_id, block_id = block.block_id })
    end
  end
  rex.stop()
end

rex.on("window_closed", function(_, ev)
  if ev.window_id == window_id then window_closed() end
end)

-- A tab closed while this script started sends no event it can still hear.
for _, window in ipairs(must(rex.session.view{}).windows or {}) do
  if window.window_id == window_id then return end
end
window_closed()

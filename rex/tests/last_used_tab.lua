-- Run with rex --autostart=false -S TEST_ENDPOINT do ./last_used_tab.lua cwd=DIR.
-- Creates and destroys disposable test sessions on that server. Uses its loaded
-- last_used_tab action and actual native history, not a history fixture.
local cwd = assert(rex.args.cwd, "provide a test terminal working directory")
local owned, passed = {}, 0
local terminal_layout = rex.layout.block{
  flavor = "com.superlogical.terminal.shell",
  options = { command = { "/bin/cat" }, shell = "none", cwd = cwd },
}

local function call(method, args)
  local result, err = rex.call(method, args)
  assert(result, err)
  return result
end

local function create(names)
  local windows = {}
  for _, name in ipairs(names) do
    windows[#windows + 1] = { window_label = name, layout = terminal_layout }
  end
  local created = call("session.create", {
    label = "last-used-tab-test", initial_windows = windows,
  })
  owned[#owned + 1] = created.session_id
  local session = { id = created.session_id, tabs = {} }
  for i, name in ipairs(names) do
    session.tabs[name] = created.initial_windows[i].window_id
  end
  call("session.attach", { session_id = session.id })
  return session
end

local function focus(session, name)
  call("session.focus_window", { session_id = session.id, window_id = session.tabs[name] })
end

local function active(session)
  local snapshot = call("session.view", { session_id = session.id })
  for _, window in ipairs(snapshot.windows) do
    if window.window_id == snapshot.active_window_id then return window end
  end
  error("test session has no active window")
end

local function switch(session, expected, reversed)
  local current = active(session)
  local response = call("client.action", {
    action = "last_used_tab", session_id = session.id,
    block_id = current.focused_block_id, origin = "key",
  })
  local result = assert(response.result, "action must return reverse result")
  assert(result.reversed == reversed, "unexpected reversed result")
  assert(call("session.view", { session_id = session.id }).active_window_id == session.tabs[expected],
    "expected active tab " .. expected)
  if reversed then
    assert(result.session_id == session.id, "cross-session history result")
    assert(result.window_id == session.tabs[expected], "result differs from active tab")
  end
end

local function check(name, fn)
  fn()
  passed = passed + 1
  print("PASS " .. name)
end

local ok, err = pcall(function()
  local session = create({ "A", "B", "C" })
  check("A -> C -> B bounces C/B four times", function()
    focus(session, "A")
    focus(session, "C")
    focus(session, "B")
    for _, expected in ipairs({ "C", "B", "C", "B" }) do switch(session, expected, true) end
  end)
  check("manual selection replaces the bounced pair", function()
    focus(session, "A")
    switch(session, "B", true)
    switch(session, "A", true)
  end)
  check("manual round trip invalidates an old pair", function()
    focus(session, "C")
    focus(session, "A")
    switch(session, "C", true)
    switch(session, "A", true)
  end)
  check("same-tab pane changes keep the different-tab predecessor", function()
    focus(session, "C")
    focus(session, "B")
    local original = active(session).focused_block_id
    local split = call("session.new_split", {
      session_id = session.id, anchor_id = original,
      direction = "horizontal", side = "after", focus = true, layout = terminal_layout,
    })
    call("session.focus_block", { session_id = session.id, block_id = original })
    call("session.focus_block", { session_id = session.id, block_id = split.block_ids[1] })
    switch(session, "C", true)
    switch(session, "B", true)
  end)
  check("previous/next and indexed-equivalent navigation update history", function()
    focus(session, "A")
    call("session.focus_next_window", { session_id = session.id })
    assert(call("session.view", { session_id = session.id }).active_window_id == session.tabs.B)
    switch(session, "A", true)
    focus(session, "C")
    call("session.focus_previous_window", { session_id = session.id })
    assert(call("session.view", { session_id = session.id }).active_window_id == session.tabs.B)
    switch(session, "C", true)
    local second = call("session.view", { session_id = session.id }).windows[2].window_id
    call("session.focus_window", { session_id = session.id, window_id = second })
    switch(session, "C", true)
  end)
  check("opening a focused tab makes the old tab last used", function()
    focus(session, "B")
    local opened = call("session.new_window", {
      session_id = session.id, window_label = "D", focus = true, layout = terminal_layout,
    })
    session.tabs.D = opened.window_id
    assert(call("session.view", { session_id = session.id }).active_window_id == session.tabs.D)
    switch(session, "B", true)
    switch(session, "D", true)
  end)
  local other = create({ "X", "Y" })
  check("interleaved second session cannot be selected", function()
    focus(session, "C")
    focus(session, "B")
    focus(other, "X")
    focus(other, "Y")
    local other_before = call("session.view", { session_id = other.id })
    switch(session, "C", true)
    switch(session, "B", true)
    assert(call("session.view", { session_id = other.id }).revision == other_before.revision,
      "changed the other session")
    switch(other, "X", true)
    assert(call("session.view", { session_id = session.id }).active_window_id == session.tabs.B)
  end)
  check("closing a tracked pane loses its still-open tab's latest visit", function()
    focus(session, "C")
    local original = active(session).focused_block_id
    local split = call("session.new_split", {
      session_id = session.id, anchor_id = original,
      direction = "horizontal", side = "after", focus = true, layout = terminal_layout,
    })
    focus(session, "A")
    focus(session, "C")
    focus(session, "B")
    call("block.close", { session_id = session.id, block_id = split.block_ids[1] })
    local snapshot = call("session.view", { session_id = session.id })
    local still_open = false
    for _, window in ipairs(snapshot.windows) do
      if window.window_id == session.tabs.C then still_open = true end
    end
    assert(still_open, "C must remain open after closing just its last visited pane")
    switch(session, "A", true)
  end)
  check("closed most-recent target is skipped for an older open tab", function()
    focus(session, "A")
    focus(session, "C")
    focus(session, "B")
    call("session.close_window", { session_id = session.id, window_id = session.tabs.C })
    switch(session, "A", true)
  end)
  check("all previous tabs closed leaves focus unchanged", function()
    focus(session, "B")
    call("session.close_window", { session_id = session.id, window_id = session.tabs.A })
    call("session.close_window", { session_id = session.id, window_id = session.tabs.D })
    switch(session, "B", false)
    switch(session, "B", false)
  end)
  check("unvisited open tab is not an eligible predecessor", function()
    local opened = call("session.new_window", {
      session_id = session.id, window_label = "E", focus = false, layout = terminal_layout,
    })
    session.tabs.E = opened.window_id
    switch(session, "B", false)
    focus(session, "E")
    switch(session, "B", true)
  end)
end)

local cleanup_errors = {}
for _, session in ipairs(owned) do
  local result, cleanup_err = rex.call("session.destroy", { session_id = session })
  if not result then cleanup_errors[#cleanup_errors + 1] = cleanup_err end
end
assert(#cleanup_errors == 0, table.concat(cleanup_errors, "\n"))
assert(ok, err)
print("last-used-tab: " .. passed .. " real-server behavior checks passed; test sessions removed")

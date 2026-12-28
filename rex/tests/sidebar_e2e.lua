local cwd = rex.args.cwd
local scratch = cwd .. "/.."
local snapshot = scratch .. "/sidebar.json"
local state_home = assert(os.getenv("XDG_STATE_HOME"))

local function must(result, err)
  if err then error(err, 0) end
  return result
end

local function terminal(argv)
  return rex.layout.block{
    flavor = "com.superlogical.terminal.shell",
    options = { command = argv, shell = "none", login = false, cwd = cwd },
  }
end

local cat = terminal{ "/bin/cat" }

local function session(label, layouts)
  local windows = {}
  for i, layout in ipairs(layouts) do windows[i] = { layout = layout } end
  local created = must(rex.call("session.create", { label = label, initial_windows = windows }))
  must(rex.call("session.attach", { session_id = created.session_id }))
  return created.session_id, created.initial_windows
end

local function action(name, sid, pane, args)
  return must(rex.call("client.action", { action = name, session_id = sid, block_id = pane, args = args })).result
end

local function blocks(sid)
  return must(rex.session.list_blocks{ session_id = sid }).blocks
end

local function placement(sid, id)
  for _, block in ipairs(blocks(sid)) do
    if block.block_id == id then return block.placement end
  end
end

local function state_id(sid)
  local found
  for _, block in ipairs(blocks(sid)) do
    if block.flavor == "dotfiles.sidebar.state" then
      assert(not found and block.placement == "detached")
      found = block.block_id
    end
  end
  return assert(found)
end

local function get_tab(sid, state, wid)
  return must(rex.block(state):get_tab{ session_id = sid, window_id = wid }).entries
end

local function save(value)
  local file = assert(io.open(snapshot, "w"))
  file:write(rex.json.encode(value))
  file:close()
end

local function load_snapshot()
  local file = assert(io.open(snapshot, "r"))
  local value = must(rex.json.decode(file:read("*a")))
  file:close()
  return value
end

local function panel(sid, wid)
  for _, window in ipairs(must(rex.session.view{ session_id = sid }).windows) do
    if window.window_id == wid then
      for _, layer in ipairs(window.layers) do
        if layer.kind == "tiled" then return layer.layout, window.focused_block_id end
      end
    end
  end
end

local function eventually(message, predicate)
  for _ = 1, 100 do
    local value = predicate()
    if value then return value end
    rex.sleep(0.05)
  end
  error(message, 0)
end

local function socket(id)
  return state_home .. "/rex-sidebar/" .. id:match("^block:(.+)$") .. ".sock"
end

local function nvim(id, expression)
  local result = must(rex.exec({ "nvim", "--server", socket(id), "--remote-expr", expression }, { timeout = 1 }))
  if result.ok then return result.stdout end
end

local function opened(id, path, line)
  local location = nvim(id, [[json_encode([luaeval("vim.uv.fs_realpath(vim.fn.expand('%:p')) or ''"), line('.')])]])
  if not location then return end
  location = must(rex.json.decode(location))
  return location[1] == path and location[2] == line
end

local function float_job(id)
  local output = nvim(id, "getwininfo(win_getid())[0].terminal ? b:terminal_job_id : 0")
  local job = tonumber(output)
  if job and job > 0 then return job end
end

local function click(sid, pane, row)
  for _, gesture in ipairs({ "press", "release" }) do
    must(rex.call("block.event", {
      session_id = sid, block_id = pane,
      event = { type = "mouse", payload = { action = gesture, button = "left", x = 1, y = row } },
    }))
  end
end

local function browser_command(...)
  local result = must(rex.exec({ "terminal-browser", ... }, { timeout = 3 }))
  assert(result.ok, result.stderr)
  return result.stdout
end

local function browsers()
  return must(rex.json.decode(browser_command("ls", "--all", "--json"))).browsers
end

local function check_browser_sidebar(sid, tab)
  local names = {}
  for _, binding in ipairs(must(rex.call("client.keymap", { server_actions = "configured" })).bindings) do
    names[binding.keys[1]] = binding.action
  end
  local editor_toggle, browser_toggle = assert(names["cmd+e"]), assert(names["shift+cmd+b"])
  local pane = tab.block_ids[1]
  local id = action(editor_toggle, sid, pane).block_id
  local pid = eventually("Neovim did not start", function() return nvim(id, "getpid()") end)
  assert(panel(sid, tab.window_id).split.after.block_id == id)

  local browser = action(browser_toggle, sid, id).block_id
  local instance = eventually("terminal-browser did not register", function()
    local list = browsers()
    assert(#list <= 1)
    return list[1]
  end)
  local url = "data:text/html,<title>Rex sidebar fixture</title>"
  browser_command("new-tab", "--browser", instance.key, url)
  browser_command("new-tab", "--browser", instance.key, "about:blank")
  local fixture = eventually("terminal-browser did not load the fixture tab", function()
    local current = assert(browsers()[1])
    assert(current.key == instance.key)
    for _, page in ipairs(current.tabs) do
      if page.title == "Rex sidebar fixture" then return page end
    end
  end)

  local function browser_split(ratio)
    local split = panel(sid, tab.window_id).split
    assert(split.direction == "horizontal" and split.after.block_id == browser)
    assert(split.ratio == ratio and math.abs(split.after.rect[3] - (1 - ratio)) < 1e-12)
    return split.before
  end

  local function check_layout(browser_ratio)
    local editor = browser_split(browser_ratio).split
    assert(editor.direction == "horizontal" and editor.before.block_id == pane and editor.after.block_id == id)
    assert(editor.ratio == 0.68 and math.abs(editor.after.rect[3] - browser_ratio * (1 - 0.68)) < 1e-12)
  end

  local function resize(before, after, ratio)
    must(rex.session.resize_pane{
      session_id = sid, direction = "horizontal", before_block_id = before, after_block_id = after, ratio = ratio,
    })
  end
  resize(pane, id, 0.68)
  resize(id, browser, 0.61)
  for _ = 1, 2 do
    assert(action(editor_toggle, sid, browser).hidden == id and placement(sid, id) == "detached")
    assert(browser_split(0.61).block_id == pane)
    assert(action(editor_toggle, sid, pane).block_id == id)
    check_layout(0.61)
  end

  assert(action(editor_toggle, sid, pane).hidden == id)
  resize(pane, browser, 0.57)
  assert(action(editor_toggle, sid, pane).block_id == id)
  check_layout(0.57)
  assert(nvim(id, "getpid()") == pid)

  assert(action(editor_toggle, sid, pane).hidden == id)
  assert(action(browser_toggle, sid, pane).hidden == browser and panel(sid, tab.window_id).block_id == pane)
  assert(action(editor_toggle, sid, pane).block_id == id)
  assert(action(browser_toggle, sid, pane).block_id == browser)
  check_layout(0.57)

  assert(action(browser_toggle, sid, pane).hidden == browser)
  assert(action(editor_toggle, sid, pane).hidden == id and panel(sid, tab.window_id).block_id == pane)
  assert(action(browser_toggle, sid, pane).block_id == browser)
  assert(action(editor_toggle, sid, pane).block_id == id)
  check_layout(0.57)

  assert(action(editor_toggle, sid, browser).hidden == id)
  local sample = cwd .. "/sample.txt"
  assert(action("nvim_open", sid, browser, { path = sample, line = 3 }).block_id == id)
  check_layout(0.57)
  assert(opened(id, sample, 3))
  assert(action("leaf_diff_toggle", sid, browser).block_id == id)
  assert(float_job(id))
  action("leaf_diff_toggle", sid, id)

  assert(action(browser_toggle, sid, browser).hidden == browser and placement(sid, browser) == "detached")
  assert(panel(sid, tab.window_id).split.after.block_id == id)
  assert(action("rexdiff_toggle", sid, pane).block_id == id)
  assert(float_job(id))
  action("rexdiff_toggle", sid, id)
  local title = browser_command("action", "--browser", instance.key, "--tab", tostring(fixture.id), "--", "eval", "document.title")
  assert(title:find("Rex sidebar fixture", 1, true), "hidden browser is not controllable")
  browser_command("action", "--browser", instance.key, "done")
  assert(action(browser_toggle, sid, pane).block_id == browser)
  check_layout(0.57)
  local restored = assert(browsers()[1])
  assert(restored.pid == instance.pid and #restored.tabs == #instance.tabs + 2)

  assert(action(browser_toggle, sid, pane).hidden == browser)
  assert(action(editor_toggle, sid, pane).hidden == id)
  must(rex.session.close_window{ session_id = sid, window_id = tab.window_id })
  eventually("reaper did not close both detached sidebars", function()
    local entries = get_tab(sid, state_id(sid), tab.window_id)
    return not placement(sid, browser) and not placement(sid, id) and next(entries) == nil
  end)
end

local phase = rex.args.phase
if phase == "hide" then
  local sid, tabs = session("sidebar-e2e", { cat, cat, cat, cat })
  local tab = tabs[1]
  local pane = tab.block_ids[1]
  local id = action("nvim_toggle", sid, pane).block_id
  local pid = eventually("Neovim did not start", function() return nvim(id, "getpid()") end)
  must(rex.session.resize_pane{
    session_id = sid, direction = "horizontal", before_block_id = pane, after_block_id = id, ratio = 0.73,
  })
  local ratio = panel(sid, tab.window_id).split.ratio
  assert(math.abs(ratio - 0.73) < 0.00001)
  assert(action("nvim_toggle", sid, id).hidden == id)
  local root, focus = panel(sid, tab.window_id)
  assert(root.block_id == pane and focus == pane and placement(sid, id) == "detached")
  save({ sid = sid, tabs = tabs, editor = id, pid = pid, state = state_id(sid), ratio = ratio })
  return "sidebar: started, resized and hidden"
end

local saved = load_snapshot()
local sid, tab, id = saved.sid, saved.tabs[1], saved.editor
must(rex.call("session.attach", { session_id = sid }))
assert(state_id(sid) == saved.state)
local entry = assert(get_tab(sid, saved.state, tab.window_id).nvim)
assert(entry.block_id == id and entry.ratio == saved.ratio)
if phase == "restored" then
  assert(placement(sid, id) == "detached")
  local links = saved.links
  must(rex.call("session.attach", { session_id = links.sid }))
  assert(get_tab(links.sid, state_id(links.sid), links.wid).nvim.block_id == links.editor)
  return "sidebar: state block, editor ID and ratio persisted across restart"
end
assert(phase == "exercise")

local pane = tab.block_ids[1]
assert(action("nvim_toggle", sid, pane).block_id == id)
assert(nvim(id, "getpid()") == saved.pid, "show after reload should keep the running Neovim")
local root, focus = panel(sid, tab.window_id)
assert(root.split.after.block_id == id and root.split.ratio == saved.ratio and focus == id)

check_browser_sidebar(sid, saved.tabs[4])

local sample = cwd .. "/sample.txt"
local quoted = cwd .. "/it's second.txt"
local file = assert(io.open(quoted, "w"))
file:write("first\nsecond\nthird\nfourth\n")
file:close()
for _, name in ipairs({ "leaf_diff_toggle", "rexdiff_toggle" }) do
  local result = must(rex.exec(
    { "rex-sidebar", "+2", "it's second.txt" }, { cwd = cwd, env = { NVIM = socket(id) }, timeout = 2 }
  ))
  assert(result.ok and opened(id, quoted, 2), result.stderr)
  assert(action(name, sid, pane).block_id == id)
  local job = assert(float_job(id), name .. " did not focus a tool")
  assert(tonumber(nvim(id, "jobwait([" .. job .. "], 0)[0]")) == -1, name .. " exited")
  action(name, sid, id)
  assert(not float_job(id), name .. " did not hide its float")
  action(name, sid, id)
  assert(float_job(id) == job, name .. " did not reuse its running terminal")
  assert(nvim(id, "chansend(" .. job .. ", 'e')"))
  eventually(name .. " e did not open the diff file and hide the float", function()
    return not float_job(id) and nvim(id, "expand('%:t')") == "sample.txt"
  end)
end

local source = terminal{
  "/bin/sh", "-c",
  [[for url do printf '\033]8;;%s\033\\link\033]8;;\033\\\n' "$url"; done; exec /bin/cat]], "sh",
  "file://otherhost" .. sample, "file://localhost" .. sample .. "#L3", "it's second.txt:4",
  "file://" .. cwd .. "/it%27s%20second.txt#L2",
}
local destination, links = session("sidebar-links", { source, cat })
local link_pane = links[1].block_ids[1]
eventually("terminal did not render its links", function()
  local screen = must(rex.block(link_pane):format{ session_id = destination, trim = true })
  local _, count = screen.content:gsub("link", "")
  return count == 4
end)
click(destination, link_pane, 0)
rex.sleep(0.3)
assert(#blocks(destination) == 2, "non-local authority created a sidebar")
click(destination, link_pane, 1)
local link_editor = eventually("file://localhost hyperlink did not open", function()
  local layout = panel(destination, links[1].window_id)
  local editor = layout.split and layout.split.after.block_id
  if editor and opened(editor, sample, 3) then return editor end
end)
assert(action("nvim_toggle", destination, link_editor).hidden == link_editor)
click(destination, link_pane, 2)
eventually("relative hyperlink did not show the same editor", function() return opened(link_editor, quoted, 4) end)
click(destination, link_pane, 3)
eventually("percent-encoded file:// hyperlink did not open", function() return opened(link_editor, quoted, 2) end)
assert(panel(destination, links[1].window_id).split.after.block_id == link_editor)

local closing, moving = saved.tabs[2], saved.tabs[3]
local function hide(window)
  local block = window.block_ids[1]
  local editor = action("nvim_toggle", sid, block).block_id
  assert(action("nvim_toggle", sid, editor).hidden == editor)
  return editor
end
local closing_editor, moving_editor = hide(closing), hide(moving)
must(rex.session.close_window{ session_id = sid, window_id = closing.window_id })
must(rex.call("session.transfer_window", {
  session_id = sid, to_session_id = destination, window_id = moving.window_id,
}))
eventually("reaper did not close the orphan or clear its entry", function()
  return not placement(sid, closing_editor) and next(get_tab(sid, saved.state, closing.window_id)) == nil
end)
assert(placement(sid, moving_editor) == "detached")
assert(get_tab(sid, saved.state, moving.window_id).nvim.block_id == moving_editor)
must(rex.session.close_window{ session_id = destination, window_id = moving.window_id })
eventually("reaper did not clean up after the transferred tab closed", function()
  return not placement(sid, moving_editor) and next(get_tab(sid, saved.state, moving.window_id)) == nil
end)
assert(placement(destination, link_editor) == "placed")
assert(action("nvim_toggle", sid, id).hidden == id)
saved.links = { sid = destination, wid = links[1].window_id, editor = link_editor }
save(saved)
return "sidebar: independent columns, browser tabs, reaping, Leaf and rexdiff, hyperlinks and transfer cleanup passed"

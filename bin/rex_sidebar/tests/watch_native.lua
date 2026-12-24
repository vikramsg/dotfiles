-- Run against a disposable Rex server with this worktree's config and rex-sidebar on PATH.
local state = os.getenv("XDG_STATE_HOME") or os.getenv("HOME") .. "/.local/state"
local sessions = {}

local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

local function terminal(command, label, cwd)
  return rex.layout.block{
    flavor = "com.superlogical.terminal.shell", label = label,
    options = { command = command, shell = "none", login = false, cwd = cwd },
  }
end

local function session(label, layouts)
  local windows = {}
  for i, layout in ipairs(layouts) do windows[i] = { layout = layout } end
  local created = must(rex.call("session.create", { label = label, initial_windows = windows }))
  local id = created.session_id
  sessions[#sessions + 1] = id
  must(rex.call("session.attach", { session_id = id }))
  return id, created.initial_windows
end

local function detached(session_id, label)
  return must(rex.session.new_block{
    session_id = session_id, flavor = "com.superlogical.terminal.shell", label = label,
    options = { command = { "/bin/cat" }, shell = "none", login = false },
  }).block_id
end

local function hidden(session_id, window_id)
  return detached(session_id, "sidebar:nvim:" .. window_id .. " 0.73")
end

local function blocks(session_id)
  return must(rex.session.list_blocks{ session_id = session_id }).blocks or {}
end

local function alive(session_id, block_id)
  for _, block in ipairs(blocks(session_id)) do
    if block.block_id == block_id then return true end
  end
  return false
end

local function eventually(message, predicate)
  for _ = 1, 100 do
    local value = predicate()
    if value then return value end
    rex.sleep(0.1)
  end
  error(message, 0)
end

local function action(name, session_id, block_id)
  return must(rex.call("client.action", {
    action = name, session_id = session_id, block_id = block_id,
  })).result
end

local function click(session_id, block_id, row)
  for _, action in ipairs({ "press", "release" }) do
    must(rex.call("block.event", {
      session_id = session_id, block_id = block_id,
      event = {
        type = "mouse",
        payload = { action = action, button = "left", x = 1, y = row },
      },
    }))
  end
end

local function focused(session_id, window_id)
  local view = must(rex.session.view{ session_id = session_id })
  assert(view.active_window_id == window_id, "the clicked tab should be active")
  for _, window in ipairs(view.windows) do
    if window.window_id == window_id then return window.focused_block_id end
  end
end

local function root_split(session_id, window_id)
  for _, window in ipairs(must(rex.session.view{ session_id = session_id }).windows) do
    if window.window_id == window_id then
      for _, layer in ipairs(window.layers) do
        if layer.kind == "tiled" then return layer.layout.split end
      end
    end
  end
end

local function foreground(session_id, block_id)
  local process = must(rex.block.call("com.superlogical.terminal", "process", {
    session_id = session_id, block_id = block_id,
  }))
  return process.foreground
end

local function opened(block_id, path, line)
  local socket = state .. "/rex-sidebar/" .. block_id:match("^block:(.+)$") .. ".sock"
  local editor = must(rex.exec{
    "nvim", "--server", socket, "--remote-expr",
    "json_encode([expand('%:p'), line('.')])",
  })
  if not editor.ok then return false end
  local location = rex.json.decode(editor.stdout)
  return location and location[1] == path and location[2] == line
end

local scratch = must(rex.exec{ "mktemp", "-d" })
assert(scratch.ok, scratch.stderr)
local cwd = scratch.stdout:gsub("%s+$", "")
-- macOS's $TMPDIR may go through /var; match the path Neovim reports.
cwd = must(rex.exec({ "pwd", "-P" }, { cwd = cwd })).stdout:gsub("%s+$", "")
local first, second, third = cwd .. "/first file", cwd .. "/it's second", cwd .. "/third"

local ok, err = pcall(function()
  local cat = terminal({ "/bin/cat" })
  local a, tabs = session("watch-test-a", { cat, cat, cat })
  local b = session("watch-test-b", { cat })
  local dead = "window:00000000-0000-0000-0000-000000000000"
  local orphan_a, orphan_b = hidden(a, dead), hidden(b, dead)
  local closing = hidden(a, tabs[1].window_id)
  local staying = hidden(a, tabs[2].window_id)
  local moving = hidden(a, tabs[3].window_id)
  local unrelated = detached(b, "watch-test-detached")

  local watcher = action("sidebar_watch_ensure").session_id
  sessions[#sessions + 1] = watcher
  must(rex.call("session.attach", { session_id = watcher }))
  local watcher_block = assert(blocks(watcher)[1]).block_id
  assert(action("sidebar_watch_ensure").session_id == watcher, "ensure must reuse its session")
  assert(#blocks(watcher) == 1 and alive(watcher, watcher_block), "ensure must reuse the watcher block")

  eventually("the startup sweep should close orphans from both sessions", function()
    return not alive(a, orphan_a) and not alive(b, orphan_b)
  end)
  assert(alive(a, closing) and alive(a, staying) and alive(a, moving), "open tabs keep their Neovims")
  assert(alive(b, unrelated), "a detached non-sidebar block stays")

  must(rex.session.close_window{ session_id = a, window_id = tabs[1].window_id })
  eventually("closing a tab should reap its hidden Neovim", function() return not alive(a, closing) end)

  local moved_window = tabs[3].window_id
  must(rex.call("session.transfer_window", { session_id = a, window_id = moved_window, to_session_id = b }))
  rex.sleep(1.5)
  assert(alive(a, moving), "a transferred tab keeps its hidden Neovim")
  must(rex.session.close_window{ session_id = b, window_id = moved_window })
  eventually("closing the transferred tab should reap the block from its original session",
    function() return not alive(a, moving) end)
  assert(alive(a, staying) and alive(b, unrelated))

  for _, path in ipairs({ first, second, third }) do
    local file = assert(io.open(path, "w"))
    file:write("first\nsecond\nthird\nfourth\n")
    file:close()
  end
  local source = terminal({
    "/bin/sh", "-c",
    [[for url do printf '\033]8;;%s\033\\link\033]8;;\033\\\n' "$url"; done; exec /bin/cat]],
    "sh",
    "file://otherhost" .. third,
    "file://localhost" .. first:gsub(" ", "%%20") .. "#L2",
    "it's second:3",
    "file://" .. third .. "#L4",
  }, nil, cwd)
  local links, link_tabs = session("watch-test-links", { source, cat })
  local tab = link_tabs[1].window_id
  local pane = link_tabs[1].block_ids[1]
  eventually("the terminal should render the hyperlinks", function()
    local screen = must(rex.block.call("com.superlogical.terminal", "format", { block_id = pane,
      session_id = links, trim = true }))
    local _, count = screen.content:gsub("link", "")
    return count == 4
  end)
  click(links, pane, 0)
  rex.sleep(0.3)
  assert(#blocks(links) == 2, "a non-local authority must not open the local file")

  click(links, pane, 1)
  local editor = eventually("a click should start Neovim and open the file in the clicked tab", function()
    for _, block in ipairs(blocks(links)) do
      if block.window_id == tab and block.block_id ~= pane and opened(block.block_id, first, 2) then
        return block.block_id
      end
    end
  end)
  assert(focused(links, tab) == editor)
  eventually("the open command should leave no extra blocks", function() return #blocks(links) == 3 end)

  must(rex.session.resize_pane{
    session_id = links, direction = "horizontal", before_block_id = pane, after_block_id = editor, ratio = 0.73,
  })
  local ratio = root_split(links, tab).ratio
  assert(math.abs(ratio - 0.73) < 0.00001)
  assert(action("nvim_toggle", links, pane).hidden == editor)
  click(links, pane, 2)
  eventually("a relative link should open in the hidden editor", function() return opened(editor, second, 3) end)
  assert(focused(links, tab) == editor)
  local restored = root_split(links, tab)
  assert(restored.after.block_id == editor and math.abs(restored.ratio - ratio) < 0.00001)
  eventually("the hidden editor should be reused", function() return #blocks(links) == 3 end)

  must(rex.session.focus_block{ session_id = links, block_id = pane })
  click(links, pane, 3)
  eventually("a click should reuse the shown editor", function() return opened(editor, third, 4) end)
  assert(focused(links, tab) == editor)
  eventually("the shown editor should be reused", function() return #blocks(links) == 3 end)

  must(rex.call("block.close", { session_id = watcher, block_id = watcher_block }))
  local launching = must(rex.session.new_window{
    session_id = watcher, layout = terminal({ "/bin/zsh", "-fc", "read -r line" }, "sidebar:watch"),
  }).block_ids[1]
  eventually("the launcher fixture should be running", function()
    local process = foreground(watcher, launching)
    return process and process.argv0
  end)
  assert(action("sidebar_watch_ensure").session_id == watcher)
  assert(alive(watcher, launching), "ensure should not replace a shell still running the launch command")
  must(rex.call("block.close", { session_id = watcher, block_id = launching }))

  local program = must(rex.session.new_window{
    session_id = watcher, layout = terminal({ "/bin/cat" }, "sidebar:watch"),
  }).block_ids[1]
  eventually("the argumentless program fixture should be running", function()
    local process = foreground(watcher, program)
    return process and process.name == "cat"
  end)
  assert(action("sidebar_watch_ensure").session_id == watcher)
  assert(alive(watcher, program), "ensure should leave a non-shell program alone")
  must(rex.call("block.close", { session_id = watcher, block_id = program }))

  local shell = must(rex.session.new_window{
    session_id = watcher, layout = rex.layout.block{
      flavor = "com.superlogical.terminal.shell", label = "sidebar:watch", options = { login = false },
    },
  }).block_ids[1]
  eventually("the replacement fixture should be running an ordinary shell", function()
    local process = foreground(watcher, shell)
    return process and process.argv0
  end)
  assert(action("sidebar_watch_ensure").session_id == watcher)
  eventually("ensure should replace a restored shell and start the watcher again", function()
    local service = blocks(watcher)
    if #service ~= 1 or service[1].block_id == shell then return end
    local process = foreground(watcher, service[1].block_id)
    return process and process.name == "rex"
  end)
end)

for _, id in ipairs(sessions) do rex.call("session.destroy", { session_id = id }) end
for _, path in ipairs({ first, second, third, cwd }) do os.remove(path) end
if not ok then error(err, 0) end
return "watch: singleton, startup and cross-session reaping, file links, and sidebar width restoration passed"

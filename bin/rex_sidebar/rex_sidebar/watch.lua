-- Run by the sidebar:watch terminal on the Rex server that owns the sessions.
local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

local function sweep()
  local hidden, window_ids = {}, {}
  -- `do --all` subscribes to events; this also grants cross-session API access.
  local scope = must(rex.call("session.attach_all", { event_scope = "all" }))
  for _, session in ipairs(scope.sessions or {}) do
    local id = session.session_id
    local blocks, err = rex.session.list_blocks{ session_id = id }
    -- A session destroyed after attach_all has no blocks left to reap.
    if not blocks and not err:find("code=session_not_found", 1, true) then error(err, 0) end
    for _, block in ipairs(blocks and blocks.blocks or {}) do
      local label = block.label or ""
      local window_id = label:match("^sidebar:nvim:(window:[^:%s]+)$")
        or label:match("^sidebar:nvim:(window:[^:%s]+):")
      if window_id and block.placement == "detached" then
        hidden[#hidden + 1] = { session_id = id, block_id = block.block_id, window_id = window_id }
        window_ids[#window_ids + 1] = window_id
      end
    end
  end
  if #window_ids == 0 then return end

  local resolved = must(rex.call("target.resolve", { kinds = { "window" }, queries = window_ids }))
  local missing = {}
  for _, result in ipairs(resolved.results or {}) do
    if result.status == "not_found" then missing[result.query] = true end
  end
  for _, block in ipairs(hidden) do
    if missing[block.window_id] then
      local _, err = rex.call("block.close", { session_id = block.session_id, block_id = block.block_id })
      if err and not err:find("code=session_not_found", 1, true) and not err:find("code=not_found", 1, true) then
        error(err, 0)
      end
    end
  end
end

local pending
rex.on("window_closed", function()
  -- A transfer also emits window_closed. Wait out a burst so a later move
  -- gets the same grace period before the next server-wide sweep.
  if pending then pending:cancel() end
  pending = rex.after(1, function()
    pending = nil
    sweep()
  end)
end)

local function regular_file(path)
  return not path:find("%z") and must(rex.exec{ "/bin/test", "-f", path }).ok
end

local function decode_path(path)
  return (path:gsub("%%(%x%x)", function(hex) return string.char(tonumber(hex, 16)) end))
end

local function local_target(url, block_id)
  local file_uri = url:sub(1, 7):lower() == "file://"
  if file_uri then
    url = url:sub(8)
    if url:sub(1, 10):lower() == "localhost/" then url = url:sub(10) end
    if url:sub(1, 1) ~= "/" then return end
  end

  local path, line = url:match("^(.+)#L(%d+)$")
  if not path then
    path, line = url:match("^(.+):(%d+)$")
    -- Colons can be literal in a file URI. Prefer an existing file with that name.
    if line and file_uri then
      local literal = decode_path(url)
      if regular_file(literal) then return literal end
    end
  end
  path = path or url
  if not file_uri and path:match("^%a[%w+.-]*:") then return end
  if file_uri then path = decode_path(path) end
  if path == "" then return end
  if line then
    line = tonumber(line)
    if line < 1 or line == math.huge then return end
  end
  if path:sub(1, 1) ~= "/" then
    local process = rex.block.call("com.superlogical.terminal", "process", { block_id = block_id }) or {}
    local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
    if not cwd then return end
    path = cwd .. "/" .. path
  end
  if regular_file(path) then return path, line end
end

rex.on("terminal.url_clicked", function(ctx, ev)
  local path, line = local_target(ev.url, ctx.block_id)
  if not path then return end
  -- rex.invoke targets the watcher's own terminal on Rex 1.1.0-preview.1.
  must(rex.call("client.action", {
    action = "nvim_open", session_id = ctx.session_id, block_id = ctx.block_id,
    args = { path = path, line = line },
  }))
end)

sweep()

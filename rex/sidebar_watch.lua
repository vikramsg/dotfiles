local session_label = "sidebar-watch"
local block_label = "sidebar:watch"
local launch = {
  "/bin/sh", "-c",
  [=[exec /bin/zsh -lc 'PATH="${2:+$2:}$PATH" exec rex-sidebar watch -S "$1"' zsh "$REX_SERVER" "$REX_BIN_DIR"]=],
}

-- Resume the fixed launcher on the restored terminal's server. The running CLI
-- uses a relative script name so tool installation directories need not match.
rex.set("resume.trust.rex-sidebar-watch", {
  command = { "rex", "--autostart=false", "do", "--all", "./watch.lua", "rex_sidebar_watch=true" },
  flags = { ["-S"] = { "drop", values = 1 } },
  run = launch,
  detect = true,
})

local function must(result, err)
  if err then error(err, 0) end
  return result
end

local function layout()
  return rex.layout.block{
    flavor = "com.superlogical.terminal.shell", label = block_label,
    options = {
      command = launch, shell = "none",
      -- On macOS /usr/bin/login would obscure the foreground Rex CLI from detection.
      login = false, exit = { quick_exit_threshold_ms = 0 },
    },
  }
end

local function is_login_shell(process)
  local shells = io.open("/etc/shells", "r")
  if not shells then return false end
  local found = false
  for path in shells:lines() do
    if path == process.invoked_path or path == process.path then
      found = true
      break
    end
  end
  shells:close()
  return found
end

local function restored_shell(session_id, block_id)
  local process = rex.block.call("com.superlogical.terminal", "process", {
    session_id = session_id, block_id = block_id,
  })
  local foreground = process and process.foreground
  if not foreground or not process.child or foreground.pid ~= process.child.pid
    or not foreground.argv0 or not is_login_shell(foreground) then return false end
  -- Rex exposes argv[0] but not the remaining words. A restored shell has no
  -- arguments; the managed launcher has arguments even while its login files run.
  local command = must(rex.exec{ "/bin/ps", "-ww", "-p", tostring(foreground.pid), "-o", "args=" })
  return command.ok and command.stdout:gsub("\n$", "") == foreground.argv0
end

local function ensure_tab(id)
  local view = must(rex.call("session.attach", { session_id = id })).view
  for _, window in ipairs(view.windows or {}) do
    for _, layer in ipairs(window.layers or {}) do
      for _, block in ipairs(layer.blocks or {}) do
        if block.label == block_label then
          if not restored_shell(id, block.block_id) then return end
          local _, err = rex.call("block.close", { session_id = id, block_id = block.block_id })
          -- Another ensure may have closed the same shell.
          if err and not err:find("code=not_found", 1, true) then error(err, 0) end
          return ensure_tab(id)
        end
      end
    end
  end
  must(rex.session.new_window{
    session_id = id, window_label = block_label, layout = layout(),
    idempotency_key = session_label .. ":" .. id .. ":" .. view.revision,
  })
end

local function create_session()
  local key = session_label
  while true do
    local created = must(rex.call("session.create", {
      label = session_label, idempotency_key = key,
      initial_windows = { { window_label = block_label, layout = layout() } },
    }))
    local id = created.session_id
    local resolved = must(rex.call("target.resolve", { kinds = { "session" }, queries = { id } }))
    if resolved.results[1].status == "resolved" then return id end
    -- Rex can replay a successful create even after that session was destroyed.
    key = session_label .. ":" .. id
  end
end

rex.action{
  name = "sidebar_watch_ensure",
  title = "Ensure Sidebar Watcher",
  category = "Sidebar",
  run = function()
    for _, session in ipairs(must(rex.call("session.list")).sessions or {}) do
      if session.label == session_label then
        ensure_tab(session.session_id)
        return { session_id = session.session_id }
      end
    end
    return { session_id = create_session() }
  end,
}

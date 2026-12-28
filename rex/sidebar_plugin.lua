local sidebar = require("sidebar")
local M = {}

local function must(result, err)
  if err then error(err, 0) end
  return result
end

local function tab_entries(tab)
  if not tab then return {} end
  if tab.block_id then return { nvim = tab } end
  return tab
end

rex.block_type{
  name = sidebar.state_flavor,
  title = "Sidebar State",
  methods = {
    get_tab = {
      args = { window_id = "string" },
      run = function(self, args)
        return { entries = tab_entries((self.state.tabs or {})[args.window_id]) }
      end,
    },
    set_tab = {
      args = { window_id = "string", kind = "string", block_id = "string", hidden = "boolean?",
        ratio = "number?", columns = "object?" },
      run = function(self, args)
        self.state.tabs = self.state.tabs or {}
        local entries = tab_entries(self.state.tabs[args.window_id])
        entries[args.kind] = { block_id = args.block_id, hidden = args.hidden, ratio = args.ratio, columns = args.columns }
        self.state.tabs[args.window_id] = entries
        return {}
      end,
    },
    clear_tab = {
      args = { window_id = "string" },
      run = function(self, args)
        if self.state.tabs then self.state.tabs[args.window_id] = nil end
        return {}
      end,
    },
    list_tabs = {
      args = {},
      run = function(self)
        return { tabs = self.state.tabs or {} }
      end,
    },
  },
}

function M.plan_reap(tabs, blocks, resolutions)
  local detached = {}
  for _, block in ipairs(blocks) do
    if block.placement == "detached" then detached[block.block_id] = true end
  end
  local orphans = {}
  for _, resolution in ipairs(resolutions) do
    if resolution.status == "not_found" then
      local window_id = resolution.query
      local close = {}
      for _, entry in pairs(tab_entries(tabs[window_id])) do
        if sidebar.was_hidden(entry) and detached[entry.block_id] then close[#close + 1] = entry.block_id end
      end
      orphans[#orphans + 1] = { window_id = window_id, close = close }
    end
  end
  return orphans
end

local function reap_session(session_id)
  local blocks, err = rex.session.list_blocks{ session_id = session_id }
  if err and err:find("code=session_not_found", 1, true) then return end
  blocks = must(blocks, err).blocks or {}
  local state_id = sidebar.state_block(blocks)
  if not state_id then return end
  local state = rex.block(state_id)
  local tabs = must(state:list_tabs{ session_id = session_id }).tabs
  local queries = {}
  for window_id in pairs(tabs) do queries[#queries + 1] = window_id end
  if #queries == 0 then return end
  local resolved = must(rex.call("target.resolve", { kinds = { "window" }, queries = queries }))
  for _, orphan in ipairs(M.plan_reap(tabs, blocks, resolved.results)) do
    for _, id in ipairs(orphan.close) do must(rex.block(id):close{ session_id = session_id }) end
    must(state:clear_tab{ session_id = session_id, window_id = orphan.window_id })
  end
end

local close_generation = 0
rex.on("window_closed", function()
  -- Transfers emit window_closed before the window arrives in its destination.
  close_generation = close_generation + 1
  local generation = close_generation
  rex.after(1, function()
    if generation ~= close_generation then return end
    for _, session in ipairs(must(rex.call("session.list")).sessions or {}) do
      reap_session(session.session_id)
    end
  end)
end)

local function decode_path(path)
  return (path:gsub("%%(%x%x)", function(hex) return string.char(tonumber(hex, 16)) end))
end

function M.parse_local_url(url)
  local file_uri = url:sub(1, 7):lower() == "file://"
  if file_uri then
    url = url:sub(8)
    if url:sub(1, 10):lower() == "localhost/" then url = url:sub(10) end
    if url:sub(1, 1) ~= "/" then return end
  end

  local path, line = url:match("^(.+)#L(%d+)$")
  local targets = {}
  if not path then
    path, line = url:match("^(.+):(%d+)$")
    -- A colon in a file URI can be part of the filename.
    if line and file_uri then targets[1] = { path = decode_path(url) } end
  end
  path = path or url
  if not file_uri and path:match("^%a[%w+.-]*:") then return end
  if file_uri then path = decode_path(path) end
  if path == "" or path:find("%z") then return end
  line = tonumber(line)
  if not line or (line >= 1 and line < math.huge) then
    targets[#targets + 1] = { path = path, line = line }
  end
  if #targets > 0 then return targets end
end

local function resolve_path(ctx, path)
  if path:sub(1, 1) == "/" then return path end
  local process = rex.block(ctx.block_id):process{ session_id = ctx.session_id } or {}
  local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
  if cwd then return cwd .. "/" .. path end
end

local function find_file(ctx, targets)
  for _, target in ipairs(targets) do
    local path = resolve_path(ctx, target.path)
    local stat = path and rex.fs.stat(path)
    if stat and stat.kind == "file" then return { path = path, line = target.line } end
  end
end

rex.on("terminal.url_clicked", function(ctx, ev)
  local targets = M.parse_local_url(ev.url)
  if not targets then return end
  local file = find_file(ctx, targets)
  if not file then return end
  must(rex.call("client.action", {
    action = "nvim_open", session_id = ctx.session_id, block_id = ctx.block_id,
    args = file,
  }))
end)

return M

-- Closes this session's hidden sidebar Neovims, detached `sidebar:nvim:<window_id>` blocks,
-- whose tab is in no session: once at start, then after a tab closes. A visible Neovim
-- closes with its tab. `rex-sidebar reap` runs this as `rex do -s <session>`, so it stops
-- when the session is destroyed.

local function must(res, err)
  if err ~= nil then error(err, 0) end
  return res
end

-- The IDs in window_ids that are a tab in some session; a tab moved to another session
-- keeps its ID. target.resolve, unlike session.view, needs no attach to the session.
local function existing(window_ids)
  local found = {}
  if #window_ids == 0 then return found end
  for _, session in ipairs(must(rex.call("session.list")).sessions or {}) do
    local resolved = must(rex.call("target.resolve", {
      kinds = { "window" }, queries = window_ids, scope = { session = session.session_id },
    }))
    for _, result in ipairs(resolved.results or {}) do
      if result.status == "resolved" then found[result.target.window_id] = true end
    end
  end
  return found
end

local function sweep()
  local hidden, window_ids = {}, {}
  for _, block in ipairs(must(rex.session.list_blocks{ session_id = rex.session_id }).blocks or {}) do
    local window_id = (block.label or ""):match("^sidebar:nvim:(window:%S+)$")
    if window_id and block.placement == "detached" then
      hidden[#hidden + 1] = { block_id = block.block_id, window_id = window_id }
      window_ids[#window_ids + 1] = window_id
    end
  end
  local open = existing(window_ids)
  for _, block in ipairs(hidden) do
    if not open[block.window_id] then
      must(rex.call("block.close", { session_id = rex.session_id, block_id = block.block_id }))
    end
  end
end

sweep()

rex.on("window_closed", function(_, ev)
  -- A tab moved with transfer_window also closes here. It has shown up in its new session
  -- before this handler ran in most checks, but one run in six of an earlier test lost
  -- that race, so a tab found nowhere is looked for again 1 s later before its Neovim closes.
  if not existing({ ev.window_id })[ev.window_id] then rex.after(1, sweep) end
end)

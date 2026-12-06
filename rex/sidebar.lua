-- A full-height column on the right of each tab, beside the tab's whole tiled
-- tree, shared by the apps in sidebar_apps.lua. It shows one app at a time. A
-- hidden app's block is detached, so its program keeps running, and showing
-- the app again puts the same block back.
--
-- Exact sidebar:<app>:<window_id> labels name an owner. After rexdiff renames
-- its block to "rexdiff", its launch argv0 carries the original owner instead.
-- A recovery label overrides that argv0. Each run reads Rex afresh, including
-- detached processes, so ownership survives config reloads. Placed blocks
-- outside their owner's right slot are left user-controlled.
--
-- Returns a function that defines a toggle action for each app it is given,
-- and the "sidebar_recover" action.
return function(apps)
  local TERM = "com.superlogical.terminal"
  -- The left tree's share when a column opens: rexdiff's split ratio.
  local RATIO = 0.45
  -- Lua state, kept between runs only if Rex runs a config's actions in one
  -- Lua state, which its docs don't say. A reload clears both.
  -- origins: window_id -> the tab's last left block an action ran from.
  -- running: session_id -> true while a sidebar change in it runs.
  local origins, running = {}, {}

  local function must(res, err)
    if err ~= nil then error(err, 0) end
    return res
  end

  local function label_for(app, window_id)
    return "sidebar:" .. app .. ":" .. window_id
  end

  -- The owner a label names, or nil for a block that isn't the sidebar's.
  local function owner_of(label)
    local app, window_id = (label or ""):match("^sidebar:([%w_]+):(window:%S+)$")
    if app then return { app = app, window_id = window_id } end
  end

  local function rexdiff_owner_of(process)
    local candidates = { process.foreground or {}, process.child or {} }
    for _, ancestor in ipairs(process.ancestors or {}) do candidates[#candidates + 1] = ancestor end
    for _, candidate in ipairs(candidates) do
      local owner = owner_of(candidate.argv0)
      if owner and owner.app == "rexdiff" then return owner end
    end
  end

  local function block_owner(block)
    local owner = owner_of(block.label)
    if owner then return owner end
    -- The generic label only narrows the lookup; it never proves ownership.
    if block.label == "rexdiff" and block.creator_name == TERM then
      local process = must(rex.block.call(TERM, "process", { block_id = block.block_id }))
      return rexdiff_owner_of(process)
    end
  end

  local function right_slot(root)
    if not root then return nil end
    local split = root.split
    return split and split.direction == "horizontal" and split.after.block_id or root.block_id
  end

  local function close(session_id, block_id)
    must(rex.call("block.close", { session_id = session_id, block_id = block_id }))
  end

  -- The session as the sidebar sees it, around the tab of ctx's block:
  --   window_id, root (its tiled layout), root_id, in_tab (block IDs placed in it)
  --   instances: app -> the block that app's key shows or hides in this tab
  --   occupant: the block ID in the column, or nil
  --   strays: detached sidebar blocks no key reaches, with their tab's label or nil
  local function read(ctx)
    local view = must(rex.session.view{})
    local window
    local tab_labels, slots = {}, {}
    for _, w in ipairs(view.windows or {}) do
      tab_labels[w.window_id] = w.label or ""
      for _, layer in ipairs(w.layers or {}) do
        if layer.kind == "tiled" then slots[w.window_id] = right_slot(layer.layout) end
        for _, block in ipairs(layer.blocks or {}) do
          if block.block_id == ctx.block_id then window = w end
        end
      end
    end
    if not window then error("Focus a pane in a tab first.", 0) end
    local tab = { window_id = window.window_id, in_tab = {}, instances = {}, strays = {} }
    for _, layer in ipairs(window.layers or {}) do
      if layer.kind == "tiled" then tab.root = layer.layout end
      for _, block in ipairs(layer.blocks or {}) do tab.in_tab[block.block_id] = true end
    end
    if not tab.root then error("This tab has no tiled panes.", 0) end
    tab.root_id = tab.root.split and tab.root.split.split_id or tab.root.block_id

    -- Per tab and app, a block placed in its owner's right slot wins, else the lowest
    -- detached ID: list_blocks sorts by ID. Other detached sidebar blocks are
    -- strays; panes moved outside their owner's right slot are left alone.
    local picked, owned = {}, {}
    for _, block in ipairs(must(rex.session.list_blocks{}).blocks or {}) do
      local owner = block_owner(block)
      if owner and (block.placement ~= "placed"
        or (block.window_id == owner.window_id and slots[owner.window_id] == block.block_id)) then
        owned[#owned + 1] = { block = block, owner = owner }
        picked[owner.window_id] = picked[owner.window_id] or {}
        local current = picked[owner.window_id][owner.app]
        if not current or (current.placement ~= "placed" and block.placement == "placed") then
          picked[owner.window_id][owner.app] = block
        end
      end
    end
    tab.instances = picked[tab.window_id] or {}
    tab.owned = {}
    for _, entry in ipairs(owned) do
      local block, owner = entry.block, entry.owner
      if owner.window_id == tab.window_id then tab.owned[block.block_id] = true end
      local reachable = tab_labels[owner.window_id] and picked[owner.window_id][owner.app] == block
      if not reachable and block.placement ~= "placed" then
        tab.strays[#tab.strays + 1] = {
          block_id = block.block_id, app = owner.app, tab_label = tab_labels[owner.window_id],
          window_id = owner.window_id, label = block.label,
        }
      end
    end

    -- After the user closes every left pane, the app is the whole tree.
    local right = slots[tab.window_id]
    if right and tab.owned[right] then tab.occupant = right end
    return tab
  end

  -- The tab's last left block, updated from ctx when ctx's block is one.
  local function origin_of(tab, ctx)
    if not tab.owned[ctx.block_id] then origins[tab.window_id] = ctx.block_id end
    local origin = origins[tab.window_id]
    if origin and tab.in_tab[origin] and not tab.owned[origin] then return origin end
    origins[tab.window_id] = nil
  end

  -- Runs change unless another sidebar change in the session is running.
  local function exclusive(ctx, change)
    if running[ctx.session_id] then return { busy = true } end
    running[ctx.session_id] = true
    local ok, result = pcall(change)
    running[ctx.session_id] = nil
    if not ok then error(result, 0) end
    return result
  end

  -- Puts a detached block in the column, in place of the occupant if there is one.
  local function show(ctx, tab, block_id)
    if tab.occupant then
      must(rex.session.move_block{
        block_id = block_id, anchor_block_id = tab.occupant, direction = "horizontal", side = "after",
      })
      must(rex.session.detach_block{ block_id = tab.occupant })
    else
      -- move_block takes only a block as anchor, so a full-height block
      -- holds the column while the app moves in beside it.
      local placeholder = must(rex.session.new_split{
        anchor_id = tab.root_id, direction = "horizontal", side = "after", ratio = RATIO,
        layout = rex.layout.block{
          flavor = TERM .. ".shell", label = "sidebar",
          options = { command = { "/bin/cat" }, shell = "none" },
        },
      }).block_ids[1]
      local ok, err = pcall(function()
        must(rex.session.move_block{
          block_id = block_id, anchor_block_id = placeholder, direction = "horizontal", side = "after",
        })
      end)
      close(ctx.session_id, placeholder)
      if not ok then error(err, 0) end
    end
    must(rex.session.focus_block{ block_id = block_id })
    return { block_id = block_id }
  end

  local function start(ctx, tab, app, origin)
    if not origin then error("Focus a pane on the left first, then press the key again.", 0) end
    local process = must(rex.block.call(TERM, "process", { block_id = origin }))
    local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
    if app.check then app.check(ctx, cwd) end
    local owner_label = label_for(app.app, tab.window_id)
    local layout = rex.layout.block{
      flavor = TERM .. ".shell",
      label = owner_label,
      options = { command = app.command(origin, owner_label), cwd = cwd },
    }
    local created = must(rex.session.new_split{
      anchor_id = tab.occupant or tab.root_id, direction = "horizontal", side = "after",
      ratio = (not tab.occupant) and RATIO or nil, focus = true, layout = layout,
    })
    if tab.occupant then must(rex.session.detach_block{ block_id = tab.occupant }) end
    return { block_id = created.block_ids[1] }
  end

  local function hide(tab, block, origin)
    if tab.root.block_id == block.block_id then
      error("The sidebar app is this tab's only pane; quit it instead.", 0)
    end
    must(rex.session.detach_block{ block_id = block.block_id })
    if origin then must(rex.session.focus_block{ block_id = origin }) end
    return { hidden = block.block_id }
  end

  for _, app in ipairs(apps) do
    rex.action{
      name = app.name,
      title = app.title,
      description = app.description,
      category = "Sidebar",
      run = function(ctx)
        return exclusive(ctx, function()
          local tab = read(ctx)
          local origin = origin_of(tab, ctx)
          local block = tab.instances[app.app]
          if not block then return start(ctx, tab, app, origin) end
          if block.placement == "placed" then return hide(tab, block, origin) end
          return show(ctx, tab, block.block_id)
        end)
      end,
    }
  end

  rex.action{
    name = "sidebar_recover",
    title = "Recover Sidebar App",
    description = "Show a hidden sidebar app that no key reaches, such as one from a closed tab",
    category = "Sidebar",
    run = function(ctx)
      local items = {}
      for _, stray in ipairs(read(ctx).strays) do
        local process = rex.block.call(TERM, "process", { block_id = stray.block_id }) or {}
        local title = rex.block.call(TERM, "title", { block_id = stray.block_id }) or {}
        items[#items + 1] = {
          id = stray.block_id,
          title = stray.app .. (title.title and title.title ~= "" and (": " .. title.title) or ""),
          subtitle = (process.foreground or process.child or {}).cwd,
          detail = stray.tab_label and ("tab " .. stray.tab_label) or "closed tab",
        }
      end
      if #items == 0 then error("No hidden sidebar app needs recovering.", 0) end
      local chosen = rex.ui.pick{ title = "Recover Sidebar App", items = items }
      if not chosen then return nil end
      return exclusive(ctx, function()
        local tab = read(ctx)
        for _, stray in ipairs(tab.strays) do
          if stray.block_id == chosen then
            if tab.instances[stray.app] then
              error("This tab already has " .. stray.app .. "; quit it first, then recover.", 0)
            end
            -- An original launch label can still be overwritten by startup.
            -- A different exact label is a completed recovery and wins over argv0.
            local recovery_label = label_for(stray.app, tab.window_id)
            if stray.app == "rexdiff" then
              local process = must(rex.block.call(TERM, "process", { block_id = stray.block_id }))
              local launch_owner = rexdiff_owner_of(process)
              if stray.label ~= "rexdiff"
                and (not launch_owner or launch_owner.window_id == stray.window_id) then
                error("Wait for rexdiff's startup rename before recovering it.", 0)
              end
              -- Returning to the launch tab uses argv0; its exact label would
              -- be indistinguishable from an unfinished startup on a later recovery.
              if launch_owner and launch_owner.window_id == tab.window_id then recovery_label = "rexdiff" end
            end
            must(rex.session.set_block_label{
              block_id = stray.block_id, label = recovery_label,
            })
            return show(ctx, tab, stray.block_id)
          end
        end
        error("That app is no longer hidden or has exited.", 0)
      end)
    end,
  }
end

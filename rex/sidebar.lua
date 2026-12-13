-- A full-height column on the right of each tab, beside the tab's whole tiled
-- tree, shared by the apps in sidebar_apps.lua. It shows one app at a time. A
-- hidden app's block sits alone in a minimized floating layer of its own tab:
-- its program keeps running, and it closes when the tab closes. Showing the app
-- again moves the same block back into the column.
--
-- Exact sidebar:<app>:<window_id> labels name an owner. An app's block in its
-- tab's right slot is shown; one alone in a floating layer of that tab, minimized
-- or restored by the user, is hidden and its key moves it back. Each run reads
-- Rex afresh, so ownership survives config reloads. A labelled block anywhere
-- else, such as in the left tree or another tab, is left user-controlled.
--
-- Returns a function that defines a toggle action for each app it is given,
-- and an open action for each app with `open`.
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

  local function right_slot(root)
    if not root then return nil end
    local split = root.split
    return split and split.direction == "horizontal" and split.after.block_id or root.block_id
  end

  local function close(session_id, block_id)
    must(rex.call("block.close", { session_id = session_id, block_id = block_id }))
  end

  -- The tab of ctx's block as the sidebar sees it:
  --   window_id, root (its tiled layout), root_id, in_tab (block IDs placed in it)
  --   instances: app -> { block_id, shown }, the block that app's key shows or hides
  --   owned: the instances' block IDs
  --   occupant: the block ID in the column, or nil
  local function read(ctx)
    local window
    for _, w in ipairs(must(rex.session.view{}).windows or {}) do
      for _, layer in ipairs(w.layers or {}) do
        for _, block in ipairs(layer.blocks or {}) do
          if block.block_id == ctx.block_id then window = w end
        end
      end
    end
    if not window then error("Focus a pane in a tab first.", 0) end
    local tab = { window_id = window.window_id, in_tab = {}, instances = {}, owned = {} }
    for _, layer in ipairs(window.layers or {}) do
      if layer.kind == "tiled" then tab.root = layer.layout end
      for _, block in ipairs(layer.blocks or {}) do tab.in_tab[block.block_id] = true end
    end
    if not tab.root then error("This tab has no tiled panes.", 0) end
    tab.root_id = tab.root.split and tab.root.split.split_id or tab.root.block_id

    -- Per app, its block in the right slot wins, else the first one alone in a floating layer.
    local right = right_slot(tab.root)
    for _, layer in ipairs(window.layers or {}) do
      local blocks = layer.blocks or {}
      for _, block in ipairs(blocks) do
        local owner = owner_of(block.label)
        local shown = layer.kind == "tiled" and block.block_id == right
        local hidden = layer.kind ~= "tiled" and #blocks == 1
        if owner and owner.window_id == tab.window_id and (shown or hidden) then
          local current = tab.instances[owner.app]
          if not current or (shown and not current.shown) then
            tab.instances[owner.app] = { block_id = block.block_id, shown = shown }
          end
          if shown then tab.occupant = block.block_id end
        end
      end
    end
    for _, instance in pairs(tab.instances) do tab.owned[instance.block_id] = true end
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

  -- Moves a block of the tiled layout into a minimized floating layer of its tab, placed
  -- where the column is. Rex refuses to minimize a tab's last visible pane, after which
  -- the block would be left floating, so callers keep another pane visible.
  local function minimize(block_id)
    local layer = must(rex.session.float_block{
      block_id = block_id, bounds = { RATIO, 0, 1 - RATIO, 1 },
    }).layer_id
    must(rex.session.set_layer_state{ layer_id = layer, state = "minimized" })
  end

  -- Puts a hidden block in the column, in place of the occupant if there is one.
  local function show(ctx, tab, block_id)
    if tab.occupant then
      must(rex.session.move_block{
        block_id = block_id, anchor_block_id = tab.occupant, direction = "horizontal", side = "after",
      })
      minimize(tab.occupant)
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

  -- Starts the app in the column; `file` is passed to its command, for an open action.
  local function start(ctx, tab, app, origin, file)
    if not origin then error("Focus a pane on the left first, then press the key again.", 0) end
    local process = must(rex.block.call(TERM, "process", { block_id = origin }))
    local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
    if app.check then app.check(ctx, cwd) end
    local owner_label = label_for(app.app, tab.window_id)
    local layout = rex.layout.block{
      flavor = TERM .. ".shell",
      label = owner_label,
      options = { command = app.command(file), cwd = cwd },
    }
    local created = must(rex.session.new_split{
      anchor_id = tab.occupant or tab.root_id, direction = "horizontal", side = "after",
      ratio = (not tab.occupant) and RATIO or nil, focus = true, layout = layout,
    })
    if tab.occupant then minimize(tab.occupant) end
    return { block_id = created.block_ids[1] }
  end

  local function hide(tab, block_id, origin)
    if tab.root.block_id == block_id then
      error("The sidebar app is this tab's only pane; quit it instead.", 0)
    end
    minimize(block_id)
    if origin then must(rex.session.focus_block{ block_id = origin }) end
    return { hidden = block_id }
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
          if block.shown then return hide(tab, block.block_id, origin) end
          return show(ctx, tab, block.block_id)
        end)
      end,
    }
    -- Opens a file in the tab of ctx's block, such as a review app in its column: in the
    -- tab's running instance, then shown and focused, or in a new one. A failed open
    -- leaves the layout as it was.
    if app.open then
      rex.action{
        name = app.open.name,
        title = app.open.title,
        description = app.open.description,
        category = "Sidebar",
        args = { path = "string", line = "integer" },
        run = function(ctx, args)
          local file = { path = args.path, line = args.line }
          return exclusive(ctx, function()
            local tab = read(ctx)
            local block = tab.instances[app.app]
            -- Without a known left pane, as after a reload, the app starts where ctx's block is.
            if not block then return start(ctx, tab, app, origin_of(tab, ctx) or ctx.block_id, file) end
            app.open.run(block.block_id, file)
            if not block.shown then return show(ctx, tab, block.block_id) end
            must(rex.session.focus_block{ block_id = block.block_id })
            return { block_id = block.block_id }
          end)
        end,
      }
    end
  end
end

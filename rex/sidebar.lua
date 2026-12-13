-- A full-height column on the right of each tab, beside the tab's whole tiled
-- tree, shared by the apps in sidebar_apps.lua. It shows one app at a time. A
-- hidden app's block is detached, so its program keeps running, and showing
-- the app again puts the same block back.
--
-- Exact sidebar:<app>:<window_id> labels name an owner. Each run reads Rex
-- afresh, including detached blocks, so ownership survives config reloads.
-- Placed blocks outside their owner's right slot are left user-controlled.
--
-- A detached block isn't in any tab, so closing the tab doesn't close it. Every
-- run makes sure the tab has a watcher, sidebar_watch.lua run by `rex do`, which
-- closes the tab's labelled blocks when the tab closes.
--
-- Returns a function that defines a toggle action for each app it is given,
-- and an open action for each app with `open`.
local owning_endpoint = require("owning_endpoint")

-- The watcher script, next to this file.
local WATCHER = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/") .. "/sidebar_watch.lua"

-- Config Lua runs in Rex.app's server, whose PATH lacks rex: Rex puts rex on PATH only in
-- terminals, through REX_BIN_DIR, and no API reports the server's own executable. Rex.app
-- installs it here, on the Mac, where the app runs every action.
local REX = (os.getenv("HOME") or "")
  .. "/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"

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
  --   instances: app -> the block that app's key shows or hides in this tab
  --   owned: block IDs of this tab's sidebar blocks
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

    -- Per app, this tab's block placed in its right slot wins, else the lowest
    -- detached ID: list_blocks sorts by ID. Panes moved elsewhere are left alone.
    local right = right_slot(tab.root)
    for _, block in ipairs(must(rex.session.list_blocks{}).blocks or {}) do
      local owner = owner_of(block.label)
      if owner and owner.window_id == tab.window_id
        and (block.placement ~= "placed" or block.block_id == right) then
        tab.owned[block.block_id] = true
        local current = tab.instances[owner.app]
        if not current or (current.placement ~= "placed" and block.placement == "placed") then
          tab.instances[owner.app] = block
        end
      end
    end

    -- After the user closes every left pane, the app is the whole tree.
    if right and tab.owned[right] then tab.occupant = right end
    return tab
  end

  -- Starts the tab's watcher unless a client labelled for this tab already runs. Two
  -- presses before the first watcher labels itself start two, which close the same blocks.
  local function watch(ctx, window_id)
    local label = "sidebar-watch:" .. window_id
    for _, client in ipairs(must(rex.call("client.list", {})).clients or {}) do
      if (client.info or {}).label == label then return end
    end
    -- The watcher runs where this action runs, on the Mac for a session on another host.
    local _, err = rex.exec.start({
      REX, "--autostart=false", "-S", ctx.server or owning_endpoint(), "do", WATCHER,
      "-s", ctx.session_id, "window=" .. window_id,
    }, { detach = true, stdout = false, stderr = false })
    if err ~= nil then error("Can't start the sidebar's tab watcher: " .. err, 0) end
  end

  -- The tab's last left block, updated from ctx when ctx's block is one.
  local function origin_of(tab, ctx)
    if not tab.owned[ctx.block_id] then origins[tab.window_id] = ctx.block_id end
    local origin = origins[tab.window_id]
    if origin and tab.in_tab[origin] and not tab.owned[origin] then return origin end
    origins[tab.window_id] = nil
  end

  -- Runs change on the tab of ctx's block, once it has a watcher, unless another
  -- sidebar change in the session is running.
  local function exclusive(ctx, change)
    if running[ctx.session_id] then return { busy = true } end
    running[ctx.session_id] = true
    local ok, result = pcall(function()
      local tab = read(ctx)
      watch(ctx, tab.window_id)
      return change(tab)
    end)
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

  -- Starts the app in the column; `file` is passed to its command, for an open action.
  local function start(ctx, tab, app, origin, file)
    if not origin then error("Focus a pane on the left first, then press the key again.", 0) end
    local process = must(rex.block.call(TERM, "process", { block_id = origin }))
    local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
    if app.check then app.check(ctx, cwd) end
    local layout = rex.layout.block{
      flavor = TERM .. ".shell",
      label = label_for(app.app, tab.window_id),
      options = { command = app.command(file), cwd = cwd },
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
        return exclusive(ctx, function(tab)
          local origin = origin_of(tab, ctx)
          local block = tab.instances[app.app]
          if not block then return start(ctx, tab, app, origin) end
          if block.placement == "placed" then return hide(tab, block, origin) end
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
          return exclusive(ctx, function(tab)
            local block = tab.instances[app.app]
            -- Without a known left pane, as after a reload, the app starts where ctx's block is.
            if not block then return start(ctx, tab, app, origin_of(tab, ctx) or ctx.block_id, file) end
            app.open.run(block.block_id, file)
            if block.placement ~= "placed" then return show(ctx, tab, block.block_id) end
            must(rex.session.focus_block{ block_id = block.block_id })
            return { block_id = block.block_id }
          end)
        end,
      }
    end
  end
end

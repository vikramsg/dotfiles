-- Keyboard shortcuts. Every shortcut is a single chord; there is no prefix key.
-- Most are Rex's own defaults, bound here so they stay if those defaults change.
-- Rex's other defaults, such as Cmd+W to close and Cmd+D to split right, also work.
--
-- Panes
--   Shift+Cmd+Left/Down/Up/Right       split in that direction
--   Alt+Cmd+Left/Down/Up/Right         focus the pane in that direction
--   Alt+Shift+Cmd+Left/Down/Up/Right   move the pane in that direction
--   Alt+Cmd+H/J/K/L                    resize left / down / up / right
--   Cmd+[                              focus the previous pane
--   Shift+Cmd+Enter                    zoom or unzoom the pane
--   Alt+Cmd+=                          balance splits
--   Ctrl+Cmd+T                         new floating pane
--   Shift+Cmd+G                        open Ziggity in a floating pane, in the pane's directory;
--                                      quitting it returns focus to that pane
--                                      (replaces Rex's defaults Go to Directory and Find Previous)
--   Shift+Cmd+E                        open the file browser in a floating pane, on the pane's host
--                                      and in its directory when known
--   Shift+Cmd+N                        split right with a new copy of the pane's agent
--                                      (opencode or agy, with its flags), or a shell
--   Shift+Cmd+F                        fork the pane's OpenCode session to the right
--
-- Right sidebar (sidebar.lua): one Neovim per tab, in a full-height column beside its panes
--   Cmd+E                              show or hide Neovim
--   Cmd+G                              show Neovim with a float of Leaf's diff of the branch against
--                                      its merge base; in Neovim, hide or show the float
--                                      (replaces Rex's default Cmd+G, Find Next)
--   Cmd+R                              the same with rexdiff
--                                      (replaces Rex's default Cmd+R, Refresh Sessions)
--
-- Tabs
--   Cmd+T                              new tab
--   Cmd+1..9                           go to tab 1..9
--   Ctrl+Cmd+Shift+Up / Down           previous / next tab
--   Alt+Tab                            last used tab in this session
--   Alt+Cmd+P                          find a tab in this session
--   Shift+Cmd+4 ($)                    rename the tab
--   Cmd+B                              show or hide the tab sidebar
--   Alt+Cmd+F                          type in the sidebar's tab filter (show the sidebar first)
--
-- Sessions
--   Cmd+K                              switch session
--   Cmd+N                              new session
--   Alt+Cmd+R                          rename the session
--
-- Go to anything
--   Cmd+P                              open Go to Anything…
--
-- Other
--   Shift+Cmd+C                        enter copy mode
--   Shift+Cmd+P                        command palette
--   Ctrl+Cmd+R                         reload this config
--   Shift+Cmd+A                        annotate an agent reply (rex-annotation, bound in init.lua)

-- Panes
for _, direction in ipairs({ "left", "down", "up", "right" }) do
  rex.bind("shift+cmd+" .. direction, "pane.split." .. direction)
  rex.bind("alt+cmd+" .. direction, "pane.focus." .. direction)
  rex.bind("alt+shift+cmd+" .. direction, "pane.move." .. direction)
end
-- Rex has no per-direction resize actions, so define them to list these keys
-- in the command palette. Holding the key keeps resizing.
for key, direction in pairs({ h = "left", j = "down", k = "up", l = "right" }) do
  local name = "pane_resize_" .. direction
  rex.action{
    name = name,
    title = "Resize Pane " .. direction:sub(1, 1):upper() .. direction:sub(2),
    category = "Pane",
    repeats = true,
    run = function()
      rex.client.queue("pane.resize", { direction = direction })
    end,
  }
  rex.bind("alt+cmd+" .. key, name)
end
rex.bind("cmd+[", "pane.focus_previous")
rex.bind("shift+cmd+enter", "pane.zoom")
rex.bind("alt+cmd+=", "pane.balance")
rex.bind("ctrl+cmd+t", "pane.new_floating")

local owning_endpoint = require("owning_endpoint")

-- Opens Ziggity in a floating pane over the invoking pane's tab, in the directory
-- of that pane's foreground program, or the home directory when it isn't a
-- terminal. The pane closes when Ziggity exits. Rex then focuses another pane of
-- its own choosing, so a clean exit focuses the invoking pane again.
rex.action{
  name = "ziggity",
  title = "Open Ziggity",
  category = "Pane",
  run = function(ctx)
    if not ctx.session_id or not ctx.block_id then return end
    local current, err = rex.session.describe_block{
      session_id = ctx.session_id,
      block_id = ctx.block_id,
    }
    if err then error(err) end
    local window = current.block.window_id
    if not window then return end
    local process = rex.block.call("com.superlogical.terminal", "process", { block_id = ctx.block_id }) or {}
    local _, err = rex.session.new_layer{
      window_id = window,
      bounds = { 0.05, 0.05, 0.9, 0.9 },
      focus = true,
      layout = rex.layout.block{
        flavor = "com.superlogical.terminal.shell",
        options = {
          cwd = (process.foreground or {}).cwd,
          -- The Rex server's PATH lacks mise's shims, so start Ziggity from a
          -- login zsh, which sets PATH and ZIGGITY_CONFIG. Its login files may set
          -- REX_SERVER to another server, so the focus names the owning one.
          command = {
            "/bin/zsh", "-lc", 'ziggity && rex -S "$2" focus "$1"', "zsh", ctx.block_id, owning_endpoint(),
          },
        },
      },
    }
    if err then error(err) end
  end,
}
rex.bind("shift+cmd+g", "ziggity")

rex.action{
  name = "file_browser",
  title = "Open File Browser",
  category = "Pane",
  run = function(ctx)
    if not ctx.session_id or not ctx.block_id then return end
    local current, err = rex.session.describe_block{
      session_id = ctx.session_id,
      block_id = ctx.block_id,
    }
    if err then error(err) end
    local block = current.block
    if not block.window_id then return end
    local process = rex.block.call("com.superlogical.terminal", "process", {
      session_id = ctx.session_id,
      block_id = ctx.block_id,
    })
    local cwd = process and process.foreground and process.foreground.cwd
    local _, err = rex.session.new_layer{
      session_id = ctx.session_id,
      window_id = block.window_id,
      bounds = { 0.05, 0.05, 0.9, 0.9 },
      focus = true,
      layout = rex.layout.block{
        flavor = "com.superlogical.fs.browser",
        host = block.host,
        options = cwd and { working_dir = cwd } or nil,
      },
    }
    if err then error(err) end
  end,
}
rex.bind("shift+cmd+e", "file_browser")

-- New Split and Fork Session are defined in mux_split.lua.
rex.bind("shift+cmd+n", "mux_split_new")
rex.bind("shift+cmd+f", "mux_split_fork")

-- Right sidebar
rex.bind("cmd+e", "nvim_toggle")
rex.bind("cmd+g", "leaf_diff_toggle")
rex.bind("cmd+r", "rexdiff_toggle")

-- Tabs
rex.bind("cmd+t", "client.tab.new")
for index = 1, 9 do
  -- The bracketed physical key keeps Cmd+1..9 on the number row in any keyboard layout.
  rex.bind("cmd+[Digit" .. index .. "]", "client.tab.goto", { index = index })
end
rex.bind("ctrl+cmd+shift+up", "client.tab.previous")
rex.bind("ctrl+cmd+shift+down", "client.tab.next")
rex.action{
  name = "last_used_tab",
  title = "Last Used Tab",
  category = "Tab",
  run = function(ctx)
    if not ctx.session_id or not ctx.block_id then return end
    local current, err = rex.session.describe_block{
      session_id = ctx.session_id,
      block_id = ctx.block_id,
    }
    if err then error(err) end
    local window = current.block.window_id
    if not window then return end
    -- A fresh reverse call records focus on Rex 1.0.1/API 31. Keeping its cursor
    -- would walk older history instead of switching between the last two tabs.
    local result, err = rex.call("focus_history.reverse", {
      session_id = ctx.session_id,
      not_window_id = window,
    })
    if err then error(err) end
    if result.reversed then
      -- Rex.app keeps its visible tab selection separate from server focus.
      rex.client.queue("session.select", {
        session_id = result.session_id,
        window_id = result.window_id,
      })
    end
    return result
  end,
}
rex.bind("alt+tab", "last_used_tab")
rex.action{
  name = "find_tab",
  title = "Find Tab…",
  category = "Tab",
  run = function(ctx)
    if not ctx.session_id or not ctx.block_id then return end
    local view, err = rex.session.view{ session_id = ctx.session_id }
    if err then error(err) end
    local current
    -- The invoking pane identifies the visible tab even when server focus differs.
    for _, window in ipairs(view.windows or {}) do
      for _, layer in ipairs(window.layers or {}) do
        for _, block in ipairs(layer.blocks or {}) do
          if block.block_id == ctx.block_id then current = window.window_id end
        end
      end
    end
    if not current then return end

    local items = {}
    for index, window in ipairs(view.windows) do
      local title = (window.label or ""):match("^%s*(.-)%s*$")
      -- Rex generates this label for an unnamed tab; the terminal title is separate.
      if title == "" or title == "Window " .. window.window_id:sub(-8) then
        title = ""
        for _, layer in ipairs(window.layers or {}) do
          for _, block in ipairs(layer.blocks or {}) do
            if block.block_id == window.focused_block_id
              and block.creator_name == "com.superlogical.terminal" then
              local result = rex.block.call("com.superlogical.terminal", "title", {
                session_id = ctx.session_id,
                block_id = block.block_id,
              })
              title = (result and result.title or ""):match("^%s*(.-)%s*$")
            end
          end
        end
        if title == "" then title = "Tab " .. index end
      end
      items[#items + 1] = {
        id = window.window_id,
        title = title,
        detail = "Tab " .. index .. (window.window_id == current and " · Current" or ""),
      }
    end
    local chosen, why, detail = rex.ui.pick{
      title = "Find Tab…",
      placeholder = "Filter tabs",
      items = items,
    }
    if not chosen then
      if why == "cancelled" then return end
      error(detail or ("Could not open Find Tab: " .. why))
    end
    -- Membership is checked by the server: a closed/moved ID must never fall back.
    local _, err = rex.session.focus_window{
      session_id = ctx.session_id,
      window_id = chosen,
    }
    if err then error(err) end
    rex.client.queue("session.select", {
      session_id = ctx.session_id,
      window_id = chosen,
    })
  end,
}
rex.bind("alt+cmd+p", "find_tab")
rex.bind("shift+cmd+[Digit4]", "client.tab.rename")
rex.bind("cmd+b", "client.sidebar.toggle")
rex.bind("alt+cmd+f", "client.sidebar.filter.focus")

-- Sessions
rex.bind("cmd+k", "session.switch")
rex.bind("cmd+n", "session.new")
rex.bind("alt+cmd+r", "session.rename")

-- Go to anything
rex.bind("cmd+p", "pane.go_to")

-- Other
rex.bind("shift+cmd+c", "pane.copy_mode.enter")
rex.bind("shift+cmd+p", "client.palette.toggle")
rex.bind("ctrl+cmd+r", "client.config.reload")

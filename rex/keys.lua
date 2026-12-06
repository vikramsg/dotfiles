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
--   Shift+Cmd+F                        fork the displayed OpenCode session to the right
--   Shift+Cmd+N                        open a new OpenCode session in a pane to the right
--
-- Right sidebar (sidebar_apps.lua): one full-height column per tab, beside its panes
--   Cmd+E                              show or hide Neovim
--   Cmd+R                              show or hide rexdiff for the agent on the left
--                                      (replaces Rex's default Cmd+R, Refresh Sessions)
--
-- Tabs
--   Cmd+T                              new tab
--   Cmd+1..9                           go to tab 1..9
--   Ctrl+Cmd+Shift+Up / Down           previous / next tab
--   Alt+Tab                            last used tab in this session
--   Alt+Cmd+P                          find a tab in this session
--   Shift+Cmd+R                        rename the tab
--   Cmd+B                              show or hide the tab sidebar
--   Alt+Cmd+F                          type in the sidebar's tab filter (show the sidebar first)
--   Cmd+G                              open Ziggity in a new tab, in the pane's directory
--
-- Sessions
--   Cmd+K                              switch session
--   Cmd+N                              new session
--   Alt+Cmd+R                          rename the session
--
-- Go to anything
--   Cmd+P                              open Go to Anything…
--   Ctrl+Cmd+P                         turn the experimental New Quick Switcher on or off; while
--                                      it's on, Go to Anything lists every session, pane and process
--
-- Other
--   Shift+Cmd+C                        enter copy mode
--   Shift+Cmd+P                        command palette
--   Ctrl+Cmd+R                         reload this config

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

rex.action{
  name = "opencode_fork",
  title = "Fork OpenCode",
  category = "Pane",
  run = function(ctx)
    local session, block = ctx.session_id, ctx.block_id
    if not session or not block then
      error("Focus a Rex pane showing OpenCode.")
    end
    -- Mac actions start locally even for remote panes. Re-enter on the owning
    -- server, without forwarding that server context a second time.
    if ctx.server then
      local result, err = rex.call("client.action", {
        action = "opencode_fork",
        session_id = session,
        block_id = block,
      })
      if err then error(err) end
      return result.result
    end
    -- Keep the executing server's runtime (including profiles), not a client
    -- shell's inherited home/server selection. Login startup supplies tool PATH.
    local result, err = rex.exec({
      "/bin/sh", "-c",
      'unset REX_SERVER REX_HOME; exec "${SHELL:-/bin/sh}" -lc \'unset REX_SERVER REX_HOME; if [ "$3" = x ]; then export REX_RUNTIME_DIR="$4"; else unset REX_RUNTIME_DIR; fi; exec opencode-split --rex-block "$1" --rex-session "$2"\' opencode-fork "$1" "$2" "${REX_RUNTIME_DIR+x}" "${REX_RUNTIME_DIR-}"',
      "opencode-fork", block, session,
    }, {
      env = { REX_SERVER = false, REX_HOME = false, REX_BLOCK = block },
    })
    if not result then error(err) end
    if not result.ok then
      -- stdout may already contain a fork ID if placement failed afterward.
      error("Could not fork OpenCode:\n" .. result.stdout .. result.stderr)
    end
    return result.stdout
  end,
}
rex.bind("shift+cmd+f", "opencode_fork")

rex.action{
  name = "opencode_new",
  title = "New OpenCode Pane",
  category = "Pane",
  run = function(ctx)
    local session, block = ctx.session_id, ctx.block_id
    if not session or not block then
      error("Focus a Rex pane.")
    end
    local process = rex.block.call("com.superlogical.terminal", "process", {
      block_id = block,
    }) or {}
    local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
    -- Session API calls go to the pane's owning server, including remote
    -- profiles. Terminal commands use its login shell's tool PATH by default.
    local _, err = rex.session.new_split{
      session_id = session,
      anchor_id = block,
      direction = "horizontal",
      side = "after",
      focus = true,
      layout = rex.layout.block{
        flavor = "com.superlogical.terminal.shell",
        options = { cwd = cwd, command = { "opencode" } },
      },
    }
    if err then
      error(err)
    end
  end,
}
rex.bind("shift+cmd+n", "opencode_new")

-- Right sidebar
rex.bind("cmd+e", "nvim_toggle")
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
rex.bind("shift+cmd+r", "client.tab.rename")
rex.bind("cmd+b", "client.sidebar.toggle")
rex.bind("alt+cmd+f", "client.sidebar.filter.focus")
-- Rex has no action that runs a command in a new tab, so open a window whose
-- only terminal runs Ziggity. The terminal closes when Ziggity exits, and the
-- window with it. It starts in the directory of the focused pane's foreground
-- program, or in the home directory when that pane isn't a terminal.
rex.action{
  name = "ziggity",
  title = "Open Ziggity",
  category = "Tab",
  run = function()
    local process = rex.block.call("com.superlogical.terminal", "process") or {}
    local foreground = process.foreground or {}
    local _, err = rex.session.new_window{
      window_label = "Ziggity",
      layout = rex.layout.block{
        flavor = "com.superlogical.terminal.shell",
        options = {
          cwd = foreground.cwd,
          -- The Rex server's PATH lacks mise's shims, so start Ziggity from a
          -- login zsh, which sets PATH and ZIGGITY_CONFIG.
          command = { "/bin/zsh", "-lc", "exec ziggity" },
        },
      },
    }
    if err then
      error(err)
    end
  end,
}
rex.bind("cmd+g", "ziggity")

-- Sessions
rex.bind("cmd+k", "session.switch")
rex.bind("cmd+n", "session.new")
rex.bind("alt+cmd+r", "session.rename")

-- Go to anything
rex.bind("cmd+p", "pane.go_to")
rex.bind("ctrl+cmd+p", "client.setting.developer.experimental.new_quick_switcher")

-- Other
rex.bind("shift+cmd+c", "pane.copy_mode.enter")
rex.bind("shift+cmd+p", "client.palette.toggle")
rex.bind("ctrl+cmd+r", "client.config.reload")

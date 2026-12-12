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
--   Shift+Cmd+N                        split right with a new copy of the pane's agent
--                                      (opencode or agy, with its flags), or a shell
--   Shift+Cmd+F                        fork the pane's OpenCode session to the right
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
--   Shift+Cmd+4 ($)                    rename the tab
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

-- Split and fork run `mux-split` in the pane's Rex session, on the session's host;
-- it reads what the pane shows and decides what to open (see bin/mux_split/README.md).
-- rex.exec.session starts it from the host's login shell, whose PATH finds mux-split,
-- rex and the OpenCode wrapper. The login files may also set REX_SERVER to another
-- server, so the action passes the owning server's endpoint, which wins over them.
-- Rex's default 10 s limit can stop a fork of a long session after OpenCode made it
-- and before its pane is placed; the limit still ends a helper that hangs.
local mux_split_timeout = 60

-- One line for Rex's error toast: mux-split's diagnostic first, then the fork it made
-- before failing, if any, so the fork can still be opened.
local function mux_split_failure(result)
  local forked
  local lines = {}
  for line in result.output:gmatch("[^\n]+") do
    line = line:match("^%s*(.-)%s*$")
    if not forked and #lines == 0 and line:find("^Forked OpenCode session: ") then
      forked = line
    elseif line ~= "" then
      lines[#lines + 1] = line
    end
  end
  local message = table.concat(lines, " "):gsub("^mux%-split: ", "")
  if result.timed_out then
    message = "mux-split did not finish in time" .. (message ~= "" and ": " .. message or "")
  elseif message == "" then
    message = forked and "mux-split failed after forking" or "mux-split failed with no output"
  end
  return forked and message .. " (" .. forked .. ")" or message
end

-- The local Unix socket the server owning the action's session listens on first. Config Lua's
-- API calls go to that server, so for a pane on another machine this is that machine's socket.
local function owning_endpoint()
  local status, err = rex.call("server.status")
  if not status then error(err, 0) end
  for _, listener in ipairs(status.listeners or {}) do
    if listener.primary then
      if listener.transport ~= "unix" then
        error("the Rex server owning this pane listens first on " .. listener.endpoint
          .. ", not a local Unix socket", 0)
      end
      return listener.endpoint
    end
  end
  error("the Rex server owning this pane reports no primary endpoint", 0)
end

-- Errors use level 0: Rex shows them on one line after "<title> could not be completed.", and a
-- "keys.lua:<line>:" prefix would push mux-split's message out of view.
local function mux_split_action(name, title, verb)
  rex.action{
    name = name,
    title = title,
    category = "Pane",
    run = function(ctx)
      local session, block = ctx.session_id, ctx.block_id
      if not session or not block then
        error("Focus a Rex pane.", 0)
      end
      -- Before Rex server 1.0.2-preview.1, rex.exec is a plain function without .session.
      if type(rex.exec) ~= "table" or not rex.exec.session then
        error(title .. " needs Rex server 1.0.2-preview.1 or later to run mux-split in the pane's session.", 0)
      end
      local result, err = rex.exec.session(
        { "mux-split", verb, "--rex-block", block, "--rex-session", session },
        { env = { REX_SERVER = owning_endpoint() }, timeout = mux_split_timeout }
      )
      if not result then error(err, 0) end
      if not result.ok then error(mux_split_failure(result), 0) end
      return result.output
    end,
  }
end
mux_split_action("mux_split_new", "New Split", "new")
rex.bind("shift+cmd+n", "mux_split_new")
mux_split_action("mux_split_fork", "Fork Session", "fork")
rex.bind("shift+cmd+f", "mux_split_fork")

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
rex.bind("shift+cmd+[Digit4]", "client.tab.rename")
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

-- Other
rex.bind("shift+cmd+c", "pane.copy_mode.enter")
rex.bind("shift+cmd+p", "client.palette.toggle")
rex.bind("ctrl+cmd+r", "client.config.reload")

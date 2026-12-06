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
--
-- Tabs
--   Cmd+T                              new tab
--   Cmd+1..9                           go to tab 1..9
--   Ctrl+Cmd+Shift+Up / Down           previous / next tab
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

-- Tabs
rex.bind("cmd+t", "client.tab.new")
for index = 1, 9 do
  -- The bracketed physical key keeps Cmd+1..9 on the number row in any keyboard layout.
  rex.bind("cmd+[Digit" .. index .. "]", "client.tab.goto", { index = index })
end
rex.bind("ctrl+cmd+shift+up", "client.tab.previous")
rex.bind("ctrl+cmd+shift+down", "client.tab.next")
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

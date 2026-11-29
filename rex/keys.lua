-- Keyboard shortcuts, behind a tmux-style Ctrl+Space prefix.
-- Press the prefix, release it, then press the key. Escape cancels the prefix.
--
-- Panes
--   prefix "          split below
--   prefix '          split above
--   prefix %          split right
--   prefix h/j/k/l    resize left / down / up / right
--   prefix H/J/K/L    move the pane left / down / up / right
--   prefix ;          focus the previous pane
--   prefix z          zoom or unzoom the pane
--   prefix x          close the pane
--   prefix =          balance splits
--   prefix T          new floating pane
--
-- Tabs
--   prefix c          new tab
--   prefix 1..9       go to tab 1..9
--   prefix ,          rename the tab
--
-- Sessions
--   prefix s          switch session
--   prefix C          new session
--   prefix $          rename the session
--
-- Copy and paste
--   prefix [          enter copy mode
--   prefix P          paste into the pane
--
-- Other
--   prefix q          reload this config
--   prefix ?          command palette
--   prefix Ctrl+Space send Ctrl+Space to the terminal
--
-- Without the prefix
--   Cmd+B                        show or hide the tab sidebar
--   Cmd+G                        open Ziggity in a new tab, in the pane's directory
--   Ctrl+Cmd+Left/Down/Up/Right  focus the pane in that direction
--   Ctrl+Cmd+H/J/K/L             resize left / down / up / right
--   Ctrl+Cmd+Shift+Up / Down     previous / next tab

local prefix = "ctrl+space"

local function bind(key, action, args)
  rex.bind(prefix .. ">" .. key, action, args)
end

-- Panes
bind("shift+'", "pane.split", { direction = "down" })
bind("'", "pane.split", { direction = "up" })
bind("shift+5", "pane.split", { direction = "right" })

local directions = { h = "left", j = "down", k = "up", l = "right" }
for key, direction in pairs(directions) do
  bind(key, "pane.resize", { direction = direction })
  bind("shift+" .. key, "pane.move", { direction = direction })
end

bind(";", "pane.focus_previous")
bind("z", "pane.zoom")
bind("x", "pane.close")
bind("=", "pane.balance")
bind("shift+t", "pane.new_floating")

-- Tabs
bind("c", "client.tab.new")
for index = 1, 9 do
  bind(tostring(index), "client.tab.goto", { index = index })
end
bind(",", "client.tab.rename")

-- Sessions
bind("s", "session.switch")
bind("shift+c", "session.new")
bind("shift+4", "session.rename")

-- Copy and paste
bind("[", "pane.copy_mode.enter")
bind("shift+p", "pane.paste")

-- Other
bind("q", "client.config.reload")
bind("shift+/", "client.palette.toggle")
bind("ctrl+space", "pane.send_key", { key = "ctrl+space" })

-- Without the prefix
rex.bind("cmd+b", "client.sidebar.toggle")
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

for _, direction in ipairs({ "left", "down", "up", "right" }) do
  -- Bind the per-direction actions so the command palette shows these keys,
  -- and drop Rex's Alt+Cmd+arrow defaults so they are the only ones listed.
  rex.unbind("alt+cmd+" .. direction)
  rex.bind("ctrl+cmd+" .. direction, "pane.focus." .. direction)
end
-- Rex has no per-direction resize actions, so define them to list these keys
-- in the command palette. Holding the key keeps resizing.
for key, direction in pairs(directions) do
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
  rex.bind("ctrl+cmd+" .. key, name)
end

rex.bind("ctrl+cmd+shift+up", "client.tab.previous")
rex.bind("ctrl+cmd+shift+down", "client.tab.next")

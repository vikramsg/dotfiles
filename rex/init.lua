-- Rex configuration, read by the Rex server from ~/.config/rex/init.lua.
-- Apply changes with `rex config reload`; check them with `rex config check`.
require("keys")
require("sidebar_apps")

local agy_flags = {}
for _, name in ipairs({ "model", "effort", "mode", "agent", "add-dir", "project" }) do
  agy_flags["--" .. name] = { "keep", values = 1 }
end
for _, name in ipairs({ "sandbox", "dangerously-skip-permissions", "remote-agent", "remote-control" }) do
  agy_flags["--" .. name] = { "keep", values = 1 }
end
-- Initial selectors, prompts and temporary settings must not replace the reported conversation.
for _, name in ipairs({ "conversation", "prompt-interactive", "settings" }) do
  agy_flags["--" .. name] = { "drop", values = 1 }
end
for _, name in ipairs({ "continue", "new-project" }) do
  agy_flags["--" .. name] = { "drop", values = 1 }
end
rex.set("resume.trust.agy", {
  command = { "agy", "--conversation", rex.match.uuid },
  flags = agy_flags,
})

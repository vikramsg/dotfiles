-- Rex configuration, read by the Rex server from ~/.config/rex/init.lua.
-- Apply changes with `rex config reload`; check them with `rex config check`.
require("keys")
require("sidebar")
require("mux_split")

-- Rex's strict launch-argv allowlist needs all 15 flags; unlisted flags fail trust with flag_not_listed.
-- drop permits one-shot launch flags without replaying them on resume.
-- values = 1 admits canonical inline booleans like --sandbox=false; the default values = 0 rejects them.
local agy_flags = {}
for _, name in ipairs({
  "model", "effort", "mode", "agent", "add-dir", "project",
  "sandbox", "dangerously-skip-permissions", "remote-agent", "remote-control",
}) do
  agy_flags["--" .. name] = { "keep", values = 1 }
end
for _, name in ipairs({ "conversation", "prompt-interactive", "settings", "continue", "new-project" }) do
  agy_flags["--" .. name] = { "drop", values = 1 }
end
rex.set("resume.trust.agy", {
  command = { "agy", "--conversation", rex.match.uuid },
  flags = agy_flags,
})

-- Mirrors Rex's built-in opencode rule; --standalone keeps a restored client on its private server.
rex.set("resume.trust.opencode-native", {
  command = { "opencode-native", "--session", rex.match.id },
  flags = { ["--standalone"] = "keep" },
})

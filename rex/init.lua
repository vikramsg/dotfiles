-- Rex configuration, read by the Rex server from ~/.config/rex/init.lua.
-- Apply changes with `rex config reload`; check them with `rex config check`.
require("keys")
rex.plugin{ name = "sidebar", module = "sidebar_plugin" }
require("sidebar").register_actions()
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

-- mise installs Amber and links it here; see mise/config.toml. Without it, such as before
-- `just mise` or in a test with a fresh data directory, the rest of this config still loads.
-- An empty XDG_DATA_HOME counts as unset, as in the mise hook's ${XDG_DATA_HOME:-…}.
local data_home = os.getenv("XDG_DATA_HOME")
if data_home == nil or data_home == "" then
  data_home = os.getenv("HOME") .. "/.local/share"
end
local amber_path = data_home .. "/rex/amber/amber.lua"
local amber_file = io.open(amber_path, "r")
if amber_file then
  amber_file:close()
  dofile(amber_path).setup({
    plugins = {
      {
        "arrokh/rex-annotation",
        version = "v0.2.36",
        build = 'flags=""; (command -v claude >/dev/null 2>&1 || command -v cux >/dev/null 2>&1) && flags="$flags --claude"; command -v agy >/dev/null 2>&1 && flags="$flags --agy"; if [ -n "$flags" ]; then python3 scripts/install.py --hooks-only $flags; fi',
        opts = { key = "shift+cmd+a", bookmarks_key = false },
      },
    },
  })
else
  rex.log("warn", "Amber is not installed at " .. amber_path .. "; run just mise")
end

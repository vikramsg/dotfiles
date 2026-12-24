local M = { state_flavor = "dotfiles.sidebar.state" }
local TERMINAL = "com.superlogical.terminal.shell"

local function must(result, err)
  if err then error(err, 0) end
  return result
end

function M.state_block(blocks)
  for _, block in ipairs(blocks) do
    if block.flavor == M.state_flavor then return block.block_id end
  end
end

function M.classify_sidebar(root, blocks, entry)
  if not entry then return { kind = "absent" } end
  local split = root.split
  local right = split and split.direction == "horizontal" and split.after.block_id
  if root.block_id == entry.block_id or right == entry.block_id then
    return { kind = "shown", block_id = entry.block_id }
  end
  -- Only hide() records a ratio for an editor it detaches.
  if entry.ratio == nil then return { kind = "absent" } end
  for _, block in ipairs(blocks) do
    if block.block_id == entry.block_id and block.placement == "detached" then
      return { kind = "hidden", block_id = entry.block_id, ratio = entry.ratio }
    end
  end
  return { kind = "absent" }
end

local function tiled_root(window)
  for _, layer in ipairs(window.layers) do
    if layer.kind == "tiled" then return layer.layout end
  end
end

local function read_tab(ctx)
  if not ctx.block_id then error("Focus a pane in a tab first.", 0) end
  local session_id = ctx.session_id
  local pane = must(rex.session.describe_block{ session_id = session_id, block_id = ctx.block_id }).block
  local window_id = pane.window_id
  if not window_id then error("Focus a pane in a tab first.", 0) end
  local view = must(rex.session.view{ session_id = session_id })
  local root
  for _, window in ipairs(view.windows) do
    if window.window_id == window_id then
      root = tiled_root(window)
      break
    end
  end
  if not root then error("This tab has no tiled panes.", 0) end

  local blocks = must(rex.session.list_blocks{ session_id = session_id }).blocks or {}
  local state_id = M.state_block(blocks)
  local entry
  if state_id then
    entry = must(rex.block(state_id):get_tab{ session_id = session_id, window_id = window_id }).tab
  end
  return {
    window_id = window_id, root = root, anchor = root.block_id or root.split.split_id,
    state_id = state_id, sidebar = M.classify_sidebar(root, blocks, entry),
  }
end

local function remember(session_id, tab, block_id, ratio)
  must(rex.block(tab.state_id):set_tab{
    session_id = session_id, window_id = tab.window_id, block_id = block_id, ratio = ratio,
  })
end

local socket_path = [[
dir=${XDG_STATE_HOME:-"$HOME/.local/state"}/rex-sidebar
socket=$dir/${1#block:}.sock
]]

local function start(ctx, tab)
  local session_id = ctx.session_id
  tab.state_id = tab.state_id or must(rex.session.new_block{
    session_id = session_id, flavor = M.state_flavor, idempotency_key = M.state_flavor .. ":" .. session_id,
  }).block_id
  local process = rex.block(ctx.block_id):process{ session_id = session_id } or {}
  local id = must(rex.session.new_split{
    session_id = session_id, anchor_id = tab.anchor, direction = "horizontal", side = "after", focus = true,
    layout = rex.layout.block{
      flavor = TERMINAL,
      options = {
        cwd = (process.foreground or {}).cwd or (process.child or {}).cwd,
        command = { "/bin/zsh", "-lc", 'set -- "$REX_BLOCK"\n' .. socket_path .. [[
umask 077
mkdir -p "$dir" && exec nvim --listen "$socket"
]] },
      },
    },
  }).block_ids[1]
  remember(session_id, tab, id)
  return id
end

local function first_block(node)
  while node.split do node = node.split.before end
  return node.block_id
end

local function show(ctx, tab)
  local session_id, sidebar = ctx.session_id, tab.sidebar
  -- move_block requires a block anchor; the placeholder holds the full-height column.
  local placeholder = must(rex.session.new_split{
    session_id = session_id, anchor_id = tab.anchor, direction = "horizontal", side = "after",
    layout = rex.layout.block{ flavor = TERMINAL, options = { command = { "/bin/cat" }, shell = "none" } },
  }).block_ids[1]
  local _, move_error = rex.session.move_block{
    session_id = session_id, block_id = sidebar.block_id, anchor_block_id = placeholder,
    direction = "horizontal", side = "after",
  }
  must(rex.block(placeholder):close{ session_id = session_id })
  if move_error then error(move_error, 0) end
  remember(session_id, tab, sidebar.block_id)
  -- Giving new_split a ratio interferes with Rex.app's Autobalance.
  must(rex.session.resize_pane{
    session_id = session_id, direction = "horizontal", before_block_id = first_block(tab.root),
    after_block_id = sidebar.block_id, ratio = sidebar.ratio,
  })
  must(rex.session.focus_block{ session_id = session_id, block_id = sidebar.block_id })
  return sidebar.block_id
end

local function hide(ctx, tab)
  local id = tab.sidebar.block_id
  if tab.root.block_id == id then error("Neovim is this tab's only pane; quit it instead.", 0) end
  remember(ctx.session_id, tab, id, tab.root.split.ratio)
  must(rex.session.detach_block{ session_id = ctx.session_id, block_id = id })
  return { hidden = id }
end

local TOGGLE = {
  absent = function(ctx, tab) return { block_id = start(ctx, tab) } end,
  hidden = function(ctx, tab) return { block_id = show(ctx, tab) } end,
  shown = hide,
}

local ENSURE_SHOWN = {
  absent = start,
  hidden = show,
  shown = function(ctx, tab)
    local id = tab.sidebar.block_id
    must(rex.session.focus_block{ session_id = ctx.session_id, block_id = id })
    return id
  end,
}

local TOOLS = { leaf = { "diff", "--branch" }, rexdiff = {} }

function M.build_nvim_rpc(method, json)
  local literal = json:gsub("'", "''")
  return string.format([[luaeval('require("config.rex_sidebar").%s(_A)', json_decode('%s'))]], method, literal)
end

local function run(argv, operation)
  local result = must(rex.exec.session(argv))
  if result.ok then return result.output:match("^%s*(.-)%s*$") end
  rex.log("error", operation .. ": " .. result.output)
  local reason = result.timed_out and "timed out" or result.output:match("%S[^\r\n]*") or "failed"
  error(operation .. ": " .. reason, 0)
end

local function nvim_rpc(block_id, method, payload)
  run({ "/bin/sh", "-c", socket_path .. [[
# Leave time for the RPC inside Rex's 10-second exec limit.
for i in $(seq 1 100); do
  if [ -S "$socket" ]; then exec nvim --server "$socket" --remote-expr "$2"; fi
  sleep 0.05
done
echo "Neovim is not listening on $socket; quit it and press Cmd+E." >&2
exit 1
]], "sh", block_id, M.build_nvim_rpc(method, rex.json.encode(payload)) }, "Sidebar Neovim")
end

local function tool_argv(binary, args)
  -- In a multiplexer the tools bypass EDITOR and open a separate pane.
  local argv = { "env", "-u", "REX_BLOCK", "-u", "REX_SESSION", "-u", "HERDR_ENV", "-u", "HERDR_PANE_ID",
    "-u", "TMUX", "-u", "TMUX_PANE", "EDITOR=rex-sidebar-edit", "VISUAL=rex-sidebar-edit", binary }
  for _, arg in ipairs(args) do argv[#argv + 1] = arg end
  return argv
end

local function register_tool(name, title, description, tool)
  rex.action{
    name = name, title = title, description = description, category = "Sidebar",
    run = function(ctx)
      local tab = read_tab(ctx)
      local id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab)
      local binary = run({ "mise", "which", tool }, "Find " .. tool)
      nvim_rpc(id, "show", { argv = tool_argv(binary, TOOLS[tool]), toggle = ctx.block_id == id })
      return { block_id = id }
    end,
  }
end

function M.register_actions()
  rex.action{
    name = "nvim_toggle", title = "Toggle Neovim", category = "Sidebar",
    description = "Show or hide this tab's Neovim in the right sidebar",
    run = function(ctx)
      local tab = read_tab(ctx)
      return TOGGLE[tab.sidebar.kind](ctx, tab)
    end,
  }

  rex.action{
    name = "nvim_open", title = "Open File in Sidebar Neovim", category = "Sidebar",
    args = { path = "string", line = "integer?" },
    run = function(ctx, args)
      if args.line and args.line < 1 then error("Line must be positive.", 0) end
      local tab = read_tab(ctx)
      local id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab)
      nvim_rpc(id, "edit", args)
      return { block_id = id }
    end,
  }

  register_tool("leaf_diff_toggle", "Toggle Leaf Diff",
    "Show this tab's Neovim with a Leaf diff of the branch, untracked files included, against its merge base", "leaf")
  register_tool("rexdiff_toggle", "Toggle rexdiff",
    "Show this tab's Neovim with rexdiff reviewing its directory's changes", "rexdiff")
end

return M

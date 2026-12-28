local M = { state_flavor = "dotfiles.sidebar.state" }
local TERMINAL = "com.superlogical.terminal.shell"

local socket_path = [[
dir=${XDG_STATE_HOME:-"$HOME/.local/state"}/rex-sidebar
socket=$dir/${1#block:}.sock
]]

local SIDEBARS = {
  nvim = {
    title = "Neovim",
    command = { "/bin/zsh", "-lc", 'set -- "$REX_BLOCK"\n' .. socket_path .. [[
umask 077
mkdir -p "$dir" && exec nvim --listen "$socket"
]] },
  },
  browser = { title = "terminal-browser", command = { "mise", "exec", "http:terminal-browser", "--", "terminal-browser" } },
}

local function must(result, err)
  if err then error(err, 0) end
  return result
end

function M.state_block(blocks)
  for _, block in ipairs(blocks) do
    if block.flavor == M.state_flavor then return block.block_id end
  end
end

local function find_pane(node, id, ratio)
  if node.block_id == id then return { ratio = ratio } end
  local split = node.split
  if not split then return end
  local before_ratio, after_ratio = ratio, ratio
  if split.direction == "horizontal" then
    -- Carry the other side's share so the width survives a change of side.
    before_ratio, after_ratio = 1 - split.ratio, split.ratio
  end
  return find_pane(split.before, id, before_ratio) or find_pane(split.after, id, after_ratio)
end

function M.was_hidden(entry)
  return entry.hidden or entry.ratio ~= nil
end

local function is_detached(blocks, id)
  for _, block in ipairs(blocks) do
    if block.block_id == id then return block.placement == "detached" end
  end
end

local function first_block(node)
  while node.split do node = node.split.before end
  return node.block_id
end

local function sidebar_anchor(root, entries, kind)
  if kind ~= "nvim" or not entries.browser then return root, "after" end
  local browser_id = entries.browser.block_id
  if root.block_id == browser_id then return root, "before" end
  local split = root.split
  if split and split.direction == "horizontal" and find_pane(split.after, browser_id) then
    return split.before, "after"
  end
  return root, "after"
end

local function build_placement(anchor, side, saved_ratio)
  local ratio = saved_ratio
  if ratio and side == "before" then ratio = 1 - ratio end
  if anchor.block_id then
    return { mode = "direct", anchor_block_id = anchor.block_id, side = side, ratio = ratio }
  end
  return {
    mode = "placeholder", anchor_id = anchor.split.split_id, side = side,
    resize_before = first_block(anchor), ratio = ratio,
  }
end

local function read_sidebar(root, blocks, entries, kind, focused)
  local entry = entries[kind]
  local pane = entry and find_pane(root, entry.block_id)
  if pane then
    return {
      kind = "shown", block_id = entry.block_id, only_pane = root.block_id == entry.block_id,
      ratio = pane.ratio, focused = focused == entry.block_id,
    }
  end

  local anchor, side = sidebar_anchor(root, entries, kind)
  if entry and M.was_hidden(entry) and is_detached(blocks, entry.block_id) then
    return {
      kind = "hidden", block_id = entry.block_id,
      placement = build_placement(anchor, side, entry.ratio),
    }
  end
  return { kind = "absent", anchor_id = anchor.block_id or anchor.split.split_id, side = side }
end

local function tiled_root(window)
  for _, layer in ipairs(window.layers) do
    if layer.kind == "tiled" then return layer.layout end
  end
end

local function contains_block(window, id)
  for _, layer in ipairs(window.layers) do
    for _, block in ipairs(layer.blocks or {}) do
      if block.block_id == id then return true end
    end
  end
end

local function read_tab(ctx, kind)
  if not ctx.block_id then error("Focus a pane in a tab first.", 0) end
  local session_id = ctx.session_id
  local view = must(rex.session.view{ session_id = session_id })
  local target
  for _, window in ipairs(view.windows) do
    if contains_block(window, ctx.block_id) then
      target = window
      break
    end
  end
  if not target then error("Focus a pane in a tab first.", 0) end
  local window_id, root = target.window_id, tiled_root(target)
  if not root then error("This tab has no tiled panes.", 0) end

  local blocks = must(rex.session.list_blocks{ session_id = session_id }).blocks or {}
  local state_id = M.state_block(blocks)
  local entries = {}
  if state_id then
    entries = must(rex.block(state_id):get_tab{ session_id = session_id, window_id = window_id }).entries
  end

  return {
    window_id = window_id, state_id = state_id, kind = kind,
    sidebar = read_sidebar(root, blocks, entries, kind, view.active_window_id == window_id and target.focused_block_id),
  }
end

local function remember(session_id, tab, block_id, hidden, ratio)
  must(rex.block(tab.state_id):set_tab{
    session_id = session_id, window_id = tab.window_id, kind = tab.kind, block_id = block_id, hidden = hidden, ratio = ratio,
  })
end

local function split_sidebar(session_id, anchor, options, focus)
  return must(rex.session.new_split{
    session_id = session_id, anchor_id = anchor.anchor_id,
    direction = "horizontal", side = anchor.side, focus = focus,
    layout = rex.layout.block{ flavor = TERMINAL, options = options },
  }).block_ids[1]
end

local function start(session_id, tab, source_block_id)
  tab.state_id = tab.state_id or must(rex.session.new_block{
    session_id = session_id, flavor = M.state_flavor, idempotency_key = M.state_flavor .. ":" .. session_id,
  }).block_id
  local process = rex.block(source_block_id):process{ session_id = session_id } or {}
  local id = split_sidebar(session_id, tab.sidebar, {
    cwd = (process.foreground or {}).cwd or (process.child or {}).cwd,
    command = SIDEBARS[tab.kind].command,
  }, true)
  remember(session_id, tab, id)
  return id
end

local function show_beside_split(session_id, id, placement)
  -- move_block accepts only a block anchor. Resize after closing the placeholder so Autobalance doesn't change the ratio.
  local placeholder = split_sidebar(session_id, placement, { command = { "/bin/cat" }, shell = "none" }, false)
  local _, move_error = rex.session.move_block{
    session_id = session_id, block_id = id, anchor_block_id = placeholder,
    direction = "horizontal", side = "after",
  }
  must(rex.block(placeholder):close{ session_id = session_id })
  if move_error then error(move_error, 0) end
  if placement.ratio then
    must(rex.session.resize_pane{
      session_id = session_id, direction = "horizontal",
      before_block_id = placement.resize_before, after_block_id = id, ratio = placement.ratio,
    })
  end
end

local PLACE = {
  direct = function(session_id, id, placement)
    must(rex.session.move_block{
      session_id = session_id, block_id = id, anchor_block_id = placement.anchor_block_id,
      direction = "horizontal", side = placement.side, ratio = placement.ratio,
    })
  end,
  placeholder = show_beside_split,
}

local function show(session_id, tab)
  local id, placement = tab.sidebar.block_id, tab.sidebar.placement
  PLACE[placement.mode](session_id, id, placement)
  remember(session_id, tab, id)
  must(rex.session.focus_block{ session_id = session_id, block_id = id })
  return id
end

local function hide(session_id, tab)
  local sidebar = tab.sidebar
  local id = sidebar.block_id
  if sidebar.only_pane then error(SIDEBARS[tab.kind].title .. " is this tab's only pane; quit it instead.", 0) end
  must(rex.session.detach_block{ session_id = session_id, block_id = id })
  remember(session_id, tab, id, true, sidebar.ratio)
  return { hidden = id }
end

local function focus_if_needed(session_id, tab)
  local sidebar = tab.sidebar
  if not sidebar.focused then
    must(rex.session.focus_block{ session_id = session_id, block_id = sidebar.block_id })
  end
  return sidebar.block_id
end

local ENSURE_SHOWN = { absent = start, hidden = show, shown = focus_if_needed }

local TOGGLE = {
  absent = function(session_id, tab, source_block_id)
    return { block_id = start(session_id, tab, source_block_id) }
  end,
  hidden = function(session_id, tab)
    return { block_id = show(session_id, tab) }
  end,
  shown = hide,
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
    "-u", "TMUX", "-u", "TMUX_PANE", "EDITOR=rex-sidebar", "VISUAL=rex-sidebar", binary }
  for _, arg in ipairs(args) do argv[#argv + 1] = arg end
  return argv
end

local function register_tool(name, title, description, tool)
  rex.action{
    name = name, title = title, description = description, category = "Sidebar",
    run = function(ctx)
      local tab = read_tab(ctx, "nvim")
      local id = ENSURE_SHOWN[tab.sidebar.kind](ctx.session_id, tab, ctx.block_id)
      local binary = run({ "mise", "which", tool }, "Find " .. tool)
      nvim_rpc(id, "show", { argv = tool_argv(binary, TOOLS[tool]), toggle = ctx.block_id == id })
      return { block_id = id }
    end,
  }
end

function M.register_actions()
  for kind, sidebar in pairs(SIDEBARS) do
    rex.action{
      name = kind .. "_toggle", title = "Toggle " .. sidebar.title, category = "Sidebar",
      description = "Show or hide this tab's " .. sidebar.title .. " in the right sidebar",
      run = function(ctx)
        local tab = read_tab(ctx, kind)
        return TOGGLE[tab.sidebar.kind](ctx.session_id, tab, ctx.block_id)
      end,
    }
  end

  rex.action{
    name = "nvim_open", title = "Open File in Sidebar Neovim", category = "Sidebar",
    args = { path = "string", line = "integer?" },
    run = function(ctx, args)
      if args.line and args.line < 1 then error("Line must be positive.", 0) end
      local tab = read_tab(ctx, "nvim")
      local id = ENSURE_SHOWN[tab.sidebar.kind](ctx.session_id, tab, ctx.block_id)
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

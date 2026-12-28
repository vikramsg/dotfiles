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
  if node.block_id == id then return { node = node, ratio = ratio } end
  local split = node.split
  if not split then return end
  if split.direction == "horizontal" then
    -- Carry the other side's share so the width survives a change of side.
    return find_pane(split.before, id, 1 - split.ratio) or find_pane(split.after, id, split.ratio)
  end
  return find_pane(split.before, id, ratio) or find_pane(split.after, id, ratio)
end

function M.was_hidden(entry)
  return entry.hidden or entry.ratio ~= nil
end

function M.classify_sidebar(root, blocks, entry)
  if not entry then return { kind = "absent" } end
  local pane = find_pane(root, entry.block_id)
  if pane then
    return { kind = "shown", block_id = entry.block_id, ratio = pane.ratio, pane = pane.node }
  end
  if not M.was_hidden(entry) then return { kind = "absent" } end
  for _, block in ipairs(blocks) do
    if block.block_id == entry.block_id and block.placement == "detached" then
      return { kind = "hidden", block_id = entry.block_id, ratio = entry.ratio, columns = entry.columns }
    end
  end
  return { kind = "absent" }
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

  local anchor, side = root, "after"
  local sibling = entries[kind == "nvim" and "browser" or "nvim"]
  local sibling_id = sibling and sibling.block_id
  if kind == "nvim" and sibling_id then
    local split = root.split
    if root.block_id == sibling_id then
      side = "before"
    elseif split and split.direction == "horizontal" and find_pane(split.after, sibling_id) then
      anchor = split.before
    end
  end
  return {
    window_id = window_id, root = root, anchor = anchor, side = side, kind = kind, sibling_id = sibling_id,
    focused_block_id = view.active_window_id == window_id and target.focused_block_id or nil,
    state_id = state_id, sidebar = M.classify_sidebar(root, blocks, entries[kind]),
  }
end

local function remember(session_id, tab, block_id, hidden, ratio, columns)
  must(rex.block(tab.state_id):set_tab{
    session_id = session_id, window_id = tab.window_id, kind = tab.kind, block_id = block_id, hidden = hidden, ratio = ratio,
    columns = columns,
  })
end

local function split_sidebar(session_id, tab, options, focus)
  return must(rex.session.new_split{
    session_id = session_id, anchor_id = tab.anchor.block_id or tab.anchor.split.split_id,
    direction = "horizontal", side = tab.side, focus = focus,
    layout = rex.layout.block{ flavor = TERMINAL, options = options },
  }).block_ids[1]
end

local function start(ctx, tab)
  local session_id = ctx.session_id
  tab.state_id = tab.state_id or must(rex.session.new_block{
    session_id = session_id, flavor = M.state_flavor, idempotency_key = M.state_flavor .. ":" .. session_id,
  }).block_id
  local process = rex.block(ctx.block_id):process{ session_id = session_id } or {}
  local id = split_sidebar(session_id, tab, {
    cwd = (process.foreground or {}).cwd or (process.child or {}).cwd,
    command = SIDEBARS[tab.kind].command,
  }, true)
  remember(session_id, tab, id)
  return id
end

local function first_block(node)
  while node.split do node = node.split.before end
  return node.block_id
end

local function right_column(node, id)
  local parent
  while node.split and node.split.direction == "horizontal" do
    parent, node = node, node.split.after
  end
  if node.block_id == id then return node, parent end
end

local function beside_column(tab, sibling, parent)
  local sidebar = tab.sidebar
  local sibling_width = sibling.rect[3]
  local width
  local columns = sidebar.columns
  local saved_ratio = sidebar.ratio or 0.5
  -- Older entries store only the pre-detach split ratio, relative to the main panes.
  if columns and columns.sibling_id == sibling.block_id then
    width, sibling_width = columns.width, columns.sibling_width
  elseif not parent then
    return tab.kind == "nvim" and 1 - saved_ratio or saved_ratio
  elseif tab.kind == "nvim" then
    width = (1 - saved_ratio) * (parent.rect[3] - sibling_width)
  else
    width = (1 - saved_ratio) * parent.rect[3]
    sibling_width = sibling_width * saved_ratio
  end

  -- The move divides the sibling's space; only an outer-border resize can change the pair's combined width.
  local span = width + sibling_width
  local ratio = (tab.kind == "nvim" and width or sibling_width) / span
  if parent and span < parent.rect[3] and math.abs(span - sibling.rect[3]) > 1e-12 then
    return ratio, 1 - span / parent.rect[3]
  end
  return ratio
end

local function show(ctx, tab)
  local session_id, sidebar = ctx.session_id, tab.sidebar
  local sibling, parent
  if tab.sibling_id then sibling, parent = right_column(tab.root, tab.sibling_id) end
  local anchor, side = tab.anchor.block_id, tab.side
  local ratio = sidebar.columns and 1 - sidebar.columns.width or sidebar.ratio
  local placeholder, border, border_ratio
  if sibling then
    anchor, side = sibling.block_id, tab.kind == "nvim" and "before" or "after"
    ratio, border_ratio = beside_column(tab, sibling, parent)
    if border_ratio then border = first_block(parent.split.before) end
  else
    if ratio and side == "before" then ratio = 1 - ratio end
    if not anchor then
      -- move_block can only anchor to a block, not a split.
      placeholder = split_sidebar(session_id, tab, { command = { "/bin/cat" }, shell = "none" }, false)
      if ratio then border, border_ratio = first_block(tab.anchor), ratio end
      anchor, side, ratio = placeholder, "after", nil
    end
  end
  local _, move_error = rex.session.move_block{
    session_id = session_id, block_id = sidebar.block_id, anchor_block_id = anchor,
    direction = "horizontal", side = side, ratio = ratio,
  }
  if placeholder then must(rex.block(placeholder):close{ session_id = session_id }) end
  if move_error then error(move_error, 0) end
  remember(session_id, tab, sidebar.block_id)
  if border then
    must(rex.session.resize_pane{
      session_id = session_id, direction = "horizontal",
      before_block_id = border, after_block_id = sidebar.block_id, ratio = border_ratio,
    })
  end
  must(rex.session.focus_block{ session_id = session_id, block_id = sidebar.block_id })
  return sidebar.block_id
end

local function hide(ctx, tab)
  local sidebar = tab.sidebar
  local id = sidebar.block_id
  if sidebar.pane == tab.root then error(SIDEBARS[tab.kind].title .. " is this tab's only pane; quit it instead.", 0) end
  local sibling = tab.sibling_id and find_pane(tab.root, tab.sibling_id)
  local columns
  if sibling and sidebar.pane.rect[4] == 1 and sibling.node.rect[4] == 1 then
    columns = { sibling_id = tab.sibling_id, width = sidebar.pane.rect[3], sibling_width = sibling.node.rect[3] }
  end
  must(rex.session.detach_block{ session_id = ctx.session_id, block_id = id })
  remember(ctx.session_id, tab, id, true, sidebar.ratio, columns)
  return { hidden = id }
end

local ENSURE_SHOWN = {
  absent = start,
  hidden = show,
  shown = function(ctx, tab)
    local id = tab.sidebar.block_id
    if tab.focused_block_id ~= id then
      must(rex.session.focus_block{ session_id = ctx.session_id, block_id = id })
    end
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
    "-u", "TMUX", "-u", "TMUX_PANE", "EDITOR=rex-sidebar", "VISUAL=rex-sidebar", binary }
  for _, arg in ipairs(args) do argv[#argv + 1] = arg end
  return argv
end

local function register_tool(name, title, description, tool)
  rex.action{
    name = name, title = title, description = description, category = "Sidebar",
    run = function(ctx)
      local tab = read_tab(ctx, "nvim")
      local id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab)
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
        if tab.sidebar.kind == "shown" then return hide(ctx, tab) end
        return { block_id = ENSURE_SHOWN[tab.sidebar.kind](ctx, tab) }
      end,
    }
  end

  rex.action{
    name = "nvim_open", title = "Open File in Sidebar Neovim", category = "Sidebar",
    args = { path = "string", line = "integer?" },
    run = function(ctx, args)
      if args.line and args.line < 1 then error("Line must be positive.", 0) end
      local tab = read_tab(ctx, "nvim")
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

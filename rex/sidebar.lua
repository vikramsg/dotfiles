local pure = {}
local M = { state_flavor = "dotfiles.sidebar.state", _pure = pure }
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

function M.index_blocks(blocks)
  local detached, state_id = {}, nil
  for _, block in ipairs(blocks) do
    if block.placement == "detached" then detached[block.block_id] = true end
    if not state_id and block.flavor == M.state_flavor then state_id = block.block_id end
  end
  return detached, state_id
end

function M.was_hidden(entry)
  return entry.hidden or entry.ratio ~= nil
end

local function index_anchor(node, first_block)
  return {
    mode = node.block_id and "direct" or "placeholder",
    anchor_id = node.block_id or node.split.split_id,
    resize_block = node.block_id or first_block,
  }
end

function pure.index_panes(root)
  local panes = {}
  local function walk(node, ratio, in_right_subtree)
    if node.block_id then
      panes[node.block_id] = { ratio = ratio, in_right_subtree = in_right_subtree }
      return node.block_id
    end
    local split = node.split
    local horizontal = split.direction == "horizontal"
    -- Store the other side's share at the nearest horizontal split: Rex's ratio is the before pane's share.
    local first = walk(split.before, horizontal and 1 - split.ratio or ratio, in_right_subtree)
    walk(split.after, horizontal and split.ratio or ratio, in_right_subtree or (horizontal and node == root))
    return first
  end
  local split = root.split
  local left = split and split.direction == "horizontal" and split.before
  local first_block = walk(root, nil, false)
  return {
    panes = panes, only_pane = root.block_id,
    anchor = index_anchor(root, first_block),
    left_anchor = left and index_anchor(left, first_block) or nil,
  }
end

local function parse_anchor(root, browser_id)
  local browser = root.panes[browser_id]
  local anchor = browser and browser.in_right_subtree and root.left_anchor or root.anchor
  local side = browser and browser_id == root.only_pane and "before" or "after"
  return anchor, side
end

local function parse_placement(anchor, side, saved_ratio)
  local resize
  if saved_ratio then
    if side == "before" then
      resize = { after = anchor.resize_block, ratio = 1 - saved_ratio }
    else
      resize = { before = anchor.resize_block, ratio = saved_ratio }
    end
  end
  return {
    mode = anchor.mode,
    anchor_id = anchor.anchor_id, side = side, resize = resize,
  }
end

function pure.plan_sidebar(root, detached, entries, kind, focused)
  local entry = entries[kind]
  local id = entry and entry.block_id
  local pane = root.panes[id]
  if pane then
    return {
      kind = "shown", block_id = id, only_pane = root.only_pane == id,
      ratio = pane.ratio, focused = focused == id,
    }
  end
  local browser = kind == "nvim" and entries.browser
  local anchor, side = parse_anchor(root, browser and browser.block_id or nil)
  if detached[id] and M.was_hidden(entry) then
    return { kind = "hidden", block_id = id, placement = parse_placement(anchor, side, entry.ratio) }
  end
  return { kind = "absent", anchor_id = anchor.anchor_id, side = side }
end

local function tab_layout(view, id)
  for _, window in ipairs(view.windows) do
    local tiled, found
    for _, layer in ipairs(window.layers) do
      if not tiled and layer.kind == "tiled" then tiled = layer end
      for _, block in ipairs(layer.blocks or {}) do
        if block.block_id == id then found = true end
      end
    end
    if found then
      if not tiled or not tiled.layout then error("This tab has no tiled panes.", 0) end
      local focused = view.active_window_id == window.window_id and window.focused_block_id
      return window.window_id, pure.index_panes(tiled.layout), focused
    end
  end
  error("Focus a pane in a tab first.", 0)
end

local function read_tab(ctx, kind)
  if not ctx.block_id then error("Focus a pane in a tab first.", 0) end
  local session_id = ctx.session_id
  local view = must(rex.session.view{ session_id = session_id })
  local window_id, layout, focused = tab_layout(view, ctx.block_id)
  local blocks = must(rex.session.list_blocks{ session_id = session_id }).blocks or {}
  local detached, state_id = M.index_blocks(blocks)
  local entries = {}
  if state_id then
    entries = must(rex.block(state_id):get_tab{ session_id = session_id, window_id = window_id }).entries
  end

  return {
    window_id = window_id, state_id = state_id, kind = kind,
    sidebar = pure.plan_sidebar(layout, detached, entries, kind, focused),
  }
end

local function remember(session_id, state_id, tab, block_id, hidden, ratio)
  must(rex.block(state_id):set_tab{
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
  local state_id = tab.state_id or must(rex.session.new_block{
    session_id = session_id, flavor = M.state_flavor, idempotency_key = M.state_flavor .. ":" .. session_id,
  }).block_id
  local process = rex.block(source_block_id):process{ session_id = session_id } or {}
  local id = split_sidebar(session_id, tab.sidebar, {
    cwd = (process.foreground or {}).cwd or (process.child or {}).cwd,
    command = SIDEBARS[tab.kind].command,
  }, true)
  remember(session_id, state_id, tab, id)
  return { block_id = id }
end

local function move_sidebar(session_id, id, anchor_id, side)
  return rex.session.move_block{
    session_id = session_id, block_id = id, anchor_block_id = anchor_id,
    direction = "horizontal", side = side,
  }
end

local PLACE = {
  direct = function(session_id, id, placement)
    must(move_sidebar(session_id, id, placement.anchor_id, placement.side))
  end,
  placeholder = function(session_id, id, placement)
    -- move_block needs a block anchor for the subtree.
    local placeholder = split_sidebar(session_id, placement, { command = { "/bin/cat" }, shell = "none" }, false)
    local _, move_error = move_sidebar(session_id, id, placeholder, "after")
    must(rex.block(placeholder):close{ session_id = session_id })
    if move_error then error(move_error, 0) end
  end,
}

local function show(session_id, tab)
  local id, placement = tab.sidebar.block_id, tab.sidebar.placement
  PLACE[placement.mode](session_id, id, placement)
  remember(session_id, tab.state_id, tab, id)
  local resize = placement.resize
  -- Restore the width after placement and the state write so Rex.app's Autobalance doesn't override it.
  if resize then
    must(rex.session.resize_pane{
      session_id = session_id, direction = "horizontal",
      before_block_id = resize.before or id, after_block_id = resize.after or id, ratio = resize.ratio,
    })
  end
  must(rex.session.focus_block{ session_id = session_id, block_id = id })
  return { block_id = id }
end

local function hide(session_id, tab)
  local sidebar = tab.sidebar
  local id = sidebar.block_id
  if sidebar.only_pane then error(SIDEBARS[tab.kind].title .. " is this tab's only pane; quit it instead.", 0) end
  must(rex.session.detach_block{ session_id = session_id, block_id = id })
  remember(session_id, tab.state_id, tab, id, true, sidebar.ratio)
  return { hidden = id }
end

local function focus_if_needed(session_id, tab)
  local sidebar = tab.sidebar
  if not sidebar.focused then must(rex.session.focus_block{ session_id = session_id, block_id = sidebar.block_id }) end
  return { block_id = sidebar.block_id }
end

local ENSURE_SHOWN = { absent = start, hidden = show, shown = focus_if_needed }
local TOGGLE = { absent = start, hidden = show, shown = hide }

local function ensure_nvim(ctx)
  local tab = read_tab(ctx, "nvim")
  return ENSURE_SHOWN[tab.sidebar.kind](ctx.session_id, tab, ctx.block_id)
end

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
      local result = ensure_nvim(ctx)
      local binary = run({ "mise", "which", tool }, "Find " .. tool)
      nvim_rpc(result.block_id, "show", { argv = tool_argv(binary, TOOLS[tool]), toggle = ctx.block_id == result.block_id })
      return result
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
      local result = ensure_nvim(ctx)
      nvim_rpc(result.block_id, "edit", args)
      return result
    end,
  }

  register_tool("leaf_diff_toggle", "Toggle Leaf Diff",
    "Show this tab's Neovim with a Leaf diff of the branch, untracked files included, against its merge base", "leaf")
  register_tool("rexdiff_toggle", "Toggle rexdiff",
    "Show this tab's Neovim with rexdiff reviewing its directory's changes", "rexdiff")
end

return M

-- New Split and Fork Session; keys.lua binds them. Each reads the pane's block through the
-- server that owns it, runs `mux-split-go` in the pane's Rex session, on the session's host,
-- to decide what to open (see bin/mux_split_go/README.md), and opens that in a split right of
-- the pane.
-- rex.exec.session starts mux-split-go from the host's login shell, whose PATH finds it,
-- and OpenCode's local service file on that host is the one a fork goes to.

-- Rex's default 10 s limit can stop a fork of a long session after OpenCode made it.
-- Rex also ends the whole action 30 s after it starts and then drops what mux-split-go
-- printed, fork included; 25 s stops mux-split-go first, so the action can still report it.
local timeout = 25

-- `mux-split-go --json` prints one JSON object per line for a Rex block: {"forked": <id>} once
-- the fork exists, then the launch, {"cwd": <directory or null>, "argv": [...]}, or
-- {"error": <message>}. Rex returns stdout and stderr as one stream, so any other line, such
-- as the login shell's "command not found", is kept as text.
local function read_output(output, decode)
  local report = { text = {} }
  for raw in output:gmatch("[^\n]+") do
    local line = raw:match("^%s*(.-)%s*$")
    local value = line ~= "" and decode(line)
    if type(value) == "table" and type(value.forked) == "string" then
      report.forked = value.forked
    elseif type(value) == "table" and type(value.error) == "string" then
      report.error = value.error
    elseif type(value) == "table" and type(value.argv) == "table" then
      report.launch = value
    elseif line ~= "" then
      report.text[#report.text + 1] = line
    end
  end
  return report
end

-- One line for Rex's error toast: the diagnostic first, then the fork made before the
-- failure, if any, so it can still be opened.
local function failure(result, report)
  local parts = { report.error }
  for _, line in ipairs(report.text) do parts[#parts + 1] = line end
  local message = table.concat(parts, " "):gsub("%s*\n%s*", " ")
  if result.timed_out then
    message = "mux-split-go did not finish in " .. timeout .. " s" .. (message ~= "" and ": " .. message or "")
  elseif message == "" then
    message = report.forked and "mux-split-go failed after forking" or "mux-split-go failed with no output"
  end
  if report.forked then
    message = message .. " (forked OpenCode session " .. report.forked .. ")"
  end
  return message
end

-- The block's replies in the order mux-split-go needs: the report before the foreground,
-- so a program that exits in between leaves a report no live process owns.
local function read_block(session_id, block_id)
  local block = rex.block(block_id)
  local records, err = block:program_resume_records{ session_id = session_id }
  if not records then error(err, 0) end
  local process
  process, err = block:process{ session_id = session_id }
  if not process then error(err, 0) end
  return rex.json.encode({ program_resume_records = records, process = process })
end

-- Opens launch right of block: focused for New Split; for Fork Session behind the pane, and
-- kept open after OpenCode exits so its pane shows why. Rex starts the command in the
-- pane machine's login shell, so its PATH finds the osc7577 agy wrapper and mise's tools.
local function open_split(session, block, launch, mode)
  local options = { exit = mode.exit }
  if #launch.argv > 0 then options.command = launch.argv end
  if type(launch.cwd) == "string" and launch.cwd ~= "" then options.cwd = launch.cwd end
  local split, err = rex.session.new_split{
    session_id = session,
    anchor_id = block,
    direction = "horizontal",
    side = "after",
    focus = mode.focus,
    layout = rex.layout.block{ flavor = "com.superlogical.terminal.shell", options = options },
  }
  if not split then return nil, err end
  local new = type(split.block_ids) == "table" and split.block_ids[1]
  if type(new) ~= "string" or new == "" then return nil, "Rex's split named no new block" end
  return { new = new, anchor = block }
end

-- Errors use level 0: Rex shows them on one line after "<title> could not be completed.", and a
-- "mux_split.lua:<line>:" prefix would push mux-split-go's message out of view.
local function mux_split_action(name, title, verb, mode)
  rex.action{
    name = name,
    title = title,
    category = "Pane",
    run = function(ctx)
      local session, block = ctx.session_id, ctx.block_id
      if not session or not block then
        error("Focus a Rex pane.", 0)
      end
      local pane = read_block(session, block)
      local result, err = rex.exec.session(
        { "mux-split-go", verb, "--json", "--rex-block", block },
        { env = { MUX_SPLIT_REX_PANE = pane }, timeout = timeout }
      )
      if not result then error(err, 0) end
      local report = read_output(result.output, rex.json.decode)
      if not result.ok then error(failure(result, report), 0) end
      if not report.launch then
        report.error = "mux-split-go printed no launch"
        error(failure(result, report), 0)
      end
      local placement
      placement, err = open_split(session, block, report.launch, mode)
      if not placement then
        report.error = "could not open the split: " .. tostring(err)
        error(failure(result, report), 0)
      end
      return { placement = placement, forked = report.forked }
    end,
  }
end
mux_split_action("mux_split_new", "New Split", "new", { focus = true })
mux_split_action("mux_split_fork", "Fork Session", "fork", { focus = false, exit = { on_completion = false } })

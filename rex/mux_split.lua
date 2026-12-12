-- New Split and Fork Session; keys.lua binds them. Each runs `mux-split` in the pane's Rex
-- session, on the session's host; it reads what the pane shows and decides what to open
-- (see bin/mux_split/README.md).
-- rex.exec.session starts it from the host's login shell, whose PATH finds mux-split,
-- rex and the OpenCode wrapper. The login files may also set REX_SERVER to another
-- server, so the action passes the owning server's endpoint, which wins over them.

-- Rex's default 10 s limit can stop a fork of a long session after OpenCode made it.
-- Rex also ends the whole action 30 s after it starts and then drops what mux-split
-- printed, fork included; 25 s stops mux-split first, so the action can still report it.
local timeout = 25

-- The local Unix socket the server owning the action's session listens on first. Config Lua's
-- API calls go to that server, so for a pane on another machine this is that machine's socket.
local function owning_endpoint()
  local status, err = rex.call("server.status")
  if not status then error(err, 0) end
  for _, listener in ipairs(status.listeners or {}) do
    if listener.primary then
      if listener.transport ~= "unix" then
        error("the Rex server owning this pane listens first on " .. listener.endpoint
          .. ", not a local Unix socket", 0)
      end
      return listener.endpoint
    end
  end
  error("the Rex server owning this pane reports no primary endpoint", 0)
end

-- `mux-split --json` prints one JSON object per line for a Rex block: {"forked": <id>} once
-- the fork exists, then the placement or {"error": <message>}. Rex returns stdout and stderr
-- as one stream, so any other line, such as the login shell's "command not found" or a
-- traceback, is kept as text.
local function read_output(output)
  local report = { text = {} }
  for raw in output:gmatch("[^\n]+") do
    local line = raw:match("^%s*(.-)%s*$")
    local value = line ~= "" and rex.json.decode(line)
    if type(value) == "table" and type(value.forked) == "string" then
      report.forked = value.forked
    elseif type(value) == "table" and type(value.error) == "string" then
      report.error = value.error
    elseif type(value) == "table" and type(value.new) == "string"
      and type(value.anchor) == "string" and type(value.where) == "string" then
      report.placement = value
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
  -- A pydantic error spans several lines; the toast shows one.
  local message = table.concat(parts, " "):gsub("%s*\n%s*", " ")
  if result.timed_out then
    message = "mux-split did not finish in " .. timeout .. " s" .. (message ~= "" and ": " .. message or "")
  elseif message == "" then
    message = report.forked and "mux-split failed after forking" or "mux-split failed with no output"
  end
  if report.forked then
    message = message .. " (forked OpenCode session " .. report.forked .. ")"
  end
  return message
end

-- Errors use level 0: Rex shows them on one line after "<title> could not be completed.", and a
-- "mux_split.lua:<line>:" prefix would push mux-split's message out of view.
local function mux_split_action(name, title, verb)
  rex.action{
    name = name,
    title = title,
    category = "Pane",
    run = function(ctx)
      local session, block = ctx.session_id, ctx.block_id
      if not session or not block then
        error("Focus a Rex pane.", 0)
      end
      -- Before Rex server 1.0.2-preview.1, rex.exec is a plain function without .session.
      if type(rex.exec) ~= "table" or not rex.exec.session then
        error(title .. " needs Rex server 1.0.2-preview.1 or later to run mux-split in the pane's session.", 0)
      end
      local result, err = rex.exec.session(
        { "mux-split", verb, "--json", "--rex-block", block, "--rex-session", session },
        { env = { REX_SERVER = owning_endpoint() }, timeout = timeout }
      )
      if not result then error(err, 0) end
      local report = read_output(result.output)
      if not result.ok then error(failure(result, report), 0) end
      return { placement = report.placement, forked = report.forked }
    end,
  }
end
mux_split_action("mux_split_new", "New Split", "new")
mux_split_action("mux_split_fork", "Fork Session", "fork")

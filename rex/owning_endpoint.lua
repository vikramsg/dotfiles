-- The local Unix socket the server owning the action's session listens on first. Config Lua's
-- API calls go to that server, so for a pane on another machine this is that machine's socket.
return function()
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

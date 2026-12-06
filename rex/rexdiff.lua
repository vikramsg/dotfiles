-- The Mac installer writes this module; config checks and other hosts may lack it.
local installed, configure = pcall(require, "rexdiff_toggle")
if installed then
  configure({ key = "cmd+r" })
elseif not tostring(configure):match("module '?rexdiff_toggle'? not found") then
  error(configure, 0)
end

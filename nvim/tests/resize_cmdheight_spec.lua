local M = {}

function M.run()
	local original = vim.o.cmdheight
	-- Neovim can grow cmdheight from 0 during a resize; the VimResized handler must undo it.
	vim.o.cmdheight = 36
	vim.api.nvim_exec_autocmds("VimResized", {})
	local after = vim.o.cmdheight
	vim.o.cmdheight = original
	assert(after == 0, "VimResized should restore cmdheight to 0, got " .. after)
end

return M

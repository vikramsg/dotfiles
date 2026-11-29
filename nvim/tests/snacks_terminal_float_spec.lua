local M = {}

function M.run()
	local editor_win = vim.api.nvim_get_current_win()
	-- The LazyGit and Ziggity mappings open their program in a float of this style.
	local opts = { win = { style = "lazygit" } }
	local terminal = Snacks.terminal("sleep 60", opts)
	local float = terminal.win
	assert(vim.api.nvim_get_current_win() == float, "the float should have the cursor")
	assert(vim.api.nvim_win_get_config(float).relative ~= "", "the terminal should open in a float")
	local job = vim.b[terminal.buf].terminal_job_id

	vim.cmd.wincmd("p")
	assert(vim.api.nvim_get_current_win() == editor_win, "<C-w>p should go back to the editor window")
	assert(
		vim.wait(1000, function()
			return not vim.api.nvim_win_is_valid(float)
		end, 20),
		"leaving the float should hide it, not leave it drawn over the editor"
	)
	assert(vim.api.nvim_buf_is_valid(terminal.buf), "hiding should keep the terminal buffer")
	assert(vim.fn.jobwait({ job }, 0)[1] == -1, "hiding should keep the program running")

	local shown = Snacks.terminal("sleep 60", opts)
	assert(shown.buf == terminal.buf, "the mapping should show the same terminal again")
	assert(vim.api.nvim_win_is_valid(shown.win), "the mapping should show the hidden float again")
	assert(vim.api.nvim_get_current_win() == shown.win, "the shown float should have the cursor")

	vim.fn.jobstop(job)
	pcall(vim.api.nvim_buf_delete, terminal.buf, { force = true })
	vim.api.nvim_set_current_win(editor_win)
end

return M

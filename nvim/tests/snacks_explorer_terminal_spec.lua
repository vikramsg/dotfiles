local M = {}

local function assert_right_split(win, editor)
	local position = vim.fn.win_screenpos(win)
	local editor_position = vim.fn.win_screenpos(editor)
	assert(
		vim.api.nvim_win_get_config(win).relative == ""
			and position[1] == editor_position[1]
			and position[2] > editor_position[2],
		"the shell should be in a split to the right of the editor"
	)
	assert(vim.api.nvim_win_get_width(win) == 65, "the terminal split should be 65 columns wide")
end

function M.run()
	local cwd = vim.fn.getcwd()
	local root = vim.fn.tempname()
	vim.fn.mkdir(root .. "/selected", "p")
	root = vim.uv.fs_realpath(root)
	local selected = root .. "/selected"
	local columns = vim.o.columns
	local editor = vim.api.nvim_get_current_win()
	local picker, shell_buf
	local ok, err = xpcall(function()
		vim.cmd("cd " .. vim.fn.fnameescape(root))
		vim.o.columns = 160
		picker = Snacks.explorer()
		assert(
			vim.wait(5000, function()
				return picker.list.win:win_valid() and #picker:items() == 2
			end),
			"Explorer should list the root and its subdirectory"
		)
		vim.api.nvim_set_current_win(picker.list.win.win)
		vim.api.nvim_feedkeys("ggj", "mx", false)
		assert(picker:current().file == selected, "Explorer should select the subdirectory")

		local ctrl_t = vim.keycode("<C-t>")
		vim.api.nvim_feedkeys(ctrl_t, "mx", false)
		local buf = vim.api.nvim_get_current_buf()
		local job = assert(vim.b[buf].terminal_job_id, "the shell should start a job")
		shell_buf = buf
		assert(vim.b[buf].snacks_terminal.cwd == selected, "the shell should use the selected directory")
		assert_right_split(vim.api.nvim_get_current_win(), editor)

		vim.cmd.stopinsert()
		vim.api.nvim_set_current_win(editor)
		vim.cmd("cd " .. vim.fn.fnameescape(selected))
		vim.api.nvim_feedkeys(ctrl_t, "mx", false)
		assert(vim.fn.bufwinid(buf) == -1, "editor Ctrl+T should hide the Explorer shell")
		vim.api.nvim_feedkeys(ctrl_t, "mx", false)
		assert(vim.api.nvim_get_current_buf() == buf, "editor Ctrl+T should reopen the same shell buffer")
		assert(vim.b[buf].terminal_job_id == job, "the shell process should survive toggling")
		assert_right_split(vim.api.nvim_get_current_win(), editor)
	end, debug.traceback)

	vim.cmd.stopinsert()
	if shell_buf and vim.api.nvim_buf_is_valid(shell_buf) then
		vim.api.nvim_buf_delete(shell_buf, { force = true })
	end
	local closed = true
	if picker then
		picker:close()
		closed = vim.wait(5000, function()
			return not picker.list.win:win_valid()
		end)
	end
	vim.o.columns = columns
	vim.cmd("cd " .. vim.fn.fnameescape(cwd))
	vim.fn.delete(root, "rf")
	assert(ok, err)
	assert(closed, "Explorer should finish closing before restoring the screen size")
end

return M

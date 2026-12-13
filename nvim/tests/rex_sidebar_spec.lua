local M = {}

local sidebar = require("config.rex_sidebar")

local function is_float(win)
	return vim.api.nvim_win_get_config(win).relative ~= ""
end

-- Terminal floats only: notifications and LSP progress open floats of their own.
local function visible_floats()
	return vim.tbl_filter(function(win)
		return is_float(win) and vim.bo[vim.api.nvim_win_get_buf(win)].buftype == "terminal"
	end, vim.api.nvim_tabpage_list_wins(0))
end

local function settle()
	-- Leaving a float hides it on the next loop iteration.
	vim.wait(50)
end

local function file_with_lines(n)
	local path = vim.fn.tempname() .. ".txt"
	local lines = {}
	for i = 1, n do
		lines[i] = "line " .. i
	end
	assert(vim.fn.writefile(lines, path) == 0)
	return vim.fn.resolve(path)
end

local function show_tool(argv, toggle)
	sidebar.show({ argv = argv, toggle = toggle })
	settle()
end

local function stop(argv)
	local terminal = Snacks.terminal.get(argv, { create = false, win = { style = "lazygit" } })
	if terminal then
		vim.fn.jobstop(vim.b[terminal.buf].terminal_job_id)
		pcall(vim.api.nvim_buf_delete, terminal.buf, { force = true })
	end
end

local function test_show_and_toggle(editor)
	local argv = { "sleep", "60" }
	show_tool(argv, false)
	local float = vim.api.nvim_get_current_win()
	assert(is_float(float), "show should focus the tool's float")
	local config = vim.api.nvim_win_get_config(float)
	assert(config.row == 0 and config.col == 0, "the float should start at Neovim's top left")
	assert(
		vim.api.nvim_win_get_width(float) == vim.o.columns
			and vim.api.nvim_win_get_height(float) >= vim.o.lines - vim.o.cmdheight,
		"the float should cover all of Neovim"
	)
	assert(config.border == nil or config.border == "none", "the float should have no border")
	local buf = vim.api.nvim_get_current_buf()

	show_tool(argv, false)
	assert(vim.api.nvim_get_current_win() == float, "show should never hide a float that has the cursor")

	show_tool(argv, true)
	assert(vim.api.nvim_get_current_win() == editor, "toggle should hide a float that has the cursor")
	assert(#visible_floats() == 0, "the hidden float should not stay drawn")

	show_tool(argv, true)
	assert(vim.api.nvim_get_current_buf() == buf, "toggle should show the same terminal again")
	show_tool({ "sleep", "61" }, false)
	assert(#visible_floats() == 1, "another tool's float should replace this one")
	assert(vim.api.nvim_get_current_buf() ~= buf, "the other tool should get its own terminal")
	show_tool(argv, false)
	assert(vim.api.nvim_get_current_buf() == buf, "show should bring back the first tool's terminal")

	stop(argv)
	stop({ "sleep", "61" })
	vim.api.nvim_set_current_win(editor)

	-- A failed tool keeps its error on screen; the next press starts it again.
	local marker = vim.fn.tempname()
	local failing = { "sh", "-c", 'if [ -e "$0" ]; then sleep 60; else touch "$0"; exit 2; fi', marker }
	show_tool(failing, false)
	local failed = vim.api.nvim_get_current_buf()
	assert(vim.wait(2000, function()
		return vim.fn.jobwait({ vim.b[failed].terminal_job_id }, 0)[1] ~= -1
	end, 20), "the tool should have failed")
	vim.api.nvim_set_current_win(editor)
	show_tool(failing, false)
	local restarted = vim.api.nvim_get_current_buf()
	assert(restarted ~= failed, "a press after a failure should start the tool again")
	assert(vim.fn.jobwait({ vim.b[restarted].terminal_job_id }, 0)[1] == -1, "the new run should be running")
	stop(failing)
	vim.api.nvim_set_current_win(editor)

	-- A tool that exits cleanly, like `q` in Leaf, closes its float; the next press starts it again.
	local quit_marker = vim.fn.tempname()
	local quitting = { "sh", "-c", 'if [ -e "$0" ]; then sleep 60; else touch "$0"; fi', quit_marker }
	show_tool(quitting, false)
	local quit = vim.api.nvim_get_current_buf()
	assert(vim.wait(2000, function()
		return #visible_floats() == 0
	end, 20), "the float should close once the tool exits cleanly")
	vim.api.nvim_set_current_win(editor)
	show_tool(quitting, false)
	local reopened = vim.api.nvim_get_current_buf()
	assert(reopened ~= quit, "a press after a clean exit should start the tool again")
	assert(vim.fn.jobwait({ vim.b[reopened].terminal_job_id }, 0)[1] == -1, "the new run should be running")
	stop(quitting)
	vim.api.nvim_set_current_win(editor)
end

local function test_edit_hides_the_float_and_opens_the_line(editor)
	local path = file_with_lines(40)
	vim.cmd.edit(vim.fn.fnameescape(path))
	vim.cmd("10,30fold")
	vim.api.nvim_buf_set_lines(0, 0, 1, false, { "unsaved change" })
	local buf = vim.api.nvim_get_current_buf()
	vim.cmd.enew()
	local empty = vim.api.nvim_get_current_buf()
	local argv = { "sleep", "62" }
	show_tool(argv, false)

	sidebar.edit({ path = path, line = 20 })
	settle()
	assert(#visible_floats() == 0, "edit should hide the tool's float")
	assert(vim.api.nvim_get_current_win() == editor, "edit should use the editable window")
	assert(vim.api.nvim_get_current_buf() == buf, "edit should reuse the open buffer")
	assert(vim.bo[buf].modified, "the unsaved change should stay")
	assert(not vim.api.nvim_buf_is_valid(empty), "the empty buffer the file replaced should go")
	assert(vim.api.nvim_win_get_cursor(0)[1] == 20, "the cursor should be on the line")
	assert(vim.fn.foldclosed(20) == -1, "the line should not stay folded")
	assert(vim.fn.mode() == "n", "edit should end in Normal mode")

	sidebar.edit({ path = path, line = 400 })
	assert(vim.api.nvim_win_get_cursor(0)[1] == 40, "a line past the end should go to the last line")

	stop(argv)
	vim.bo[buf].modified = false
end

local function test_edit_picks_or_makes_an_editable_window(editor)
	local path = file_with_lines(5)
	vim.cmd.enew()
	vim.cmd("vnew")
	vim.bo.buftype = "nofile"
	local scratch_win, scratch = vim.api.nvim_get_current_win(), vim.api.nvim_get_current_buf()
	sidebar.edit({ path = path, line = 2 })
	assert(vim.api.nvim_get_current_win() == editor, "edit should move to the editable window")
	assert(vim.api.nvim_buf_get_name(0) == path, "the file should open there")
	assert(vim.api.nvim_win_get_buf(scratch_win) == scratch, "the scratch window should keep its buffer")

	vim.api.nvim_set_current_win(scratch_win)
	vim.cmd.only()
	local other = file_with_lines(3)
	local function empty_buffers()
		return #vim.tbl_filter(function(b)
			return vim.api.nvim_buf_get_name(b) == "" and vim.bo[b].buftype == ""
		end, vim.api.nvim_list_bufs())
	end
	local empty = empty_buffers()
	sidebar.edit({ path = other })
	local win = vim.api.nvim_get_current_win()
	assert(win ~= scratch_win and not is_float(win), "with no editable window, edit should make one")
	assert(vim.api.nvim_buf_get_name(0) == other, "the file should open in the new window")
	assert(vim.api.nvim_win_get_buf(scratch_win) == scratch, "the scratch window should keep its buffer")
	assert(empty_buffers() == empty, "the new window's empty buffer should not linger")

	local before = vim.api.nvim_get_current_buf()
	local ok = pcall(sidebar.edit, { path = path .. ".missing" })
	assert(not ok, "a missing file should be refused")
	assert(vim.api.nvim_get_current_buf() == before, "a refused edit should change nothing")
	vim.cmd.only()
end

function M.run()
	vim.cmd.tabnew()
	local editor = vim.api.nvim_get_current_win()
	local arglist = vim.fn.argc()
	test_show_and_toggle(editor)
	test_edit_hides_the_float_and_opens_the_line(editor)
	test_edit_picks_or_makes_an_editable_window(editor)
	assert(vim.fn.argc() == arglist, "edit should not touch the arglist")
	vim.cmd.tabclose()
end

return M

-- Neovim's side of the Rex right sidebar. `rex-sidebar` (bin/rex_sidebar) calls these
-- functions through this Neovim's socket: `tool` to show Leaf or rexdiff in a float, and
-- `edit`, the tools' $EDITOR, to open a file here. Nothing loads this module at startup.
local M = {}

-- A borderless float over the whole of Neovim, as the sidebar column is narrow. It has the
-- LazyGit and Ziggity style, so leaving it hides it and its program keeps running.
local float = {
	win = { style = "lazygit", row = 0, col = 0, width = 0, height = 0, border = "none", backdrop = false },
}

---Shows the terminal running argv in the float, starting it if needed, and focuses it.
---With toggle, a float that has the cursor is hidden instead. A tool that has exited
---starts again.
---@param opts {argv: string[], toggle: boolean}
function M.show(opts)
	-- Snacks keeps a failed tool's terminal so its error stays readable; the next press
	-- replaces it rather than showing the old error. After a clean exit Snacks has closed the
	-- terminal itself, but the lookup can return a window whose buffer is no longer valid.
	local exited = Snacks.terminal.get(opts.argv, vim.tbl_extend("force", float, { create = false }))
	if exited and exited:buf_valid() and vim.fn.jobwait({ vim.b[exited.buf].terminal_job_id }, 0)[1] ~= -1 then
		vim.api.nvim_buf_delete(exited.buf, { force = true })
	end
	if opts.toggle then
		Snacks.terminal.focus(opts.argv, float)
	else
		Snacks.terminal.get(opts.argv, float):show():focus()
	end
	-- A Snacks window can't be returned over RPC.
	return nil
end

local function editable(win)
	return vim.api.nvim_win_get_config(win).relative == ""
		and vim.bo[vim.api.nvim_win_get_buf(win)].buftype == ""
end

---Opens path at line, unfolded, in an editable window of the current tab, and hides the
---tool's float. A buffer already open for path is reused, unsaved changes included.
---@param opts {path: string, line?: integer}
function M.edit(opts)
	if vim.fn.filereadable(opts.path) == 0 then
		error("can't read " .. opts.path, 0)
	end
	for _, terminal in ipairs(Snacks.terminal.list()) do
		if terminal:win_valid() and terminal:is_floating() then
			terminal:hide()
		end
	end
	local win = vim.api.nvim_get_current_win()
	if not editable(win) then
		win = vim.iter(vim.api.nvim_tabpage_list_wins(0)):find(editable)
		if win then
			vim.api.nvim_set_current_win(win)
		else
			vim.cmd("aboveleft vnew")
			win = vim.api.nvim_get_current_win()
		end
	end
	-- bufadd and nvim_win_set_buf, unlike :edit, keep the arglist and switch away from a
	-- modified buffer without E37.
	local buf = vim.fn.bufadd(opts.path)
	vim.bo[buf].buflisted = true
	-- An empty unnamed buffer, such as the one Neovim starts with, goes once the file
	-- replaces it, as :edit would reuse it.
	local previous = vim.api.nvim_win_get_buf(win)
	if
		previous ~= buf
		and vim.api.nvim_buf_get_name(previous) == ""
		and not vim.bo[previous].modified
		and vim.api.nvim_buf_line_count(previous) == 1
		and vim.api.nvim_buf_get_lines(previous, 0, 1, false)[1] == ""
	then
		vim.bo[previous].bufhidden = "wipe"
	end
	vim.api.nvim_win_set_buf(win, buf)
	if opts.line then
		vim.api.nvim_win_set_cursor(win, { math.min(opts.line, vim.api.nvim_buf_line_count(buf)), 0 })
	end
	vim.cmd("normal! zvzz")
	vim.cmd.stopinsert()
end

return M

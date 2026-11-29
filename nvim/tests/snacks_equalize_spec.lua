local M = {}

local function wait_scheduled()
	-- Snacks schedules equalize() after opening a split.
	vim.wait(100, function()
		return false
	end, 10)
end

local function close_all(wins)
	for _, win in ipairs(wins) do
		win:close()
	end
	vim.cmd("only")
end

function M.run()
	vim.cmd("only")
	vim.o.cmdheight = 0
	local full = vim.o.lines - 1

	-- Side by side on the right: a sidebar box (like the explorer's) and a stacking terminal.
	local box = Snacks.win({ position = "right", width = 30, enter = false })
	local term = Snacks.win({ position = "right", width = 30, stack = true, enter = false })
	wait_scheduled()
	assert(vim.o.cmdheight == 0, "side-by-side right splits must not grow cmdheight, got " .. vim.o.cmdheight)
	assert(
		vim.api.nvim_win_get_height(box.win) == full and vim.api.nvim_win_get_height(term.win) == full,
		"side-by-side right splits should stay full height"
	)
	close_all({ term, box })

	-- Two stacking terminals share one column and should still split its height.
	local first = Snacks.win({ position = "right", width = 30, stack = true, enter = false })
	local second = Snacks.win({ position = "right", width = 30, stack = true, enter = false })
	wait_scheduled()
	local h1, h2 = vim.api.nvim_win_get_height(first.win), vim.api.nvim_win_get_height(second.win)
	-- Snacks sizes each to floor(lines / n) without counting the separator, so they can differ by 2.
	assert(math.abs(h1 - h2) <= 2, ("stacked splits should be equalized, got %d and %d"):format(h1, h2))
	assert(vim.o.cmdheight == 0, "stacked splits must not grow cmdheight, got " .. vim.o.cmdheight)
	close_all({ second, first })
end

return M

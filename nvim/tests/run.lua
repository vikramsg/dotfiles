local M = {}

local specs = {
	"tests.editor_wrapping_spec",
	-- Verifies Snacks equalizes only stacked splits, so side-by-side ones don't grow cmdheight.
	"tests.snacks_equalize_spec",
	-- Verifies leaving a tool float hides it while its program keeps running.
	"tests.snacks_terminal_float_spec",
	-- Verifies the Rex sidebar's tool floats and that its editor opens files in an editable window.
	"tests.rex_sidebar_spec",
	-- Exercises CodeDiff's working-tree default and review-mode toggle in a real Git repository.
	"tests.codediff_review_spec",
	-- Verifies the ty LSP configuration and startup command for Python files.
	"tests.lsp_ty_spec",
	-- Verifies Snacks Explorer lists hidden and ignored files by default and reveals them on demand.
	"tests.snacks_explorer_reveal_spec",
	-- Verifies the nvim-treesitter main API, parsers, queries, and file loading.
	"tests.treesitter_main_spec",
	-- Verifies TypeScript and TSX indentation across comments and nested blocks.
	"tests.typescript_indent_spec",
	"tests.snacks_explorer_terminal_spec",
}

function M.run()
	local failures = {}
	local initial_cwd = vim.fn.getcwd()

	for _, spec in ipairs(specs) do
		local cwd = vim.fn.getcwd()
		package.loaded[spec] = nil
		local ok, mod = pcall(require, spec)
		if not ok then
			failures[#failures + 1] = string.format("%s failed to load\n%s", spec, mod)
		elseif type(mod.run) ~= "function" then
			failures[#failures + 1] = string.format("%s is missing a run() function", spec)
		else
			local passed, err = pcall(mod.run)
			if not passed then
				failures[#failures + 1] = string.format("%s failed\n%s", spec, err)
			end
		end
		vim.cmd("cd " .. vim.fn.fnameescape(cwd))
	end

	vim.cmd("cd " .. vim.fn.fnameescape(initial_cwd))

	if #failures > 0 then
		vim.api.nvim_err_writeln(table.concat(failures, "\n\n"))
		vim.cmd("cquit 1")
	end
	return true
end

return M

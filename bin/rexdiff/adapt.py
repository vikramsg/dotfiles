#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Generate a full-height Rex action without modifying upstream's installed module."""

import argparse
from pathlib import Path


def adapt(source: str) -> str:
    """Reject changed upstream edit sites before producing the derived Lua module."""
    open_site = (
        "-- The rex package of rexdiff finds the cwd the same way. The shell flavor\n"
        "-- gives rexdiff the login environment, such as EDITOR.\n"
        "local function open_rexdiff(ctx, placement, direction, config)\n"
    )
    split_site = "  local s = must(rex.session.new_split{\n    anchor_id = ctx.block_id,\n"
    for name, site in (("open_rexdiff declaration", open_site), ("split anchor", split_site)):
        count = source.count(site)
        if count != 1:
            raise ValueError(
                f"rexdiff full-height adaptation: expected one {name}, found {count}; "
                "review the adaptation against the installed upstream version"
            )
    helper = """-- dotfiles: split the tiled root, while upstream keeps the invoking block as agent.
local function tab_split_anchor(ctx)
  local view = must(rex.session.view{ session_id = ctx.session_id })
  for _, window in ipairs(view.windows or {}) do
    for _, layer in ipairs(window.layers or {}) do
      for _, block in ipairs(layer.blocks or {}) do
        if block.block_id == ctx.block_id then
          for _, tiled in ipairs(window.layers or {}) do
            if tiled.kind == "tiled" and tiled.layout then
              local root = tiled.layout
              local anchor = root.split and root.split.split_id or root.block_id
              if anchor then return anchor end
            end
          end
          error("rexdiff: invoking block's tab has no tiled root", 0)
        end
      end
    end
  end
  error("rexdiff: invoking block is not in a tab", 0)
end

"""
    return source.replace(open_site, helper + open_site).replace(
        split_site, "  local s = must(rex.session.new_split{\n    anchor_id = tab_split_anchor(ctx),\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="rexdiff install's generated rexdiff_toggle.lua")
    parser.add_argument("output", type=Path, help="derived action module; must differ from upstream")
    args = parser.parse_args()
    if args.upstream.resolve() == args.output.resolve():
        parser.error("upstream and output must differ; the upstream module must stay unchanged")
    try:
        derived = adapt(args.upstream.read_text())
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    args.output.write_text(derived)


if __name__ == "__main__":
    main()

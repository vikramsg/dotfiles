"""Build payloads in the fake Herdr app's document format."""


def _block(terminal: str) -> dict[str, object]:
    return {"id": f"p-{terminal}", "type": "block", "content": {"terminal": terminal}, "size": {"weight": 1.0}}


def make_space(space_id: str, folder: str, *tabs: list[str]) -> dict[str, object]:
    """Return a space whose tabs nest their terminals in a row holding a column."""
    return {
        "folder": folder,
        "id": space_id,
        "name": "",
        "tabs": [
            {
                "id": f"tb-{space_id}-{i}",
                "name": "",
                "root": {
                    "id": f"tb-{space_id}-{i}",
                    "type": "row",
                    "children": [
                        _block(terminals[0]),
                        {
                            "id": f"s-{space_id}-{i}",
                            "type": "column",
                            "children": [_block(terminal) for terminal in terminals[1:]],
                        },
                    ],
                },
            }
            for i, terminals in enumerate(tabs)
        ],
    }

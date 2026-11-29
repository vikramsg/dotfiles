"""Validate PR titles against Conventional Commits: ``type(scope): summary``."""

import re
import sys
from enum import StrEnum


class TitleType(StrEnum):
    """Conventional Commits types a PR title may start with."""

    BUILD = "build"
    CHORE = "chore"
    CI = "ci"
    DOCS = "docs"
    FEAT = "feat"
    FIX = "fix"
    PERF = "perf"
    REFACTOR = "refactor"
    REVERT = "revert"
    STYLE = "style"
    TEST = "test"


def validate_pr_title(title: str) -> str | None:
    """Return an error for an invalid title, otherwise ``None``.

    The scope is optional and free-form: a lowercase tool, binary or config
    name made of letters, digits, ``-``, ``_`` and ``.``.
    """
    if title != title.strip():
        return "PR title must not have leading or trailing whitespace"
    if "\n" in title or "\r" in title:
        return "PR title must be one line"
    match = re.fullmatch(r"([a-z]+)(?:\(([a-z0-9._-]+)\))?: (\S.*)", title)
    if match is None:
        return "PR title must use 'type(scope): non-empty summary' or 'type: non-empty summary'"
    if match.group(1) not in {title_type.value for title_type in TitleType}:
        return f"PR title type must be one of: {', '.join(TitleType)}"
    return None


def main() -> int:
    title = sys.argv[1] if len(sys.argv) == 2 else ""
    error = validate_pr_title(title)
    if error is not None:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

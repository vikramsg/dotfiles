"""Validate PR titles against Conventional Commits: ``type(scope): summary``."""

import re
import sys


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
    allowed_types = ("build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor", "revert", "style", "test")
    if match.group(1) not in allowed_types:
        return f"PR title type must be one of: {', '.join(allowed_types)}"
    return None


def main() -> int:
    """Validate one command-line argument and report any error to stderr."""
    arguments = sys.argv[1:]
    title = arguments[0] if len(arguments) == 1 else ""
    error = validate_pr_title(title)
    if error is not None:
        sys.stderr.write(f"{error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from pathlib import Path

import pytest

from scripts.validate_pr_title import validate_pr_title

EXPECTED_TYPES = (
    "build",
    "chore",
    "ci",
    "docs",
    "feat",
    "fix",
    "perf",
    "refactor",
    "revert",
    "style",
    "test",
)


def test_unknown_type_reports_allowed_types() -> None:
    # GIVEN
    title = "feature: useful summary"

    # WHEN
    error = validate_pr_title(title)

    # THEN
    assert error == f"PR title type must be one of: {', '.join(EXPECTED_TYPES)}"


@pytest.mark.parametrize("title_type", EXPECTED_TYPES)
@pytest.mark.parametrize("scope", ["", "(ziggity)", "(opener_tunnel)", "(lch-sync)", "(v2.1)"])
def test_allowed_types_are_accepted_with_and_without_scope(title_type: str, scope: str) -> None:
    # GIVEN
    title = f"{title_type}{scope}: useful summary"

    # WHEN
    error = validate_pr_title(title)

    # THEN
    assert error is None


@pytest.mark.parametrize(
    "invalid_title",
    [
        "lch: summary",
        "feature: summary",
        "Fix: summary",
        "chore(): summary",
        "chore(Rex): summary",
        "chore(rex tab): summary",
        "chore(rex/tab): summary",
        "chore(rex: summary",
        "chore (rex): summary",
        "feat(rex)!: summary",
        "chore:summary",
        "chore: ",
        "chore(rex): ",
        " chore: summary",
        "chore: summary ",
        "chore: first\nsecond",
    ],
)
def test_invalid_titles_are_rejected(invalid_title: str) -> None:
    # GIVEN
    # A title outside the convention, supplied by the parameterization.

    # WHEN
    error = validate_pr_title(invalid_title)

    # THEN
    assert error is not None


def test_shell_syntax_is_inert_title_data() -> None:
    # GIVEN
    title = "fix(lch): preserve $(touch /tmp/nope); $HOME"

    # WHEN
    error = validate_pr_title(title)

    # THEN
    assert error is None


def test_workflow_uses_trusted_validator_with_one_time_bootstrap_fallback() -> None:
    # GIVEN
    path = Path(__file__).parents[3] / ".github/workflows/pr-title.yml"

    # WHEN
    workflow = path.read_text()

    # THEN
    assert 'git show "$BASE_SHA:scripts/validate_pr_title.py" > "$validator"' in workflow
    assert 'cp scripts/validate_pr_title.py "$validator"' in workflow
    assert 'python3 "$validator" "$PR_TITLE"' in workflow

import importlib.util
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).parents[3] / "scripts" / "validate_pr_title.py"
SPEC = importlib.util.spec_from_file_location("validate_pr_title", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
TitleType = MODULE.TitleType
validate_pr_title = MODULE.validate_pr_title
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


def test_type_allowlist_is_exact() -> None:
    # GIVEN the agreed Conventional Commits types
    # WHEN the implementation allowlist is inspected
    # THEN additions and removals both fail this contract
    assert tuple(TitleType) == EXPECTED_TYPES


@pytest.mark.parametrize("title_type", EXPECTED_TYPES)
@pytest.mark.parametrize("scope", ["", "(ziggity)", "(opener_tunnel)", "(lch-sync)", "(v2.1)"])
def test_allowed_types_are_accepted_with_and_without_scope(title_type: str, scope: str) -> None:
    # GIVEN an allowed type with no scope or a free-form tool scope
    title = f"{title_type}{scope}: useful summary"

    # WHEN the title is validated
    error = validate_pr_title(title)

    # THEN it is valid
    assert error is None


@pytest.mark.parametrize(
    "title",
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
def test_invalid_titles_are_rejected(title: str) -> None:
    # GIVEN a title outside the convention
    # WHEN the title is validated
    error = validate_pr_title(title)

    # THEN validation explains the failure
    assert error is not None


def test_shell_syntax_is_inert_title_data() -> None:
    # GIVEN shell syntax in an otherwise valid summary
    title = "fix(lch): preserve $(touch /tmp/nope); $HOME"

    # WHEN the title is validated
    error = validate_pr_title(title)

    # THEN it remains ordinary text
    assert error is None


def test_workflow_uses_trusted_validator_with_one_time_bootstrap_fallback() -> None:
    # GIVEN the repository PR-title workflow
    workflow = (Path(__file__).parents[3] / ".github/workflows/pr-title.yml").read_text()

    # WHEN the validator selection is inspected
    # THEN established repositories execute the base revision and only bootstrap uses the PR copy
    assert 'git show "$BASE_SHA:scripts/validate_pr_title.py" > "$validator"' in workflow
    assert 'cp scripts/validate_pr_title.py "$validator"' in workflow
    assert 'python3 "$validator" "$PR_TITLE"' in workflow

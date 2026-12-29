import subprocess
import sys
from pathlib import Path

import pytest

from scripts.lint_markdown_docs import Rule, lint_markdown_docs


@pytest.mark.parametrize(
    "markdown",
    [
        "[chapter](<chapter (one).md#details> 'optional title')",
        "[chapter](chapter%20%28one%29.md?plain=1#details)",
        "[chapter](/docs/chapter%20(one).md)",
        "[chapter][draft]\n\n[draft]: <chapter (one).md>",
        "[chapter](\n<chapter (one).md>\n)",
        "[docs](.)",
        "[section](#details)",
        "[root](/)",
        "[external](https://example.org/another.md)",
        "```markdown\n[example](never.md)\n```",
        "~~~markdown\n[example](never.md)\n~~~",
        "    [example](never.md)",
        "Use ``[example](never.md)`` here.",
        r"\[escaped](never.md)",
    ],
)
def test_top_level_docs_accept_valid_links_and_ignore_examples(repo: Path, git: str, markdown: str) -> None:
    # GIVEN
    docs = repo / "docs"
    docs.mkdir()
    (docs / "README.md").write_text(markdown)
    (docs / "chapter (one).md").touch()
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == []


@pytest.mark.parametrize(
    ("markdown", "destination", "line"),
    [
        ("[missing](missing.md#details)", "missing.md#details", 1),
        ("[reference][ref]\n\n[ref]: missing.py", "missing.py", 1),
        ("![screenshot](missing.png)", "missing.png", 1),
        ("| A |\n| --- |\n| [missing](missing.txt) |", "missing.txt", 3),
        ("[local-only](untracked.md)", "untracked.md", 1),
        ("[outside](../outside.md)", "../outside.md", 1),
        ("[invalid path](%00)", "%00", 1),
    ],
)
def test_missing_or_untracked_destinations_are_broken(
    repo: Path, git: str, markdown: str, destination: str, line: int
) -> None:
    # GIVEN
    (repo / "README.md").write_text(markdown)
    (repo / "untracked.md").touch()
    (repo.parent / "outside.md").touch()
    subprocess.run([git, "add", "README.md"], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == [f"README.md:{line}: {Rule.BROKEN_LINK}: {destination}"]


def test_missing_source_remains_checked_as_a_link_destination(repo: Path, git: str) -> None:
    # GIVEN
    (repo / "README.md").write_text("[guide](guide.md)")
    guide = repo / "guide.md"
    guide.touch()
    subprocess.run([git, "add", "."], cwd=repo, check=True)
    guide.unlink()

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == [f"README.md:1: {Rule.BROKEN_LINK}: guide.md"]


def test_symlink_outside_repo_is_broken(repo: Path, git: str) -> None:
    # GIVEN
    outside = repo.parent / "outside.md"
    outside.touch()
    (repo / "alias.md").symlink_to(outside)
    (repo / "README.md").write_text("[alias](alias.md)")
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == [f"README.md:1: {Rule.BROKEN_LINK}: alias.md"]


@pytest.mark.parametrize(
    ("markdown", "destination"),
    [
        ("[guide](../README.md#install)", "../README.md#install"),
        ("[guide](..)", ".."),
        (
            "[guide](https://github.com/vikramsg/dotfiles/blob/main/README.md)",
            "https://github.com/vikramsg/dotfiles/blob/main/README.md",
        ),
        (
            "[guide](https://raw.githubusercontent.com/vikramsg/dotfiles/HEAD/README.md)",
            "https://raw.githubusercontent.com/vikramsg/dotfiles/HEAD/README.md",
        ),
        (
            "See https://github.com/vikramsg/dotfiles/blob/main/README.md.",
            "https://github.com/vikramsg/dotfiles/blob/main/README.md",
        ),
        (
            "See (https://raw.githubusercontent.com/vikramsg/dotfiles/HEAD/README.md).",
            "https://raw.githubusercontent.com/vikramsg/dotfiles/HEAD/README.md",
        ),
    ],
)
def test_reference_doc_cannot_link_to_local_markdown(repo: Path, git: str, markdown: str, destination: str) -> None:
    # GIVEN
    (repo / "README.md").touch()
    doc = repo / "docs/agents/guide.md"
    doc.parent.mkdir(parents=True)
    (doc.parent.parent / "README.md").touch()
    doc.write_text(markdown)
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == [f"docs/agents/guide.md:1: {Rule.DOC_HIERARCHY}: {destination}"]


def test_reference_doc_can_link_to_itself_code_and_external_sources(repo: Path, git: str) -> None:
    # GIVEN
    (repo / "config.toml").touch()
    skill = repo / ".agents/skills/example"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").touch()
    (skill / "run.py").touch()
    (repo / "guide.md").write_text(
        "[fragment](#details) [self](guide.md#details) [config](config.toml) "
        "[source](.agents/skills/example/run.py) "
        "[upstream](https://example.com/README.md) "
        "[evidence](https://github.com/vikramsg/dotfiles/blob/"
        "b84fe66a59cc46ba564de0cb939c64b2eb8090e7/old-guide.md)"
    )
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == []


@pytest.mark.parametrize(
    ("markdown", "destination"),
    [
        ("[guide](README.md)", "README.md"),
        ("[guide](.)", "."),
        (
            "[guide](https://example.com/docs/README.md?plain=1)",
            "https://example.com/docs/README.md?plain=1",
        ),
        (
            "See https://example.com/docs/README.md?plain=1.",
            "https://example.com/docs/README.md?plain=1",
        ),
    ],
)
def test_skill_entry_cannot_link_to_a_readme(repo: Path, git: str, markdown: str, destination: str) -> None:
    # GIVEN
    skill = repo / ".agents/skills/example"
    skill.mkdir(parents=True)
    (skill / "README.md").touch()
    (skill / "SKILL.md").write_text(f"---\nname: example\n---\n\n{markdown}\n")
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == [f".agents/skills/example/SKILL.md:5: {Rule.SKILL_README}: {destination}"]


@pytest.mark.parametrize(
    ("source", "markdown", "citation"),
    [
        (".agents/skills/first/SKILL.md", "[run](../other/run.py)", "../other/run.py"),
        (".agents/skills/first/SKILL.md", "[the skill](../other/)", "../other/"),
        (
            ".agents/skills/first/references/use.md",
            "[run](../../other/run.py)",
            "../../other/run.py",
        ),
        (
            ".agents/skills/first/references/use.md",
            "Run `uv run ../../other/run.py`.",
            "../../other/run.py",
        ),
        (
            "skills/first/SKILL.md",
            "Read .agents/skills/other/run.py.",
            ".agents/skills/other/run.py",
        ),
        (
            "bin/tool/skills/first/SKILL.md",
            "Look at (`.agents/skills/other/run.py`).",
            ".agents/skills/other/run.py",
        ),
    ],
)
def test_skill_guidance_cannot_cite_another_skills_internals(
    repo: Path, git: str, source: str, markdown: str, citation: str
) -> None:
    # GIVEN
    other = repo / ".agents/skills/other"
    other.mkdir(parents=True)
    (other / "run.py").touch()
    guide = repo / source
    guide.parent.mkdir(parents=True)
    owner = guide.parent.parent if guide.parent.name == "references" else guide.parent
    (owner / "SKILL.md").touch()
    guide.write_text(markdown)
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == [f"{source}:1: {Rule.CROSS_SKILL}: {citation}"]


def test_skill_can_use_its_own_reference_or_name_another_skill(repo: Path, git: str) -> None:
    # GIVEN
    first = repo / ".agents/skills/first"
    other = repo / ".agents/skills/other"
    (first / "references").mkdir(parents=True)
    other.mkdir()
    (other / "SKILL.md").touch()
    (first / "references/guide.md").touch()
    (first / "SKILL.md").write_text(
        "---\nname: first\ndescription: '[example](missing.md)'\n---\n\n"
        "Load the `other` skill, then read [the guide](references/guide.md).\n\n"
        "`[example](../other/SKILL.md)`\n\n"
        "`https://example.com/README.md`\n\n"
        "[https://example.com/README.md](https://example.com)\n\n"
        "```sh\nuv run ../other/run.py\nhttps://example.com/README.md\n```"
    )
    subprocess.run([git, "add", "."], cwd=repo, check=True)

    # WHEN
    violations = lint_markdown_docs(repo)

    # THEN
    assert violations == []


def test_cli_checks_tracked_plans_from_a_nested_directory(repo: Path, git: str) -> None:
    # GIVEN
    script = Path(__file__).parents[3] / "scripts/lint_markdown_docs.py"
    archive = repo / ".archive"
    archive.mkdir()
    (archive / "old.md").write_text("[archived](missing.md)")
    plans = repo / ".agents/plans"
    plans.mkdir(parents=True)
    tracked = plans / "tracked.md"
    tracked.touch()
    subprocess.run([git, "add", "."], cwd=repo, check=True)
    tracked.write_text("[active](missing.md)")
    (plans / "untracked.md").write_text("[scratch](missing.md)")

    # WHEN
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=plans,
        capture_output=True,
        text=True,
        check=False,
    )

    # THEN
    assert result.returncode == 1
    assert result.stderr.splitlines() == [
        f".agents/plans/tracked.md:1: {Rule.BROKEN_LINK}: missing.md",
        f".agents/plans/tracked.md:1: {Rule.DOC_HIERARCHY}: missing.md",
    ]


@pytest.fixture
def repo(tmp_path: Path, git: str) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run([git, "init", "--quiet"], cwd=root, check=True)
    return root

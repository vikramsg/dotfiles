"""Check tracked Markdown links in the current Git worktree without editing it.

Usage: uv run --locked --group dev python -m scripts.lint_markdown_docs
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

if TYPE_CHECKING:
    from collections.abc import Iterator
    from collections.abc import Set as AbstractSet

    from markdown_it.token import Token


class Rule(StrEnum):
    """Diagnostic codes printed by the Markdown check."""

    BROKEN_LINK = "broken-link"
    DOC_HIERARCHY = "doc-hierarchy"
    SKILL_README = "skill-readme"
    CROSS_SKILL = "cross-skill"


def _git_output(*args: str, cwd: Path | None = None) -> bytes:
    git = shutil.which("git")
    if git is None:
        raise FileNotFoundError("Git executable not found")
    return subprocess.run([Path(git).absolute(), *args], cwd=cwd, check=True, stdout=subprocess.PIPE).stdout


def _tracked_paths(root: Path) -> set[Path]:
    paths = _git_output("ls-files", "-z", cwd=root)
    return {root / os.fsdecode(name) for name in paths.split(b"\0") if name}


def _skill_for(path: Path, skills: AbstractSet[Path]) -> Path | None:
    return next((ancestor for ancestor in (path, *path.parents) if ancestor in skills), None)


def _is_skill_guidance(source: Path, skill: Path | None) -> bool:
    if skill is None:
        return False
    within_skill = source.relative_to(skill)
    return within_skill == Path("SKILL.md") or within_skill.parts[0] == "references"


def _markdown_without_frontmatter(text: str) -> str:
    frontmatter = re.match(
        r"\A---[ \t]*\n(?=[\w-]+[ \t]*:).*?^(?:---|\.\.\.)[ \t]*$",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if frontmatter is None:
        return text
    return "\n" * frontmatter[0].count("\n") + text[frontmatter.end() :]


def _github_worktree_path(host: str, path: str) -> str | None:
    if host in {"github.com", "www.github.com"}:
        match = re.fullmatch(r"(?i:/vikramsg/dotfiles)/(?:blob|tree|raw)/(?:main|HEAD)(/.*)?", path)
    elif host == "raw.githubusercontent.com":
        match = re.fullmatch(r"(?i:/vikramsg/dotfiles)/(?:main|HEAD)(/.*)?", path)
    else:
        return None
    if match is None:
        return None
    (checkout_path,) = match.groups(default="/")
    return checkout_path


def _local_target(root: Path, source: Path, destination: str) -> Path:
    if destination.startswith("/"):
        return root / destination.lstrip("/")
    return source.parent / destination


def _readme_name(path: str) -> bool:
    return PurePosixPath(path).name.lower() == "readme.md"


def _document_link_rules(
    source: Path,
    lexical: Path,
    real: Path,
    entries: AbstractSet[Path],
    skills: AbstractSet[Path],
    skill: Path | None,
) -> Iterator[Rule]:
    readme = any(_readme_name(path.name) or path / "README.md" in entries for path in (lexical, real))
    if skill is not None and source == skill / "SKILL.md" and readme:
        yield Rule.SKILL_README
    reference = source.name not in {"AGENTS.md", "REVIEW.md", "SKILL.md", "README.md"}
    if reference and real != source and (readme or any(path.suffix.lower() == ".md" for path in (lexical, real))):
        yield Rule.DOC_HIERARCHY
    if _is_skill_guidance(source, skill) and any(
        owner is not None and owner != skill for owner in (_skill_for(lexical, skills), _skill_for(real, skills))
    ):
        yield Rule.CROSS_SKILL


def _link_rules(
    root: Path,
    source: Path,
    href: str,
    *,
    image: bool,
    entries: AbstractSet[Path],
    skills: AbstractSet[Path],
) -> Iterator[Rule]:
    url = urlsplit(href)
    destination = unquote(url.path)
    skill = _skill_for(source, skills)
    skill_entry = skill is not None and source == skill / "SKILL.md"
    if not destination:
        return

    relative = not url.scheme and not url.netloc
    if not relative:
        github_path = _github_worktree_path(url.hostname or "", destination)
        if github_path is None:
            if skill_entry and not image and _readme_name(destination):
                yield Rule.SKILL_README
            return
        destination = github_path

    if "\0" in destination:
        if relative:
            yield Rule.BROKEN_LINK
        return
    target = _local_target(root, source, destination)
    lexical = Path(os.path.normpath(target))
    real = target.resolve()
    inside = lexical.is_relative_to(root) and real.is_relative_to(root)
    if relative and (
        not inside or lexical not in entries or real not in entries or not (target.is_file() or target.is_dir())
    ):
        yield Rule.BROKEN_LINK
    if not image:
        yield from _document_link_rules(source, lexical, real, entries, skills, skill)


def _foreign_skill_citations(
    root: Path, source: Path, text: str, skill: Path, skills: AbstractSet[Path]
) -> Iterator[str]:
    for match in re.finditer(r"(?<!\]\()(?<![\w./$~%:])(?:\.\.?/|/|(?:[\w.-]+/)*skills/)[\w./%-]+", text):
        citation = match[0].rstrip(".")
        destination = unquote(citation)
        if "\0" in destination:
            continue
        candidate = (
            _local_target(root, source, destination)
            if destination.startswith((".", "/")) and not destination.startswith(".agents/")
            else root / destination
        )
        for target in (Path(os.path.normpath(candidate)), candidate.resolve()):
            owner = _skill_for(target, skills)
            if owner is not None and owner != skill:
                yield citation
                break


def _block_violations(
    root: Path,
    source: Path,
    block: Token,
    entries: AbstractSet[Path],
    skills: AbstractSet[Path],
) -> Iterator[str]:
    if block.map is None or block.children is None:
        return
    location = f"{source.relative_to(root).as_posix()}:{block.map[0] + 1}"
    skill = _skill_for(source, skills)
    in_link = False
    for token in block.children:
        if token.type in {"link_open", "image"}:
            image = token.type == "image"
            href = token.attrGet("src" if image else "href")
            if isinstance(href, str):
                for rule in _link_rules(root, source, href, image=image, entries=entries, skills=skills):
                    yield f"{location}: {rule}: {href}"
            in_link = in_link or not image
        elif token.type == "link_close":
            in_link = False
        elif (
            not in_link
            and skill is not None
            and _is_skill_guidance(source, skill)
            and token.type in {"text", "code_inline"}
        ):
            for citation in _foreign_skill_citations(root, source, token.content, skill, skills):
                yield f"{location}: {Rule.CROSS_SKILL}: {citation}"


def lint_markdown_docs(root: Path) -> list[str]:
    """Return diagnostics in tracked-file and source order for a Git worktree."""
    root = root.resolve()
    tracked = _tracked_paths(root)
    directories = {parent for path in tracked for parent in path.parents if parent.is_relative_to(root)}
    entries = tracked | directories
    sources = sorted(path for path in tracked if path.suffix == ".md" and path.relative_to(root).parts[0] != ".archive")
    skills = {path for path in directories if path.parent in {root / ".agents/skills", root / "skills"}} | {
        path.parent for path in sources if path.name == "SKILL.md" and path.parent.parent.name == "skills"
    }
    parser = MarkdownIt("commonmark", {"linkify": True}).enable(["table", "linkify"])
    violations = []
    for source in sources:
        if not source.is_file() or not source.resolve().is_relative_to(root):
            continue
        text = source.read_text(encoding="utf-8")
        if source.name == "SKILL.md":
            text = _markdown_without_frontmatter(text)
        for block in parser.parse(text):
            violations.extend(_block_violations(root, source, block, entries, skills))
    return violations


def main() -> int:
    """Print violations and exit 1, or exit 0 for a clean checkout."""
    argparse.ArgumentParser(description="Check tracked Markdown links.").parse_args()
    try:
        top_level = _git_output("rev-parse", "--show-toplevel")
        root = Path(os.fsdecode(top_level.removesuffix(b"\n")))
        violations = lint_markdown_docs(root)
    except subprocess.CalledProcessError:
        return 2
    except FileNotFoundError as error:
        sys.stderr.write(f"{error}\n")
        return 2
    for violation in violations:
        sys.stderr.write(f"{violation}\n")
    return int(bool(violations))


if __name__ == "__main__":
    raise SystemExit(main())

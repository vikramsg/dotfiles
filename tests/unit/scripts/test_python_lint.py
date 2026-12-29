"""Exercise the shared checker against isolated Python projects."""

import subprocess
import sys
from pathlib import Path
from textwrap import dedent, indent

import pytest


def test_default_layout_reports_values_and_private_order(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    source = tmp_path / "src" / "example.py"
    source.parent.mkdir()
    source.write_text(
        dedent("""\
        from typing import TypeAlias as Alias, TypeVar

        type NewAlias = int
        OldAlias: Alias = str
        T = TypeVar("T")
        declared: int
        CACHE = {}
        if __name__ == "__main__":
            (state := 1)
        class Model:
            value = 3
        def public():
            cache = []
            return cache, CACHE, state
        @staticmethod
        async def _late():
            return public()
        """),
        encoding="utf-8",
    )

    # WHEN
    result = subprocess.run([*checker], cwd=tmp_path, capture_output=True, text=True, check=False)

    # THEN
    assert result.returncode == 1, result.stderr
    rules = {"AP-1", "private-first"}
    diagnostics = [line.split(":", 3)[:3] for line in result.stdout.splitlines()]
    assert [parts for parts in diagnostics if parts[2].strip() in rules] == [
        ["src/example.py", "7", " AP-1"],
        ["src/example.py", "9", " AP-1"],
        ["src/example.py", "16", " private-first"],
    ]


def test_flat_layout_checks_environment_boundary(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    package = tmp_path / "flat_tool"
    package.mkdir()
    for name in ("cli.py", "config.py", "worker.py"):
        (package / name).write_text(
            dedent("""\
            import os as system
            from os import environ as env
            def read():
                import sys as runtime
                return system.getenv("HOME"), env["PATH"], runtime.platform
            def from_process():
                import os as runtime
                return runtime.environ
            if __name__ == "__main__":
                read(), from_process()
            """),
            encoding="utf-8",
        )

    # WHEN
    result = subprocess.run(
        [*checker, "--prod", package.name], cwd=tmp_path, capture_output=True, text=True, check=False
    )

    # THEN
    assert result.returncode == 1, result.stderr
    assert [line.split(":", 3)[:3] for line in result.stdout.splitlines()] == [
        ["flat_tool/worker.py", "2", " environment-boundary"],
        ["flat_tool/worker.py", "5", " environment-boundary"],
        ["flat_tool/worker.py", "8", " environment-boundary"],
    ]


def test_explicit_test_path_checks_order_helpers_and_assertions(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    production = tmp_path / "module.py"
    production.touch()
    tests = tmp_path / "specs"
    tests.mkdir()
    (tests / "test_features.py").write_text(
        dedent("""\
        from pytest import fixture as setup
        @setup(name="top")
        async def _top():
            return "top"
        def test_first(top):
            from builtins import isinstance as has_type
            assert top == "top" and has_type(top, str)
        @setup
        def middle():
            yield 1
        class TestFeatures:
            def test_second(self, middle):
                from builtins import isinstance as has_type
                assert middle == 1, has_type(middle, int)
        @setup
        def bottom():
            return 2
        def extra_helper():
            return bottom
        """),
        encoding="utf-8",
    )

    # WHEN
    result = subprocess.run(
        [*checker, "--prod", production.name, "--tests", tests.name],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    # THEN
    assert result.returncode == 1, result.stderr
    assert [(int(line.split(":")[1]), line.split(":")[2].strip()) for line in result.stdout.splitlines()] == [
        (3, "PY-2"),
        (7, "no-isinstance-assertion"),
        (9, "PY-2"),
        (18, "AP-17"),
        (18, "PY-1"),
    ]


@pytest.mark.parametrize(
    "definition",
    [
        "def helper():\n    return lambda value: value",
        "def helper():\n    return report",
        "def helper():\n    callback = bind(report, 'ready')\n    yield callback",
        "async def helper() -> Callback[[], str]:\n    return factory()",
        "def helper():\n    return CallbackFake()",
        "def helper():\n    return CallbackFake",
    ],
)
def test_root_conftest_rejects_callable_fixtures(tmp_path: Path, checker: list[str], definition: str) -> None:
    # GIVEN
    (tmp_path / "src").mkdir()
    (tmp_path / "conftest.py").write_text(
        "from typing import Callable as Callback\n"
        "from functools import partial as bind\n"
        "import pytest as pt\n"
        "def report(state):\n    return state\n"
        "class CallbackFake:\n    def __call__(self):\n        return 1\n"
        "@pt.fixture()\n"
        f"{definition}\n",
        encoding="utf-8",
    )

    # WHEN
    result = subprocess.run(checker, cwd=tmp_path, capture_output=True, text=True, check=False)

    # THEN
    assert result.returncode == 1, result.stderr
    assert "conftest.py:4: PY-1:" in result.stdout
    assert "conftest.py:10: PY-1: Return concrete setup from the fixture." in result.stdout


def test_pytest_hooks_are_recognized_only_in_conftest(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    hook = "def pytest_configure():\n    pass\n"
    (tmp_path / "conftest.py").write_text(hook, encoding="utf-8")
    (tmp_path / "tests" / "test_example.py").write_text(hook, encoding="utf-8")

    # WHEN
    result = subprocess.run(checker, cwd=tmp_path, capture_output=True, text=True, check=False)

    # THEN
    assert result.returncode == 1, result.stderr
    assert [line.split(":", 3)[:3] for line in result.stdout.splitlines()] == [
        ["tests/test_example.py", "1", " AP-17"],
        ["tests/test_example.py", "1", " PY-1"],
    ]


@pytest.mark.parametrize(
    ("body", "has_callable"),
    [
        pytest.param(
            "if flag:\n    value = lambda: 1\nelse:\n    value = 0\nreturn value\n",
            True,
            id="if-else-return",
        ),
        pytest.param(
            "match flag:\n    case True:\n        value = lambda: 1\n    case _:\n        value = 0\nyield value\n",
            True,
            id="match-yield",
        ),
        pytest.param(
            "value = lambda: 1\nif flag:\n    value = 0\nreturn value\n",
            True,
            id="implicit-else",
        ),
        pytest.param(
            "if flag:\n    value = lambda: 1\nelse:\n    value = 0\nvalue = 2\nreturn value\n",
            False,
            id="unconditional-overwrite",
        ),
        pytest.param(
            "value = lambda: 1\n"
            "match flag:\n    case True:\n        value = 0\n    case _:\n        value = 2\n"
            "return value\n",
            False,
            id="exhaustive-match-overwrites",
        ),
    ],
)
def test_callable_bindings_join_across_fixture_branches(
    tmp_path: Path, checker: list[str], body: str, *, has_callable: bool
) -> None:
    # GIVEN
    (tmp_path / "src").mkdir()
    fixture = "import pytest\n@pytest.fixture\ndef data(flag):\n" + indent(body, "    ")
    (tmp_path / "conftest.py").write_text(fixture, encoding="utf-8")

    # WHEN
    result = subprocess.run(checker, cwd=tmp_path, capture_output=True, text=True, check=False)

    # THEN
    assert result.returncode == int(has_callable), result.stdout + result.stderr
    assert ("conftest.py:3: PY-1:" in result.stdout) == has_callable


def test_registered_callbacks_do_not_hide_same_named_dead_code(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    package = tmp_path / "tool"
    package.mkdir()
    (tmp_path / "pyproject.toml").write_text('[project.scripts]\ntool = "tool.cli:run"\n', encoding="utf-8")
    (package / "cli.py").write_text(
        dedent("""\
        from pydantic import BaseModel, model_validator as validate

        class Record(BaseModel):
            @validate(mode="after")
            def verified(self):
                return self

        def run():
            return Record()
        """),
        encoding="utf-8",
    )
    (package / "dead.py").write_text("def run():\n    return 1\n", encoding="utf-8")

    # WHEN
    result = subprocess.run(
        [*checker, "--prod", package.name], cwd=tmp_path, capture_output=True, text=True, check=False
    )

    # THEN
    assert result.returncode == 1, result.stderr
    assert result.stdout == "tool/dead.py:1: AP-17: unused function 'run'\n"


def test_class_fixture_must_follow_tests_and_return_data(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    (tmp_path / "src").mkdir()
    test = tmp_path / "test_class.py"
    test.write_text(
        dedent("""\
        import pytest
        class TestReport:
            @pytest.fixture
            def data(self):
                return lambda: 1
            def test_value(self, data):
                assert data() == 1
        """),
        encoding="utf-8",
    )

    # WHEN
    result = subprocess.run([*checker, "--tests", test.name], cwd=tmp_path, capture_output=True, text=True, check=False)

    # THEN
    assert result.returncode == 1, result.stderr
    assert [line.split(":", 3)[:3] for line in result.stdout.splitlines()] == [
        ["test_class.py", "4", " PY-1"],
        ["test_class.py", "4", " PY-2"],
    ]


def test_reports_test_only_production_code_as_well_as_dead_test_code(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    source, tests = tmp_path / "src", tmp_path / "tests"
    source.mkdir()
    tests.mkdir()
    (source / "example.py").write_text("def value():\n    return 1\n", encoding="utf-8")
    (tests / "test_example.py").write_text(
        dedent("""\
        import pytest
        from example import value
        def test_fixture(data):
            assert data == value()
        @pytest.fixture()
        def data():
            return 1
        """),
        encoding="utf-8",
    )
    (tests / "fakes.py").write_text("def unused_fake():\n    return 2\n", encoding="utf-8")

    # WHEN
    result = subprocess.run(checker, cwd=tmp_path, capture_output=True, text=True, check=False)

    # THEN
    assert result.returncode == 1, result.stderr
    assert result.stdout.splitlines() == [
        "src/example.py:1: AP-17: unused function 'value'",
        "tests/fakes.py:1: AP-17: unused function 'unused_fake'",
    ]


def test_clean_project_passes_with_one_test_file(tmp_path: Path, checker: list[str]) -> None:
    # GIVEN
    source = tmp_path / "config.py"
    source.write_text(
        "import os\nPATH = os.environ.get('PATH')\nif __name__ == '__main__':\n    print(PATH)\n",
        encoding="utf-8",
    )
    test = tmp_path / "example_test.py"
    test.write_text(
        dedent("""\
        import pytest
        def test_example(data):
            assert data == 1
        @pytest.fixture(name="data")
        def _data():
            return 1
        """),
        encoding="utf-8",
    )

    # WHEN
    result = subprocess.run(
        [*checker, "--prod", source.name, "--tests", test.name],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    # THEN
    assert result.returncode == 0, result.stdout + result.stderr
    assert not result.stdout


@pytest.fixture
def checker() -> list[str]:
    script = Path(__file__).resolve().parents[3] / "scripts/lint/python/check.py"
    return [sys.executable, str(script)]

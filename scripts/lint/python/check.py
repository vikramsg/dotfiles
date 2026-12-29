#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["vulture"]
# ///
"""Check Python structure and dead code from the current project's directory."""

import argparse
import ast
import sys
import tomllib
from pathlib import Path
from tokenize import open as open_source
from typing import TYPE_CHECKING, NamedTuple

from vulture import Vulture

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

type Function = ast.FunctionDef | ast.AsyncFunctionDef
type Binding = dict[str, str]
type Location = tuple[Path, int]


class Finding(NamedTuple):
    """A source line and the rule it violates."""

    path: Path
    line: int
    rule: str
    message: str


class Module(NamedTuple):
    """Parsed source and its imported names."""

    path: Path
    source: str
    tree: ast.Module
    imports: Binding


def _scope_nodes(node: ast.AST) -> Iterator[ast.AST]:
    yield node
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        for child in ast.iter_child_nodes(node):
            yield from _scope_nodes(child)


def _imported_names(nodes: Iterable[ast.AST]) -> Binding:
    names = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.partition(".")[0]
                names[alias.asname or top] = alias.name if alias.asname is not None else top
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            names.update({alias.asname or alias.name: f"{node.module}.{alias.name}" for alias in node.names})
    return names


def _nodes_with_imports(node: ast.AST, imports: Binding) -> Iterator[tuple[ast.AST, Binding]]:
    yield node, imports
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        inner = imports | _imported_names(child for stmt in node.body for child in _scope_nodes(stmt))
        for child in ast.iter_child_nodes(node):
            yield from _nodes_with_imports(child, inner if child in node.body else imports)
    else:
        for child in ast.iter_child_nodes(node):
            yield from _nodes_with_imports(child, imports)


def _qualified(expr: ast.expr, imports: Binding) -> str:
    if isinstance(expr, ast.Name):
        return imports.get(expr.id, expr.id)
    if isinstance(expr, ast.Attribute):
        return f"{_qualified(expr.value, imports)}.{expr.attr}"
    return ""


def _has_decorator(function: Function, imports: Binding, *names: str) -> bool:
    return any(
        _qualified(decorator.func if isinstance(decorator, ast.Call) else decorator, imports) in names
        for decorator in function.decorator_list
    )


def _is_type_definition(node: ast.Assign | ast.AnnAssign, imports: Binding) -> bool:
    if isinstance(node, ast.AnnAssign) and _qualified(node.annotation, imports) in (
        "typing.TypeAlias",
        "typing_extensions.TypeAlias",
    ):
        return True
    if not isinstance(node.value, ast.Call):
        return False
    name = _qualified(node.value.func, imports)
    if name == "collections.namedtuple":
        return True
    module, _, factory = name.rpartition(".")
    return module in ("typing", "typing_extensions") and factory in (
        "NamedTuple",
        "NewType",
        "ParamSpec",
        "TypeAliasType",
        "TypedDict",
        "TypeVar",
        "TypeVarTuple",
    )


def _module_values(module: Module, scope: Iterable[ast.AST]) -> Iterator[Finding]:
    for node in scope:
        match node:
            case ast.AnnAssign(value=None):
                continue
            case ast.Assign() | ast.AnnAssign() if _is_type_definition(node, module.imports):
                continue
            case ast.Assign() | ast.AnnAssign() | ast.AugAssign() | ast.NamedExpr():
                yield Finding(
                    module.path,
                    node.lineno,
                    "AP-1",
                    "Give the value a model, config, or caller.",
                )


def _environment_access(module: Module) -> Iterator[Finding]:
    for node, imports in _nodes_with_imports(module.tree, module.imports):
        match node:
            case ast.Attribute() if _qualified(node, imports) in (
                "os.environ",
                "os.getenv",
            ):
                pass
            case ast.ImportFrom(module="os", level=0) if any(
                alias.name in ("environ", "getenv") for alias in node.names
            ):
                pass
            case _:
                continue
        yield Finding(module.path, node.lineno, "environment-boundary", "Read the environment in cli.py or config.py.")


def _callable_expression(expr: ast.expr, functions: set[str], factories: set[str], imports: Binding) -> bool:
    match expr:
        case ast.Lambda():
            return True
        case ast.Name(id=name):
            return name in functions or _qualified(expr, imports) == "functools.partial"
        case ast.Attribute():
            return _qualified(expr, imports) == "functools.partial"
        case ast.Call(func=func):
            return _qualified(func, imports) == "functools.partial" or (
                isinstance(func, ast.Name) and func.id in factories
            )
        case ast.IfExp(body=body, orelse=other):
            return _callable_expression(body, functions, factories, imports) or _callable_expression(
                other, functions, factories, imports
            )
        case _:
            return False


def _irrefutable(pattern: ast.pattern) -> bool:
    match pattern:
        case ast.MatchAs(pattern=inner):
            return inner is None or _irrefutable(inner)
        case ast.MatchOr(patterns=patterns):
            return any(_irrefutable(option) for option in patterns)
        case _:
            return False


def _fixture_branches(node: ast.AST) -> list[list[ast.AST]]:
    match node:
        case ast.If(test=test, body=body, orelse=other):
            return [[test, *body], [test, *other]]
        case ast.Match(subject=subject, cases=cases):
            branches = [[subject, *ast.iter_child_nodes(case)] for case in cases]
            if not any(case.guard is None and _irrefutable(case.pattern) for case in cases):
                branches.append([subject])
            return branches
        case _:
            return []


def _assign_callable(node: ast.Assign | ast.AnnAssign, known: set[str], factories: set[str], imports: Binding) -> None:
    match node:
        case ast.Assign(targets=targets, value=value):
            assigned = {target.id for target in targets if isinstance(target, ast.Name)}
        case ast.AnnAssign(target=ast.Name(id=name), value=ast.expr() as value):
            assigned = {name}
        case _:
            return
    if _callable_expression(value, known, factories, imports):
        known.update(assigned)
    else:
        known.difference_update(assigned)


def _callable_return(nodes: Iterable[ast.AST], known: set[str], factories: set[str], imports: Binding) -> bool:
    for node in nodes:
        if branches := _fixture_branches(node):
            joined: set[str] = set()
            for branch in branches:
                names = known.copy()
                if _callable_return(branch, names, factories, imports):
                    return True
                joined.update(names)
            known.clear()
            known.update(joined)
            continue

        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef() | ast.Lambda():
                continue
            case ast.Assign() | ast.AnnAssign():
                _assign_callable(node, known, factories, imports)
            case ast.Return(value=value) | ast.Yield(value=value) if value is not None and _callable_expression(
                value, known, factories, imports
            ):
                return True
        if _callable_return(ast.iter_child_nodes(node), known, factories, imports):
            return True
    return False


def _fixture_returns_callable(
    fixture: Function,
    module: Module,
    functions: Iterable[Function],
    classes: Iterable[ast.ClassDef],
) -> bool:
    if fixture.returns is not None and any(
        isinstance(node, (ast.Name, ast.Attribute))
        and _qualified(node, module.imports)
        in ("collections.abc.Callable", "typing.Callable", "typing_extensions.Callable")
        for node in ast.walk(fixture.returns)
    ):
        return True
    scope = [node for stmt in fixture.body for node in _scope_nodes(stmt)]
    imports = module.imports | _imported_names(scope)
    known = {function.name for function in functions} | {cls.name for cls in classes}
    known.update(node.name for node in scope if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
    factories = {
        cls.name
        for cls in classes
        if any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "__call__" for node in cls.body
        )
    }
    return _callable_return(fixture.body, known, factories, imports)


def _is_test_module(path: Path) -> bool:
    return path.name == "conftest.py" or path.name.startswith("test_") or path.name.endswith("_test.py")


def _is_pytest_hook(path: Path, function: Function) -> bool:
    return path.name == "conftest.py" and function.name.startswith("pytest_")


def _function_findings(module: Module, scope: list[ast.AST], *, test: bool) -> Iterator[Finding]:
    functions = sorted(
        (node for node in scope if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))),
        key=lambda node: node.lineno,
    )
    test_module = test and _is_test_module(module.path)
    classes = [node for node in scope if isinstance(node, ast.ClassDef)]
    class_methods = (
        method
        for cls in classes
        if cls.name.startswith("Test")
        for method in cls.body
        if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    pytest_functions = (*functions, *class_methods) if test_module else ()
    fixtures = {func for func in pytest_functions if _has_decorator(func, module.imports, "pytest.fixture")}
    last_test = max(
        (func.lineno for func in pytest_functions if func.name.startswith("test_") and func not in fixtures),
        default=0,
    )
    for fixture in fixtures:
        if fixture.lineno < last_test:
            yield Finding(module.path, fixture.lineno, "PY-2", "Move the fixture below all tests.")
        if _fixture_returns_callable(fixture, module, functions, classes):
            yield Finding(module.path, fixture.lineno, "PY-1", "Return concrete setup from the fixture.")

    public_seen = False
    for function in functions:
        if function in fixtures:
            continue
        if test_module and not (function.name.startswith("test_") or _is_pytest_hook(module.path, function)):
            yield Finding(
                module.path,
                function.lineno,
                "PY-1",
                "Use a fixture or put test-specific setup in the test.",
            )
        if not function.name.startswith("_"):
            public_seen = True
        elif public_seen:
            yield Finding(
                module.path, function.lineno, "private-first", "Move the private helper above public functions."
            )


def _isinstance_assertions(module: Module) -> Iterator[Finding]:
    for node, imports in _nodes_with_imports(module.tree, module.imports):
        if isinstance(node, ast.Assert) and any(
            isinstance(expr, ast.Call) and _qualified(expr.func, imports) in ("isinstance", "builtins.isinstance")
            for expr in ast.walk(node.test)
        ):
            yield Finding(
                module.path,
                node.lineno,
                "no-isinstance-assertion",
                "Assert the observable value or effect.",
            )


def _entry_points(root: Path, production: Iterable[Path]) -> set[tuple[Path, str]]:
    metadata = root / "pyproject.toml"
    if not metadata.is_file():
        return set()
    project = tomllib.loads(metadata.read_text(encoding="utf-8")).get("project", {})
    targets: tuple[object, ...] = (
        *project.get("scripts", {}).values(),
        *project.get("gui-scripts", {}).values(),
    )
    import_roots = {root, root / "src", *(path for path in production if path.is_dir())}
    entries = set()
    for target in targets:
        if not isinstance(target, str):
            raise TypeError(f"Expected an entry point string in {metadata}: {target!r}")
        module, separator, function = target.partition(":")
        if separator and function.isidentifier():
            path = Path(*module.split("."))
            for import_root in import_roots:
                entries.add(((import_root / path).with_suffix(".py").resolve(), function))
                entries.add(((import_root / path / "__init__.py").resolve(), function))
    return entries


def _definition_line(function: Function) -> int:
    # Vulture starts a decorated definition at its first decorator.
    return min((decorator.lineno for decorator in function.decorator_list), default=function.lineno)


def _framework_callbacks(module: Module, entries: set[tuple[Path, str]], *, test: bool) -> Iterator[Location]:
    module_path = module.path.resolve()
    pytest_module = test and _is_test_module(module.path)
    for node in _scope_nodes(module.tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            (module_path, node.name) in entries
            or (
                pytest_module
                and (_is_pytest_hook(module.path, node) or _has_decorator(node, module.imports, "pytest.fixture"))
            )
        ):
            yield module.path, _definition_line(node)
        if isinstance(node, ast.ClassDef):
            decorators = ["pydantic.model_validator", "pydantic.field_validator"]
            if pytest_module and node.name.startswith("Test"):
                decorators.append("pytest.fixture")
            for method in node.body:
                if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and _has_decorator(
                    method, module.imports, *decorators
                ):
                    yield module.path, _definition_line(method)


def _unused_code(production: list[Module], tests: list[Module], entries: set[tuple[Path, str]]) -> Iterator[Finding]:
    scanner = Vulture()
    # Test references must never keep a production definition alive.
    for modules, is_test in ((production, False), (tests, True)):
        paths = {module.path for module in modules}
        callbacks = {callback for module in modules for callback in _framework_callbacks(module, entries, test=is_test)}
        for module in modules:
            scanner.scan(module.source, filename=str(module.path))
        for item in scanner.get_unused_code():
            registered = item.typ in ("function", "method") and (item.filename, item.first_lineno) in callbacks
            if item.filename in paths and not registered:
                yield Finding(item.filename, item.first_lineno, "AP-17", item.message)


def _modules(paths: Iterable[Path]) -> list[Module]:
    files = {file for path in paths for file in ([path] if path.is_file() else path.rglob("*.py"))}
    modules = []
    for path in sorted(files):
        with open_source(path) as stream:
            source = stream.read()
        tree = ast.parse(source, filename=str(path))
        modules.append(Module(path, source, tree, _imported_names(_scope_nodes(tree))))
    return modules


def _check(project: Path, prod_paths: Iterable[Path], test_paths: Iterable[Path]) -> list[Finding]:
    production_paths = tuple(prod_paths)
    tests = _modules(test_paths)
    test_files = {module.path.resolve() for module in tests}
    production = [module for module in _modules(production_paths) if module.path.resolve() not in test_files]
    findings = []
    for module in production + tests:
        is_test = module.path.resolve() in test_files
        scope = list(_scope_nodes(module.tree))
        findings.extend(_function_findings(module, scope, test=is_test))
        if module.path.name not in ("cli.py", "config.py"):
            findings.extend(_environment_access(module))
        if is_test:
            findings.extend(_isinstance_assertions(module))
        elif module.path.name != "config.py":
            findings.extend(_module_values(module, scope))
    findings.extend(_unused_code(production, tests, _entry_points(project, production_paths)))
    return sorted(findings)


def main() -> int:
    """Report lint violations for src/ and tests/, or for explicitly selected paths."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prod",
        action="append",
        type=Path,
        help="production file or directory (default: src/)",
    )
    parser.add_argument(
        "--tests",
        action="append",
        type=Path,
        help="test file or directory (default: tests/ and conftest.py, if present)",
    )
    args = parser.parse_args()
    production = args.prod if args.prod is not None else [Path("src")]
    tests = (
        args.tests
        if args.tests is not None
        else [path for path in (Path("tests"), Path("conftest.py")) if path.exists()]
    )
    for path in production + tests:
        if not path.is_dir() and not (path.is_file() and path.suffix == ".py"):
            parser.error(f"expected a Python file or directory: {path}")
    findings = _check(Path.cwd(), production, tests)
    for finding in findings:
        sys.stdout.write(f"{finding.path}:{finding.line}: {finding.rule}: {finding.message}\n")
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())

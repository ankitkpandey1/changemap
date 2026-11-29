"""The reader for Python files, on the standard library's `ast`.

The record depends only on the file's bytes, never on its path or on the rest of the project.
"""

from __future__ import annotations

import ast
import hashlib
import textwrap
import warnings

from changemap.readers.base import Call, Func, Record

HTTP = {"get", "post", "put", "patch", "delete", "route", "websocket", "head"}


def parse_source(source: bytes) -> Record | None:
    """The record of a Python file, or None if it cannot be parsed."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    imports: dict[str, str] = {}
    consts: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imports[alias.asname or alias.name] = f"{node.module}:{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports[alias.asname or alias.name.split(".")[0]] = alias.name + ":"
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id.isupper()
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, (str, int))
        ):
            text = repr(node.value.value)
            consts[node.targets[0].id] = text if len(text) <= 60 else text[:57] + "..."
    funcs: list[Func] = []
    emits: list[tuple[str, str, int]] = []
    _visit(tree.body, "", funcs, emits)
    return Record(imports, funcs, emits, consts)


def _visit(body: list[ast.stmt], prefix: str, funcs: list[Func], emits: list[tuple[str, str, int]]) -> None:
    """Collect the functions of a module and of the classes in it. Nested functions are not listed."""
    for node in body:
        if isinstance(node, ast.ClassDef):
            _visit(node.body, f"{prefix}{node.name}.", funcs, emits)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = f"{prefix}{node.name}"
            calls, types = _scan(node, qual, emits)
            entry = None
            for deco in node.decorator_list:
                entry = _entry(deco) or entry
            funcs.append(
                Func(
                    qual=qual,
                    cls=prefix[:-1] or None,
                    line=node.lineno,
                    digest=hashlib.sha1(ast.dump(node).encode()).hexdigest()[:10],
                    sig=ast.unparse(node.args),
                    start=min([node.lineno] + [d.lineno for d in node.decorator_list]),
                    end=node.end_lineno or node.lineno,
                    entry=entry,
                    calls=calls,
                    types=types,
                    ctor=node.name == "__init__",
                )
            )


def _scan(
    func: ast.FunctionDef | ast.AsyncFunctionDef, qual: str, emits: list[tuple[str, str, int]]
) -> tuple[list[Call], dict[str, str]]:
    """The calls in a function, and the local names whose class the code states.

    Types come from annotated parameters and from `x = ClassName(...)`. One walk finds both.
    """
    calls: list[Call] = []
    types: dict[str, str] = {}
    args = func.args
    for arg in args.posonlyargs + args.args + args.kwonlyargs:
        note = arg.annotation
        if isinstance(note, ast.Constant) and isinstance(note.value, str):
            types[arg.arg] = note.value.split("[")[0].split(".")[-1].strip()
        elif isinstance(note, ast.Name):
            types[arg.arg] = note.id
        elif isinstance(note, ast.Attribute):
            types[arg.arg] = note.attr
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Name):
                calls.append(Call("name", target.id, None, node.lineno))
            elif isinstance(target, ast.Attribute):
                base = target.value.id if isinstance(target.value, ast.Name) else None
                calls.append(Call("attr", target.attr, base, node.lineno))
                if target.attr == "emit":
                    event = [k.value for k in node.keywords if k.arg == "event_id"] + node.args[:1]
                    if event and isinstance(event[0], ast.Constant) and isinstance(event[0].value, str):
                        emits.append((qual, event[0].value, node.lineno))
        elif (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id[:1].isupper()
        ):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    types[target.id] = node.value.func.id
    return calls, types


def _entry(deco: ast.expr) -> tuple[str, str] | None:
    """Say whether a decorator makes a function a route, a task or an event listener."""
    call = deco if isinstance(deco, ast.Call) else None
    target = call.func if call else deco
    name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
    if name in ("task", "shared_task"):
        return ("task", name)
    if call is None:
        return None
    first = call.args[0] if call.args else None
    text = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
    if name == "listener" and text is not None:
        return ("event", "event " + text)
    if name.lower() in HTTP:
        path: object = text
        for keyword in call.keywords:
            if keyword.arg == "path" and isinstance(keyword.value, ast.Constant):
                path = keyword.value.value
        has_path_keyword = any(k.arg == "path" for k in call.keywords)
        if (path is not None and str(path).startswith("/")) or has_path_keyword:
            return ("route", f"{name.upper()} {path or '(computed)'}")
    return None


def same_but_docs(a: str, b: str) -> bool:
    """True when two versions of a function differ only in docstrings and comments."""

    def bare(source: str) -> str:
        tree = ast.parse(textwrap.dedent(source))
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if (
                isinstance(body, list)
                and body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                body[0] = ast.Pass()
        return ast.dump(tree)

    try:
        return bool(a and b) and bare(a) == bare(b)
    except (SyntaxError, ValueError):
        return False


class PythonReader:
    """Reads `.py` files. Tests are left out; a package's `__init__.py` is the package itself."""

    language = "Python"
    extensions: tuple[str, ...] = (".py",)
    builtins = frozenset(n for t in (dict, list, str, set, bytes, tuple) for n in dir(t))
    exact_types = False
    named_receivers = True

    def is_test(self, path: str) -> bool:
        return "/tests/" in path or "/test_" in path or path.startswith("tests/") or "conftest" in path

    def module_name(self, path: str) -> str:
        """'a/b/c.py' is module 'a.b.c'; a package's __init__.py is the package itself."""
        return path[: -len(".py")].replace("/", ".").removesuffix(".__init__")

    def is_package(self, path: str) -> bool:
        return path.endswith("__init__.py")

    def parse(self, source: bytes) -> Record | None:
        """The record of a file, or None if it cannot be read."""
        return parse_source(source)

    def finish(self, path: str, record: Record) -> Record:
        return record

    def same_but_docs(self, a: str, b: str) -> bool:
        return same_but_docs(a, b)

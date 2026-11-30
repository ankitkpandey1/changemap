"""The reader for Python files, on the standard library's `ast`.

The record depends only on the file's bytes, never on its path or on the rest of the project
(`finish` adds what the path says: relative imports and the name of a management command).

How names are given to the linker in `changemap/reader.py`:

- `__init__` is the constructor of its class; `Foo(...)` is the call `Foo`. A class has `members`
  (what `self.x = Foo()`, `self.x: Foo`, a class attribute or a property says) and `bases`.
- `self.f()`, `cls.f()` (the first parameter of a method) and `cls(...)` are on the receiver `self`;
  `super().f()` has the receiver `super`, whose class is the first parent.
- A local name is typed in `types` only if everything the function does with it agrees: an annotation,
  `x = Foo()`, `x = f()` (typed `"=f"`: whatever `f` is declared to return), `for x in xs` over
  `list[Foo]`, `with Foo() as x`, `except Foo as x`. A name that is also assigned something else, or
  is a parameter of a nested function, is untyped. `isinstance(x, Foo)` types `x` inside its branch
  only: such a call has the receiver `(Foo)`.
- Calls made when the file is loaded (decorators, class bodies, `urlpatterns`) are the function
  `<module>`; those under `if __name__ == "__main__":` are the function `__main__`, an entry "main".
- A variable is a name set outside every function: at the top of the file (also inside an `if`, `try`
  or `with` there) or in a class body, with or without a value (`x: int`). It is a `Func` with `var`
  set, named "RATE" or "Limits.MAX"; a name set more than once is one variable. Its lines are left out
  of the digest of `<module>`, so a changed value is said once. `self.x = ...` in a method is not one,
  nor is a name the language keeps for itself (`__all__`, `__slots__`).
- A "use" is a read or a write of such a name where the file shows it may be one: a plain name that
  the file sets at its top or imports by name, `module.NAME`, `Class.NAME`, and `self.NAME` or
  `cls.NAME` for a name the class body sets (or any name when the class has parents), and a field of
  an object the code types: `order.MAX` where `order` is typed as above, `self.limits.MAX`, and
  `limits.MAX` for an object the file makes at its top. A field of an object nothing types is not a use.
- Entry points: web routes (FastAPI, Litestar, Flask, with the prefix of their router in the same
  file), Django `path()` and DRF `router.register()` (named in `routes`), management commands, click
  and typer commands, argparse sub-commands (`add_parser("name")` with `set_defaults(func=f)`, or
  an `if args.cmd == "name":` that calls `f`), Celery tasks, and `@receiver` and `.connect()`
  listeners of signals. `scripts` reads the commands `[project.scripts]` of a pyproject.toml names.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import re
import sys
import textwrap
import warnings
from collections.abc import Iterator

from changemap.readers.base import MODULE, UNKNOWN, Call, Func, Record

HTTP = {"get", "post", "put", "patch", "delete", "route", "websocket", "head", "options"}
NO_CLASS = {"Any", "object", "T", "None", "NoReturn", "Never", "TypeVar", "Callable", "Type", "type", "Literal"}
CONTAINERS = {"list", "List", "set", "Set", "frozenset", "tuple", "Tuple", "Sequence", "Iterable", "Iterator"}
CONTAINERS |= {"Collection", "Generator", "AsyncIterator", "AsyncIterable", "MutableSequence", "Deque", "deque"}
COMMAND_BASES = {"BaseCommand", "AppCommand", "LabelCommand"}
ROUTERS = {"APIRouter", "Blueprint", "Router"}
ACTIONS = [  # what a DRF router makes of a viewset: (method, HTTP verb, path after the prefix)
    ("list", "GET", ""),
    ("create", "POST", ""),
    ("retrieve", "GET", "/{id}"),
    ("update", "PUT", "/{id}"),
    ("partial_update", "PATCH", "/{id}"),
    ("destroy", "DELETE", "/{id}"),
]
MAIN = "__main__"
SCRIPT = re.compile(r"""^\s*["']?([\w.-]+)["']?\s*=\s*["']([\w.]+):(\w+)""")
COMMAND = ("command", "")  # a management command, until `finish` knows its file


def parse_source(source: bytes) -> Record | None:
    """The record of a Python file, or None if it cannot be parsed."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    try:
        return _File(tree).record()
    except RecursionError:
        return None


def _name(node: ast.expr | None) -> str | None:
    """`Foo`, `a.b.Foo` and `Foo[T]` name the class Foo."""
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _dotted(node: ast.expr | None) -> str | None:
    """`a.b.c` as text, when it is only names."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return None


def _string(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _own_nodes(nodes: list[ast.stmt]) -> Iterator[ast.AST]:
    """Every node of these statements, but not what is inside a def or a class (they run later)."""
    stack: list[ast.AST] = list(reversed(nodes))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack.extend(reversed([*node.decorator_list, *getattr(node, "bases", []), *getattr(node, "keywords", [])]))
        else:
            stack.extend(reversed(list(ast.iter_child_nodes(node))))


def _annotation(node: ast.expr | None, cls: str | None) -> str | None:
    """The class an annotation names: `Foo`, `"Foo"`, `Foo | None`, `Optional[Foo]`, `Self`; else None.
    A list of Foo is "[]Foo": what a loop over it gives."""
    if node is None:
        return None
    text = _string(node)
    if text is not None:
        try:
            return _annotation(ast.parse(text, mode="eval").body, cls)
        except (SyntaxError, ValueError, RecursionError):
            return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        found = {a for a in (_annotation(node.left, cls), _annotation(node.right, cls)) if a != "None"}
        return found.pop() if len(found) == 1 else None
    if isinstance(node, ast.Subscript):
        head = _name(node.value)
        inner = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if not inner:  # `Optional[()]`
            return None
        if head in ("Optional", "Annotated", "Final", "ClassVar", "Awaitable", "Coroutine", "Required", "NotRequired"):
            return _annotation(inner[0], cls)
        if head == "Union":
            found = {a for a in (_annotation(i, cls) for i in inner) if a != "None"}
            return found.pop() if len(found) == 1 else None
        if head in CONTAINERS:
            item = _annotation(inner[0], cls) if len(inner) == 1 or head in ("Tuple", "tuple") else None
            return "[]" + item if item and not item.startswith("[]") else None
        return _annotation(node.value, cls)
    if isinstance(node, ast.Constant) and node.value is None:
        return "None"
    named = _name(node)
    if named == "Self":
        return cls.rsplit(".", 1)[-1] if cls else None
    return None if named is None or named in NO_CLASS else named


class _File:
    def __init__(self, tree: ast.Module):
        self.imports: dict[str, str] = {}
        self.funcs: list[Func] = []
        self.emits: list[tuple[str, str, int]] = []
        self.members: dict[str, dict[str, str]] = {}
        self.bases: dict[str, list[str]] = {}
        self.routes: list[tuple[str, str, Call]] = []
        self.prefixes: dict[str, str] = {}  # a router's name -> its path prefix
        self.routers: set[str] = set()  # names assigned a DRF router
        self.globals: dict[str, str] = {}  # module-level name -> its class, or "=f"; UNKNOWN if it disagrees
        self.top: list[ast.stmt] = []  # what runs when the file is loaded
        self.main: list[ast.stmt] = []  # what runs under `if __name__ == "__main__"`
        self.containers: dict[str, dict[str, str]] = {}  # class -> attribute -> element class
        self.var_stmts: dict[str, list[ast.stmt]] = {}  # a variable -> the statements that set it
        self.var_ids: set[int] = set()  # id() of every such statement
        self.varnames: set[str] = set()  # the variables of the file's top level
        self.class_vars: dict[str, set[str]] = {}  # class -> the names its body sets
        self._nodes = list(ast.walk(tree))  # walked once: every pass below goes over the same nodes
        self._scan_names(tree)
        self._variables(tree.body, "", True, True)
        self._prefixes(tree.body)
        self._globals(tree.body)
        self._visit(tree.body, "", top=True)
        self._variable_funcs()
        self._load_calls()
        self._subcommands(tree)
        self._nodes = []

    # ---- the file as a whole

    def _scan_names(self, tree: ast.Module) -> None:
        for node in self._nodes:
            if isinstance(node, ast.ImportFrom):
                module = "." * node.level + (node.module or "")
                for alias in node.names:
                    if module:
                        self.imports[alias.asname or alias.name] = f"{_exact(module)}:{alias.name}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self.imports[alias.asname] = _exact(alias.name) + ":"
                    else:
                        parts = alias.name.split(".")
                        for i in range(1, len(parts) + 1):
                            self.imports[".".join(parts[:i])] = _exact(".".join(parts[:i])) + ":"

    def _variables(self, body: list[ast.stmt], prefix: str, direct: bool, top: bool = False) -> None:
        """The names set outside every function. `direct` is the body of the file or of a class, where a class
        is read as a class; inside an `if` or a `try` it is not (see `_visit`)."""
        for stmt in body:
            if isinstance(stmt, ast.ClassDef):
                if direct:
                    self.class_vars.setdefault(prefix + stmt.name, set())
                    self._variables(stmt.body, f"{prefix}{stmt.name}.", True)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            elif top and isinstance(stmt, ast.If) and _is_main_guard(stmt.test):
                continue  # what it sets are the locals of `__main__`
            elif (names := _targets(stmt)) is not None:
                self.var_ids.add(id(stmt))
                for name in names:
                    if name.startswith("__") and name.endswith("__"):
                        continue  # `__all__`, `__slots__`: the language's own names, not the project's values
                    self.var_stmts.setdefault(prefix + name, []).append(stmt)
                    if prefix:
                        self.class_vars[prefix[:-1]].add(name)
                    else:
                        self.varnames.add(name)
            else:
                for field in ("body", "orelse", "finalbody"):
                    inner = getattr(stmt, field, None)
                    if isinstance(inner, list):
                        self._variables(inner, prefix, False)
                for block in (*getattr(stmt, "handlers", ()), *getattr(stmt, "cases", ())):
                    self._variables(block.body, prefix, False)

    def _variable_funcs(self) -> None:
        """Each variable as a `Func` with `var` set. A name that is also a function of the file is the function."""
        taken = {f.qual for f in self.funcs}
        for qual, stmts in self.var_stmts.items():
            if qual in taken:
                continue
            cls = qual.rpartition(".")[0] or None
            scan = _Scan(self, None, MODULE, None, stmts, scope=cls)
            own = ((qual.rpartition(".")[2], None), (qual.rpartition(".")[2], cls))
            self.funcs.append(
                Func(
                    qual=qual,
                    cls=cls,
                    line=stmts[0].lineno,
                    digest=hashlib.sha1(b"".join(ast.dump(n).encode() for n in stmts)).hexdigest()[:10],
                    sig="",
                    start=min(n.lineno for n in stmts),
                    end=max(n.end_lineno or n.lineno for n in stmts),
                    entry=None,
                    calls=[c for c in scan.calls if c.kind == "use" and (c.name, c.base) not in own],
                    types={},
                    shown=qual,
                    var=True,
                )
            )

    def _without_variables(self, stmt: ast.stmt) -> ast.stmt | None:
        """The statement without the variable statements inside it; None when it is one."""
        if id(stmt) in self.var_ids:
            return None
        new: dict[str, list[ast.AST]] = {}
        for field in ("body", "orelse", "finalbody"):
            inner = getattr(stmt, field, None)
            if isinstance(inner, list) and inner and isinstance(inner[0], ast.stmt):
                kept = [k for k in map(self._without_variables, inner) if k is not None]
                if len(kept) != len(inner) or any(a is not b for a, b in zip(kept, inner, strict=True)):
                    new[field] = list(kept)
        for field in ("handlers", "cases"):
            blocks = getattr(stmt, field, None)
            if blocks:
                made = []
                for block in blocks:
                    kept = [k for k in map(self._without_variables, block.body) if k is not None]
                    if len(kept) != len(block.body) or any(a is not b for a, b in zip(kept, block.body, strict=True)):
                        block = copy.copy(block)
                        block.body = kept
                    made.append(block)
                if any(a is not b for a, b in zip(made, blocks, strict=True)):
                    new[field] = made
        if not new:
            return stmt
        clone = copy.copy(stmt)
        for field, value in new.items():
            setattr(clone, field, value)
        return clone

    def _globals(self, body: list[ast.stmt]) -> None:
        """The class of each variable the file makes at its top level: `x = Foo()`, `x = f()`, `x: Foo`."""
        for node in body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, kind = node.targets[0], _produced(node.value)
            elif isinstance(node, ast.AnnAssign):
                target, kind = node.target, _annotation(node.annotation, None) or _produced(node.value)
            else:
                continue
            if isinstance(target, ast.Name):
                old = self.globals.get(target.id, kind)
                self.globals[target.id] = kind if old == kind else UNKNOWN

    def _prefixes(self, body: list[ast.stmt]) -> None:
        """The path prefix of each router of this file: `APIRouter(prefix="/a")`, then `include_router(r, prefix=)`."""
        for node in body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and len(node.targets) == 1:
                target, made = node.targets[0], _name(node.value.func) or ""
                if not isinstance(target, ast.Name):
                    continue
                if made in ROUTERS:
                    keys = {k.arg: _string(k.value) for k in node.value.keywords}
                    self.prefixes[target.id] = keys.get("prefix") or keys.get("url_prefix") or ""
                elif made.endswith("Router"):
                    self.routers.add(target.id)
        for item in ast.walk(ast.Module(body=body, type_ignores=[])):
            if (
                isinstance(item, ast.Call)
                and _name(item.func) in ("include_router", "register_blueprint")
                and item.args
            ):
                router = _name(item.args[0])
                prefix = next((_string(k.value) for k in item.keywords if k.arg in ("prefix", "url_prefix")), None)
                if router in self.prefixes and prefix:
                    self.prefixes[router] = prefix.rstrip("/") + self.prefixes[router]

    def record(self) -> Record:
        members = {c: {k: v for k, v in found.items() if v != UNKNOWN} for c, found in self.members.items()}
        if variables := {k: v for k, v in self.globals.items() if v != UNKNOWN and not v.startswith(("=", "[]"))}:
            members[MODULE] = variables
        return Record(self.imports, self.funcs, self.emits, {}, members, self.bases, self.routes)

    # ---- definitions

    def _visit(self, body: list[ast.stmt], prefix: str, top: bool = False) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                self._class(node, prefix)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._function(node, prefix)
            elif top and isinstance(node, ast.If) and _is_main_guard(node.test):
                self.main.extend(node.body)
            else:
                self.top.append(node)

    def _class(self, node: ast.ClassDef, prefix: str) -> None:
        path = prefix + node.name
        parents = [p for p in (_name(b) for b in node.bases) if p and p not in ("object", "Generic", "Protocol")]
        self.bases[path] = parents
        members = self.members.setdefault(path, {})
        self.containers.setdefault(path, {})
        for base in (*node.bases, *(k.value for k in node.keywords)):
            self.top.append(ast.copy_location(ast.Expr(value=base), base))
        for item in node.body:  # attributes written in the class body
            target = value = note = None
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                target, value, note = item.target.id, item.value, item.annotation
            elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name):
                target, value = item.targets[0].id, item.value
            if target is not None:
                self._member(path, members, target, value, note, {})
        self._visit(node.body, path + ".")

    def _member(
        self,
        path: str,
        members: dict[str, str],
        attr: str,
        value: ast.expr | None,
        note: ast.expr | None,
        params: dict[str, str],
    ) -> None:
        """What a class says about its attribute `attr`: only one answer is kept, two make it unknown."""
        kind = _annotation(note, path)
        if kind is None and value is not None:
            if isinstance(value, ast.Call) and (made := _name(value.func)) and made[:1].isupper():
                kind = made
            elif isinstance(value, ast.Name):
                kind = params.get(value.id)
        if kind is None:
            if attr not in members:
                members[attr] = UNKNOWN
            return
        if kind.startswith("[]"):
            self.containers[path][attr] = kind[2:]
            kind = ""  # the attribute is a list: its own methods are the library's
        if members.get(attr, kind) not in (kind, UNKNOWN):
            members[attr] = UNKNOWN
        elif members.get(attr, UNKNOWN) in (UNKNOWN, kind):
            members[attr] = kind

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, prefix: str) -> None:
        qual = f"{prefix}{node.name}"
        cls = prefix[:-1] or None
        scan = _Scan(self, node, qual, cls)
        entry = None
        for deco in node.decorator_list:
            entry = self._entry(deco, node) or entry
        if entry is None and cls and node.name == "handle" and set(self.bases.get(cls, ())) & COMMAND_BASES:
            entry = COMMAND  # `finish` names it from its file
        self.top.extend(ast.copy_location(ast.Expr(value=d), d) for d in node.decorator_list)
        self.funcs.append(
            Func(
                qual=qual,
                cls=cls,
                line=node.lineno,
                digest=hashlib.sha1(ast.dump(node).encode()).hexdigest()[:10],
                sig=ast.unparse(node.args),
                start=min([node.lineno] + [d.lineno for d in node.decorator_list]),
                end=node.end_lineno or node.lineno,
                entry=entry,
                calls=scan.calls,
                types=scan.types,
                ctor=node.name == "__init__",
                ret=scan.returns or None,
            )
        )
        if cls and any(_name(d) in ("property", "cached_property") for d in node.decorator_list) and scan.returns:
            self.members[cls][node.name] = scan.returns

    # ---- the code that runs when the file is loaded

    def _load_calls(self) -> None:
        # the lines of a variable: what is read on them is read by the variable, not by `<module>`
        held = {
            line
            for stmts in self.var_stmts.values()
            for n in stmts
            for line in range(n.lineno, (n.end_lineno or n.lineno) + 1)
        }
        for name, body in ((MODULE, self.top), (MAIN, self.main)):
            scan = _Scan(self, None, name, None, body)
            if not any(c.kind != "use" for c in scan.calls):
                continue
            start, end = min(n.lineno for n in body), max(n.end_lineno or n.lineno for n in body)
            # a variable's statement is the variable's own change: `<module>` is what else runs at load,
            # and "" says that nothing else does
            own = [k for k in map(self._without_variables, body) if k is not None] if name == MODULE else body
            if name == MODULE:
                scan.calls = [c for c in scan.calls if c.kind != "use" or c.line not in held]
            self.funcs.append(
                Func(
                    qual=name,
                    cls=None,
                    line=start,
                    digest=hashlib.sha1(b"".join(ast.dump(n).encode() for n in own)).hexdigest()[:10] if own else "",
                    sig="",
                    start=start,
                    end=end,
                    entry=("main", "main") if name == MAIN else None,
                    calls=scan.calls,
                    types=scan.types,
                )
            )
            if name == MODULE:
                self._urls(body)

    def _urls(self, body: list[ast.stmt]) -> None:
        """Django `path("x/", view)` and DRF `router.register("x", ViewSet)`: routes named away from their handler."""
        for node in _own_nodes(body):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id in ("path", "re_path", "url") and len(node.args) >= 2:
                if not self.imports.get(func.id, "").startswith("django"):
                    continue
                text = _string(node.args[0])
                handler = node.args[1]
                if text is None or (isinstance(handler, ast.Call) and _name(handler.func) == "include"):
                    continue
                label = "/" + text.lstrip("^").rstrip("$").lstrip("/")
                if isinstance(handler, ast.Call) and _name(handler.func) == "as_view":  # a class-based view
                    cls = _base(handler.func.value if isinstance(handler.func, ast.Attribute) else None, self.imports)
                    for verb in ("get", "post"):
                        self.routes.append(("route", f"{verb.upper()} {label}", Call("attr", verb, cls, node.lineno)))
                else:
                    call = _handler(handler, self.imports, node.lineno)
                    if call is not None:
                        self.routes.append(("route", f"ANY {label}", call))
            elif (
                isinstance(func, ast.Attribute)
                and func.attr == "register"
                and isinstance(func.value, ast.Name)
                and func.value.id in self.routers
                and len(node.args) >= 2
            ):
                text = _string(node.args[0]) or "(computed)"
                cls = _base(node.args[1], self.imports)
                for action, verb, suffix in ACTIONS:
                    label = f"/{text.strip('^$/')}{suffix}"
                    self.routes.append(("route", f"{verb} {label}", Call("attr", action, cls, node.lineno)))

    def _subcommands(self, tree: ast.Module) -> None:
        """argparse: `sub.add_parser("name")` and the function it runs, named by `set_defaults(func=f)` or by the
        `if args.command == "name":` that follows."""
        commands = {n for node in self._nodes if (n := _parser_name(node))}
        if not commands:
            return  # no `add_parser("name")`: nothing below can name a sub-command
        parsers: dict[str, str] = {}  # the variable a parser is kept in -> its sub-command
        for node in self._nodes:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and _parser_name(node.value):
                parsers[node.targets[0].id] = _parser_name(node.value) or ""
        for node in self._nodes:
            handler = name = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "set_defaults":
                owner = node.func.value
                name = parsers.get(owner.id) if isinstance(owner, ast.Name) else _parser_name(owner)
                func = next((k.value for k in node.keywords if k.arg == "func"), None)
                handler = _handler(func, self.imports, node.lineno) if func is not None else None
            elif isinstance(node, ast.If) and (name := _dispatched(node.test, commands)):
                handler = _dispatch(node.body, self.imports)
            if name and handler is not None:
                self.routes.append(("command", f"command {name}", handler))

    # ---- entry points

    def _entry(self, deco: ast.expr, func: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, str] | None:
        """Say whether a decorator makes a function a route, a command, a task or an event listener."""
        call = deco if isinstance(deco, ast.Call) else None
        target = call.func if call else deco
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        owner = target.value.id if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) else None
        if name in ("task", "shared_task"):
            return ("task", f"task {func.name}")
        if call is None:
            return None
        first = call.args[0] if call.args else None
        text = _string(first)
        if name == "listener" and text is not None:
            return ("event", "event " + text)
        if name == "receiver" and first is not None:
            signal = _name(first)
            return ("event", f"event {signal}") if signal else None
        if name in ("command", "group"):
            label = text or next((_string(k.value) for k in call.keywords if k.arg == "name"), None)
            return ("command", f"command {label or func.name.replace('_', '-')}")
        if name.lower() in HTTP:
            path: str | None = text
            for keyword in call.keywords:
                if keyword.arg == "path":
                    path = _string(keyword.value)
            has_path_keyword = any(k.arg == "path" for k in call.keywords)
            if (path is not None and path.startswith("/")) or has_path_keyword:
                verb = _verb(name, call)
                prefix = self.prefixes.get(owner or "", "")
                return ("route", f"{verb} {prefix}{path or '(computed)'}")
        return None


def _targets(stmt: ast.stmt) -> list[str] | None:
    """The names a statement sets, when it sets only names: `A = 1`, `A = B = 1`, `A, B = 1, 2`, `A: int`, `A += 1`."""
    if isinstance(stmt, ast.Assign):
        names: list[str] = []
        for target in stmt.targets:
            for item in target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]:
                if isinstance(item, ast.Starred):
                    item = item.value
                if not isinstance(item, ast.Name):
                    return None
                names.append(item.id)
        return names
    if isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) and isinstance(stmt.target, ast.Name):
        return [stmt.target.id]
    return None


def _exact(module: str) -> str:
    """A standard library module is named exactly ("/json"), so no project file ending in `.json` is taken for it."""
    return "/" + module if module.split(".")[0] in sys.stdlib_module_names else module


def _produced(value: ast.expr | None) -> str:
    """The class of what a call makes, for a name at the top of a file: `Foo(...)` is Foo, `f(...)` is "=f"."""
    if isinstance(value, ast.Call):
        if isinstance(value.func, ast.Name):
            return value.func.id if value.func.id[:1].isupper() else f"={value.func.id}()"
        if (dotted := _dotted(value.func)) is not None:
            return f"={dotted}()"
    return UNKNOWN


def _verb(name: str, call: ast.Call) -> str:
    """The HTTP method of a route decorator: `.get` is GET; `.route(methods=["POST"])` is POST."""
    if name.lower() != "route":
        return name.upper()
    for keyword in call.keywords:
        if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple, ast.Set)):
            verbs = [_string(e) for e in keyword.value.elts]
            if len(verbs) == 1 and verbs[0]:
                return verbs[0].upper()
            return "ANY"
    return "ROUTE"


def _is_main_guard(test: ast.expr) -> bool:
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and len(test.comparators) == 1
        and _string(test.comparators[0]) == "__main__"
    )


def scripts(text: str) -> list[tuple[str, str, str]]:
    """The commands `[project.scripts]` of a pyproject.toml names: (command, module, function)."""
    found: list[tuple[str, str, str]] = []
    inside = False
    for row in text.splitlines():
        if row.lstrip().startswith("["):
            inside = row.split("#")[0].strip() in ("[project.scripts]", "[project.gui-scripts]")
        elif inside and (match := SCRIPT.match(row)):
            found.append((match[1], match[2], match[3]))
    return found


def _parser_name(node: ast.AST) -> str | None:
    """`sub.add_parser("name", ...)` is the sub-command `name`."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser":
        return _string(node.args[0]) if node.args else None
    return None


def _dispatched(test: ast.expr, commands: set[str]) -> str | None:
    """`args.command == "name"` (or `"name" == command`), for a name that `add_parser` made a sub-command."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        for text, other in ((test.left, test.comparators[0]), (test.comparators[0], test.left)):
            if (name := _string(text)) in commands and isinstance(other, (ast.Name, ast.Attribute)):
                return name
    return None


def _dispatch(body: list[ast.stmt], imports: dict[str, str]) -> Call | None:
    """The function a branch hands over to: the call of its first `f(...)`, `return f(...)` or `sys.exit(f(...))`."""
    for stmt in body:
        value = stmt.value if isinstance(stmt, (ast.Return, ast.Expr, ast.Assign)) else None
        while isinstance(value, ast.Call) and _name(value.func) in ("exit", "SystemExit") and value.args:
            value = value.args[0]
        if isinstance(value, ast.Call):
            return _handler(value.func, imports, value.lineno)
    return None


def _handler(node: ast.expr, imports: dict[str, str], line: int) -> Call | None:
    """The call that names a handler written as a value: `view` or `views.view`."""
    if isinstance(node, ast.Name):
        return Call("name", node.id, None, line)
    if isinstance(node, ast.Attribute):
        return Call("attr", node.attr, _base(node.value, imports), line)
    return None


def _base(node: ast.expr | None, imports: dict[str, str]) -> str | None:
    """The receiver of a call as the linker takes it: a name, `a.b`, or a chain with calls, `f()`, `a.f().g()`.

    A receiver that is not a plain chain of names or calls is None."""
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            return func.id + "()"
        if isinstance(func, ast.Attribute):
            owner = _base(func.value, imports)
            return f"{owner}.{func.attr}()" if owner is not None else None
        return None
    if isinstance(node, ast.Name):
        return node.id
    return _dotted(node)


class _Scan:
    """One function, or the statements that run at load: its calls, and the classes of its names."""

    def __init__(
        self,
        file: _File,
        node: ast.FunctionDef | ast.AsyncFunctionDef | None,
        qual: str,
        cls: str | None,
        body: list[ast.stmt] | None = None,
        scope: str | None = None,
    ):
        self.file, self.cls, self.qual = file, cls, qual
        self.scope = scope  # the class whose body these statements are in, when they are
        self.called: set[int] = set()  # id() of what is called: a call is not a use
        self.used: set[tuple[str, str | None]] = set()
        self.held: set[tuple[str, str | None]] = set()  # uses through an object: `order.MAX`, `self.limits.MAX`
        self.declared: set[str] = set()  # names the function says are `global`
        self.calls: list[Call] = []
        self.types: dict[str, str] = {}
        self.returns = ""
        self.names: dict[str, str] = {}  # name -> its class, "[]Foo" for a list of Foo; UNKNOWN if it disagrees
        self.first = ""  # the first parameter of a method: self, or cls
        self.cls_name = cls.rsplit(".", 1)[-1] if cls else None
        self.local: set[str] = set()
        self.is_static = False
        self.nodes: list[ast.stmt]
        if node is not None:
            self.is_static = any(_name(d) == "staticmethod" for d in node.decorator_list)
            args = node.args.posonlyargs + node.args.args
            self.first = args[0].arg if cls and args and not self.is_static else ""
            self._params(node)
            self.nodes = node.body
            self.returns = self._returns(node)
        else:
            self.nodes = body or []
        if node is not None:
            self._bindings(node)
            for default in (*node.args.defaults, *node.args.kw_defaults):
                for item in ast.walk(default) if default is not None else ():
                    if isinstance(item, ast.Call):
                        self.called.add(id(item.func))
                    elif isinstance(item, (ast.Name, ast.Attribute)):
                        self._use(item)
        self._walk(self.nodes, {})
        self.types.update({k: v for k, v in self.names.items() if v and v != UNKNOWN and not v.startswith("[]")})
        # a field read through a local name is a use only when the function says what the name holds
        if self.held:
            self.calls = [
                c
                for c in self.calls
                if c.kind != "use"
                or (c.name, c.base) not in self.held
                or (c.base or "").startswith("self.")
                or (c.base or "").split(".")[0] in self.types
            ]

    # ---- what the names are

    def _params(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = node.args
        for arg in args.posonlyargs + args.args + args.kwonlyargs + [a for a in (args.vararg, args.kwarg) if a]:
            self.local.add(arg.arg)
            kind = _annotation(arg.annotation, self.cls)
            if kind and kind != "None" and arg.arg != self.first:
                self._bind(arg.arg, kind)

    def _bind(self, name: str, kind: str) -> None:
        old = self.names.get(name, kind)
        self.names[name] = kind if old == kind else UNKNOWN

    def _typed(self, value: ast.expr | None) -> str:
        """The class of an expression the code assigns: UNKNOWN when it does not say."""
        if isinstance(value, ast.Await):
            value = value.value
        if isinstance(value, ast.Call):
            func = value.func
            if isinstance(func, ast.Name):
                if func.id == self.first and self.first:
                    return self.cls_name or UNKNOWN  # cls(...)
                if func.id[:1].isupper():
                    return func.id
                if func.id in self.local:
                    return UNKNOWN
                return f"={func.id}()"
            if isinstance(func, ast.Attribute):
                owner = _base(func.value, self.file.imports)
                if isinstance(func.value, ast.Name) and func.value.id == self.first:
                    owner = "self"
                return f"={owner}.{func.attr}()" if owner is not None else UNKNOWN
        if isinstance(value, ast.Name):
            return self.names.get(value.id, UNKNOWN)
        if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
            # `config or Config()`: one of them, typed when they all say the same class
            said = {self._typed(v) for v in value.values}
            return said.pop() if len(said) == 1 else UNKNOWN
        return UNKNOWN

    def _elements(self, source: ast.expr) -> str:
        """What a loop over `source` gives: the class of its items, when `source` is a list of one class."""
        if isinstance(source, ast.Name):
            kind = self.names.get(source.id, "")
        elif isinstance(source, ast.Attribute) and isinstance(source.value, ast.Name) and source.value.id == self.first:
            return self.file.containers.get(self.cls or "", {}).get(source.attr, UNKNOWN)
        else:
            return UNKNOWN
        return kind[2:] if kind.startswith("[]") else UNKNOWN

    def _bindings(self, func: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Types of the names the function binds, from everything it does with them."""
        for node in ast.walk(func):
            if node is func:
                continue
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                args = node.args
                for arg in args.posonlyargs + args.args + args.kwonlyargs + [a for a in (args.vararg, args.kwarg) if a]:
                    self.names[arg.arg] = UNKNOWN
                if not isinstance(node, ast.Lambda):
                    self.names[node.name] = UNKNOWN
                    self.local.add(node.name)
            elif isinstance(node, ast.Assign):
                kind = self._typed(node.value)
                for target in node.targets:
                    self._assigned(target, kind)
            elif isinstance(node, ast.AnnAssign):
                self._assigned(node.target, _annotation(node.annotation, self.cls) or self._typed(node.value))
            elif isinstance(node, (ast.AugAssign, ast.NamedExpr)):
                self._assigned(node.target, UNKNOWN)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                self._assigned(node.target, self._elements(node.iter))
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                self._assigned(node.optional_vars, self._typed(node.context_expr))
            elif isinstance(node, ast.ExceptHandler) and node.name:
                caught = _name(node.type) if node.type is not None and not isinstance(node.type, ast.Tuple) else None
                self._assigned(ast.Name(id=node.name), caught or UNKNOWN)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    self.names[(alias.asname or alias.name).split(".")[0]] = UNKNOWN
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                for name in node.names:
                    self.names[name] = UNKNOWN
                if isinstance(node, ast.Global):
                    self.declared.update(node.names)

    def _assigned(self, target: ast.expr, kind: str) -> None:
        if isinstance(target, ast.Name):
            self.local.add(target.id)
            self._bind(target.id, kind)
        elif isinstance(target, (ast.Tuple, ast.List, ast.Starred)):
            for item in getattr(target, "elts", [getattr(target, "value", None)]):
                if item is not None:
                    self._assigned(item, UNKNOWN)
        elif (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == self.first
            and self.cls
        ):
            self._attribute(target.attr, kind)

    def _attribute(self, attr: str, kind: str) -> None:
        """`self.attr = value` somewhere in the class: what the class's `members` says of `attr`."""
        members = self.file.members.setdefault(self.cls or "", {})
        if kind.startswith("="):
            kind = UNKNOWN
        if kind.startswith("[]"):
            self.file.containers.setdefault(self.cls or "", {})[attr] = kind[2:]
            kind = ""
        if members.get(attr, kind) != kind:
            members[attr] = UNKNOWN
        else:
            members[attr] = kind

    def _returns(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
        """The class the function gives back: its annotation, or else what every `return` plainly makes."""
        if node.name == "__init__":
            return ""
        kind = _annotation(node.returns, self.cls)
        if node.returns is not None:
            return kind if kind and not kind.startswith("[]") and kind != "None" else ""
        found: set[str] = set()
        for item in _own_nodes(node.body):
            if isinstance(item, (ast.Yield, ast.YieldFrom)):
                return ""
            if isinstance(item, ast.Return) and item.value is not None:
                value = item.value
                if isinstance(value, ast.Name) and value.id == self.first and self.cls_name:
                    found.add(self.cls_name)
                elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
                    if value.func.id == self.first and self.first and self.cls_name:
                        found.add(self.cls_name)
                    elif value.func.id[:1].isupper():
                        found.add(value.func.id)
                    else:
                        found.add("")
                else:
                    found.add("")
        return found.pop() if len(found) == 1 else ""

    # ---- calls

    def _walk(self, body: list[ast.stmt], narrow: dict[str, str]) -> None:
        """Read the statements in order; `isinstance` narrows a name inside the branch it guards."""
        narrow = dict(narrow)
        for stmt in body:
            if isinstance(stmt, ast.If):
                self._calls(stmt.test, narrow)
                self._walk(stmt.body, {**narrow, **_narrowed(stmt.test)})
                self._walk(stmt.orelse, narrow)
            elif isinstance(stmt, ast.Assert):
                self._calls(stmt.test, narrow)
                narrow.update(_narrowed(stmt.test))
            elif isinstance(stmt, ast.ClassDef) or (
                isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and self.qual == MODULE
            ):
                continue  # a class inside a function has its own `self`; a def at load time is read on its own
            else:
                for child in list(ast.iter_child_nodes(stmt)):
                    if isinstance(child, ast.stmt):
                        self._walk([child], narrow)
                    else:
                        self._calls(child, narrow)

    def _calls(self, node: ast.AST, narrow: dict[str, str]) -> None:
        stack = [node]
        while stack:
            item = stack.pop()
            if isinstance(item, ast.stmt):  # a statement inside a lambda cannot be; this is a nested body
                self._walk([item], narrow)
                continue
            stack.extend(ast.iter_child_nodes(item))
            if isinstance(item, ast.Call):
                self.called.add(id(item.func))
                self._call(item, narrow)
            elif isinstance(item, (ast.Name, ast.Attribute)):
                self._use(item)

    def _use(self, node: ast.Name | ast.Attribute) -> None:
        """A read or a write of a name that may be a variable of the project (see the top of this file)."""
        if id(node) in self.called:
            return
        file = self.file
        name: str
        base: str | None = None
        if isinstance(node, ast.Name):
            name = node.id
            if name == self.first or (name in self.local and name not in self.declared):
                return
            if self.qual == MODULE and not isinstance(node.ctx, ast.Load):
                return  # the statement that sets it
            if self.scope and name in file.class_vars.get(self.scope, ()):
                base = self.scope  # in a class body a plain name is the class's own
            elif name not in file.varnames:
                held = file.imports.get(name, "")
                if not held or held.startswith("/") or held.endswith(":"):
                    return  # not imported by name, or from the standard library
        else:
            name, value = node.attr, node.value
            if isinstance(value, ast.Name) and value.id == self.first and self.first:
                if name not in file.class_vars.get(self.cls or "", ()) and not file.bases.get(self.cls or ""):
                    return  # not a name the class body sets, and it has no parent that could
                base = "self"
            else:
                base = _dotted(value)
                root = base.split(".")[0] if base else ""
                if not base:
                    return
                if root == self.first and self.first:
                    base = "self" + base[len(root) :]  # `self.limits.MAX`: a field of what a field holds
                    self.held.add((name, base))
                elif root in self.local and root not in self.declared:
                    self.held.add((name, base))  # `order.MAX`: kept only if the function says what `order` is
                elif base not in file.bases and (base not in file.imports or file.imports[base].startswith("/")):
                    kind = file.globals.get(base, UNKNOWN)
                    if kind == UNKNOWN or kind.startswith(("=", "[]")):
                        return  # neither a class of this file, nor something it imports, nor an object it makes
                    self.types[base] = kind  # a variable the file makes at its top level
        if (name, base) not in self.used:
            self.used.add((name, base))
            self.calls.append(Call("use", name, base, node.lineno))

    def _call(self, node: ast.Call, narrow: dict[str, str]) -> None:
        target, line = node.func, node.lineno
        if isinstance(target, ast.Name):
            if target.id == self.first and self.first:
                self.calls.append(Call("attr", "__init__", "self", line))  # cls(...): the class's constructor
            elif target.id not in self.local:
                self.calls.append(Call("name", target.id, None, line))
            return
        if not isinstance(target, ast.Attribute):
            return
        name, value = target.attr, target.value
        base: str | None
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "super":
            parents = self.file.bases.get(self.cls or "", [])
            base = "super" if parents else None
            if base:
                self.types["super"] = parents[0]
        elif isinstance(value, ast.Name) and value.id == self.first and self.first:
            base = "self"
        elif isinstance(value, ast.Name) and value.id in narrow:
            base = f"({narrow[value.id]})"
            self.types[base] = narrow[value.id]
        elif isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id == self.first:
            base = f"self.{value.attr}" if self.first else None
        else:
            base = _base(value, self.file.imports)
            if base and self.first and "(" in base and base.startswith(f"{self.first}."):
                base = "self." + base[len(self.first) + 1 :]
        if (
            isinstance(value, ast.Name)
            and value.id not in self.local
            and self.file.globals.get(value.id, UNKNOWN) != UNKNOWN
            and base == value.id
        ):
            self.types[base] = self.file.globals[value.id]  # a variable the file makes at its top level
        self.calls.append(Call("attr", name, base, line))
        if name == "emit" and node.args:
            event = [k.value for k in node.keywords if k.arg == "event_id"] + node.args[:1]
            if isinstance(event[0], ast.Constant) and isinstance(event[0].value, str):
                self.file.emits.append((self.qual, event[0].value, line))
        elif name in ("send", "send_robust") and isinstance(value, ast.Name):
            self.file.emits.append((self.qual, f"event {value.id}", line))
        elif name == "connect" and node.args and isinstance(value, ast.Name):
            handler = _handler(node.args[0], self.file.imports, line)
            if handler is not None:
                self.file.routes.append(("event", f"event {value.id}", handler))


def _narrowed(test: ast.expr) -> dict[str, str]:
    """`isinstance(x, Foo)` (alone or in an `and`) says `x` is a Foo in the branch it guards."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        found: dict[str, str] = {}
        for part in test.values:
            found.update(_narrowed(part))
        return found
    if (
        isinstance(test, ast.Call)
        and isinstance(test.func, ast.Name)
        and test.func.id == "isinstance"
        and len(test.args) == 2
        and isinstance(test.args[0], ast.Name)
    ):
        kind = _name(test.args[1])
        if kind and kind[:1].isupper():
            return {test.args[0].id: kind}
    return {}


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


COMMAND_FILE = re.compile(r"(?:^|/)management/commands/(\w+)\.py$")


class PythonReader:
    """Reads `.py` files. Tests are left out; a package's `__init__.py` is the package itself."""

    language = "Python"
    extensions: tuple[str, ...] = (".py",)
    builtins = frozenset(n for t in (dict, list, str, set, bytes, tuple) for n in dir(t))
    exact_types = False
    named_receivers = False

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
        """Relative imports become exact module names; a management command is named by its file."""
        imports = record.imports
        if any(v.startswith(".") for v in imports.values()):
            package = self.module_name(path) if self.is_package(path) else self.module_name(path).rpartition(".")[0]
            imports = {k: self._absolute(v, package) for k, v in imports.items()}
        found = COMMAND_FILE.search(path)
        funcs = [
            f._replace(entry=("command", f"command {found.group(1)}") if found else None) if f.entry == COMMAND else f
            for f in record.funcs
        ]
        return record._replace(imports=imports, funcs=funcs)

    @staticmethod
    def _absolute(value: str, package: str) -> str:
        """ ".models:Foo" in package "a.b" is "/a.b.models:Foo"; "..:x" is "/a:x"."""
        module, _, name = value.partition(":")
        level = len(module) - len(module.lstrip("."))
        if not level:
            return value
        up = package.split(".") if package else []
        up = up[: max(0, len(up) - (level - 1))]
        rest = module.lstrip(".")
        found = ".".join([*up, rest] if rest else up)
        return f"/{found}:{name}" if found else f"{found}:{name}"

    def same_but_docs(self, a: str, b: str) -> bool:
        return same_but_docs(a, b)

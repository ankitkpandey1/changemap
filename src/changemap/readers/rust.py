"""The reader for Rust files, on tree-sitter.

The record depends only on the file's bytes, never on its path or on the rest of the project.

How names are given to the linker in `changemap/reader.py`:

- `impl Type` and `impl Trait for Type` give `Type.method`; a trait's own methods are
  `Trait.method`. An inline `mod m { .. }` is named like a class: `m.f`, `m.Type.method`. Methods
  that share a name (`fmt` of `Display` and of `Debug`) become one function, as Java's overloads do.
- `Type::new()` is an attribute call with the receiver `Type`; Rust has no constructor call, so no
  function is flagged `ctor`. `Self::f()` and `self.f()` have the receiver `self`. A call on a field
  has the field's name as its receiver; the struct's fields are its `members`, and the traits it
  implements are its `bases`.
- `use` paths keep `crate`, `self` and `super`, because the record cannot know the file's own path;
  `finish` turns them into exact module names ("/app.users:Svc"). A path that starts with a crate or
  a module name is matched by the end of the module name, in Rust files only. `mod users;` is an
  import of the child module. Glob imports are written as `"*a.b": "a.b:*"`.
- A module is the crate's folder and the path inside its `src`: `crates/app/src/users/db.rs` is
  `app.users.db`. `lib.rs` is the crate, `mod.rs` its folder; `main.rs` is `app.main`, and the entry "main".
- A route written away from its handler (`.route("/x", get(users::list))`) is in `Record.routes`;
  `#[tauri::command]` is the entry "command".
- Tests (`#[test]`, `#[cfg(test)]`) are left out of the record.
"""

from __future__ import annotations

import functools
from collections.abc import Iterator
from typing import TYPE_CHECKING

from changemap.readers import _treesitter as ts
from changemap.readers.base import Call, Func, Record

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

COMMENTS = {"line_comment", "block_comment"}
VERBS = {"get", "post", "put", "delete", "patch", "head", "options"}
WRAPPERS = {"Arc", "Rc", "Box", "Data", "State", "Extension"}
# Methods of the standard library that nearly every type has: on a receiver of unknown type they say nothing.
COMMON = {"clone", "unwrap", "expect", "map", "into", "to_string", "to_owned", "as_ref", "as_str", "iter", "len"}
COMMON |= {"is_empty", "push", "insert", "get", "remove", "contains", "ok", "fmt", "next", "poll", "collect", "borrow"}
ITEMS = {"struct_item", "enum_item", "trait_item", "union_item", "type_item"}
LITERALS = {"string_literal", "integer_literal", "float_literal", "boolean_literal", "char_literal"}


@functools.cache
def _parser() -> Parser:
    return ts.parser("Rust", "tree_sitter_rust")


def _type_name(node: Node | None) -> str | None:
    """The type a written type names: `&Arc<Svc>` is `Svc`, `Vec<Foo>` is `Vec`; None for the rest."""
    if node is None:
        return None
    kind = node.type
    if kind == "type_identifier":
        return ts.text(node)
    if kind in ("reference_type", "dynamic_type", "abstract_type"):
        return _type_name(node.child_by_field_name("type") or node.child_by_field_name("trait"))
    if kind == "scoped_type_identifier":
        return ts.text(node.child_by_field_name("name"))
    if kind == "generic_type":
        name = _type_name(node.child_by_field_name("type"))
        args = node.child_by_field_name("type_arguments")
        if name in WRAPPERS and args is not None and args.named_children:
            return _type_name(args.named_children[0])
        return name
    return None


def _items(body: Node | None) -> Iterator[tuple[Node, list[Node]]]:
    """The items of a file or block with the attributes written above each."""
    attrs: list[Node] = []
    for child in body.named_children if body is not None else ():
        if child.type == "attribute_item":
            attrs.append(child)
        elif child.type not in COMMENTS:
            yield child, attrs
            attrs = []


def _attr(node: Node) -> tuple[str, str]:
    """The name of an attribute without its path (`tokio::main` is `main`) and its full path."""
    inner = node.named_children[0] if node.named_children else node
    path = ts.text(inner.named_children[0]) if inner.named_children else ""
    return path.rsplit("::", 1)[-1], path


def _is_test(attrs: list[Node]) -> bool:
    for attr in attrs:
        name, _ = _attr(attr)
        text = ts.flat(attr)
        if name in ("test", "bench") or (name == "cfg" and "test" in text and "not" not in text):
            return True
    return False


def _params(node: Node) -> list[Node]:
    params = node.child_by_field_name("parameters")
    return [c for c in params.named_children if c.type == "parameter"] if params is not None else []


def _strings(node: Node) -> list[str]:
    return [ts.text(c).strip('"') for c in node.named_children if c.type == "string_literal"]


class _File:
    """One parsed file: its types, free functions, imports and the names its code uses."""

    def __init__(self, root: Node):
        self.imports: dict[str, str] = {}
        self.names: dict[str, str] = {}  # simple type name -> its path in this file
        self.fields: dict[str, dict[str, str]] = {}  # type path -> field name -> its type
        self.free: dict[str, set[str]] = {}  # module path -> names of its free functions
        self.bases: dict[str, list[str]] = {}  # type path -> the traits it implements
        self.consts: dict[str, str] = {}
        self.used: set[str] = set()  # names the code mentions that are neither declared nor imported
        self.funcs: list[Func] = []
        self.routes: list[tuple[str, str, Call]] = []  # from `.route(..)`: (kind, label, the handler)
        self._scan_items(root, "")
        self._read_items(root, "")

    def _scan_items(self, body: Node | None, scope: str) -> None:
        """First pass: type names, struct fields, imports and the free functions of each module."""
        free = self.free.setdefault(scope, set())
        for item, attrs in _items(body):
            kind = item.type
            name = ts.text(item.child_by_field_name("name"))
            if _is_test(attrs):
                continue
            if kind in ITEMS:
                path = f"{scope}.{name}" if scope else name
                self.names.setdefault(name, path)
                self._struct_fields(item, path)
            elif kind == "impl_item":  # its methods live in this module, so its type is named here
                owner = _type_name(item.child_by_field_name("type"))
                if owner:
                    self.names.setdefault(owner, f"{scope}.{owner}" if scope else owner)
                    if trait := _type_name(item.child_by_field_name("trait")):
                        self.bases.setdefault(self.names[owner], []).append(trait)
            elif kind == "function_item":
                free.add(name)
            elif kind == "mod_item":
                if item.child_by_field_name("body") is None:  # `mod users;` is a file of its own
                    self.imports.setdefault(name, f"self:{name}")
                else:
                    self._scan_items(item.child_by_field_name("body"), f"{scope}.{name}" if scope else name)
            elif kind == "use_declaration":
                self._use(item.child_by_field_name("argument"), [])

    def _struct_fields(self, item: Node, path: str) -> None:
        body = item.child_by_field_name("body")
        fields = self.fields.setdefault(path, {})
        for field in body.named_children if body is not None and body.type == "field_declaration_list" else ():
            fields[ts.text(field.child_by_field_name("name"))] = _type_name(field.child_by_field_name("type")) or ""

    def _use(self, node: Node | None, prefix: list[str], alias: str | None = None) -> None:
        if node is None:
            return
        kind = node.type
        if kind in ("identifier", "crate", "self", "super"):
            self._bind([*prefix, ts.text(node)], alias)
        elif kind == "scoped_identifier":
            self._bind([*prefix, *ts.text(node).split("::")], alias)
        elif kind == "use_as_clause":
            self._use(node.child_by_field_name("path"), prefix, ts.text(node.child_by_field_name("alias")))
        elif kind == "scoped_use_list":
            path = node.child_by_field_name("path")
            self._use(node.child_by_field_name("list"), [*prefix, *(ts.text(path).split("::") if path else [])])
        elif kind == "use_list":
            for child in node.named_children:
                self._use(child, prefix)
        elif kind == "use_wildcard":
            tail = ts.text(node.named_children[0]).split("::") if node.named_children else []
            dotted = ".".join([*prefix, *tail])
            self.imports["*" + dotted] = dotted + ":*"

    def _bind(self, segments: list[str], alias: str | None) -> None:
        if segments[-1] == "self" and len(segments) > 1:  # `use a::b::{self}` names the module b
            segments = segments[:-1]
        if alias != "_":
            self.imports[alias or segments[-1]] = _import_value(segments)

    def _read_items(self, body: Node | None, scope: str, cls: str | None = None) -> None:
        """Second pass: every function, with its calls."""
        for item, attrs in _items(body):
            kind = item.type
            if _is_test(attrs):
                continue
            name = ts.text(item.child_by_field_name("name"))
            if kind in ("function_item", "function_signature_item"):
                self.funcs.append(_Scan(self, item, attrs, scope, cls).func)
            elif kind == "mod_item":
                self._read_items(item.child_by_field_name("body"), f"{scope}.{name}" if scope else name)
            elif kind == "impl_item":
                owner = _type_name(item.child_by_field_name("type")) or "impl"
                self._read_items(item.child_by_field_name("body"), scope, self._path(scope, owner))
            elif kind == "trait_item":
                self._read_items(item.child_by_field_name("body"), scope, self._path(scope, name))
            elif kind in ("const_item", "static_item"):
                self._const(item, cls or scope)

    def _path(self, scope: str, name: str) -> str:
        return self.names.get(name) or (f"{scope}.{name}" if scope else name)

    def _const(self, item: Node, owner: str) -> None:
        value = item.child_by_field_name("value")
        if value is not None and (value.type in LITERALS or value.type == "unary_expression"):
            text = ts.flat(value)
            name = ts.text(item.child_by_field_name("name"))
            self.consts[f"{owner}.{name}" if owner else name] = text if len(text) <= 60 else text[:57] + "..."

    def record(self) -> Record:
        imports = dict(self.imports)
        for name in self.used:
            if name not in imports:  # a prelude or library type, or a module of this crate
                imports[name] = f"std:{name}" if name[:1].isupper() else f"{name}:"
        members = {path: fields for path, fields in self.fields.items() if fields}
        return Record(imports, ts.merge(self.funcs), [], self.consts, members, self.bases, self.routes)


KEYWORDS = ("crate", "self", "super")


def _import_value(path: list[str]) -> str:
    return f"{'.'.join(path[:-1])}:{path[-1]}" if len(path) > 1 else f"{path[0]}:"


class _Scan:
    """One function: its signature, entry point, calls and the types of its names."""

    def __init__(self, file: _File, node: Node, attrs: list[Node], scope: str, cls: str | None):
        self.file, self.scope, self.cls = file, scope, cls
        self.calls: list[Call] = []
        self.types: dict[str, str] = {}
        self.known: set[str] = set()  # names used as a receiver; their types go into `types`
        self.names: dict[str, str] = {}  # parameters and variables -> their type
        for param in _params(node):
            self._bind(param.child_by_field_name("pattern"), param.child_by_field_name("type"), None)
        name = ts.text(node.child_by_field_name("name"))
        qual = f"{cls or scope}.{name}" if cls or scope else name
        body = node.child_by_field_name("body")
        if body is not None:
            self._walk(body)
        types = {k: self.type_of(v) for k, v in self.names.items() if k in self.known and v}
        first = attrs[0] if attrs else node
        self.func = Func(
            qual=qual,
            cls=cls or scope or None,
            line=ts.line(node.child_by_field_name("name") or node),
            digest=ts.digest(*attrs, node),
            sig=self._sig(node),
            start=ts.line(first),
            end=int(node.end_point[0]) + 1,
            entry=self._entry(name, attrs),
            calls=self.calls,
            types={**self.types, **types},
        )

    def type_of(self, simple: str) -> str:
        """The name to put in `types`: the path in this file, or the plain type name."""
        if simple == "Self" and self.cls:
            return self.cls
        path = self.file.names.get(simple)
        if path is None and simple not in self.file.imports:
            self.file.used.add(simple)
        return path or simple

    def _sig(self, node: Node) -> str:
        generics = ts.flat(node.child_by_field_name("type_parameters"))
        params = ts.flat(node.child_by_field_name("parameters"))[1:-1]
        ret = ts.flat(node.child_by_field_name("return_type"))
        where = next((ts.flat(c) for c in node.named_children if c.type == "where_clause"), "")
        text = f"{params} -> {ret}" if ret else params
        return " ".join(p for p in (generics, text, where) if p)

    # --- names and calls ------------------------------------------------------------------

    def _bind(self, pattern: Node | None, kind: Node | None, value: Node | None) -> None:
        """Remember the type of a name from its written type, or from `Type::new()` / `Type { .. }`."""
        name = _type_name(kind)
        if pattern is not None and pattern.type == "tuple_struct_pattern":  # `State(s): State<App>`
            args = kind.child_by_field_name("type_arguments") if kind is not None else None
            name = _type_name(args.named_children[0]) if args is not None and args.named_children else name
            pattern = pattern.named_children[-1] if pattern.named_children else None
        if name is None and value is not None:
            while value.type in ("await_expression", "try_expression") and value.named_children:
                value = value.named_children[0]
            made = None
            if value.type == "struct_expression":
                made = ts.text(value.child_by_field_name("name"))
            elif value.type == "call_expression":
                func = value.child_by_field_name("function")
                path = (
                    func.child_by_field_name("path") if func is not None and func.type == "scoped_identifier" else None
                )
                made = ts.text(path) if path is not None and path.type in ("identifier", "type_identifier") else None
                if (
                    path is not None
                    and path.type == "scoped_identifier"
                    and ts.text(path.child_by_field_name("name"))[:1].isupper()
                ):
                    made = ts.text(path)  # `service::Repo::new()`: the type, by the path that names it
                    self._path_base(made.split("::"))
            if made and (made == "Self" or made in self.file.names or made in self.file.imports):
                name = made
        if pattern is not None and pattern.type == "identifier" and name:
            self.names[ts.text(pattern)] = name

    def _walk(self, body: Node) -> None:
        stack = [body]
        while stack:
            node = stack.pop()
            stack.extend(reversed(node.children))
            if node.type == "call_expression":
                self._call(node)
            elif node.type == "let_declaration":
                self._bind(
                    node.child_by_field_name("pattern"),
                    node.child_by_field_name("type"),
                    node.child_by_field_name("value"),
                )

    def _call(self, node: Node) -> None:
        func = node.child_by_field_name("function")
        while func is not None and func.type == "generic_function":
            func = func.child_by_field_name("function")
        args = node.child_by_field_name("arguments")
        if func is not None:
            self._path_call(func, ts.line(node))
            if (
                func.type == "field_expression"
                and ts.text(func.child_by_field_name("field")) == "route"
                and args is not None
            ):
                self._route(args)

    def _path_call(self, func: Node, line: int) -> Call | None:
        """Add the call that a path or a method call names, and return it. Variants and tuple structs are not calls."""
        call = self._call_of(func, line)
        if call is not None:
            self.calls.append(call)
        return call

    def _call_of(self, func: Node, line: int) -> Call | None:
        kind = func.type
        if kind == "identifier":
            name = ts.text(func)
            if name[:1].isupper():
                return None
            if self.scope and name in self.file.free.get(self.scope, ()):  # a function of this inline module
                return Call("attr", name, "self" if self.cls is None else self._module(self.scope), line)
            return Call("name", name, None, line)
        elif kind == "field_expression":
            method = ts.text(func.child_by_field_name("field"))
            recv = self._receiver(func.child_by_field_name("value"))
            if method not in COMMON or recv == "self" or self.names.get(recv or ""):
                return Call("attr", method, recv, line)
        elif kind == "scoped_identifier":
            name = ts.text(func.child_by_field_name("name"))
            path = func.child_by_field_name("path")
            if name[:1].isupper() or path is None:
                return None
            segments = (
                ts.text(path).split("::")
                if path.type in ("identifier", "scoped_identifier", "self", "crate", "super")
                else None
            )
            if path.type == "generic_type":  # `Vec::<u8>::new()`
                segments = [_type_name(path) or ""]
            if segments is None or not all(segments):
                return None
            if segments == ["self"]:  # `self::f()` is `f()` of this module
                return Call("name", name, None, line)
            return Call("attr", name, self._path_base(segments), line)
        return None

    def _module(self, scope: str) -> str:
        self.types[f"${scope}"] = scope
        return f"${scope}"

    def _path_base(self, segments: list[str]) -> str | None:
        """The receiver for `a::b::f()`: a type, or a module path the linker can look up."""
        if segments == ["Self"]:
            return "self"
        if len(segments) == 1:
            first = segments[0]
            path = self.file.names.get(first)
            if path:
                self.types[first] = path
            elif first not in self.file.imports:
                if first in KEYWORDS:  # `crate::f()`, `super::f()`
                    self.file.imports[first] = f"{first}:"
                else:
                    self.file.used.add(first)
            return first
        base = "::".join(segments)
        head = self.file.imports.get(segments[0])
        full = list(segments)
        if head:  # `use a::b;` then `b::c::f()` is a::b::c::f
            module, _, member = head.partition(":")
            full = [*(module.split(".") if module else []), *([member] if member else []), *segments[1:]]
        self.file.imports.setdefault(base, _import_value(full))
        return base

    def _receiver(self, node: Node | None) -> str | None:
        """The plain name `x` of the receiver in `x.f()`, with its type in `names` when known."""
        if node is None:
            return None
        if node.type == "self":
            return "self"
        if node.type == "identifier":
            self.known.add(ts.text(node))
            return ts.text(node)
        owner = node.child_by_field_name("value") if node.type == "field_expression" else None
        if owner is not None and owner.type == "self":  # self.field.f()
            field = ts.text(node.child_by_field_name("field"))
            return field if field.isidentifier() else None  # its type is in the struct's members
        return None

    # --- routes and entry points ------------------------------------------------------------

    def _route(self, args: Node) -> None:
        """`.route("/x", get(handler))` of axum, and `.route("/x", web::get().to(handler))` of actix."""
        strings = _strings(args)
        if not strings:
            return
        verb = ""
        stack = [c for c in args.named_children if c.type != "string_literal"]
        while stack:
            node = stack.pop(0)
            stack[0:0] = node.named_children
            if node.type != "call_expression":
                continue
            func = node.child_by_field_name("function")
            name = ts.text(
                func.child_by_field_name("field") if func is not None and func.type == "field_expression" else func
            )
            name = name.rsplit("::", 1)[-1]
            first = (node.child_by_field_name("arguments") or node).named_children
            if name in VERBS:
                verb = name
            handler = first[0] if first and first[0].type in ("identifier", "scoped_identifier") else None
            if (name in VERBS or name == "to") and handler is not None and verb:
                call = self._path_call(handler, ts.line(node))
                if call is not None:
                    self.file.routes.append(("route", f"{verb.upper()} {strings[0]}", call))

    def _entry(self, name: str, attrs: list[Node]) -> tuple[str, str] | None:
        for attr in attrs:
            short, path = _attr(attr)
            args = next(_find(attr, "token_tree"), None)
            strings = _strings(args) if args is not None else []
            if short in VERBS and strings:
                return ("route", f"{short.upper()} {strings[0].split('?')[0]}")
            if short == "route" and strings:
                words = [ts.text(c) for c in args.named_children] if args is not None else []
                method = strings[1] if "method" in words and len(strings) > 1 else "ANY"
                return ("route", f"{method.upper()} {strings[0]}")
            if path == "tauri::command":
                return ("command", f"command {name}")
        if name == "main" and not self.cls and not self.scope:
            return ("main", "main")
        return None


def _find(node: Node, kind: str) -> Iterator[Node]:
    for child in node.named_children:
        if child.type == kind:
            yield child
        else:
            yield from _find(child, kind)


def _place(path: str) -> tuple[str, list[str]]:
    """The crate's folder name (with underscores, as Rust names a crate; "" at the root) and the module path in it."""
    parts = path[: -len(".rs")].split("/")
    crate = ""
    if "src" in parts[:-1]:
        at = len(parts) - 1 - parts[::-1].index("src")
        crate = parts[at - 1].replace("-", "_") if at else ""
        parts = parts[at + 1 :]
    if parts[-1] == "mod" and len(parts) > 1:
        parts = parts[:-1]
    elif parts == ["lib"]:
        parts = []
    return crate, parts


def parse_source(source: bytes) -> Record | None:
    """The record of a Rust file, or None if it cannot be parsed."""
    parser = _parser()
    try:
        return _File(parser.parse(source).root_node).record()
    except (RecursionError, ValueError, MemoryError):
        return None


def same_but_docs(a: str, b: str) -> bool:
    """True when two versions of a function differ only in comments, documentation and layout."""

    def bare(source: str) -> str | None:
        root = _parser().parse(source.encode()).root_node
        return None if root.has_error else ts.digest(root)

    first = bare(a) if a and b else None
    return first is not None and first == bare(b)


class RustReader:
    """Reads `.rs` files. A file is named by its path from the crate's `src`, with the crate folder in front."""

    language = "Rust"
    extensions: tuple[str, ...] = (".rs",)
    builtins: frozenset[str] = frozenset()
    exact_types = True

    def is_test(self, path: str) -> bool:
        return any(f"/{d}/" in "/" + path for d in ("tests", "benches", "examples"))

    def module_name(self, path: str) -> str:
        """'crates/app/src/users/db.rs' is 'app.users.db'; `lib.rs` is the crate and `mod.rs` its folder."""
        crate, parts = _place(path)
        return ".".join([*([crate] if crate else []), *parts]) or "lib"

    def is_package(self, path: str) -> bool:
        return False

    def parse(self, source: bytes) -> Record | None:
        return parse_source(source)

    def finish(self, path: str, record: Record) -> Record:
        """`crate::a::B`, `self::B` and `super::B` as the exact module names of this crate."""
        crate, parts = _place(path)
        root = [crate] if crate else []
        here = [*root, *parts]
        own = here[:-1] if path.endswith("/main.rs") or path == "main.rs" else here
        imports = {}
        for name, value in record.imports.items():
            module, _, member = value.rpartition(":")
            head, _, rest = module.partition(".")
            if head in KEYWORDS:
                up = 1 if head == "super" else 0
                while head == "super" and rest.startswith("super"):  # `super::super::x`
                    up, rest = up + 1, rest.partition(".")[2]
                where = {"crate": root or ([] if member else ["lib"]), "self": own}.get(
                    head, here[:-up] if up else here
                )
                module = "/" + ".".join([*where, *([rest] if rest else [])])
                value = f"{module}:{member}"
            imports[name] = value
        return record._replace(imports=imports)

    def same_but_docs(self, a: str, b: str) -> bool:
        return same_but_docs(a, b)

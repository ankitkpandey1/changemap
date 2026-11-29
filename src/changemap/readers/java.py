"""The reader for Java files, on tree-sitter.

The record depends only on the file's bytes, never on its path or on the rest of the project.

How names are given to the linker in `changemap/reader.py`:

- A constructor is the function `Class.Class`, flagged `ctor`; `new Foo()` is the call `Foo`.
- `this.f()` and an unqualified `f()` of the class are `self.f()`. `super.f()` has the receiver
  `super`, whose class is in `types`. A call on a field (`this.repo.save()`) has the field's name
  as its receiver, and `types` says what the field is.
- Java sees every class of its own package, so the package is a star import, like a wildcard
  import: `"*pkg": "pkg:*"`. The fields of a class are its `members`; its superclass and
  interfaces are its `bases`.
- `main` is the entry "main"; a Spring or JAX-RS handler is a route.
- Overloads share one function: their calls and signatures are joined, and its range runs from
  the first to the last.
"""

from __future__ import annotations

import functools
import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from changemap.readers import _treesitter as ts
from changemap.readers.base import UNKNOWN, Call, Func, Record

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

COMMENTS = {"line_comment", "block_comment"}
TYPES = {"class_declaration", "interface_declaration", "enum_declaration", "record_declaration"}
CLASS_OBJECT = "<Class>"
PLAIN = {"toString", "equals", "hashCode", "getClass", "clone", "wait", "notify", "notifyAll"}
SPRING = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "PatchMapping": "PATCH"}
SPRING["DeleteMapping"] = "DELETE"
JAXRS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}
LISTENERS = {"KafkaListener": "kafka", "RabbitListener": "rabbit", "JmsListener": "jms"}
LISTENER_KEYS = ("topics", "queues", "destination", "value")


# Methods of the collections, strings, streams and builders of the Java library.
BUILTINS = frozenset(
    {
        "getMessage",
        "getCause",
        "getLocalizedMessage",
        "printStackTrace",
        "getStackTrace",
        "addSuppressed",
        "getSuppressed",
        "initCause",
        "name",
        "ordinal",
        "compareTo",
        "size",
        "get",
        "put",
        "add",
        "remove",
        "contains",
        "containsKey",
        "isEmpty",
        "stream",
        "map",
        "filter",
        "collect",
        "forEach",
        "orElse",
        "orElseThrow",
        "isPresent",
        "set",
        "append",
        "length",
        "charAt",
        "substring",
        "trim",
        "split",
        "build",
        "getKey",
        "getValue",
        "iterator",
        "next",
        "hasNext",
        "equalsIgnoreCase",
        "startsWith",
        "endsWith",
        "valueOf",
        "close",
    }
)


@functools.cache
def _parser() -> Parser:
    return ts.parser("Java", "tree_sitter_java")


def _type_name(node: Node | None) -> str | None:
    """The class a written type names: `List<Foo>` is `List`, `a.b.Foo` is `Foo`; None for the rest."""
    if node is None:
        return None
    if node.type == "type_identifier":
        return ts.text(node)
    if node.type == "generic_type" and node.named_children:
        return _type_name(node.named_children[0])
    if node.type == "scoped_type_identifier" and node.named_children:
        return ts.text(node.named_children[-1])
    return None


def _literal(node: Node | None, names: dict[str, str]) -> str | None:
    """The text of a string literal, a `+` of them, or a constant of this file."""
    if node is None:
        return None
    if node.type == "string_literal":
        text = ts.text(node)
        return None if text.startswith('"""') else text[1:-1]
    if node.type == "binary_expression":
        left, right = (
            _literal(node.child_by_field_name("left"), names),
            _literal(node.child_by_field_name("right"), names),
        )
        return left + right if left is not None and right is not None else None
    if node.type in ("identifier", "field_access"):
        return names.get(ts.text(node).rsplit(".", 1)[-1])
    return None


def _first(value: Node | None, names: dict[str, str]) -> str | None:
    if value is not None and value.type == "element_value_array_initializer":
        value = value.named_children[0] if value.named_children else None
    return _literal(value, names)


def _members(body: Node | None) -> Iterator[Node]:
    for child in body.named_children if body is not None else ():
        if child.type == "enum_body_declarations":
            yield from child.named_children
        else:
            yield child


def _annotations(node: Node) -> dict[str, dict[str, Node]]:
    """The annotations of a declaration: name -> {argument name -> value}; a lone argument is `value`."""
    found: dict[str, dict[str, Node]] = {}
    for mods in (c for c in node.children if c.type == "modifiers"):
        for ann in (c for c in mods.children if c.type in ("annotation", "marker_annotation")):
            args: dict[str, Node] = {}
            arglist = ann.child_by_field_name("arguments")
            for arg in arglist.named_children if arglist is not None else ():
                key, value = arg.child_by_field_name("key"), arg.child_by_field_name("value")
                if arg.type == "element_value_pair" and key is not None and value is not None:
                    args[ts.text(key)] = value
                else:
                    args["value"] = arg
            found[ts.text(ann.child_by_field_name("name")).rsplit(".", 1)[-1]] = args
    return found


def _has(node: Node, *keywords: str) -> bool:
    return any(
        c.type == "modifiers" and all(any(k.type == w for k in c.children) for w in keywords) for c in node.children
    )


def _join(prefix: str | None, path: str | None) -> str:
    pieces = [(p if p is not None else "(computed)").strip("/") for p in (prefix or "", path)]
    return "/" + "/".join(p for p in pieces if p)


@dataclass
class _Class:
    path: str
    node: Node
    methods: set[str] = field(default_factory=set)
    fields: dict[str, str] = field(default_factory=dict)  # field name -> its class
    superclass: str | None = None
    parents: list[str] = field(default_factory=list)  # superclass and interfaces


class _File:
    """One parsed file: its classes, imports and the names its code uses."""

    def __init__(self, root: Node):
        self.root = root
        self.package = ""
        self.imports: dict[str, str] = {}
        self.static: set[str] = set()
        self.classes: dict[str, _Class] = {}
        self.names: dict[str, str] = {}  # simple class name -> its path in this file
        self.strings: dict[str, str] = {}  # constant name -> text
        self.consts: dict[str, str] = {}
        self.funcs: list[Func] = []
        self.emits: list[tuple[str, str, int]] = []
        self.routes: list[tuple[str, str, Call]] = []
        for child in root.named_children:
            if child.type == "package_declaration":
                self.package = ts.text(child.named_children[0])
            elif child.type == "import_declaration":
                self._import(child)
            elif child.type in TYPES:
                self._collect(child, "")
        for info in list(self.classes.values()):
            self._funcs(info)

    def _import(self, node: Node) -> None:
        name = ts.text(node.named_children[0])
        wild = any(c.type == "asterisk" for c in node.children)
        static = any(c.type == "static" for c in node.children)
        parts = name.split(".")
        first = next((i for i, p in enumerate(parts) if p[:1].isupper()), None)
        if wild:
            self.imports["*" + name] = name + ":*"
        elif first is None:
            self.imports[parts[-1]] = f"{name}:{parts[-1]}"
        else:
            module, rest = ".".join(parts[: first + 1]), ".".join(parts[first:])
            self.imports[parts[-1]] = f"{module}:{rest}"
            if static:
                self.static.add(parts[-1])

    def _collect(self, node: Node, prefix: str) -> None:
        path = prefix + ts.text(node.child_by_field_name("name"))
        info = self.classes[path] = _Class(path, node)
        self.names.setdefault(path.rsplit(".", 1)[-1], path)
        sup = node.child_by_field_name("superclass")
        info.superclass = _type_name(sup.named_children[0]) if sup is not None and sup.named_children else None
        implemented = (
            _type_name(t)
            for c in node.children
            if c.type in ("super_interfaces", "extends_interfaces")
            for group in c.named_children
            for t in (group.named_children if group.type == "type_list" else [group])
        )
        info.parents = [p for p in (info.superclass, *implemented) if p]
        for param in _params(node):
            name, kind = ts.text(param.child_by_field_name("name")), param.child_by_field_name("type")
            info.fields[name] = _type_name(kind) or ""
        interface = node.type == "interface_declaration"
        for member in _members(node.child_by_field_name("body")):
            if member.type in TYPES:
                self._collect(member, path + ".")
            elif member.type == "method_declaration":
                info.methods.add(ts.text(member.child_by_field_name("name")))
            elif member.type == "field_declaration":
                self._field(info, member, interface)

    def _field(self, info: _Class, node: Node, interface: bool) -> None:
        kind = _type_name(node.child_by_field_name("type")) or ""
        const = interface or _has(node, "static", "final")
        for decl in (c for c in node.children if c.type == "variable_declarator"):
            name, value = ts.text(decl.child_by_field_name("name")), decl.child_by_field_name("value")
            info.fields[name] = kind
            if const and value is not None:
                text = _literal(value, self.strings)
                if text is not None:
                    self.strings[name] = text
                if value.type.endswith("_literal") or value.type in ("unary_expression", "true", "false"):
                    flat = ts.flat(value)
                    self.consts[f"{info.path}.{name}"] = flat if len(flat) <= 60 else flat[:57] + "..."

    def chain(self, info: _Class) -> list[_Class]:
        """The class, then the classes of this file it extends, then the classes around it."""
        out: list[_Class] = []
        outer: _Class | None = info
        while outer is not None:
            cur: _Class | None = outer
            while cur is not None and cur not in out:
                out.append(cur)
                cur = self.classes.get(self.names.get(cur.superclass or "", ""))
            outer = self.classes.get(outer.path.rpartition(".")[0])
        return out

    def _funcs(self, info: _Class) -> None:
        prefix = self._prefix(info)
        setups: dict[str, list[Node]] = {"static setup": [], "field setup": []}
        interface = info.node.type == "interface_declaration"
        for member in _members(info.node.child_by_field_name("body")):
            if member.type in ("method_declaration", "constructor_declaration", "compact_constructor_declaration"):
                self.funcs.append(_Scan(self, info, member, prefix).func)
            elif member.type in ("static_initializer", "enum_constant"):
                setups["static setup"].append(member)
            elif member.type == "block":
                setups["field setup"].append(member)
            elif member.type == "field_declaration" and any(c.child_by_field_name("value") for c in member.children):
                setups["static setup" if interface or _has(member, "static") else "field setup"].append(member)
        for setup, nodes in setups.items():
            if nodes and (found := _Scan(self, info, nodes[0], None, setup).setup_func(nodes, setup)):
                self.funcs.append(found)

    def _prefix(self, info: _Class) -> str | None:
        ann = _annotations(info.node)
        if "FeignClient" in ann:
            return None
        for key in ("RequestMapping", "Path"):
            if key in ann:
                args = ann[key]
                return _first(args.get("value") or args.get("path"), self.strings) or ""
        return ""

    def record(self) -> Record:
        imports = dict(self.imports)
        if self.package:  # the classes of a package see each other
            imports["*" + self.package] = f"{self.package}:*"
        members = {path: info.fields for path, info in self.classes.items() if info.fields}
        bases = {path: info.parents for path, info in self.classes.items() if info.parents}
        return Record(imports, ts.merge(self.funcs), self.emits, self.consts, members, bases, self.routes)


def _params(node: Node) -> list[Node]:
    params = node.child_by_field_name("parameters")
    return [c for c in params.named_children if c.type in ("formal_parameter", "spread_parameter")] if params else []


def _param_name(param: Node) -> str:
    name = param.child_by_field_name("name")
    if name is None:  # spread_parameter keeps its name in a declarator
        name = next((c.child_by_field_name("name") for c in param.children if c.type == "variable_declarator"), None)
    return ts.text(name)


def _param_type(param: Node) -> Node | None:
    kind = param.child_by_field_name("type")
    return kind or next((c for c in param.named_children if c.type.endswith("type_identifier")), None)


class _Scan:
    """One method: its signature, entry point, calls and the classes of its names."""

    def __init__(self, file: _File, info: _Class, node: Node, prefix: str | None, setup: str = ""):
        """A method or constructor `node`; or, with `setup` ("static setup", "field setup"), the nodes of the
        class (`node` is then the list's first) that run when the class or an object of it is made."""
        self.file, self.info = file, info
        self.node = node
        self.calls: list[Call] = []
        self.types: dict[str, str] = {}
        self.names = {k: v for c in reversed(file.chain(info)) for k, v in c.fields.items()}
        params = [] if setup else _params(node)
        for param in params:
            self.names[_param_name(param)] = _type_name(_param_type(param)) or ""
        self.known: set[str] = set()  # names whose class goes into `types`: not the fields of this class
        self.local = {_param_name(p) for p in params}
        name = "" if setup else ts.text(node.child_by_field_name("name"))
        self.ctor = not setup and node.type != "method_declaration"
        self.qual = f"{info.path} ({setup})" if setup else f"{info.path}.{name}"
        self.line = ts.line(node)
        body = node.child_by_field_name("body")
        if body is not None and not setup:
            self._walk(body)
        types = {k: self.file_type(self.names[k]) for k in self.known if self.names.get(k)}
        if setup:
            return
        self.func = Func(
            qual=self.qual,
            cls=info.path,
            line=ts.line(node.child_by_field_name("name") or node),
            digest=_digest(node),
            sig=self._sig(),
            start=ts.line(node),
            end=int(node.end_point[0]) + 1,
            entry=self._entry(name, prefix) if not self.ctor else None,
            calls=self.calls,
            types={**self.types, **types},
            ctor=self.ctor,
            ret=None if self.ctor else self.file_type(_type_name(node.child_by_field_name("type")) or "") or None,
        )

    def setup_func(self, nodes: list[Node], setup: str) -> Func | None:
        """The function for what a class runs when it is loaded or an object is made: None if it calls nothing."""
        for node in nodes:
            self._walk(node)
        if not self.calls:
            return None
        types = {k: self.file_type(self.names[k]) for k in self.known if self.names.get(k)}
        return Func(
            qual=self.qual,
            cls=self.info.path,
            line=ts.line(nodes[0]),
            digest=_digest(*nodes),
            sig="",
            start=ts.line(nodes[0]),
            end=max(int(n.end_point[0]) for n in nodes) + 1,
            entry=None,
            calls=self.calls,
            types={**self.types, **types},
        )

    def file_type(self, simple: str) -> str:
        """The name to put in `types`: the path in this file, or the plain class name."""
        return self.file.names.get(simple) or simple

    def _sig(self) -> str:
        params = ", ".join(
            f"{ts.flat(_param_type(p))}{'...' if p.type == 'spread_parameter' else ''} {_param_name(p)}"
            for p in _params(self.node)
        )
        kind = self.node.child_by_field_name("type")
        return f"{params} -> {ts.flat(kind)}" if kind is not None else params

    # --- calls -------------------------------------------------------------------------

    def _walk(self, body: Node) -> None:
        stack = [body]
        while stack:
            node = stack.pop()
            kind = node.type
            if kind in ("class_body", "enum_body") and (
                node.parent is None or node.parent.type != "object_creation_expression"
            ):
                continue  # a local class or enum-constant body has its own `this`; an anonymous one is the method's
            stack.extend(reversed(node.children))
            if kind == "method_invocation":
                self._invocation(node)
            elif kind == "object_creation_expression":
                self._new(_type_name(node.child_by_field_name("type")), node)
            elif kind == "method_reference":
                self._reference(node)
            elif kind == "lambda_expression":
                self._implicit(node)
            elif kind == "explicit_constructor_invocation":
                if node.children and node.children[0].type == "super" and self.info.superclass:
                    self._new(self.info.superclass, node)
            elif kind in (
                "local_variable_declaration",
                "field_declaration",
                "resource",
                "enhanced_for_statement",
                "catch_formal_parameter",
            ):
                self._declared(node)
            elif kind in ("formal_parameter", "spread_parameter"):
                self.names[_param_name(node)] = _type_name(_param_type(node)) or ""
                self.local.add(_param_name(node))
            elif kind == "instanceof_expression" and node.child_by_field_name("name") is not None:
                self.names[ts.text(node.child_by_field_name("name"))] = (
                    _type_name(node.child_by_field_name("right")) or ""
                )

    def _implicit(self, node: Node) -> None:
        """The parameters of a lambda that name no type: what calls on them reach is not certain, and not guessed."""
        first = node.children[0] if node.children else None
        if first is None:
            return
        names = (
            first.named_children
            if first.type == "inferred_parameters"
            else [first]
            if first.type == "identifier"
            else []
        )
        for name in names:
            self.names[ts.text(name)] = UNKNOWN
            self.local.add(ts.text(name))

    def _declared(self, node: Node) -> None:
        kind = _type_name(node.child_by_field_name("type"))
        if node.type == "catch_formal_parameter":
            types = [c for c in node.named_children if c.type == "catch_type"]
            kind = _type_name(types[0].named_children[0]) if types and len(types[0].named_children) == 1 else None
        pairs = [(node.child_by_field_name("name"), node.child_by_field_name("value"))]
        if node.type in ("local_variable_declaration", "field_declaration"):
            pairs = [
                (d.child_by_field_name("name"), d.child_by_field_name("value"))
                for d in node.children
                if d.type == "variable_declarator"
            ]
        for name, value in pairs:
            self.names[ts.text(name)] = (self._inferred(value) if kind == "var" else kind) or ""
            self.local.add(ts.text(name))

    def _inferred(self, value: Node | None) -> str | None:
        """The class of what `var x = value` holds, when the value says: `new Foo()`, a cast, or a call."""
        if value is None:
            return None
        if value.type == "object_creation_expression":
            return _type_name(value.child_by_field_name("type"))
        if value.type == "cast_expression":
            return _type_name(value.child_by_field_name("type"))
        if value.type == "method_invocation":
            return f"={base}" if (base := self._receiver(value)) else None
        return None

    def _new(self, kind: str | None, node: Node) -> None:
        if kind:
            self.calls.append(Call("name", self.file_type(kind), None, ts.line(node)))

    def _owner(self, name: str) -> str | None:
        for cls in self.file.chain(self.info):
            if name in cls.methods:
                return cls.path
        return None

    def _own(self, name: str) -> str:
        """The receiver for a method of this class, or of one around it or above it in this file."""
        owner = self._owner(name)
        if owner is None or owner == self.info.path:
            return "self"
        self.types[f"${owner}"] = owner
        return f"${owner}"

    def _invocation(self, node: Node) -> None:
        name_node, target = node.child_by_field_name("name"), node.child_by_field_name("object")
        name = ts.text(name_node)
        if name in PLAIN or name_node is None:
            return
        line = ts.line(name_node)
        if name in JAXRS and name.isupper():
            self._functional_route(node, name)
        if target is None:
            kind = "name" if name in self.file.static else "attr"
            self.calls.append(Call(kind, name, None if kind == "name" else self._own(name), line))
            return
        self.calls.append(Call("attr", name, self._receiver(target), line))
        if name == "publishEvent":
            args = node.child_by_field_name("arguments")
            first = args.named_children[0] if args is not None and args.named_children else None
            event = None
            if first is not None and first.type == "object_creation_expression":
                event = _type_name(first.child_by_field_name("type"))
            elif first is not None and first.type == "identifier":
                event = self.names.get(ts.text(first))
            if event:
                self.file.emits.append((self.qual, event, line))

    def _functional_route(self, node: Node, verb: str) -> None:
        """`route().GET("/x", this::h)` and `route(GET("/x"), this::h)`: the route is named away from its handler."""
        args = node.child_by_field_name("arguments")
        items = args.named_children if args is not None else []
        if not items or items[0].type != "string_literal":
            return
        path = _first(items[0], self.file.strings) or ""
        handler = next((i for i in items[1:] if i.type == "method_reference"), None)
        if handler is None and node.parent is not None and node.parent.type == "argument_list":
            after = node.next_named_sibling
            handler = after if after is not None and after.type == "method_reference" else None
        if handler is None or len(handler.named_children) < 2:
            return
        call = Call(
            "attr", ts.text(handler.named_children[-1]), self._receiver(handler.named_children[0]), ts.line(node)
        )
        self.file.routes.append(("route", f"{verb} {path}", call))

    def _reference(self, node: Node) -> None:
        parts, target = node.named_children, node.children
        if len(parts) < 2 and not any(c.type == "new" for c in target):
            return
        if any(c.type == "new" for c in target):
            self._new(_type_name(parts[0]) or ts.text(parts[0]), node)
        else:
            self.calls.append(Call("attr", ts.text(parts[-1]), self._receiver(parts[0]), ts.line(node)))

    def _receiver(self, node: Node) -> str | None:
        """The plain name `x` of the receiver in `x.f()`, with its class in `types` when known."""
        kind = node.type
        if kind == "this":
            return "self"
        if kind == "super":
            if not self.info.superclass:
                return None
            self.types["super"] = self.file_type(self.info.superclass)
            return "super"
        if kind == "identifier":
            return self._name(ts.text(node))
        if kind == "class_literal":  # `Foo.class` is an object of the library's `Class`
            self.types[CLASS_OBJECT] = ""
            return CLASS_OBJECT
        if kind == "method_invocation":  # `a.f()`; the call of a method of this class is `self.f()`
            name, owner = ts.text(node.child_by_field_name("name")), node.child_by_field_name("object")
            base = self._receiver(owner) if owner is not None else self._own(name)
            return f"{base}.{name}()" if base else None
        if kind == "field_access":
            owner, name = node.child_by_field_name("object"), ts.text(node.child_by_field_name("field"))
            if owner is not None and owner.type == "this":
                self._field(name)
                return name
            if name[:1].isupper() and name not in self.names:
                return self._name(name)
            base = self._receiver(owner) if owner is not None else None
            return f"{base}.{name}" if base and "(" not in base else None
        if kind == "object_creation_expression":
            made = _type_name(node.child_by_field_name("type"))
            if made:
                self.types[f"new {made}"] = self.file_type(made)
                return f"new {made}"
        if kind == "parenthesized_expression" and node.named_children:
            inner = node.named_children[0]
            if inner.type == "cast_expression":
                cast = _type_name(inner.child_by_field_name("type"))
                if cast:
                    self.types[f"({cast})"] = self.file_type(cast)
                    return f"({cast})"
            return self._receiver(inner)
        return None

    def _field(self, name: str) -> None:
        """A field of this class is typed by the class's members; one of another class, by `types`."""
        if name not in self.info.fields:
            self.known.add(name)

    def _name(self, name: str) -> str:
        if name in self.local:
            self.known.add(name)
        elif name in self.names:
            self._field(name)
        elif name[:1].isupper() and (path := self.file.names.get(name)):  # a class: Type.staticCall()
            self.types[name] = path
        return name

    # --- entry points -------------------------------------------------------------------

    def _entry(self, name: str, prefix: str | None) -> tuple[str, str] | None:
        ann = _annotations(self.node)
        strings = self.file.strings
        found: list[tuple[int, tuple[str, str]]] = []
        for key, args in ann.items():
            verb: str | None = None
            if prefix is not None and key in SPRING:
                verb = SPRING[key]
            elif prefix is not None and key == "RequestMapping":
                method = args.get("method")
                if method is not None and method.type == "element_value_array_initializer":
                    method = method.named_children[0] if method.named_children else None
                verb = ts.text(method).rsplit(".", 1)[-1].upper() if method is not None else "ANY"
            elif prefix is not None and key in JAXRS:
                verb, args = key, ann.get("Path", {})
            if verb:
                node = args.get("value") or args.get("path")
                path = "" if node is None else _first(node, strings)
                found.append((0, ("route", f"{verb} {_join(prefix, path)}")))
            elif key in ("EventListener", "TransactionalEventListener"):
                params = _params(self.node)
                kind = _type_name(_param_type(params[0])) if params else None
                value = args.get("value")
                if kind is None and value is not None and value.named_children:
                    kind = _type_name(value.named_children[0])
                if kind:
                    found.append((1, ("event", f"event {kind}")))
            elif key in LISTENERS:
                topic = next((_first(args[k], strings) for k in LISTENER_KEYS if k in args), None)
                found.append((2, ("task", f"{LISTENERS[key]} {topic or self.info.path + '.' + name}")))
            elif key in ("Scheduled", "Async"):
                found.append((3, ("task", f"{key.lower()} {self.info.path}.{name}")))
        if name in ("run", "call") and self._is_runner(name):
            found.append((4, ("command", f"command {self.info.path}")))
        if not found and self._is_main(name):
            found.append((4, ("main", "main")))
        return min(found)[1] if found else None

    def _is_runner(self, name: str) -> bool:
        """`run` of a Spring CommandLineRunner or ApplicationRunner; `call` or `run` of a picocli @Command."""
        if name == "run" and {"CommandLineRunner", "ApplicationRunner"} & set(self.info.parents):
            return True
        return "Command" in _annotations(self.info.node) and bool({"Callable", "Runnable"} & set(self.info.parents))

    def _is_main(self, name: str) -> bool:
        params = _params(self.node)
        return (
            name == "main"
            and _has(self.node, "public", "static")
            and ts.flat(self.node.child_by_field_name("type")) == "void"
            and len(params) == 1
            and ts.flat(_param_type(params[0])).removesuffix("[]") == "String"
        )


TOKENS = re.compile(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*[\s\S]*?\*/|\w+|[^\s\w]')


def _digest(*nodes: Node) -> str:
    """A hash of the code of these nodes that ignores comments and layout; the tokens come from one regex pass over
    the text, much faster than walking the tree (the same check as `treesitter.digest`)."""
    hasher = hashlib.sha1()
    for node in nodes:
        text = (node.text or b"").decode("utf-8", "replace")
        for token in TOKENS.findall(text):
            if token[:2] not in ("//", "/*"):
                hasher.update(token.encode() + b"\0")
    return hasher.hexdigest()[:10]


def parse_source(source: bytes) -> Record | None:
    """The record of a Java file, or None if it cannot be parsed."""
    parser = _parser()
    try:
        return _File(parser.parse(source).root_node).record()
    except (RecursionError, ValueError, MemoryError):
        return None


def same_but_docs(a: str, b: str) -> bool:
    """True when two versions of a function differ only in comments, documentation and layout."""

    def bare(source: str) -> str | None:
        root = _parser().parse(f"class _ {{\n{source}\n}}".encode()).root_node
        return None if root.has_error else ts.digest(root)

    first = bare(a) if a and b else None
    return first is not None and first == bare(b)


class JavaReader:
    """Reads `.java` files. A file is named as Java names its class, from the source root."""

    language = "Java"
    extensions: tuple[str, ...] = (".java",)
    builtins = BUILTINS
    exact_types = True
    named_receivers = True

    def is_test(self, path: str) -> bool:
        return "/src/test/" in "/" + path or path.endswith(("Test.java", "Tests.java", "IT.java"))

    def module_name(self, path: str) -> str:
        """'mod/src/main/java/com/acme/A.java' is 'com.acme.A': the source root and what is above it go."""
        parts = path[: -len(".java")].split("/")
        roots = [i for i in range(len(parts) - 3) if parts[i] == "src" and parts[i + 2] == "java"]
        if roots:
            parts = parts[roots[-1] + 3 :]
        elif "src" in parts[:-1]:
            parts = parts[len(parts) - parts[::-1].index("src") :]
        return ".".join(parts)

    def is_package(self, path: str) -> bool:
        return False

    def parse(self, source: bytes) -> Record | None:
        return parse_source(source)

    def finish(self, path: str, record: Record) -> Record:
        return record

    def same_but_docs(self, a: str, b: str) -> bool:
        return same_but_docs(a, b)

"""The reader for TypeScript and JavaScript files, on tree-sitter.

`parse` depends only on the file's bytes. An import of a project file is written as it stands in the
code (`"../svc/user"`), and `finish` turns it into the exact module name, using the file's path. A
bare specifier (`"@/lib/user"`) is the dotted tail of it, which the linker matches against the end of
each module's name. `finish` also finds the entry points that a folder makes (Next.js `app/**/route.ts`).

How names are given to the linker in `changemap/reader.py`:

- A constructor is `Class.constructor` and flagged; `new Foo()` is a call to `Foo`.
- `this` is `self`: `this.repo.save()` is a call with the receiver `self.repo`, and the fields of a
  class are its `members`. A file's own top-level statements are the function `<module>`.
"""

from __future__ import annotations

import posixpath
import re
from functools import cache
from typing import TYPE_CHECKING

from changemap.readers import _treesitter as ts
from changemap.readers._treesitter import digest, line, text
from changemap.readers.base import ANY_METHOD, MODULE, Call, Func, Record

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")

FUNCTION_DECLARATIONS = {"function_declaration", "generator_function_declaration"}
FUNCTION_VALUES = {"arrow_function", "function_expression", "generator_function"}
COMPONENT_WRAPPERS = {"memo", "forwardRef", "observer"}
HTTP = {"get", "post", "put", "patch", "delete", "head", "options", "all"}
NEST_HTTP = {"Get", "Post", "Put", "Patch", "Delete", "Head", "Options", "All"}
NEST_TASKS = {"Cron", "Interval", "Timeout", "Process"}
ROUTER = re.compile(r"(app|router|routes?|server|fastify|hono|koa)$", re.IGNORECASE)
EMITTER = re.compile(r"(emitter|events?|bus|dispatcher|pubsub|hub)$", re.IGNORECASE)
TEST_FILE = re.compile(r"\.(test|spec|unittest|e2e|bench|stories)\.[^./]+$")
TEST_DIRS = {
    "test", "tests", "spec", "specs", "__tests__", "__mocks__", "e2e", "cypress", "fixtures", "__fixtures__",
    "testdata", "benchmark", "benchmarks",
}  # fmt: skip
GENERATED_DIRS = {"dist", "build", "node_modules", "vendor"}
LAYOUT = frozenset({";", ",", '"', "'"})  # optional, or changed by a formatter
ROUTE_VERBS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}  # the exports of a Next.js route file

Entry = tuple[str, str]


@cache
def _parsers() -> tuple[Parser, Parser]:
    """The parser with JSX and the one without; some TypeScript only reads without JSX."""
    return (
        ts.parser("TypeScript and JavaScript", "tree_sitter_typescript", "language_tsx"),
        ts.parser("TypeScript and JavaScript", "tree_sitter_typescript", "language_typescript"),
    )


def _root(source: bytes) -> Node:
    with_jsx, without_jsx = _parsers()
    root = with_jsx.parse(source).root_node
    if root.has_error:
        other = without_jsx.parse(source).root_node  # `<T>value` casts, which JSX would swallow
        if not other.has_error:
            return other
    return root


def _string(node: Node | None) -> str | None:
    """The value of a string, or of a template without substitutions; None for anything else."""
    plain = node is not None and not any(c.type == "template_substitution" for c in node.children)
    return text(node)[1:-1] if plain and node is not None and node.type in ("string", "template_string") else None


def _bare(node: Node) -> Node:
    """The expression inside parentheses, `!`, `as T` and `satisfies T`."""
    while node.type in ("parenthesized_expression", "non_null_expression", "as_expression", "satisfies_expression"):
        if not node.named_children:
            break
        node = node.named_children[0]
    return node


def _chain(node: Node) -> list[str] | None:
    """`a.b.c` as ["a", "b", "c"]; None when the chain starts with anything but a name or `this`."""
    parts: list[str] = []
    while node.type == "member_expression":
        prop, obj = node.child_by_field_name("property"), node.child_by_field_name("object")
        if prop is None or obj is None:
            return None
        parts.append(text(prop))
        node = obj
    if node.type not in ("identifier", "this"):
        return None
    return [text(node), *reversed(parts)]


def _receiver(node: Node) -> str | None:
    """The `base` of a call: a plain name, "self" for `this`, or "self.field"."""
    node = _bare(node)
    if node.type == "identifier":
        return text(node)
    if node.type == "this":
        return "self"
    chain = _chain(node)
    return ".".join(["self", *chain[1:]]) if chain and chain[0] == "this" and len(chain) == 2 else None


def _reference(node: Node, line: int) -> Call | None:
    """The call that `node(...)` makes: `f` or `x.f`."""
    if node.type == "identifier":
        return Call("name", text(node), None, line)
    if node.type == "member_expression":
        prop, obj = node.child_by_field_name("property"), node.child_by_field_name("object")
        if prop is not None and obj is not None:
            base = _receiver(obj)
            return None if base in GLOBALS else Call("attr", text(prop), base, line)
    return None


def _arguments(call: Node) -> list[Node]:
    args = call.child_by_field_name("arguments")
    return [c for c in args.named_children if c.type != "comment"] if args else []


def _type_name(annotation: Node | None) -> str | None:
    """The class a type annotation names: `Repo<T>`, `ns.Repo`, `typeof Repo` and `Repo | null` are `Repo`."""
    for node in annotation.named_children if annotation else ():
        return _named_type(node)
    return None


def _named_type(node: Node) -> str | None:
    if node.type == "union_type":
        found = {_named_type(c) for c in node.named_children if text(c) not in ("null", "undefined", "void")}
        return found.pop() if len(found) == 1 else None
    if node.type in ("type_query", "parenthesized_type") and node.named_children:
        return _named_type(node.named_children[0])
    if node.type == "generic_type":
        node = node.child_by_field_name("name") or node
    if node.type == "nested_type_identifier":
        node = node.child_by_field_name("name") or node
    return text(node) if node.type in ("type_identifier", "identifier") else None


def _new_type(value: Node | None) -> str | None:
    """`Foo` for `new Foo()` and `new ns.Foo()`."""
    if value is None:
        return None
    value = _bare(value)
    ctor = value.child_by_field_name("constructor") if value.type == "new_expression" else None
    if ctor is None:
        return None
    ref = _reference(ctor, 0)
    return ref.name if ref else None


def _signature(fn: Node) -> tuple[str, str]:
    """The parameters and the return type as written, each on one line."""
    params = fn.child_by_field_name("parameters")
    written = text(params)[1:-1] if params else text(fn.child_by_field_name("parameter"))
    return " ".join(written.split()), " ".join(text(fn.child_by_field_name("return_type")).lstrip(": ").split())


def _decorator(node: Node) -> tuple[str, list[Node]]:
    """The name and arguments of `@Name(args)`."""
    inner = node.named_children[0] if node.named_children else node
    if inner.type != "call_expression":
        return text(inner).split(".")[-1], []
    ref = _reference(inner.child_by_field_name("function") or inner, 0)
    return (ref.name if ref else ""), _arguments(inner)


def _path_argument(args: list[Node]) -> str:
    """The path in `@Get("x")` or `@Controller({ path: "x" })`; empty when there is none."""
    if not args:
        return ""
    found = _string(args[0])
    if found is not None:
        return found
    for pair in args[0].named_children if args[0].type == "object" else ():
        if pair.type == "pair" and text(pair.child_by_field_name("key")) == "path":
            return _string(pair.child_by_field_name("value")) or ""
    return ""


def _join_paths(*parts: str) -> str:
    return "/" + "/".join(p for p in (part.strip("/") for part in parts) if p)


def _member_key(node: Node) -> str | None:
    """The written name of a class or object member; None for computed keys."""
    name = node.child_by_field_name("name")
    if name is None or name.type == "computed_property_name":
        return None
    return _string(name) if name.type == "string" else text(name)


def _accessor(node: Node) -> str:
    """ "get " or "set " for a getter or setter, so that the two do not share one name."""
    for child in node.children:
        if child.type in ("get", "set"):
            return child.type + " "
    return ""


# The namespaces and objects every script has. Calls on them are the language's, never the project's.
GLOBALS = frozenset(
    {"Object", "Array", "Math", "JSON", "Promise", "Number", "String", "Boolean", "Date", "Reflect", "Symbol", "BigInt"}
    | {"Intl", "Atomics", "Buffer", "console", "process", "globalThis", "window", "document", "Error", "RegExp", "URL"}
    | {"Map", "Set", "WeakMap", "WeakSet", "Proxy", "Uint8Array", "TextEncoder", "TextDecoder", "AbortController"}
)  # fmt: skip

# Methods of strings, arrays, regular expressions, maps, promises, streams and loggers, which most objects
# of a script have.
_BUILTIN_NAMES = """
    map filter forEach reduce some every find findIndex includes indexOf slice splice push pop shift unshift concat
    join sort reverse flat flatMap then catch finally toString toJSON valueOf hasOwnProperty length call apply bind
    next emit on once off get set has delete keys values entries add clear
    charAt charCodeAt codePointAt split replace replaceAll match matchAll trim trimStart trimEnd startsWith endsWith
    padStart padEnd repeat substring substr toLowerCase toUpperCase localeCompare normalize search at exec test fill
    lastIndexOf findLast findLastIndex copyWithin toFixed toPrecision toLocaleString
    log debug info warn error trace write end close pipe destroy pause resume
"""
BUILTINS = frozenset(_BUILTIN_NAMES.split())


def _dotted(parts: list[str]) -> str:
    """The module name of a path without folders like `.`: its extension and a final `index` go."""
    if parts and parts[-1].endswith(EXTENSIONS):
        parts[-1] = parts[-1].rsplit(".", 1)[0]
    if len(parts) > 1 and parts[-1] == "index":
        parts.pop()
    return ".".join(parts).replace(":", ".")


def _module(specifier: str) -> str:
    """What an import specifier says: a relative one as written, for `finish`; another as the end of a module name."""
    if specifier.startswith("."):
        return specifier.replace(":", ".")
    parts = specifier.lstrip("#").split("/")
    while parts and parts[0] in ("@", "~"):
        parts.pop(0)
    if len(parts) > 1 and parts[0].startswith("@") and len(parts[0]) > 1:
        parts.pop(0)  # `@scope/pkg`: a package of this repository (a workspace) is found by its folder
    return _dotted(parts)


def _required(value: Node) -> tuple[str, str | None] | None:
    """(module, member) for `require("m")` and `require("m").member`."""
    member = None
    if value.type == "member_expression":
        member = text(value.child_by_field_name("property"))
        value = value.child_by_field_name("object") or value
    if value.type != "call_expression" or text(value.child_by_field_name("function")) != "require":
        return None
    args = _arguments(value)
    specifier = _string(args[0]) if args else None
    module = _module(specifier) if specifier else ""
    return (module, member) if module else None


JSDOC_TAG = re.compile(r"@(param|type|returns?|typedef|import)\b")
NOT_CLASSES = {"undefined", "null", "void", "never", "unknown", "any"}


def _doc(node: Node) -> str:
    """The `/** ... */` comment right before a statement or member; its decorators sit between."""
    prev = node.prev_sibling
    while prev is not None and prev.type == "decorator":
        prev = prev.prev_sibling
    return text(prev) if prev is not None and prev.type == "comment" and text(prev).startswith("/**") else ""


def _braced(doc: str, start: int) -> tuple[str, int] | None:
    """The text inside the braces that open at `start`, and the offset after the closing one."""
    depth = 0
    for i in range(start, len(doc)):
        if doc[i] == "{":
            depth += 1
        elif doc[i] == "}":
            depth -= 1
            if depth == 0:
                return doc[start + 1 : i].strip(), i + 1
    return None


def _doc_tags(doc: str) -> list[tuple[str, str, str]]:
    """(tag, type, the word after the type) of each tag that has a type in braces."""
    found = []
    for m in JSDOC_TAG.finditer(doc):
        at = doc.find("{", m.end())
        if at < 0 or doc[m.end() : at].strip():
            continue
        braced = _braced(doc, at)
        if braced:
            word = re.match(r"\s*\[?([\w$.]+)", doc[braced[1] :])
            found.append((m.group(1), braced[0], word.group(1) if word else ""))
    return found


def _doc_class(written: str) -> str | None:
    """The class a JSDoc type names: `Chunk`, `?Chunk`, `Chunk | null`, `import("./a").Chunk`; None for the rest."""
    parts = [p.strip() for p in re.split(r"\|(?![^<({]*[>)}])", written.lstrip("?!").rstrip("="))]
    parts = [p for p in parts if p not in NOT_CLASSES]
    if len(parts) != 1:
        return None
    named = re.fullmatch(r"(?:typeof\s+)?(?:import\([^)]*\)\.)?(?:[\w$]+\.)*([A-Za-z_$][\w$]*)(?:<.*>)?", parts[0])
    return named.group(1) if named else ("Array" if parts[0].endswith("[]") else None)


def _doc_imports(doc: str) -> dict[str, str]:
    """The names a comment brings in for types: `@import Chunk from "./a"` and `@typedef {import("./a")} Chunk`."""
    found: dict[str, str] = {}
    for m in re.finditer(r"@import\s+(?:\{([^}]*)\}|([\w$]+))\s+from\s+[\"']([^\"']+)[\"']", doc):
        module = _module(m.group(3))
        for spec in (m.group(1) or "").split(","):
            name, _, alias = spec.strip().partition(" as ")
            if name.strip():
                found[(alias or name).strip()] = f"{module}:{name.strip()}"
        if m.group(2):
            found[m.group(2)] = f"{module}:default"
    for tag, written, name in _doc_tags(doc):
        named = re.fullmatch(r"import\([\"']([^\"']+)[\"']\)(?:\.([\w$]+))?", written)
        if tag == "typedef" and named and name:
            found[name] = f"{_module(named.group(1))}:{named.group(2) or ''}"
    return found


def _doc_params(doc: str) -> dict[str, str]:
    """Parameter name -> class, from `@param {Chunk} chunk`."""
    return {name: kind for tag, written, name in _doc_tags(doc) if tag == "param" and (kind := _doc_class(written))}


def _doc_kind(doc: str, tag: str) -> str | None:
    """The class of the first `@type {T}` (or `@returns {T}`) in a comment."""
    return next((k for t, written, _ in _doc_tags(doc) if t == tag and (k := _doc_class(written))), None)


class _File:
    """What one file says, collected in one pass over its top level."""

    def __init__(self) -> None:
        self.imports: dict[str, str] = {}
        self.consts: dict[str, str] = {}
        self.funcs: list[Func] = []
        self.emits: list[tuple[str, str, int]] = []
        self.members: dict[str, dict[str, str]] = {}
        self.bases: dict[str, list[str]] = {}
        self.routes: list[tuple[str, str, Call]] = []
        self._top_nodes: list[Node] = []  # the top-level statements that make calls
        self._top_calls: list[Call] = []
        # Routes and listeners whose handler is not written inline, settled once the whole file is read.
        self._registered: list[tuple[Entry, Node, Node, str | None]] = []

    def read(self, root: Node) -> None:
        for node in root.named_children:
            self._top(node, node, [])
        for node in root.named_children:
            if node.type == "comment":  # `@import` and `@typedef {import("./a")} A` name what types mean
                for local, value in _doc_imports(text(node)).items():
                    self.imports.setdefault(local, value)
        self._settle()
        if self._top_calls:
            first, last = self._top_nodes[0], self._top_nodes[-1]
            self.funcs.append(
                Func(
                    qual=MODULE,
                    cls=None,
                    line=line(first),
                    digest=digest(*self._top_nodes, layout=LAYOUT),
                    sig="",
                    start=line(first),
                    end=last.end_point[0] + 1,
                    entry=None,
                    calls=self._top_calls,
                    types={},
                )
            )

    def _top_scan(self, node: Node) -> None:
        """The calls a top-level statement makes when the file is loaded."""
        calls, _ = self._scan(node, "", None)
        if calls:
            self._top_nodes.append(node)
            self._top_calls.extend(calls)

    def _top(self, node: Node, extent: Node, decorators: list[Node]) -> None:
        kind = node.type
        if kind == "export_statement":
            self._export(node)
        elif kind in FUNCTION_DECLARATIONS:
            self._add(text(node.child_by_field_name("name")), None, node, node, extent, decorators)
        elif kind == "interface_declaration":
            self.bases[text(node.child_by_field_name("name"))] = _interface_parents(node)
        elif kind in ("class_declaration", "abstract_class_declaration"):
            self._class(node, text(node.child_by_field_name("name")), extent, decorators)
        elif kind in ("lexical_declaration", "variable_declaration"):
            self._declaration(node, extent)
        elif kind == "import_statement":
            self._import(node)
        elif kind == "expression_statement" and node.named_children:
            inner = node.named_children[0]
            if inner.type == "assignment_expression":
                self._assignment(inner, extent)
            else:
                self._top_scan(node)

    def _export(self, node: Node) -> None:
        decorators = [c for c in node.children if c.type == "decorator"]
        source = node.child_by_field_name("source")
        declaration = node.child_by_field_name("declaration")
        value = node.child_by_field_name("value")
        if source is not None:
            self._reexport(node, _module(_string(source) or ""))
        elif declaration is not None:
            self._top(declaration, node, decorators)
        elif value is not None:
            self._value("default", _bare(value), value, node, decorators)

    def _reexport(self, node: Node, module: str) -> None:
        if not module:
            return
        clause = next((c for c in node.named_children if c.type == "export_clause"), None)
        if clause is not None:
            for spec in clause.named_children:
                name = text(spec.child_by_field_name("name"))
                self.imports[text(spec.child_by_field_name("alias")) or name] = f"{module}:{name}"
            return
        namespace = next((c for c in node.named_children if c.type == "namespace_export"), None)
        if namespace is not None:
            self.imports[text(namespace.named_children[0])] = f"{module}:"
        else:
            self.imports["*" + module] = f"{module}:*"

    def _import(self, node: Node) -> None:
        clause = next((c for c in node.named_children if c.type in ("import_clause", "import_require_clause")), None)
        source = node.child_by_field_name("source") or (clause.child_by_field_name("source") if clause else None)
        module = _module(_string(source) or "")
        if clause is None or not module:
            return
        if clause.type == "import_require_clause":
            self.imports[text(clause.named_children[0])] = f"{module}:"
            return
        for item in clause.named_children:
            if item.type == "identifier":
                self.imports[text(item)] = f"{module}:default"
            elif item.type == "namespace_import":
                self.imports[text(item.named_children[0])] = f"{module}:"
            elif item.type == "named_imports":
                for spec in item.named_children:
                    name = text(spec.child_by_field_name("name"))
                    self.imports[text(spec.child_by_field_name("alias")) or name] = f"{module}:{name}"

    def _declaration(self, node: Node, extent: Node) -> None:
        declarators = [c for c in node.named_children if c.type == "variable_declarator"]
        is_const = text(node.child_by_field_name("kind")) == "const"
        for declarator in declarators:
            name, value = declarator.child_by_field_name("name"), declarator.child_by_field_name("value")
            if name is None or value is None:
                continue
            value = _bare(value)
            required = _required(value)
            if required:
                self._bind_require(name, *required)
            elif name.type == "identifier":
                ident = text(name)
                if is_const and ident.isupper() and value.type in ("string", "number"):
                    literal = text(value)
                    self.consts[ident] = literal if len(literal) <= 60 else literal[:57] + "..."
                else:
                    self._value(ident, value, declarator, extent if len(declarators) == 1 else declarator, [])

    def _bind_require(self, name: Node, module: str, member: str | None) -> None:
        if name.type == "identifier":
            self.imports[text(name)] = f"{module}:{member or ''}"
            return
        for item in name.named_children:
            if item.type == "shorthand_property_identifier_pattern":
                self.imports[text(item)] = f"{module}:{text(item)}"
            elif item.type == "pair_pattern":
                key, local = item.child_by_field_name("key"), item.child_by_field_name("value")
                if local is not None and local.type == "identifier":
                    self.imports[text(local)] = f"{module}:{text(key)}"

    def _value(self, name: str, value: Node, head: Node, extent: Node, decorators: list[Node]) -> None:
        """Whatever `name` is bound to: a function, a component, a class or an object of functions."""
        if value.type in FUNCTION_VALUES:
            self._add(name, None, value, head, extent, decorators)
        elif value.type == "class":
            self._class(value, name, extent, decorators)
        elif value.type == "object":
            self._object(name, value)
        elif value.type == "call_expression" and _wrapped(value) is not None:
            self._add(name, None, _wrapped(value) or value, head, extent, decorators)
        else:
            if (kind := _new_type(value)) and name != "default":
                self.bases[name] = [kind]  # an instance has the methods of its class
            self._top_scan(value)

    def _assignment(self, node: Node, extent: Node) -> None:
        """CommonJS and prototype style: `exports.f = function`, `module.exports = {...}`, `A.prototype.f = ...`."""
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        chain = _chain(left) if left is not None else None
        value = _bare(right) if right is not None else None
        if not chain or value is None or chain[0] == "this":
            return
        if chain == ["module", "exports"] and value.type == "object":
            self._object("", value)
            return
        if chain == ["module", "exports"]:
            chain = ["default"]
        elif chain[0] == "exports":
            chain = chain[1:]
        elif chain[:2] == ["module", "exports"]:
            chain = chain[2:]
        chain = [part for part in chain if part != "prototype"]
        if chain and value.type in FUNCTION_VALUES:
            self._add(".".join(chain), ".".join(chain[:-1]) or None, value, node, extent, [])
        else:
            self._top_scan(node)

    def _object(self, prefix: str, node: Node) -> None:
        for member in node.named_children:
            fn: Node | None
            if member.type == "method_definition":
                key, fn = _member_key(member), member
            elif member.type == "pair":
                pair_key = member.child_by_field_name("key")
                key = _string(pair_key) if pair_key is not None and pair_key.type == "string" else text(pair_key)
                value = member.child_by_field_name("value")
                fn = _bare(value) if value is not None else None
            else:
                continue
            if not key or fn is None:
                continue
            qual = f"{prefix}.{key}" if prefix else key
            if fn.type == "object":
                self._object(qual, fn)
            elif fn.type in FUNCTION_VALUES or fn.type == "method_definition":
                self._add(
                    f"{prefix}.{_accessor(member)}{key}" if prefix else qual, prefix or None, fn, member, member, []
                )

    def _class(self, node: Node, name: str, extent: Node, decorators: list[Node]) -> None:
        decorators = decorators + [c for c in node.children if c.type == "decorator"]
        base = ""
        for decorator in decorators:
            label, args = _decorator(decorator)
            if label == "Controller":
                base = _path_argument(args)
        body = node.child_by_field_name("body")
        members: list[tuple[Node, Node, list[Node]]] = []  # (member, its function, its decorators)
        waiting: list[Node] = []
        fields: dict[str, str] = {}  # the members of the class, and their classes
        parents = _parents(node)
        if parents:
            self.bases[name] = parents
        for child in body.children if body else ():
            if child.type == "decorator":
                waiting.append(child)
                continue
            fn = None
            if child.type == "method_definition":
                fn = child
                if text(child.child_by_field_name("name")) == "constructor":
                    fields.update(_parameter_properties(child))
            elif child.type == "public_field_definition":
                value = child.child_by_field_name("value")
                fn = _bare(value) if value is not None and _bare(value).type in FUNCTION_VALUES else None
                kind = (
                    _type_name(child.child_by_field_name("type")) or _new_type(value) or _doc_kind(_doc(child), "type")
                )
                if kind and not fn:
                    fields[text(child.child_by_field_name("name"))] = kind
            if fn is not None:
                members.append((child, fn, waiting))
            if child.is_named and child.type != "comment":
                waiting = []
        members.sort(key=lambda m: _member_key(m[0]) != "constructor")  # its assignments to `this.x` type the rest
        for member, fn, own in members:
            key = _member_key(member)
            if key is None:
                continue
            qual = f"{name}.{_accessor(member)}{key}"
            entry: Entry | None = None
            for decorator in own:
                entry = _decorator_entry(decorator, base, qual) or entry
            func = self._add(qual, name, fn, member, member, own, entry, key == "constructor")
            for k, v in func.types.items():  # `this.x = new X()` in any method says what `x` holds
                if k.startswith("self.") and k.count(".") == 1:
                    fields.setdefault(k[5:], v)
        if fields:
            self.members[name] = fields

    def _add(
        self,
        qual: str,
        cls: str | None,
        fn: Node,
        head: Node,
        extent: Node,
        decorators: list[Node],
        entry: Entry | None = None,
        ctor: bool = False,
    ) -> Func:
        """Record a function. `head` gives its line, `extent` its first and last line (`export` included)."""
        doc = _doc(extent)
        calls, types = self._scan(fn, qual, cls, _doc_params(doc) if doc else None)
        params, returns = _signature(fn)
        func = Func(
            qual=qual,
            cls=cls,
            line=line(head),
            digest=digest(*decorators, head, layout=LAYOUT),
            sig=f"{params} -> {returns}" if returns else params,
            start=min([line(extent)] + [line(d) for d in decorators]),
            end=extent.end_point[0] + 1,
            entry=entry,
            calls=calls,
            types=types,
            shown=f"{qual}({params})" + (f": {returns}" if returns else ""),
            ctor=ctor,
        )
        self.funcs.append(func)
        return func

    def _scan(
        self, root: Node, qual: str, cls: str | None, seed: dict[str, str] | None = None
    ) -> tuple[list[Call], dict[str, str]]:
        """The calls written in `root`, in order, and the names whose class the code states.

        Nested functions are part of their enclosing function. A route or listener registered with
        an inline handler is the exception: it becomes a function of its own.
        """
        calls: list[Call] = []
        types: dict[str, str] = dict(seed or {})
        stack = [root]
        while stack:
            node = stack.pop()
            kind = node.type
            line = node.start_point[0] + 1
            if kind == "call_expression":
                if self._register(node, cls, stack):
                    continue
                ref = _reference(node.child_by_field_name("function") or node, line)
                if ref and not (ref.kind == "name" and ref.name == "require"):
                    calls.append(ref)
                self._emit(node, qual, line)
            elif kind == "new_expression":
                if self._register_worker(node, cls, stack):
                    continue
                ctor = node.child_by_field_name("constructor")
                ref = _reference(ctor, line) if ctor is not None else None
                if ref:
                    calls.append(ref)
            elif kind in ("jsx_opening_element", "jsx_self_closing_element"):
                tag = node.child_by_field_name("name")
                ref = _reference(tag, line) if tag is not None else None
                if ref and ref.name[:1].isupper():
                    calls.append(ref)
            elif kind in ("required_parameter", "optional_parameter"):
                pattern = node.child_by_field_name("pattern")
                kind_name = _type_name(node.child_by_field_name("type"))
                if pattern is not None and pattern.type == "identifier" and kind_name:
                    types[text(pattern)] = kind_name
            elif kind == "variable_declarator":
                name = node.child_by_field_name("name")
                kind_name = _type_name(node.child_by_field_name("type")) or _new_type(node.child_by_field_name("value"))
                if kind_name is None and node.parent is not None:
                    kind_name = _doc_kind(_doc(node.parent), "type")
                if name is not None and name.type == "identifier" and kind_name:
                    types[text(name)] = kind_name
            elif kind == "assignment_expression":
                right = node.child_by_field_name("right")
                kind_name = _new_type(right)
                if kind_name is None and right is not None and node.parent is not None:  # `this.a = a`, `@type {T}`
                    kind_name = types.get(text(_bare(right))) or _doc_kind(_doc(node.parent), "type")
                left = node.child_by_field_name("left")
                chain = _chain(left) if left is not None else None
                if kind_name and chain and (chain[0] == "this") == (len(chain) == 2):
                    types[".".join(["self", *chain[1:]] if chain[0] == "this" else chain)] = kind_name
            stack.extend(reversed(node.children))
        return calls, types

    def _emit(self, call: Node, qual: str, line: int) -> None:
        fn = call.child_by_field_name("function")
        if (
            qual
            and fn is not None
            and fn.type == "member_expression"
            and text(fn.child_by_field_name("property")) == "emit"
        ):
            args = _arguments(call)
            event = _string(args[0]) if args else None
            if event is not None:
                self.emits.append((qual, event, line))

    def _register(self, call: Node, cls: str | None, stack: list[Node]) -> bool:
        """Take `app.get("/path", handler)` and `emitter.on("name", handler)` as entry points."""
        fn = call.child_by_field_name("function")
        args = _arguments(call)
        if fn is None or fn.type != "member_expression" or len(args) < 2:
            return False
        method = text(fn.child_by_field_name("property"))
        receiver = text(fn.child_by_field_name("object"))
        first = _string(args[0])
        entry: Entry
        if method in HTTP and first and first.startswith("/") and ROUTER.search(receiver):
            entry = ("route", f"{method.upper()} {first}")
        elif method in ("on", "once", "addListener") and first is not None and EMITTER.search(receiver):
            entry = ("event", f"event {first}")
        elif method == "schedule" and receiver == "cron" and first is not None:
            entry = ("task", f"cron {first}")
        else:
            return False
        self._handle(entry, call, args[-1], cls, stack)
        stack.extend(reversed(args[:-1]))
        return True

    def _register_worker(self, node: Node, cls: str | None, stack: list[Node]) -> bool:
        """Take `new Worker("queue", handler)` as a task."""
        args = _arguments(node)
        if text(node.child_by_field_name("constructor")) != "Worker" or len(args) < 2 or _string(args[0]) is None:
            return False
        self._handle(("task", f"worker {_string(args[0])}"), node, args[-1], cls, stack)
        return True

    def _handle(self, entry: Entry, call: Node, handler: Node, cls: str | None, stack: list[Node]) -> None:
        """An inline handler becomes a function named after its entry point; a named one is settled later."""
        handler = _bare(handler)
        if handler.type in FUNCTION_VALUES:
            self._add(entry[1], cls, handler, call, call, [], entry)
        else:
            self._registered.append((entry, handler, call, cls))

    def _settle(self) -> None:
        """Mark each named handler as the entry point; one from another file is left to the linker."""
        where = {func.qual: i for i, func in enumerate(self.funcs)}
        for entry, handler, call, cls in self._registered:
            chain = _chain(handler)
            local = ".".join(cls if part == "this" and cls else part for part in chain) if chain else ""
            ref = _reference(handler, line(call))
            if local in where:
                self.funcs[where[local]] = self.funcs[where[local]]._replace(entry=entry)
            elif ref:
                self.routes.append((entry[0], entry[1], ref))


def _wrapped(call: Node) -> Node | None:
    """The function inside `memo(() => ...)`, `forwardRef(function ...)` and `observer(...)`."""
    ref = _reference(call.child_by_field_name("function") or call, 0)
    if ref is None or ref.name not in COMPONENT_WRAPPERS:
        return None
    return next((_bare(a) for a in _arguments(call) if _bare(a).type in FUNCTION_VALUES), None)


def _parameter_properties(constructor: Node) -> dict[str, str]:
    """`constructor(private repo: Repo)` makes `repo` a `Repo`."""
    found: dict[str, str] = {}
    params = constructor.child_by_field_name("parameters")
    for param in params.named_children if params else ():
        if any(c.type in ("accessibility_modifier", "readonly") for c in param.children):
            kind = _type_name(param.child_by_field_name("type"))
            if kind:
                found[text(param.child_by_field_name("pattern"))] = kind
    return found


def _decorator_entry(decorator: Node, base: str, qual: str) -> Entry | None:
    """Say whether a decorator makes a method a route, a task or an event listener."""
    name, args = _decorator(decorator)
    if name in NEST_HTTP:
        return ("route", f"{name.upper()} {_join_paths(base, _path_argument(args))}")
    if name == "OnEvent" and args and _string(args[0]) is not None:
        return ("event", f"event {_string(args[0])}")
    if name in NEST_TASKS:
        return ("task", f"{name.lower()} {(_string(args[0]) if args else None) or qual}")
    return None


def _parents(node: Node) -> list[str]:
    """The classes after `extends` and the interfaces after `implements`: `class A extends B<T>` has the parent `B`."""
    found = []
    for heritage in (c for c in node.children if c.type == "class_heritage"):
        for clause in heritage.named_children:
            for value in clause.children_by_field_name("value") if clause.type == "extends_clause" else [clause]:
                ref = _reference(_bare(value), 0) if clause.type == "extends_clause" else None
                found.append(ref.name if ref else _named_type(value) or "")
    return [name for name in found if name]


def _interface_parents(node: Node) -> list[str]:
    """The interfaces after `extends` in `interface A extends B, C`."""
    clause = next((c for c in node.named_children if c.type == "extends_type_clause"), None)
    return [name for c in clause.named_children if (name := _named_type(c))] if clause else []


def parse_source(source: bytes) -> Record | None:
    """The record of a TypeScript or JavaScript file, or None if it is empty of sense or not source."""
    try:
        root = _root(source)
        file = _File()
        file.read(root)
    except (RecursionError, MemoryError):
        return None
    return Record(file.imports, file.funcs, file.emits, file.consts, file.members, file.bases, file.routes)


def same_but_docs(a: str, b: str) -> bool:
    """True when two versions of a function differ only in comments and layout."""

    def hashed(source: str) -> str:
        root = _root(source.encode())
        if root.has_error:  # a method on its own is not a statement; give it a class
            wrapped = _root(b"class _ {\n" + source.encode() + b"\n}")
            root = root if wrapped.has_error else wrapped
        return digest(root, layout=LAYOUT)

    try:
        return bool(a and b) and hashed(a) == hashed(b)
    except (RecursionError, MemoryError):
        return False


def _below(parts: list[str], folder: str) -> list[str] | None:
    """The folders under the last folder called `folder`; None when there is none."""
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] == folder:
            return parts[i + 1 : -1]
    return None


def _route_of(path: str) -> tuple[str, bool] | None:
    """The URL path a folder layout gives a file, and whether the file has one handler per method.

    Next.js: `app/api/users/[id]/route.ts` exports `GET`, `POST`...; `pages/api/users.ts` exports one handler.
    """
    parts = path.split("/")
    stem = parts[-1].rsplit(".", 1)[0]
    under_app, under_pages = _below(parts, "app"), _below(parts, "pages")
    if stem == "route" and under_app is not None:
        return "/" + "/".join(p for p in under_app if not p.startswith(("(", "@"))), True
    if under_pages and under_pages[0] == "api":
        return "/" + "/".join([*under_pages, *([] if stem == "index" else [stem])]), False
    return None


class TypeScriptReader:
    """Reads TypeScript and JavaScript. Tests, declaration files and built output are left out."""

    language = "TypeScript/JavaScript"
    extensions: tuple[str, ...] = EXTENSIONS
    builtins = BUILTINS
    exact_types = True

    def is_test(self, path: str) -> bool:
        parts = path.split("/")
        name = parts[-1]
        return (
            bool(TEST_FILE.search(name))
            or ".d." in name
            or ".min." in name
            or bool(TEST_DIRS.intersection(parts[:-1]))
            or bool(GENERATED_DIRS.intersection(parts[:-1]))
        )

    def module_name(self, path: str) -> str:
        """'a/b/c.ts' is module 'a.b.c'; an `index` file is its folder."""
        return _dotted(path.split("/"))

    def is_package(self, path: str) -> bool:
        return path.split("/")[-1].rsplit(".", 1)[0] == "index"

    def parse(self, source: bytes) -> Record | None:
        return parse_source(source)

    def finish(self, path: str, record: Record) -> Record:
        """Resolve the relative imports against the file's folder; add the entry points its folder makes."""
        folder = path.rpartition("/")[0]
        imports = {}
        for local, value in record.imports.items():
            module, _, name = value.rpartition(":")
            if module.startswith("."):
                module = "/" + _dotted(posixpath.normpath(posixpath.join(folder, module)).split("/"))
            imports[local] = f"{module}:{name}"
        funcs = record.funcs
        route = _route_of(path)
        if route:
            where, each = route
            funcs = [
                f._replace(entry=("route", f"{f.qual if each else ANY_METHOD} {where}"))
                if f.qual in (ROUTE_VERBS if each else ("default", "handler"))
                else f
                for f in funcs
            ]
        return record._replace(imports=imports, funcs=funcs)

    def same_but_docs(self, a: str, b: str) -> bool:
        return same_but_docs(a, b)

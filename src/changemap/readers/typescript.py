"""The reader for TypeScript and JavaScript files, on tree-sitter.

`parse` depends only on the file's bytes. An import of a project file is written as it stands in the
code (`"../svc/user"`), and `finish` turns it into the exact module name, using the file's path. A
bare specifier (`"@/lib/user"`) is the dotted tail of it, which the linker matches against the end of
each module's name. `finish` also finds the entry points that a folder makes (Next.js `app/**/route.ts`).

How names are given to the linker in `changemap/reader.py`:

- A constructor is `Class.constructor` and flagged; `new Foo()` is a call to `Foo`.
- `this` is `self`: `this.repo.save()` is a call with the receiver `self.repo`, and the fields of a
  class are its `members`. A file's own top-level statements are the function `<module>`.
- An object built by assignment is a class: `app.use = function ...` and `Foo.prototype.use = ...` are the
  methods of `app` and `Foo`. What makes an object like another is a base: `Object.create(Foo.prototype)`,
  `Object.setPrototypeOf(a, b)`, `util.inherits(A, B)` and `mixin(a, b)` (`merge-descriptors`, `utils-merge`,
  or `Object.assign(a, B.prototype)`) give it the methods of `Foo`, `b`, `B`.
- What a file exports as a whole (`module.exports = x`, `export default x`) is its `default`: the class
  `default` has the base `x` when `x` is an object or a class, and the import `default` is `x` itself when
  `x` is a function. `module.exports = require("./y")` passes the default of `y` on.
- A function that returns one class (`return new Foo()`, `return obj`, with `obj` an object of known class)
  says so in `ret`. `const x = f()` is the type `=f()`: what `f` returns. A name declared at the top of
  the file with such a value keeps its type inside the functions that do not declare it again.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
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
NEST_HTTP = {"Get", "Post", "Put", "Patch", "Delete", "Head", "Options", "All", "Sse"}
NEST_GRAPHQL = {"Query", "Mutation", "Subscription", "ResolveField"}
NEST_TASKS = {"Cron", "Interval", "Timeout", "Process"}
ROUTER = re.compile(r"(app|router|routes?|server|fastify|hono|koa)$", re.IGNORECASE)
EMITTER = re.compile(r"(emitter|events?|bus|dispatcher|pubsub|hub)$", re.IGNORECASE)
TEST_FILE = re.compile(r"\.(test|spec|unittest|e2e|bench|stories)\.[^./]+$")
TEST_DIRS = {
    "test", "tests", "spec", "specs", "__tests__", "__mocks__", "e2e", "cypress", "fixtures", "__fixtures__",
    "testdata", "benchmark", "benchmarks",
}  # fmt: skip
GENERATED_DIRS = {"dist", "build", "node_modules", "vendor"}
MAX_MOUNTS = 4  # routers inside routers
LAYOUT = frozenset({";", ",", '"', "'"})  # optional, or changed by a formatter
CONTROL_STATEMENTS = {
    "if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement", "try_statement",
    "switch_statement",
}  # fmt: skip
MAIN_GUARD = re.compile(r"require\.main\s*===?\s*module|module\.parent|import\.meta\.main|\bimport\.meta\.url\s*===")
CLIENTS = {"fetch", "$fetch", "ofetch", "axios", "ky"}  # functions that make a request: `fetch("/x", { method })`
ROUTE_VERBS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}  # the exports of a Next.js route file

MIXERS = {"merge-descriptors", "utils-merge"}  # packages whose `f(target, source)` copies the source onto the target
INHERITS = {"inherits", "util"}  # packages with `inherits(Child, Parent)`
SELF = "<self>"  # the file itself, as the module of an import; `finish` knows its name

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
    """`Foo` for `new Foo()`, `new ns.Foo()` and `Object.create(Foo.prototype)`."""
    if value is None:
        return None
    value = _bare(value)
    if value.type == "call_expression":
        args = _arguments(value)
        proto = _bare(args[0]) if args else None
        if proto is None or text(value.child_by_field_name("function")) != "Object.create":
            return None
        return _class_operand(proto) if text(proto.child_by_field_name("property")) == "prototype" else None
    ctor = value.child_by_field_name("constructor") if value.type == "new_expression" else None
    if ctor is None:
        return None
    ref = _reference(ctor, 0)
    return ref.name if ref else None


def _class_operand(node: Node) -> str | None:
    """The class that `X`, `ns.X` and `X.prototype` name."""
    node = _bare(node)
    if node.type == "member_expression" and text(node.child_by_field_name("property")) == "prototype":
        node = _bare(node.child_by_field_name("object") or node)
    chain = _chain(node)
    return chain[-1] if chain and chain[0] != "this" else None


def _bound(pattern: Node) -> list[str]:
    """The names a parameter or a declaration binds: one name, or those inside a destructuring pattern."""
    return [text(n) for n in _walk(pattern) if n.type in ("identifier", "shorthand_property_identifier_pattern")]


def _member(chain: list[str]) -> list[str]:
    """The name an assignment gives within its file: `exports.f` and `module.exports.f` are `f`, `module.exports` is
    the file's `default`."""
    if chain == ["module", "exports"]:
        return ["default"]
    if chain[0] == "exports":
        return chain[1:]
    return chain[2:] if chain[:2] == ["module", "exports"] else chain


def _assigned(node: Node) -> tuple[list[list[str] | None], Node | None]:
    """`a = b.c = value`: the chain of each target, and the value."""
    chains: list[list[str] | None] = []
    while node.type == "assignment_expression":
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        chains.append(_chain(left) if left is not None else None)
        if right is None:
            return chains, None
        node = _bare(right)
    return chains, node


def _call_chain(value: Node) -> str | None:
    """`f()` or `a.b.f()` for a call of a function the project may own, as a chain names it."""
    fn = _bare(value).child_by_field_name("function") if _bare(value).type == "call_expression" else None
    chain = _chain(fn) if fn is not None else None
    if not chain or chain[0] in GLOBALS or chain == ["require"]:
        return None
    return ".".join(["self" if chain[0] == "this" else chain[0], *chain[1:]]) + "()"


def _returned_class(fn: Node, types: dict[str, str]) -> str | None:
    """The one class that every `return` of the function itself gives (`return new Foo()`, `return obj`); None when
    the code does not say, or the function is async or a generator, which return a promise or an iterator."""
    body = fn.child_by_field_name("body")
    if body is None or fn.type.startswith("generator") or any(c.type in ("async", "*") for c in fn.children):
        return None
    values: list[Node | None] = [body]
    if body.type == "statement_block":
        values, stack = [], list(reversed(body.named_children))
        while stack:  # the returns of this function, not of the functions inside it
            node = stack.pop()
            if node.type == "return_statement":
                values.append(next((c for c in node.named_children if c.type != "comment"), None))
            elif node.type not in FUNCTION_VALUES | FUNCTION_DECLARATIONS | {"class", "class_declaration"}:
                stack.extend(reversed(node.children))
    kinds: set[str | None] = set()
    for value in values:
        value = _bare(value) if value is not None else None
        if value is not None and text(value) not in ("null", "undefined"):
            held = types.get(text(value)) if value.type == "identifier" else _new_type(value)
            kinds.add(None if held is None or held.startswith("=") else held)
    return kinds.pop() if len(kinds) == 1 else None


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
        self.main = False  # the file is a program: a script with a `#!` line, or a `require.main === module` guard
        self.actions = False  # the file says "use server": its exported functions are server actions
        self._mounts: list[tuple[str, str, str]] = []  # (router, path, router mounted there): `a.use("/x", b)`
        self._prefixed: dict[int, str] = {}  # index of a route function -> the router it was registered on
        self._prefixed_routes: dict[int, str] = {}  # the same for `routes`
        self._top_nodes: list[Node] = []  # the top-level statements that make calls
        self._top_calls: list[Call] = []
        self._top_types: dict[str, str] = {}  # names bound at the top of the file to a call: `app = express()`
        self._top_seen: set[str] = set()  # names bound at the top of the file; one bound twice is not typed
        self._defaults: list[str] = []  # what the file exports as a whole: `module.exports = x`
        # Routes and listeners whose handler is not written inline, settled once the whole file is read.
        self._registered: list[tuple[Entry, Node, Node, str | None, str]] = []

    def read(self, root: Node) -> None:
        first = next((c for c in root.named_children if c.type != "comment"), None)
        self.actions = first is not None and text(first).strip("; ").strip("\"'") == "use server"
        for node in root.named_children:
            self._top(node, node, [])
        for node in root.named_children:
            if node.type == "comment":  # `@import` and `@typedef {import("./a")} A` name what types mean
                for local, value in _doc_imports(text(node)).items():
                    self.imports.setdefault(local, value)
        self._settle()
        self._mount()
        self._default()
        self._objects()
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
                    entry=("main", "main") if self.main else None,
                    calls=self._top_calls,
                    types=dict(self._top_types),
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
        elif kind in CONTROL_STATEMENTS:
            if kind == "if_statement" and MAIN_GUARD.search(text(node.child_by_field_name("condition"))):
                self.main = True
            self._top_scan(node)

    def _export(self, node: Node) -> None:
        decorators = [c for c in node.children if c.type == "decorator"]
        source = node.child_by_field_name("source")
        declaration = node.child_by_field_name("declaration")
        value = node.child_by_field_name("value")
        if source is not None:
            self._reexport(node, _module(_string(source) or ""))
        elif declaration is not None:
            start = len(self.funcs)
            self._top(declaration, node, decorators)
            if any(c.type == "default" for c in node.children):  # `export default class Foo`
                self._defaults.append(text(declaration.child_by_field_name("name")))
            for i in range(start, len(self.funcs)) if self.actions else ():
                if self.funcs[i].cls is None and self.funcs[i].entry is None:  # a server action
                    self.funcs[i] = self.funcs[i]._replace(entry=("route", f"ACTION {self.funcs[i].qual}"))
        elif value is not None:
            if _bare(value).type == "identifier":  # `export default Foo`
                self._defaults.append(text(_bare(value)))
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
        elif value.type == "assignment_expression":  # `var app = exports = module.exports = {}`
            chains, inner = _assigned(value)
            if ["module", "exports"] in chains:
                self._defaults.append(name)
            self._assignment(value, extent)
            if inner is not None:
                self._typed(name, inner)
        else:
            self._typed(name, value)
            self._top_scan(value)

    def _typed(self, name: str, value: Node) -> None:
        """What `name = value` at the top of the file says of `name`: an instance has the methods of its class
        (`new Foo()`), and a call gives what the function it calls returns."""
        if name == "default":
            return
        seen = name in self._top_seen
        self._top_seen.add(name)
        if kind := _new_type(value):
            self.bases[name] = [kind]
        elif seen:
            self._top_types.pop(name, None)  # bound twice: which one a function sees is not certain
        elif made := _call_chain(value):
            self._top_types[name] = "=" + made

    def _assignment(self, node: Node, extent: Node) -> None:
        """CommonJS and prototype style: `exports.f = function`, `module.exports = {...}`, `A.prototype.f = ...`."""
        chains, value = _assigned(node)
        exported = ["module", "exports"] in chains  # also `exports = module.exports = value`
        chain = ["module", "exports"] if exported else chains[0]  # `a.f = a.g = fn` is `a.f`, the one written first
        if not chain or value is None or chain[0] == "this":
            return
        if exported:
            if value.type == "identifier":
                self._defaults.append(text(value))
            elif required := _required(value):
                self.imports["default"] = f"{required[0]}:{required[1] or 'default'}"
        if chain == ["module", "exports"] and value.type == "object":
            self._object("", value)
            return
        chain = _member(chain)
        if chain[-1:] == ["prototype"] and len(chain) == 2 and (parent := _new_type(value)):
            self._inherit(chain[0], [parent])  # `A.prototype = Object.create(B.prototype)`
        chain = [part for part in chain if part != "prototype"]
        if chain and value.type in FUNCTION_VALUES:
            func = self._add(".".join(chain), ".".join(chain[:-1]) or None, value, node, extent, [])
            for other in chains[1:]:  # `res.contentType = res.type = function`: each name is a method
                if other and (alias := [p for p in _member(other) if p != "prototype"]):
                    self._alias(func, alias, chain)
        elif chain and value.type == "class":
            self._class(value, text(value.child_by_field_name("name")) or ".".join(chain), extent, [])
        elif chain and value.type == "object":
            self._object(".".join(chain), value)
        else:
            self._top_scan(node)

    def _alias(self, func: Func, alias: list[str], chain: list[str]) -> None:
        """A second name for `func`: a method of its own that does nothing but call the first."""
        owner = ".".join(alias[:-1]) or None
        if owner != func.cls:
            return  # `a.f = b.g = fn`: the first name is not a method of the same object
        call = Call("attr", chain[-1], "self", func.line) if owner else Call("name", func.qual, None, func.line)
        qual = ".".join(alias)
        self.funcs.append(
            func._replace(
                qual=qual, cls=owner, calls=[call], types={}, ret=None, shown=func.shown.replace(func.qual, qual, 1)
            )
        )

    def _objects(self) -> None:
        """What the methods that are assigned to an object say about it: a function that has methods on its
        prototype and calls `this.x()` is the constructor of that class, and `this.x = new X()` in a method says
        what field `x` holds."""
        owned = {f.cls for f in self.funcs if f.cls}
        for i, f in enumerate(self.funcs):
            if f.cls is None and f.qual in owned and any((c.base or "").split(".")[0] == "self" for c in f.calls):
                self.funcs[i] = f._replace(cls=f.qual, ctor=True)
        for f in self.funcs:
            for key, kind in f.types.items():
                if f.cls and key.startswith("self.") and key.count(".") == 1:
                    self.members.setdefault(f.cls, {}).setdefault(key[5:], kind)

    def _inherit(self, child: str, parents: list[str]) -> None:
        self.bases.setdefault(child, [])
        self.bases[child] += [p for p in parents if p not in self.bases[child] and p != child]

    def _default(self) -> None:
        """The export of the whole file, `module.exports = x`: an object or class is the class `default`, a function
        is the import `default`, and a module that is loaded and exported again passes its own default on."""
        name = self._defaults[-1] if self._defaults else ""
        if not name or name == "default":
            return
        classes = {f.cls for f in self.funcs} | set(self.bases) | set(self.members)
        if name in classes:
            self.bases.setdefault("default", [name])
        if any(f.qual == name or (f.ctor and f.cls == name) for f in self.funcs):
            self.imports["default"] = f"{SELF}:{name}"
        elif name in self.imports and name not in classes:
            module, _, member = self.imports[name].rpartition(":")
            self.imports["default"] = f"{module}:{member or 'default'}"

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
        body = fn.child_by_field_name("body")
        first = (
            body.named_children[0]
            if body is not None and body.type == "statement_block" and body.named_children
            else None
        )
        if entry is None and first is not None and text(first).strip("; ").strip("\"'") == "use server":
            entry = ("route", f"ACTION {qual}")  # an action written inside a component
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
            ret=None if ctor else _returned_class(fn, types),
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
        types: dict[str, str] = {**self._top_types, **(seed or {})}
        declared: set[str] = set()  # names the function declares with `var`, `let` or `const`

        def hide(
            name: str,
        ) -> None:  # a parameter or variable of the function hides the name of the same spelling above
            if not seed or name not in seed:
                types.pop(name, None)

        stack = [root]
        while stack:
            node = stack.pop()
            kind = node.type
            line = node.start_point[0] + 1
            if kind == "call_expression":
                if self._register(node, cls, stack):
                    continue
                target = node.child_by_field_name("function") or node
                ref = _reference(target, line)
                if ref and not (ref.kind == "name" and ref.name == "require"):
                    calls.append(ref)
                self._related(node, qual, types, declared)
                self._emit(node, qual, line)
                self._mounted(node, _arguments(node))
                if request := self._request(node, target, _arguments(node), line):
                    calls.append(request)
            elif kind == "new_expression":
                if self._register_worker(node, cls, stack):
                    continue
                ctor = node.child_by_field_name("constructor")
                ref = _reference(ctor, line) if ctor is not None else None
                if ref:
                    calls.append(ref)
            elif kind in ("jsx_opening_element", "jsx_self_closing_element"):
                tag = node.child_by_field_name("name")
                if tag is not None and text(tag) == "Route":
                    self._route_element(node, cls)
                ref = _reference(tag, line) if tag is not None else None
                if ref and ref.name[:1].isupper():
                    calls.append(ref)
            elif kind in ("required_parameter", "optional_parameter"):
                pattern = node.child_by_field_name("pattern")
                kind_name = _type_name(node.child_by_field_name("type"))
                if pattern is not None and pattern.type == "identifier" and kind_name:
                    types[text(pattern)] = kind_name
                else:
                    for bound in _bound(pattern) if pattern is not None else ():
                        hide(bound)
            elif kind == "variable_declarator":
                name, value = node.child_by_field_name("name"), node.child_by_field_name("value")
                kind_name = _type_name(node.child_by_field_name("type")) or _new_type(value)
                if kind_name is None and node.parent is not None:
                    kind_name = _doc_kind(_doc(node.parent), "type")
                if kind_name is None and value is not None and (made := _call_chain(value)):
                    kind_name = "=" + made  # what the function called gives
                if name is not None and name.type == "identifier" and kind_name:
                    types[text(name)] = kind_name
                    declared.add(text(name))
                elif name is not None:
                    for bound in _bound(name):
                        hide(bound)
                        declared.add(bound)
            elif kind == "arrow_function" and (param := node.child_by_field_name("parameter")) is not None:
                hide(text(param))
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

    def _related(self, call: Node, qual: str, types: dict[str, str], declared: set[str]) -> None:
        """`util.inherits(A, B)`, `Object.setPrototypeOf(a, b)` and `mixin(target, source)` give an object a base."""
        args, fn = _arguments(call), text(call.child_by_field_name("function"))
        imported = self.imports.get(fn, "")
        if len(args) < 2:
            return
        if fn in ("util.inherits", "Object.setPrototypeOf") or imported in (
            "inherits:",
            "inherits:default",
            "util:inherits",
        ):
            child, parent = _class_operand(args[0]), _class_operand(args[1])
            if child and parent:
                self._inherit(child, [parent])
            return
        if fn == "Object.assign":  # the usual mixin: `Object.assign(Foo.prototype, Bar.prototype)`
            sources = [
                c
                for a in args[1:]
                if text(_bare(a).child_by_field_name("property")) == "prototype" and (c := _class_operand(a))
            ]
        elif imported.rpartition(":")[0] in MIXERS:
            sources = [c for a in args[1:] if (c := _class_operand(a))]
        else:
            return
        target = _bare(args[0])
        if not sources:
            return
        if target.type == "member_expression" and (cls := _class_operand(target)):  # `Foo.prototype`
            self._inherit(cls, sources)
        elif target.type == "identifier" and not qual:  # a name of the top of the file
            self._inherit(text(target), sources)
        elif target.type == "identifier" and text(target) in declared and qual.isidentifier():
            types[text(target)] = qual  # the object that this function makes is its own kind of class
            self._inherit(qual, sources)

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
        """Take `app.get("/path", handler)`, `router.route("/path").get(handler)` and `emitter.on("name", handler)`
        as entry points."""
        fn = call.child_by_field_name("function")
        args = _arguments(call)
        if fn is not None and fn.type == "call_expression" and len(args) == 1:  # createFileRoute("/x")({ component })
            return self._page(call, fn, args[0], cls, stack)
        if fn is None or fn.type != "member_expression" or len(args) < 1:
            return False
        method = text(fn.child_by_field_name("property"))
        obj = fn.child_by_field_name("object")
        receiver = text(obj)
        first = _string(args[0])
        entry: Entry
        on = ""  # the router the route is on
        if method in HTTP and obj is not None and (chained := _route_chain(obj)) is not None:
            entry, on, args = ("route", f"{method.upper()} {chained[1]}"), chained[0], [args[0], *args]
        elif len(args) < 2:
            return False
        elif method in HTTP and first and first.startswith("/") and ROUTER.search(receiver):
            entry, on = ("route", f"{method.upper()} {first}"), receiver
        elif method in ("on", "once", "addListener") and first is not None and EMITTER.search(receiver):
            entry = ("event", f"event {first}")
        elif method == "schedule" and receiver == "cron" and first is not None:
            entry = ("task", f"cron {first}")
        else:
            return False
        self._handle(entry, call, args[-1], cls, stack, on, args[1:-1])
        stack.extend(reversed(args[1:-1]))
        if obj is not None:
            stack.append(obj)  # the earlier verbs of `router.route("/x").get(a).post(b)`
        return True

    def _page(self, call: Node, maker: Node, options: Node, cls: str | None, stack: list[Node]) -> bool:
        """`createFileRoute("/login")({ component: Login })` is a page of the app: the route `GET /login`."""
        name, args = text(maker.child_by_field_name("function")), _arguments(maker)
        path = _string(args[0]) if args else None
        if name not in ("createFileRoute", "createLazyFileRoute") or not path or options.type != "object":
            return False
        for pair in options.named_children:
            value = pair.child_by_field_name("value") if pair.type == "pair" else None
            if value is not None and text(pair.child_by_field_name("key")) == "component":
                self._handle(("route", f"GET {path}"), call, value, cls, stack)
            elif value is not None:
                stack.append(value)
        return True

    def _route_element(self, node: Node, cls: str | None) -> None:
        """`<Route path="/x" element={<X />} />` or `Component={X}` is a page of the app."""
        attrs = {text(a.children[0]): a for a in node.children if a.type == "jsx_attribute" and a.children}
        path = attrs.get("path")
        shown = next((attrs[k] for k in ("element", "Component", "component") if k in attrs), None)
        if path is None or shown is None or path.named_children[-1].type != "string":
            return
        target = next((n for n in _walk(shown) if n.type in ("jsx_self_closing_element", "jsx_opening_element")), None)
        tag = target.child_by_field_name("name") if target is not None else None
        handler = tag if tag is not None else next((n for n in _walk(shown) if n.type == "identifier"), None)
        if handler is not None and handler.type == "identifier":
            self._registered.append((("route", f"GET {_string(path.named_children[-1])}"), handler, node, cls, ""))

    def _mounted(self, call: Node, args: list[Node]) -> None:
        """Note `parent.use("/prefix", child)`: the routes of `child` start with the prefix."""
        fn = call.child_by_field_name("function")
        if fn is None or fn.type != "member_expression" or text(fn.child_by_field_name("property")) != "use":
            return
        parent, child = fn.child_by_field_name("object"), _bare(args[-1]) if args else None
        if parent is not None and parent.type == "identifier" and child is not None and child.type == "identifier":
            self._mounts.append((text(parent), (_string(args[0]) if len(args) > 1 else "") or "", text(child)))

    def _request(self, call: Node, fn: Node, args: list[Node], line: int) -> Call | None:
        """`fetch("/x")`, `axios.post("/x")`, `client.get({ url: "/x" })`: a request to a route of another program."""
        if not args:
            return None
        if fn.type == "identifier" and text(fn) in CLIENTS:
            verb = "GET"
        elif fn.type == "member_expression" and (prop := text(fn.child_by_field_name("property"))) in HTTP:
            if ROUTER.search(text(fn.child_by_field_name("object"))):
                return None
            verb = prop.upper()
        else:
            return None
        options = (
            args[0] if args[0].type == "object" else args[1] if len(args) > 1 and args[1].type == "object" else None
        )
        path = _url(args[0])
        for pair in options.named_children if options is not None else ():
            key = text(pair.child_by_field_name("key")) if pair.type == "pair" else ""
            value = pair.child_by_field_name("value") if pair.type == "pair" else None
            if key == "url" and path is None and value is not None:
                path = _url(value)
            elif key == "method" and value is not None and _string(value):
                verb = (_string(value) or "").upper() if fn.type == "identifier" else verb
        return Call("route", f"{verb} {path}", None, line) if path else None

    def _register_worker(self, node: Node, cls: str | None, stack: list[Node]) -> bool:
        """Take `new Worker("queue", handler)` as a task."""
        args = _arguments(node)
        if text(node.child_by_field_name("constructor")) != "Worker" or len(args) < 2 or _string(args[0]) is None:
            return False
        self._handle(("task", f"worker {_string(args[0])}"), node, args[-1], cls, stack)
        return True

    def _handle(
        self,
        entry: Entry,
        call: Node,
        handler: Node,
        cls: str | None,
        stack: list[Node],
        router: str = "",
        before: list[Node] | None = None,
    ) -> None:
        """An inline handler becomes a function named after its entry point; a named one is settled later.

        The functions named before the handler (middleware) run first, so they are its first calls."""
        handler = _bare(handler)
        if handler.type in FUNCTION_VALUES:
            func = self._add(entry[1], cls, handler, call, call, [], entry)
            func.calls[:0] = [ref for node in before or () if (ref := _reference(_bare(node), line(call)))]
            if router:
                self._prefixed[len(self.funcs) - 1] = router
        else:
            self._registered.append((entry, handler, call, cls, router))

    def _settle(self) -> None:
        """Mark each named handler as the entry point; one from another file is left to the linker."""
        where = {func.qual: i for i, func in enumerate(self.funcs)}
        for entry, handler, call, cls, router in self._registered:
            chain = _chain(handler)
            local = ".".join(cls if part == "this" and cls else part for part in chain) if chain else ""
            ref = _reference(handler, line(call))
            if local in where:
                self.funcs[where[local]] = self.funcs[where[local]]._replace(entry=entry)
                if router:
                    self._prefixed[where[local]] = router
            elif ref:
                self.routes.append((entry[0], entry[1], ref))
                if router:
                    self._prefixed_routes[len(self.routes) - 1] = router

    def _prefix(self, router: str, depth: int = 0) -> str:
        """The path a router is mounted at in this file: `app.use("/api", api)` gives `api` the prefix "/api"."""
        for parent, path, child in self._mounts:
            if child == router and parent != router and depth < MAX_MOUNTS:
                return _join_paths(self._prefix(parent, depth + 1), path).rstrip("/")
        return ""

    def _mount(self) -> None:
        """Give the routes of a mounted router the whole path."""
        for i, router in self._prefixed.items():
            if prefix := self._prefix(router):
                func = self.funcs[i]
                verb, _, path = (func.entry or ("", ""))[1].partition(" ")
                label = f"{verb} {_join_paths(prefix, path)}"
                if func.qual == (func.entry or ("", ""))[1]:
                    self.funcs[i] = func._replace(qual=label, shown=f"{label}({func.sig})", entry=("route", label))
                else:
                    self.funcs[i] = func._replace(entry=("route", label))
        for i, router in self._prefixed_routes.items():
            if prefix := self._prefix(router):
                kind, label, ref = self.routes[i]
                verb, _, path = label.partition(" ")
                self.routes[i] = (kind, f"{verb} {_join_paths(prefix, path)}", ref)


def _walk(node: Node) -> Iterator[Node]:
    """The node and everything below it."""
    stack = [node]
    while stack:
        found = stack.pop()
        yield found
        stack.extend(reversed(found.children))


def _route_chain(node: Node) -> tuple[str, str] | None:
    """(router, path) of `router.route("/x")`, also under earlier verbs: `router.route("/x").get(a).post(b)`."""
    while node.type == "call_expression":
        fn = node.child_by_field_name("function")
        if fn is None or fn.type != "member_expression" or (obj := fn.child_by_field_name("object")) is None:
            return None
        if text(fn.child_by_field_name("property")) == "route":
            args = _arguments(node)
            path = _string(args[0]) if args else None
            return (text(obj), path) if path is not None and path.startswith("/") else None
        node = obj
    return None


def _url(node: Node) -> str | None:
    """The path a request goes to, when the code writes it: "/a/b", or a template `${base}/a/${id}` as "/a/{}"."""
    if node.type not in ("string", "template_string"):
        return None
    written = re.sub(r"\$\{[^}]*\}", "{}", text(node)[1:-1])
    written = re.sub(r"^\{\}(?=/)", "", written)  # a base address in a variable
    return written if written.startswith("/") and not written.startswith("//") else None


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
    if name in ("SubscribeMessage", "MessagePattern", "EventPattern") and args:
        pattern = _string(args[0]) or text(args[0])
        return ("event", f"{'ws' if name == 'SubscribeMessage' else 'message'} {pattern}")
    if name in NEST_GRAPHQL:
        return ("route", f"{name.upper()} {(_string(args[0]) if args else None) or qual.rsplit('.', 1)[-1]}")
    if name in NEST_TASKS:
        return ("task", f"{name.lower()} {(_string(args[0]) if args else None) or qual}")
    return None


def _parents(node: Node) -> list[str]:
    """The classes after `extends` and the interfaces after `implements`: `class A extends B<T>` has the parent `B`."""
    found = []
    for heritage in (c for c in node.children if c.type == "class_heritage"):
        for clause in heritage.named_children:
            extends = clause.type == "extends_clause"
            for value in clause.children_by_field_name("value") if extends else clause.named_children:
                ref = _reference(_bare(value), 0) if extends else None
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
        file.main = source.startswith(b"#!")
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
    named_receivers = True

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
            if module == SELF:
                module = "/" + self.module_name(path)
            elif module.startswith("."):
                parts = posixpath.normpath(posixpath.join(folder, module)).split("/")
                module = "/" + (_dotted(parts) if parts != ["."] else "index")  # `require("../..")` is the root's index
            imports[local] = f"{module}:{name}"
        funcs = record.funcs
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if "bin" in path.split("/")[:-1]:  # a script of the package: `bin/tool.js` is the command `tool`
            funcs = [
                f._replace(entry=("command", f"command {stem}")) if f.qual == MODULE and f.entry else f for f in funcs
            ]
        elif stem in ("main", "server"):  # the file that starts the program
            funcs = [f._replace(entry=("main", "main")) if f.qual == MODULE and not f.entry else f for f in funcs]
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

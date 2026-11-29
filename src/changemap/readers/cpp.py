"""The reader for C and C++ files, on tree-sitter.

The record depends only on the file's bytes, never on its path or on the rest of the project.

Names. A function is `Class.method` or `function`. Namespaces are not part of the name (the file is
the module). A constructor is `Class.Class`, flagged as the constructor, and a destructor `Class.~Class`.
Overloads share one entry: one digest over all of them, their signatures joined by " | ".

Headers. `x.h` and `x.cpp` are two modules (`x_h` and `x`) so that every function still sits in
the one file its line numbers belong to. `#include "a/x.h"` is recorded as the star import
`*a.x_h`: every name in that header is visible. Linking those names to the definitions in `x.cpp`
is the linker's job, and so is joining the members that a header declares to the methods that a
source file defines: both are in the record's `members`, a library object's type being "".

Limits: calls through function pointers, operators written as `a + b`, and functions made by macros
(except `TEST(...)`-like definitions).
"""

from __future__ import annotations

import re
from functools import cache
from typing import TYPE_CHECKING

from changemap.readers import _treesitter as ts
from changemap.readers._treesitter import digest, leaves
from changemap.readers.base import ANY_METHOD, Call, Func, Record

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

HEADERS = {"h", "hpp", "hh", "hxx", "ipp", "inl"}
SMART = {"unique_ptr", "shared_ptr", "weak_ptr", "scoped_ptr", "intrusive_ptr", "optional"}
MAKE = {"make_unique", "make_shared", "allocate_shared", "MakeRefCounted", "MakeOrphanable", "MakeUnique", "MakeShared"}
MAINS = {"main", "wmain", "WinMain", "wWinMain"}
# function name -> (index of the callback argument, label): the callback starts a task of its own
CALLBACKS = {
    "signal": (1, "signal"), "atexit": (0, "exit"), "pthread_create": (2, "thread"), "thread": (0, "thread"),
    "jthread": (0, "thread"), "thrd_create": (1, "thread"), "kthread_run": (0, "thread"),
    "kthread_create": (0, "thread"), "INIT_WORK": (1, "work"), "INIT_DELAYED_WORK": (1, "work"),
    "timer_setup": (1, "timer"), "request_irq": (1, "irq"), "request_threaded_irq": (1, "irq"),
    "tasklet_setup": (1, "tasklet"),
}  # fmt: skip
# `module_init(f);` at file level: (kind, label)
INITS = {
    "module_init": ("main", "module_init"), "module_exit": ("task", "module_exit"),
    "early_initcall": ("task", "early_initcall"), "core_initcall": ("task", "core_initcall"),
    "postcore_initcall": ("task", "postcore_initcall"), "arch_initcall": ("task", "arch_initcall"),
    "subsys_initcall": ("task", "subsys_initcall"), "fs_initcall": ("task", "fs_initcall"),
    "device_initcall": ("task", "device_initcall"), "late_initcall": ("task", "late_initcall"),
}  # fmt: skip
SYSCALL = re.compile(r"(COMPAT_)?SYSCALL_DEFINE\d")
SERVICE = re.compile(r"(\w+)::(?:Async|Callback|WithAsync\w*|WithCallback\w*|Experimental\w*)?Service\b")
NOT_A_FUNCTION = re.compile(r"[A-Z][A-Z0-9_]*|nullptr|true|false|this")
VERBS = {"Get", "Post", "Put", "Delete", "Patch", "Options"}
WRAPPERS = {"pointer_declarator", "reference_declarator", "parenthesized_declarator", "attributed_declarator"}
CLASSES = {"class_specifier", "struct_specifier", "union_specifier"}
CONTAINERS = {
    "translation_unit", "namespace_definition", "declaration_list", "linkage_specification", "preproc_if",
    "preproc_ifdef", "preproc_else", "preproc_elif", "preproc_elifdef", "template_declaration",
    "field_declaration_list", "type_definition", "declaration", "field_declaration",
}  # fmt: skip
LITERAL = re.compile(r"""[-+]?(0[xX][0-9a-fA-F]+|\d[\d.']*([eE][-+]?\d+)?)[uUlLfF]*|"[^"\\]*"|'\\?.'""")
SKIP_DIRS = {
    "test", "tests", "testing", "unittest", "unittests", "third_party", "thirdparty", "vendor", "external",
    "extern", "deps", "build", "generated",
}  # fmt: skip
SKIP_FILE = re.compile(r"(_|\.)(test|tests|unittest|unittests|generated)\.|^test_|\.pb\.|^moc_")


# Methods of the standard containers and strings, which a receiver of unknown type most likely is.
BUILTINS = frozenset(
    {
        "size",
        "empty",
        "data",
        "begin",
        "end",
        "rbegin",
        "rend",
        "cbegin",
        "cend",
        "clear",
        "push_back",
        "pop_back",
        "emplace_back",
        "front",
        "back",
        "insert",
        "erase",
        "find",
        "count",
        "at",
        "c_str",
        "str",
        "append",
        "substr",
        "swap",
        "reserve",
        "resize",
        "emplace",
        "get",
        "reset",
        "release",
        "lock",
        "unlock",
        "first",
        "second",
        "compare",
        "length",
        "ok",
        "status",
        "value",
        "value_or",
        "has_value",
        "code",
        "message",
        "error_message",
        "contains",
        "assign",
        "starts_with",
        "ends_with",
        "remove_prefix",
        "remove_suffix",
        "exchange",
        "fetch_add",
        "fetch_sub",
        "detach",
        "joinable",
        "notify_one",
        "notify_all",
    }
)


@cache
def _parsers() -> tuple[Parser, Parser]:
    return ts.parser("C and C++", "tree_sitter_cpp"), ts.parser("C and C++", "tree_sitter_c")


def _errors(root: Node) -> int:
    count, stack = 0, [root]
    while stack:
        node = stack.pop()
        if node.type == "ERROR" or node.is_missing:
            count += 1
        elif node.has_error:
            stack.extend(node.children)
    return count


PLUS = re.compile(
    rb"\bnamespace\b|\bclass\b|\btemplate\b|\bnullptr\b|\bstd::|\bpublic:|\busing\b|\bconstexpr\b|\bvirtual\b"
)


def _parse_tree(source: bytes) -> Node | None:
    """The tree of the grammar with fewer errors. A file with no sign of C++ is read as C first, the rest as C++
    first; the other grammar is tried only when the first finds errors, so most files are parsed once."""
    cpp, c = _parsers()
    first, other = (cpp, c) if PLUS.search(source) else (c, cpp)
    root = first.parse(source).root_node
    if root.has_error:
        second = other.parse(source).root_node
        if _errors(second) < _errors(root):
            return second
    return root


def _dotted(path: str) -> str:
    """'a/b/x.h' is 'a.b.x_h': the extension stays on headers so `x.h` and `x.cpp` are two modules."""
    *folders, name = path.split("/")
    stem, dot, ext = name.rpartition(".")
    stem = (stem + "_" + ext if ext.lower() in HEADERS else stem) if dot else name
    return ".".join(p.replace(".", "_") for p in [*folders, stem] if p not in ("", ".", ".."))


class _Scan:
    """One file: its classes and namespaces, then each function definition."""

    def __init__(self, source: bytes, root: Node):
        self.src = source
        self.root = root
        self.classes: set[str] = set()
        self.namespaces: set[str] = set()
        self.members: dict[str, dict[str, str]] = {}  # class -> member -> class of its value, "" for the library's
        self.bases: dict[str, list[str]] = {}
        self.methods: dict[str, set[str]] = {}
        self.defs: list[tuple[Node, tuple[str, ...]]] = []
        self.consts: dict[str, str] = {}
        self.imports: dict[str, str] = {}
        self.pending: list[tuple[str, str, str, Call]] = []  # (handler qual, entry kind, label, call naming it)
        self.tables: list[Func] = []  # file-level tables of function pointers
        self.services: dict[str, str] = {}  # class -> the gRPC service it implements
        self.refs: list[Call] = []  # in the function being scanned: functions named but not called
        self.declared: set[str] = set()  # in the function being scanned: every name it declares
        self.tparams: set[str] = set()  # the names of the template parameters in the file
        self.own: set[str] = set()  # the methods of the class of the function being scanned
        self._walk()

    def text(self, node: Node) -> str:
        return self.src[node.start_byte : node.end_byte].decode("utf-8", "replace")

    def flat(self, node: Node) -> str:
        """The node's text with comments gone and each run of blanks one space."""
        out, end = [], None
        for leaf in leaves(node):
            if end is not None and leaf.start_byte > end:
                out.append(" ")
            out.append(self.text(leaf))
            end = leaf.end_byte
        return "".join(out)

    def class_like(self, name: str) -> bool:
        return name in self.classes or (name[:1].isupper() and name not in self.namespaces)

    # ---- the outline of the file

    def _walk(self) -> None:
        stack: list[tuple[Node, tuple[str, ...]]] = [(self.root, ())]
        while stack:
            node, path = stack.pop()
            kind = node.type
            if kind == "function_definition":
                self.defs.append((node, path))
                self._method(node, path)
            elif kind in CLASSES:
                self._class(node, path, stack)
            elif kind in ("field_declaration", "declaration") and path:
                self._member(node, path)
            elif kind == "preproc_include":
                self._include(node)
            elif kind == "preproc_def":
                self._define(node)
            elif kind == "expression_statement" and not path:
                self._macro(node)
            elif kind == "alias_declaration":
                self._alias(node.child_by_field_name("name"), node.child_by_field_name("type"))
            elif kind in CONTAINERS:
                if kind == "namespace_definition":
                    self._namespace(node)
                elif kind == "template_declaration":
                    self._template(node)
                elif kind == "type_definition":
                    for declarator in node.children_by_field_name("declarator"):
                        self._alias(declarator, node.child_by_field_name("type"))
                elif kind == "declaration" and not path:
                    self._const(node)
                    self._table(node)
                stack.extend((child, path) for child in reversed(node.children))

    def _class(self, node: Node, path: tuple[str, ...], stack: list[tuple[Node, tuple[str, ...]]]) -> None:
        body = node.child_by_field_name("body")
        if body is None:
            return
        name_node = node.child_by_field_name("name")
        name = self.parts(name_node)[-1] if name_node else ""
        if not name and node.parent is not None and node.parent.type == "type_definition":
            declarator = node.parent.child_by_field_name("declarator")
            name = self.text(declarator) if declarator else ""
        if name:
            self.classes.add(name)
            path = (*path, name)
            clause = next((c for c in node.children if c.type == "base_class_clause"), None)
            parents = (
                [self.parts(c)[-1] for c in clause.named_children if c.type != "access_specifier"] if clause else []
            )
            if parents:
                self.bases[".".join(path)] = parents
            service = SERVICE.search(self.text(clause)) if clause else None
            if service:
                self.services[".".join(path)] = service.group(1)
        stack.append((body, path))

    def _macro(self, node: Node) -> None:
        """`module_init(f);` at file level: f is where a kernel module starts."""
        call = node.children[0] if node.children else None
        fn = call.child_by_field_name("function") if call is not None and call.type == "call_expression" else None
        args = call.child_by_field_name("arguments") if call is not None else None
        if fn is not None and args is not None and fn.type == "identifier" and self.text(fn) in INITS:
            kind, label = INITS[self.text(fn)]
            given = args.named_children
            if given and (found := self._handler(given[0], node.start_point.row + 1)):
                self.pending.append((found[0], kind, label, found[1]))

    def _table(self, node: Node) -> None:
        """`static const struct ops x = { .read = f, ... };`: a table that names functions, drawn as a function
        that refers to each. A row that starts with a string and names a function is a command of that name."""
        for declarator in node.children_by_field_name("declarator"):
            value = declarator.child_by_field_name("value") if declarator.type == "init_declarator" else None
            name = self.declarator_name(declarator.child_by_field_name("declarator")) if value else None
            if value is None or name is None or value.type != "initializer_list":
                continue
            refs: list[Call] = []
            stack = list(reversed(value.named_children))
            while stack:
                item = stack.pop()
                if item.type == "initializer_pair":
                    item = item.child_by_field_name("value") or item
                if item.type in ("initializer_list", "call_expression"):
                    kids = item.child_by_field_name("arguments") if item.type == "call_expression" else item
                    stack.extend(reversed(kids.named_children if kids is not None else []))
                elif found := self.name_ref(item):
                    refs.append(Call("ref", found[0], found[1], item.start_point.row + 1))
            if not refs:
                continue
            for row in value.named_children:
                self._row(row)
            head = self.src[node.start_byte : value.start_byte].decode("utf-8", "replace")
            shown = " ".join(head.rstrip().removesuffix("=").split())
            local = any(c.type == "storage_class_specifier" and self.text(c) == "static" for c in node.children)
            self.tables.append(
                Func(name, None, node.start_point.row + 1, digest(node), "table", node.start_point.row + 1,
                     node.end_point.row + 1, None, list(dict.fromkeys(refs)), {}, shown, False, None, local)
            )  # fmt: skip

    def _row(self, row: Node) -> None:
        """`{"get", getCommand, ...}` or `{MAKE_CMD("get", ..., getCommand, ...), .args = x}`: a command."""
        if row.type == "initializer_list" and row.named_children:
            row = row.named_children[0] if row.named_children[0].type == "call_expression" else row
        items = (row.child_by_field_name("arguments") or row).named_children if row.type != "string_literal" else []
        if not items or items[0].type != "string_literal":
            return
        label = self.text(items[0]).strip('"')[:40]
        for item in items[1:]:
            found = self.name_ref(item)
            if found and found[0][:1].islower():
                self.pending.append((found[0], "command", label, Call("ref", found[0], found[1], 0)))
                return

    def _template(self, node: Node) -> None:
        """The names of the type parameters: `T` is not a class anyone could find."""
        stack = [c for c in node.children if c.type == "template_parameter_list"]
        while stack:
            for child in stack.pop().children:
                if child.type.endswith("parameter_declaration") or child.type == "template_parameter_list":
                    stack.append(child)
                if child.type == "type_identifier":
                    self.tparams.add(self.text(child))

    def _alias(self, name: Node | None, written: Node | None) -> None:
        """`using A = B<...>;` and `typedef struct b A;`: A has what B has, so it is B's child."""
        if name is None or written is None:
            return
        alias = self.declarator_name(name) if name.type != "type_identifier" else self.text(name)
        target = self.type_info(written.child_by_field_name("type") if written.type == "type_descriptor" else written)
        if alias and target[0] and target[0] != alias and not target[1]:
            self.bases.setdefault(alias, [target[0]])

    def _namespace(self, node: Node) -> None:
        name = node.child_by_field_name("name")
        if name:
            self.namespaces.update(self.text(name).split("::"))

    def _member(self, node: Node, path: tuple[str, ...]) -> None:
        """A data member (its type) or a declared method (its name), in the body of the class at `path`."""
        cls = ".".join(path)
        info = self.type_info(node.child_by_field_name("type"))
        wrapped = self.pointee(node.child_by_field_name("type"))
        for declarator in node.children_by_field_name("declarator"):
            if declarator.type == "init_declarator":
                declarator = declarator.child_by_field_name("declarator") or declarator
            name = self.declarator_name(declarator)
            if name:
                if info[1]:
                    self.members.setdefault(cls, {})[name] = ""
                elif info[0]:
                    self.members.setdefault(cls, {})[name] = info[0]
                    if wrapped and not self.is_pointer(declarator):
                        self.members[cls][name + "->"] = wrapped
            elif declarator.type == "function_declarator":
                inner = declarator.child_by_field_name("declarator")
                method = self.parts(inner)[-1] if inner else ""
                if method and method != path[-1] and not method.startswith("~"):
                    self.methods.setdefault(path[-1], set()).add(method)

    def _include(self, node: Node) -> None:
        path = node.child_by_field_name("path")
        if path is None:
            return
        name = self.text(path).strip('"<>')
        if name.rpartition(".")[2].lower() in HEADERS | {"c", "cc", "cpp", "cxx"}:
            module = _dotted(name)
            self.imports["*" + module] = module + ":*"

    def _define(self, node: Node) -> None:
        name, value = node.child_by_field_name("name"), node.child_by_field_name("value")
        if name and value and LITERAL.fullmatch(self.text(value).strip()):
            self._const_set(self.text(name), self.text(value).strip())

    def _const(self, node: Node) -> None:
        """`const int kMax = 5;` at file or namespace level."""
        words = {self.text(c) for c in node.children if c.type == "type_qualifier"}
        if not words & {"const", "constexpr"}:
            return
        for declarator in node.children_by_field_name("declarator"):
            value = declarator.child_by_field_name("value") if declarator.type == "init_declarator" else None
            name = declarator.child_by_field_name("declarator") if value else None
            if name and value and LITERAL.fullmatch(self.text(value).strip()):
                self._const_set(self.text(name), self.text(value).strip())

    def _const_set(self, name: str, value: str) -> None:
        self.consts[name] = value if len(value) <= 60 else value[:57] + "..."

    # ---- names and types

    def parts(self, node: Node | None) -> list[str]:
        """The names in `a::B::f`, template arguments dropped."""
        if node is None:
            return [""]
        kind = node.type
        if kind == "qualified_identifier":
            scope = node.child_by_field_name("scope")
            return (self.parts(scope) if scope else []) + self.parts(node.child_by_field_name("name"))
        if kind in ("template_type", "template_function", "template_method"):
            return self.parts(node.child_by_field_name("name"))
        if kind == "operator_name":
            text = self.flat(node)
            return [text if re.match(r"operator \w", text) else text.replace(" ", "")]
        return [self.text(node).replace(" ", "")]

    def declarator_name(self, node: Node | None) -> str | None:
        """The variable a declarator names, or None when it declares a function."""
        while node is not None and node.type in WRAPPERS | {"array_declarator"}:
            node = node.child_by_field_name("declarator") or next(iter(node.named_children), None)
        if node is not None and node.type in ("identifier", "field_identifier"):
            return self.text(node)
        return None

    def declared_name(self, node: Node | None) -> str:
        """The name a declarator introduces, also for a function pointer `void (*cb)(int)`."""
        while node is not None and node.type in WRAPPERS | {"array_declarator", "function_declarator"}:
            node = node.child_by_field_name("declarator") or next(iter(node.named_children), None)
        return self.text(node) if node is not None else ""

    def type_info(self, node: Node | None) -> tuple[str | None, bool, bool]:
        """(class named by a type, whether it is the standard library's, whether the type names it directly).

        `std::unique_ptr<Client>` is the class Client but not directly: it holds one.
        """
        if node is None:
            return None, False, False
        kind = node.type
        if kind == "type_identifier":
            written = self.text(node)
            return (None, False, False) if written in self.tparams else (written, False, True)
        if kind in CLASSES | {"enum_specifier"}:
            name = node.child_by_field_name("name")
            return (self.parts(name)[-1] if name else None), False, True
        if kind in ("qualified_identifier", "template_type"):
            names = self.parts(node)
            template = node if kind == "template_type" else node.child_by_field_name("name")
            if template is not None and template.type == "template_type" and names[-1] in SMART:
                args = template.child_by_field_name("arguments")
                first = args.named_children[0] if args and args.named_children else None
                inner = self.type_info(first.child_by_field_name("type")) if first else (None, False, False)
                return inner[0], inner[1], False
            if names[0] == "std":
                return None, True, False
            return names[-1], False, True
        return None, False, False

    def pointee(self, node: Node | None) -> str | None:
        """Foo for a type like `RefCountedPtr<Foo>`: a project's class with one class argument, which `->` reaches."""
        if node is None:
            return None
        names = self.parts(node)
        template = node if node.type == "template_type" else node.child_by_field_name("name")
        if template is None or template.type != "template_type" or names[0] == "std" or names[-1] in SMART:
            return None
        args = template.child_by_field_name("arguments")
        types = [c for c in args.named_children if c.type == "type_descriptor"] if args else []
        if len(types) != 1:
            return None
        inner = self.type_info(types[0].child_by_field_name("type"))
        return inner[0] if inner[0] and inner[2] else None

    @staticmethod
    def is_pointer(declarator: Node | None) -> bool:
        while declarator is not None and declarator.type in WRAPPERS | {"array_declarator", "init_declarator"}:
            if declarator.type == "pointer_declarator":
                return True
            declarator = declarator.child_by_field_name("declarator") or next(iter(declarator.named_children), None)
        return False

    def value_type(self, value: Node) -> str | None:
        """The class of `auto x = Foo(...)`, `new Foo`, `std::make_unique<Foo>(...)`; else the chain that gives it."""
        if value.type == "new_expression":
            return self.type_info(value.child_by_field_name("type"))[0]
        if value.type == "call_expression":
            fn = value.child_by_field_name("function")
            made = self.make_type(fn)
            if made:
                return made
            if fn is not None and fn.type == "identifier" and self.class_like(self.text(fn)):
                return self.text(fn)
        chain = self.chain(value)
        return "=" + chain if chain and ("." in chain or chain.endswith(")")) else None

    def arrow(self, node: Node) -> str:
        """ "->" when the field expression is written with an arrow: the object may be a pointer-like wrapper."""
        op = node.child_by_field_name("operator")
        return "->" if op is not None and self.text(op) == "->" else ""

    def chain(self, node: Node | None, depth: int = 0) -> str | None:
        """An expression as the linker reads a receiver: `a`, `self`, `a.b`, `f()`, `a.f()`, `Class.f()`.
        None for anything else (an index, a cast, an operator)."""
        if node is None or depth > 12:
            return None
        kind = node.type
        if kind == "identifier":
            return self.text(node)
        if kind == "this":
            return "self"
        if kind in ("parenthesized_expression", "pointer_expression"):
            return self.chain(node.named_children[0] if node.named_children else None, depth + 1)
        if kind == "field_expression":
            field = node.child_by_field_name("field")
            obj = self.chain(node.child_by_field_name("argument"), depth + 1)
            return (
                f"{obj}.{self.text(field)}" if obj and field is not None and field.type == "field_identifier" else None
            )
        if kind != "call_expression":
            return None
        fn = node.child_by_field_name("function")
        if fn is None:
            return None
        if fn.type == "identifier":
            name = self.text(fn)
            return f"self.{name}()" if name in self.own else f"{name}()"
        if fn.type == "field_expression":
            head = self.chain(fn)
            return f"{head}()" if head else None
        if fn.type in ("qualified_identifier", "template_function"):
            names = self.parts(fn)
            if names[0] == "std" or names[-1] in MAKE:
                return None
            scope = names[-2] if len(names) > 1 and self.class_like(names[-2]) else None
            return f"{scope}.{names[-1]}()" if scope else f"{names[-1]}()"
        return None

    def make_type(self, fn: Node | None) -> str | None:
        """Foo for `make_unique<Foo>`, `std::make_shared<Foo>`."""
        if fn is not None and fn.type == "qualified_identifier":
            fn = fn.child_by_field_name("name")
        if fn is None or fn.type != "template_function" or self.parts(fn)[-1] not in MAKE:
            return None
        args = fn.child_by_field_name("arguments")
        first = args.named_children[0] if args and args.named_children else None
        return self.type_info(first.child_by_field_name("type"))[0] if first else None

    # ---- one function

    def function_declarator(self, decl: Node | None) -> tuple[Node | None, str]:
        """The `f(args)` part of a declarator, and the `*` and `&` of the return type around it."""
        pointers = ""
        while decl is not None and decl.type in WRAPPERS:
            pointers += "*" if decl.type == "pointer_declarator" else "&" if decl.type == "reference_declarator" else ""
            decl = decl.child_by_field_name("declarator") or next(iter(decl.named_children), None)
        return (decl if decl is not None and decl.type == "function_declarator" else None), pointers

    def _method(self, node: Node, path: tuple[str, ...]) -> None:
        """Note a defined method by its name, so a call to it without `this->` is known to be a method."""
        decl, _ = self.function_declarator(node.child_by_field_name("declarator"))
        names = self.parts(decl.child_by_field_name("declarator")) if decl is not None else []
        if not names:
            return
        owner = (names[-2] if len(names) > 1 else path[-1] if path else "").split(".")[-1]
        if owner and names[-1] != owner and not names[-1].startswith("~"):
            self.methods.setdefault(owner, set()).add(names[-1])

    def func(self, node: Node, path: tuple[str, ...]) -> Func | None:
        body = node.child_by_field_name("body")
        decl = node.child_by_field_name("declarator")
        if body is None or body.type not in ("compound_statement", "function_try_block") or decl is None:
            return None
        decl, pointers = self.function_declarator(decl)
        if decl is None:
            return None
        names = self.parts(decl.child_by_field_name("declarator"))
        name, scopes = names[-1], names[:-1]
        while scopes and not self.class_like(scopes[0]):
            scopes.pop(0)  # `util::f` is the function f of namespace util
        cls = ".".join(scopes or path) or None
        typed = node.child_by_field_name("type") is not None
        ctor = cls is not None and not typed and name == cls.split(".")[-1]
        entry = ("main", "main") if name in MAINS and not cls else None
        if not typed and not cls and SYSCALL.fullmatch(name):
            params = decl.child_by_field_name("parameters")  # SYSCALL_DEFINE3(read, int, fd, ...) { ... }
            first = params.named_children[0] if params is not None and params.named_children else None
            call = self.text(first).strip() if first is not None else ""
            if re.fullmatch(r"\w+", call):
                name = ("compat_sys_" if name.startswith("COMPAT") else "sys_") + call
                entry = ("command", f"syscall {call}")
        elif not typed and not cls and re.fullmatch(r"[A-Z][A-Z0-9_]+", name):
            params = decl.child_by_field_name("parameters")  # TEST(Suite, Name) { ... }
            name += "_" + "_".join(re.findall(r"\w+", self.text(params))) if params else ""
        qual = f"{cls}.{name}" if cls else name
        if cls and self.is_handler(decl):  # a method of a gRPC service: Status Say(ServerContext*, ...)
            entry = ("route", f"RPC /{self.services.get(cls, cls.split('.')[-1])}/{name}")
        calls, types = self.scan(node, decl, cls)
        sig, shown = self.sig(node, decl, pointers, qual.replace(".", "::"))
        start = node
        while start.parent is not None and start.parent.type == "template_declaration":
            start = start.parent
        written = node.child_by_field_name("type") or self.trailing(decl)
        returned = self.type_info(written)
        wrapped = self.pointee(written)
        return Func(
            qual=qual,
            cls=cls,
            line=node.start_point.row + 1,
            digest=digest(node),
            sig=sig,
            start=start.start_point.row + 1,
            end=node.end_point.row + 1,
            entry=entry,
            calls=calls,
            types=types,
            shown=shown,
            ctor=ctor,
            ret=None
            if ctor
            else (f"{returned[0]}<{wrapped}>" if wrapped else returned[0]) or ("" if returned[1] else None),
            local=not cls and self.is_local(node),
        )

    def is_handler(self, decl: Node) -> bool:
        """True when the first parameter is the context of a gRPC call."""
        params = decl.child_by_field_name("parameters")
        first = params.named_children[0] if params is not None and params.named_children else None
        found = self.type_info(first.child_by_field_name("type")) if first is not None else (None,)
        return found[0] in ("ServerContext", "CallbackServerContext")

    @staticmethod
    def trailing(decl: Node) -> Node | None:
        """The type after `->` in `auto f() -> T`."""
        found = next((c for c in decl.children if c.type == "trailing_return_type"), None)
        return found.named_children[0].child_by_field_name("type") if found and found.named_children else None

    def is_local(self, node: Node) -> bool:
        """True for a function only its own file can call: `static`, or in an unnamed namespace."""
        if any(c.type == "storage_class_specifier" and self.text(c) == "static" for c in node.children):
            return True
        parent = node.parent
        while parent is not None:
            if parent.type == "namespace_definition" and parent.child_by_field_name("name") is None:
                return True
            parent = parent.parent
        return False

    def sig(self, node: Node, decl: Node, pointers: str, name: str) -> tuple[str, str]:
        """The comparable signature: parameters, `-> return type`, then the qualifiers (static, const, ...).
        And the declaration as C++ writes it: `bool Class::name(int a) const`."""
        params = decl.child_by_field_name("parameters")
        text = self.flat(params)[1:-1].strip() if params else ""
        kind = node.child_by_field_name("type")
        ret = (self.flat(kind) + pointers) if kind else ""
        quals = [self.flat(c) for c in node.children if c.type in ("storage_class_specifier", "virtual")]
        for child in decl.children:
            if child.type == "trailing_return_type":
                ret = ret or self.flat(child).removeprefix("->").strip()
            elif child.type in ("type_qualifier", "noexcept", "virtual_specifier", "ref_qualifier"):
                quals.append(self.flat(child))
        sig = " ".join(filter(None, [text, f"-> {ret}" if ret else "", f"[{' '.join(quals)}]" if quals else ""]))
        trailing = [q for q in quals if q not in ("static", "virtual", "inline")]
        return sig, " ".join(filter(None, [ret, f"{name}({text})", *trailing]))

    def scan(self, func: Node, decl: Node, cls: str | None) -> tuple[list[Call], dict[str, str]]:
        """The calls in a function and the names whose class the code states."""
        owner = cls.split(".")[-1] if cls else ""
        types: dict[str, str] = {}
        own = self.own = self.methods.get(owner, set())
        calls: list[Call] = []
        self.refs, self.declared = [], set()
        parts = [func.child_by_field_name("body"), decl.child_by_field_name("parameters")]
        init = next((c for c in func.children if c.type == "field_initializer_list"), None)
        stack = [n for n in reversed([*parts, init]) if n is not None]
        while stack:
            node = stack.pop()
            kind = node.type
            line = node.start_point.row + 1
            if kind == "call_expression":
                self._call(node, calls, own)
            elif kind == "new_expression":
                held = self.type_info(node.child_by_field_name("type"))
                if held[0] and held[2]:
                    calls.append(Call("name", held[0], None, line))
            elif kind in ("declaration", "parameter_declaration"):
                self._declare(node, types, calls)
            elif kind == "assignment_expression":
                self._assign(node)
            elif kind == "return_statement":
                self._add_ref(node.named_children[0] if node.named_children else None)
            elif kind == "initializer_list":
                for item in node.named_children:
                    self._add_ref(item.child_by_field_name("value") if item.type == "initializer_pair" else item)
            elif kind == "field_initializer":
                member = self.text(node.children[0])
                made = self.members.get(cls or "", {}).get(member) or (member if member[:1].isupper() else None)
                if made:
                    calls.append(Call("name", made, None, line))
            stack.extend(reversed(node.children))
        calls.extend(dict.fromkeys(r for r in self.refs if r.name not in self.declared))
        return calls, types

    def _assign(self, node: Node) -> None:
        """`ops->read = f;` names f. `act.sa_handler = f;` also makes f the handler of a signal."""
        right = node.child_by_field_name("right")
        self._add_ref(right)
        left = node.child_by_field_name("left")
        found = self._handler(right, node.start_point.row + 1) if right is not None else None
        if found and left is not None and left.type == "field_expression":
            field = left.child_by_field_name("field")
            if field is not None and self.text(field) in ("sa_handler", "sa_sigaction"):
                self.pending.append((found[0], "task", f"signal {found[0]}", found[1]))

    def _declare(self, node: Node, types: dict[str, str], calls: list[Call]) -> None:
        kind_node = node.child_by_field_name("type")
        held, lib, direct = self.type_info(kind_node)
        line = node.start_point.row + 1
        for declarator in node.children_by_field_name("declarator"):
            value = None
            if declarator.type == "init_declarator":
                value = declarator.child_by_field_name("value")
                declarator = declarator.child_by_field_name("declarator") or declarator
            self.declared.add(self.declared_name(declarator))
            self._add_ref(value)
            name = self.declarator_name(declarator)
            if name is None:
                continue
            made = held or (self.value_type(value) if value is not None and not lib else None)
            if made or lib:
                types[name] = made or ""
                if held and (wrapped := self.pointee(kind_node)) and not self.is_pointer(declarator):
                    types[name + "->"] = wrapped
            if value is not None and value.type == "argument_list" and self.parts(kind_node)[-1] in CALLBACKS:
                self._callback(self.parts(kind_node)[-1], value, line)  # std::thread t(worker);
            if node.type != "declaration" or not direct or not held:
                continue
            args = value is not None and value.type in ("argument_list", "initializer_list")
            if args or (value is None and self.class_like(held)):
                calls.append(Call("name", held, None, line))

    def _call(self, node: Node, calls: list[Call], own: set[str]) -> None:
        fn = node.child_by_field_name("function")
        args = node.child_by_field_name("arguments")
        if fn is None:
            return
        line = node.start_point.row + 1
        kind = fn.type
        name = ""
        made = self.make_type(fn)
        if made:
            calls.append(Call("name", made, None, line))
            return
        if kind == "identifier":
            name = self.text(fn)
            calls.append(Call("attr", name, "self", line) if name in own else Call("name", name, None, line))
        elif kind == "field_expression":
            obj, field = fn.child_by_field_name("argument"), fn.child_by_field_name("field")
            if field is not None:
                name = self.parts(field.named_children[0] if field.type == "dependent_name" else field)[-1]
                base = self.chain(obj)
                if base and base != "self":
                    base += self.arrow(fn)
                calls.append(Call("attr", name, base, line))
        elif kind in ("qualified_identifier", "template_function"):
            names = self.parts(fn)
            name = names[-1]
            if names[0] != "std" and names[-1] not in MAKE:
                scope = names[-2] if len(names) > 1 else None
                if scope and self.class_like(scope):
                    calls.append(Call("attr", names[-1], scope, line))
                else:
                    calls.append(Call("name", names[-1], None, line))
        if args is None:
            return
        if name in CALLBACKS:
            self._callback(name, args, line)
        elif name in VERBS and kind == "field_expression":
            self._route(name.upper(), args, line)  # cpp-httplib: svr.Get("/x", handler)
        elif name == "registerHandler" and kind == "field_expression":
            self._route(self.verb(args), args, line)  # Drogon: app().registerHandler("/x", handler, {Get})
        elif kind == "call_expression":
            self._crow(fn, args, line)
        for arg in args.named_children:
            self._add_ref(arg)  # a function handed to the call, to run later

    def verb(self, args: Node) -> str:
        """The HTTP method written among a Drogon handler's arguments, else any."""
        found = re.search(
            r"\b(Get|Post|Put|Delete|Patch|Options|Head)\b", " ".join(self.text(a) for a in args.named_children[2:])
        )
        return found.group(1).upper() if found else ANY_METHOD

    def name_ref(self, node: Node) -> tuple[str, str | None] | None:
        """(function name, its class if written) for `f`, `&f`, `&Class::f`, `(cb)f`; None for anything else."""
        kind = node.type
        if kind == "pointer_expression":
            op = node.child_by_field_name("operator")
            inner = node.child_by_field_name("argument")
            return self.name_ref(inner) if inner is not None and op is not None and self.text(op) == "&" else None
        if kind in ("cast_expression", "parenthesized_expression"):
            inner = node.child_by_field_name("value") or next(iter(node.named_children), None)
            return self.name_ref(inner) if inner is not None else None
        if kind == "identifier":
            names = [self.text(node)]
        elif kind == "qualified_identifier":
            names = self.parts(node)
        else:
            return None
        if NOT_A_FUNCTION.fullmatch(names[-1]) or names[0] == "std":
            return None
        scope = names[-2] if len(names) > 1 and self.class_like(names[-2]) else None
        return names[-1], scope

    def _add_ref(self, node: Node | None) -> None:
        found = self.name_ref(node) if node is not None else None
        if found and node is not None:
            self.refs.append(Call("ref", found[0], found[1], node.start_point.row + 1))

    def _handler(self, node: Node, line: int) -> tuple[str, Call] | None:
        """The qual and a reference for a function named as an argument: `f`, `&f`, `&Class::f`."""
        found = self.name_ref(node)
        if found is None:
            return None
        name, scope = found
        return (f"{scope}.{name}" if scope else name), Call("ref", name, scope, line)

    def _callback(self, name: str, args: Node, line: int) -> None:
        index, label = CALLBACKS[name]
        given = args.named_children
        if index < len(given) and (found := self._handler(given[index], line)):
            what = self.text(given[0]) if name == "signal" else found[0]
            self.pending.append((found[0], "task", f"{label} {what}", found[1]))

    def _route(self, verb: str, args: Node, line: int, path: str | None = None) -> None:
        given = args.named_children
        if path is None:
            first = given[0] if given else None
            path = self.text(first).strip('"') if first is not None and first.type == "string_literal" else None
            given = given[1:]
        if path and path.startswith("/") and given and (found := self._handler(given[0], line)):
            self.pending.append((found[0], "route", f"{verb} {path}", found[1]))

    def _crow(self, fn: Node, args: Node, line: int) -> None:
        """`CROW_ROUTE(app, "/x")(handler)`, possibly with `.methods("POST"_method)` between."""
        verb, node = "GET", fn
        while node.type in ("call_expression", "field_expression"):
            if node.type == "call_expression":
                head = node.child_by_field_name("function")
                if head is not None and head.type == "identifier" and self.text(head) == "CROW_ROUTE":
                    given = (node.child_by_field_name("arguments") or node).named_children
                    if len(given) > 1 and given[1].type == "string_literal":
                        self._route(verb, args, line, self.text(given[1]).strip('"'))
                    return
                node = head or node
                continue
            if self.text(node.child_by_field_name("field") or node) == "methods":
                found = re.search(r"[A-Z]{3,7}", self.text(node.parent or node))
                verb = found.group(0) if found else verb
            node = node.child_by_field_name("argument") or node
            if node.type == "call_expression" and node.child_by_field_name("function") is None:
                return


def parse_source(source: bytes) -> Record | None:
    """The record of a C or C++ file, or None if it cannot be parsed."""
    try:
        root = _parse_tree(source)
    except RecursionError:
        return None
    if root is None:
        return None
    scan = _Scan(source, root)
    funcs = ts.merge([f for node, path in scan.defs if (f := scan.func(node, path))])
    funcs += [t for t in scan.tables if t.qual not in {f.qual for f in funcs}]
    entries: dict[str, tuple[str, str]] = {}
    routes: list[tuple[str, str, Call]] = []
    here = {f.qual for f in funcs}
    for qual, kind, label, call in scan.pending:
        if qual in here:
            entries.setdefault(qual, (kind, label))
        else:
            routes.append((kind, label, call))
    funcs = [f._replace(entry=f.entry or entries.get(f.qual)) for f in funcs]
    return Record(scan.imports, funcs, [], scan.consts, scan.members, scan.bases, routes)


def same_but_docs(a: str, b: str) -> bool:
    """True when two versions of a function differ only in comments."""
    try:
        ta, tb = _parse_tree(a.encode()), _parse_tree(b.encode())
    except RecursionError:
        return False
    if ta is None or tb is None:
        return False
    return digest(ta) == digest(tb)


class CppReader:
    """Reads C and C++ files. A header is its own module, named with its extension: `x.h` is `x_h`."""

    language = "C/C++"
    extensions: tuple[str, ...] = (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".ipp", ".inl", ".def")
    builtins = BUILTINS
    exact_types = True
    named_receivers = True

    def is_test(self, path: str) -> bool:
        *folders, name = path.split("/")
        return bool(SKIP_FILE.search(name)) or any(f in SKIP_DIRS or f.startswith("cmake-build") for f in folders)

    def module_name(self, path: str) -> str:
        return _dotted(path)

    def is_package(self, path: str) -> bool:
        return False

    def parse(self, source: bytes) -> Record | None:
        return parse_source(source)

    def finish(self, path: str, record: Record) -> Record:
        """A `.def` file is text that another file includes (Redis's command table): it sees what its folder has."""
        folder = ".".join(p.replace(".", "_") for p in path.split("/")[:-1] if p not in ("", ".", ".."))
        if path.endswith(".def") and folder:
            return record._replace(imports={**record.imports, "*.": folder + ":*"})
        return record

    def same_but_docs(self, a: str, b: str) -> bool:
        return same_but_docs(a, b)

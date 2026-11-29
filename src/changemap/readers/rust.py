"""The reader for Rust files, on tree-sitter.

The record depends only on the file's bytes, never on its path or on the rest of the project.

How names are given to the linker in `changemap/reader.py`:

- `impl Type` and `impl Trait for Type` give `Type.method`; a trait's own methods are
  `Trait.method`. An inline `mod m { .. }` is named like a class: `m.f`, `m.Type.method`. Methods
  that share a name (`fmt` of `Display` and of `Debug`) become one function, as Java's overloads do.
  An `impl` of a type that another file declares is told by the `use` of that type.
- `Type::new()` is an attribute call with the receiver `Type`; Rust has no constructor call, so no
  function is flagged `ctor`. `Self::f()` and `self.f()` have the receiver `self`. A call on a field
  is `self.field`; the struct's fields are its `members`, and the traits it implements are its
  `bases`. An enum's variants are members too, named `Variant:0`, `Variant:name`.
- What a receiver is, is told as far as the file says. A name has the type the code writes
  (`x: &Svc`, `let x: Svc`), the result of what it was bound to (`let x = self.db().conn()`), or the
  part of a value a pattern takes out (`Some(x)`, `Kind::A(x)`, a loop or a closure over a list).
  A longer receiver is an expression (`Call.base` starting with "="); the linker reads it with what
  the project says about each function's return type (`Func.ret`) and each struct's fields. A type
  inside a list, an `Option` or a `Result` has a leading "?" for each layer, and the calls that
  unwrap one (`unwrap`, `?`, `.await`, a loop) are told in the expression. A name that the code
  binds twice has a second key (`x#2`), so each call is read with the type it had.
- `use` paths keep `crate`, `self` and `super`, because the record cannot know the file's own path;
  `finish` turns them into exact module names ("/app.users:Svc"). A path that starts with a crate or
  a module name is matched by the end of the module name, in Rust files only; one that starts with
  `std`, `core` or `alloc` is no module of the project. `mod users;` is an import of the child
  module. Glob imports are written as `"*a.b": "a.b:*"`.
- A module is the crate's folder and the path inside its `src`: `crates/app/src/users/db.rs` is
  `app.users.db`. `lib.rs` is the crate, `mod.rs` its folder; `main.rs` is `app.main`, and the entry "main".
- Calls inside the arguments of a macro (`println!`, `vec!`, `assert!`) are read by parsing its
  tokens as an expression.
- A route written away from its handler (`.route("/x", get(users::list))`) is in `Record.routes`;
  `#[tauri::command]` is the entry "command", and so is a variant of a command enum
  (`Command::Check(args) => check(args)`).
- Tests (`#[test]`, `#[cfg(test)]`, `#[cfg(all(test, ..))]`) are left out of the record.
"""

from __future__ import annotations

import functools
import hashlib
import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from changemap.readers import _treesitter as ts
from changemap.readers.base import Call, Func, Record

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

COMMENTS = {"line_comment", "block_comment"}
VERBS = {"get", "post", "put", "delete", "patch", "head", "options"}
EXTERNAL = "/<external>"  # an exact module name no file has: the standard library and the crates of others
STD_CRATES = {"std", "core", "alloc"}
# A type that holds what is in its argument and passes the methods on: `&Arc<Svc>` is a `Svc`.
SAME = {"Arc", "Rc", "Box", "Cow", "Pin", "Ref", "RefMut", "MutexGuard", "RwLockReadGuard", "RwLockWriteGuard"}
SAME |= {"Data", "State", "Extension", "Json", "Query", "Path", "Form", "ManuallyDrop", "NonNull", "Reverse"}
# A type that holds other values: its own methods are the library's. The argument whose type is inside:
LAYERS = {"Option": 0, "Result": 0, "Vec": 0, "VecDeque": 0, "HashSet": 0, "BTreeSet": 0, "LinkedList": 0}
LAYERS |= {"BinaryHeap": 0, "SmallVec": 0, "IndexSet": 0, "Mutex": 0, "RwLock": 0, "RefCell": 0, "Cell": 0}
LAYERS |= {"OnceCell": 0, "OnceLock": 0, "Poll": 0, "HashMap": 1, "BTreeMap": 1, "IndexMap": 1, "DashMap": 1}
ITEM_TRAITS = {"Iterator", "IntoIterator", "DoubleEndedIterator", "ExactSizeIterator", "Stream", "Future", "IntoFuture"}
ITEM_BINDINGS = {"Item", "Output"}
STD_TRAITS = {"Clone", "Copy", "Debug", "Display", "Send", "Sync", "Sized", "Default", "Eq", "PartialEq", "Ord"}
STD_TRAITS |= {"PartialOrd", "Hash", "Unpin", "Into", "From", "AsRef", "AsMut", "ToString", "Fn", "FnMut", "FnOnce"}
# Methods of the standard library that give back what they are called on, however it is wrapped ("~"), or
# that unwrap one layer ("?"). In an expression the linker looks them up in the project first.
KEEPS = {"clone", "cloned", "copied", "to_owned", "as_ref", "as_mut", "as_deref", "as_deref_mut", "iter", "iter_mut"}
KEEPS |= {"into_iter", "filter", "rev", "skip", "take", "chain", "peekable", "fuse", "by_ref", "inspect", "lock"}
KEEPS |= {"read", "write", "try_lock", "first", "last", "get", "get_mut", "pop", "next", "next_back", "peek", "nth"}
KEEPS |= {"find", "min", "max", "min_by_key", "max_by_key", "front", "back", "pop_front", "pop_back", "values"}
KEEPS |= {"values_mut", "drain", "ok", "ok_or", "ok_or_else", "map_err", "or", "or_else", "take_while", "skip_while"}
UNWRAPS = {"unwrap", "expect", "unwrap_or", "unwrap_or_else", "unwrap_or_default", "unwrap_unchecked", "borrow"}
UNWRAPS |= {"borrow_mut"}
# Methods whose closure gets an item of what they are called on (some a pair of them).
ITEMS = {"map", "filter", "any", "all", "find", "for_each", "filter_map", "flat_map", "and_then", "map_or"}
ITEMS |= {"map_or_else", "position", "take_while", "skip_while", "inspect", "retain", "is_some_and", "is_ok_and"}
ITEMS |= {"sort_by_key", "max_by_key", "min_by_key", "find_map", "partition", "retain_mut", "is_none_or", "then"}
PAIRS = {"sort_by", "max_by", "min_by", "sort_unstable_by"}
CTORS = {"new", "default", "from"}  # `Type::new()` is a `Type` even where the project does not write it
# Methods of the standard library that nearly every type has: on a receiver of unknown type they say nothing.
STD_WORDS = """unwrap_or_else is_some is_none is_ok is_err ok err map_or flatten zip and xor transpose collect enumerate
        fold count sum product last nth step_by cycle windows chunks len is_empty contains insert remove push extend
        clear sort sort_by sort_unstable dedup truncate join split trim starts_with ends_with to_string to_vec as_str
        as_slice as_bytes chars bytes lines parse push_str entry or_insert or_insert_with or_default keys
        contains_key swap_remove split_at binary_search into_boxed_slice into try_into fmt eq cmp partial_cmp hash
        deref deref_mut drop write_str write_char write_fmt as_ptr saturating_sub saturating_add wrapping_add
        checked_add checked_sub abs pow to_lowercase to_uppercase trim_start trim_end strip_prefix strip_suffix
        split_once rsplit_once concat reserve extend_from_slice copy_from_slice swap split_off append unzip
        rposition scan get_or_insert get_or_insert_with replace into_inner get_ref is_char_boundary try_from
        unwrap_err expect_err iter_mut last_mut first_mut min_by max_by rev flat_map max min mul add sub div
        is_sorted from_iter cmp_by partial_cmp_by and_modify or_insert_with_key fetch_add fetch_sub load store
        borrow clone_from to_ne_bytes to_le_bytes to_be_bytes from_le_bytes from_be_bytes leading_zeros
        trailing_zeros count_ones pow_ rem_euclid div_euclid is_power_of_two next_power_of_two as_any downcast_ref
        as_secs as_millis as_nanos elapsed duration_since checked_mul saturating_mul wrapping_sub wrapping_mul"""
BUILTINS = frozenset(KEEPS | UNWRAPS | ITEMS | PAIRS | set(STD_WORDS.split()))
LITERALS = {"string_literal", "integer_literal", "float_literal", "boolean_literal", "char_literal"}
# Nodes the call walk need not enter: they hold no call, or, as a type or a literal, nothing it reads.
SKIP = {"string_literal", "raw_string_literal", "char_literal", "integer_literal", "float_literal", "boolean_literal"}
SKIP |= {
    "line_comment",
    "block_comment",
    "attribute_item",
    "inner_attribute_item",
    "macro_definition",
    "use_declaration",
}
SKIP |= {"generic_type", "type_arguments", "primitive_type", "type_identifier", "scoped_type_identifier"}
ITEM_KINDS = {"function_item", "struct_item", "enum_item", "impl_item", "mod_item", "trait_item", "use_declaration"}
ITEM_KINDS |= {"const_item", "static_item", "type_item", "union_item"}
ITEM_WORDS = (b"fn ", b"struct ", b"enum ", b"impl", b"mod ", b"use ", b"trait ", b"const ", b"static ", b"type ")
PUSH, POP = "push", "pop"  # marks on the walk's stack
SELECTS = {"select", "select_biased"}
NO_PARSE = {"stringify", "concat", "env", "option_env", "include_str", "include_bytes", "include", "cfg", "line"}
NO_PARSE |= {"file", "column", "module_path", "macro_rules", "compile_error", "thread_local", "lazy_static"}
NO_PARSE |= {"bitflags", "quote", "parse_quote", "json", "sqlx", "diesel", "table", "define_rule", "paste"}
# What a function's digest keeps: strings and chars whole, a run of blanks as one, no comments.
SOURCE = re.compile(
    r"""\s*(?://[^\n]*|/\*.*?\*/)\s*|(?P<s>b?r(?P<h>\#*)".*?"(?P=h)|b?"(?:\\.|[^"\\])*"|b?'(?:\\[^']*|[^\\'])')|\s+""",
    re.S,
)
CAMEL = re.compile(r"(?<!^)(?=[A-Z])")


@functools.cache
def _parser() -> Parser:
    return ts.parser("Rust", "tree_sitter_rust")


def _attr(node: Node) -> tuple[str, str]:
    """The name of an attribute without its path (`tokio::main` is `main`) and its full path."""
    inner = node.named_children[0] if node.named_children else node
    path = ts.text(inner.named_children[0]) if inner.named_children else ""
    return path.rsplit("::", 1)[-1], path


def _test_only(predicate: str) -> bool:
    """True when a `cfg(..)` holds in test builds only: `test`, `all(test, ..)`, `any(test, ..)` of tests."""
    tokens = re.findall(r"[A-Za-z_][A-Za-z_0-9]*|[(),]", predicate)
    pos = 0

    def one() -> bool:
        nonlocal pos
        name = tokens[pos] if pos < len(tokens) else ""
        pos += 1
        if pos < len(tokens) and tokens[pos] == "(":
            pos += 1
            parts = []
            while pos < len(tokens) and tokens[pos] != ")":
                parts.append(one())
                if pos < len(tokens) and tokens[pos] == ",":
                    pos += 1
            pos += 1
            return any(parts) if name == "all" else bool(parts) and all(parts) if name == "any" else False
        return name == "test"

    return one() if tokens else False


def _is_test(attrs: list[Node]) -> bool:
    for attr in attrs:
        name, _ = _attr(attr)
        if name in ("test", "bench"):
            return True
        if name == "cfg":
            text = ts.flat(attr)
            if _test_only(text[text.find("cfg") + 3 :].strip().rstrip("]").strip()[1:-1]):
                return True
    return False


def _params(node: Node) -> list[Node]:
    params = node.child_by_field_name("parameters")
    return [c for c in params.named_children if c.type == "parameter"] if params is not None else []


def _strings(node: Node) -> list[str]:
    return [ts.text(c).strip('"') for c in node.named_children if c.type == "string_literal"]


def _peel(value: str | None) -> str | None:
    """What is inside one layer of a value: of `?Foo` the `Foo`; of an expression, an unwrap of it."""
    if value is None:
        return None
    if value.startswith("="):
        return value + ".?"
    return value[1:] if value.startswith("?") else None


def _import_value(path: list[str]) -> str:
    if path[0] in STD_CRATES and len(path) > 1:
        return f"{EXTERNAL}:{path[-1]}"
    return f"{'.'.join(path[:-1])}:{path[-1]}" if len(path) > 1 else f"{path[0]}:"


KEYWORDS = ("crate", "self", "super")
KNOWN_MACROS = {
    "println",
    "print",
    "eprintln",
    "eprint",
    "format",
    "format_args",
    "write",
    "writeln",
    "panic",
    "assert",
}
KNOWN_MACROS |= {
    "assert_eq",
    "assert_ne",
    "debug_assert",
    "debug_assert_eq",
    "debug_assert_ne",
    "vec",
    "matches",
    "dbg",
}
KNOWN_MACROS |= {"todo", "unimplemented", "unreachable", "trace", "debug", "info", "warn", "error", "ready", "pin"}
KNOWN_MACROS |= {"join", "try_join", "select", "select_biased", "bail", "ensure", "anyhow", "ensure_eq", "log"}
KNOWN_MACROS |= {
    "cfg_if",
    "if_chain",
    "try_ready",
    "tracing",
    "instrument",
    "span",
    "event",
    "trace_span",
    "debug_span",
}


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
        self.owners: list[str] = []  # the free function each route is written in
        self.mounts: dict[str, str] = {}  # a function that gives a router -> the path it is nested under
        self.commands: set[str] = set()  # enums that derive clap's `Subcommand`
        self.shift = 0  # rows to add to a line: items in a macro are parsed apart, from where its tokens start
        self._trees: list[Any] = []  # the trees of such items, kept while their nodes are read
        self._scan_items(root, "")
        self._read_items(root, "")

    def _items(self, body: Node | None) -> Iterator[tuple[Node, list[Node]]]:
        """The items of a file or block with the attributes written above each; the items a macro wraps
        (`cfg_net! { .. }`) are told as if they were written in its place."""
        attrs: list[Node] = []
        for child in body.named_children if body is not None else ():
            if child.type == "attribute_item":
                attrs.append(child)
            elif child.type == "macro_invocation":
                parsed = None if _is_test(attrs) else self._wrapped(child)
                if parsed is not None:
                    shift, self.shift = self.shift, self.shift + parsed[1]
                    yield from self._items(parsed[0])
                    self.shift = shift
                attrs = []
            elif child.type not in COMMENTS:
                yield child, attrs
                attrs = []

    def _wrapped(self, node: Node) -> tuple[Node, int] | None:
        """The items inside a macro's braces, parsed, and the row they start on; None if it holds none."""
        tokens = next((c for c in node.named_children if c.type == "token_tree"), None)
        name = ts.text(node.child_by_field_name("macro")).rsplit("::", 1)[-1]
        text = tokens.text or b"" if tokens is not None else b""
        if tokens is None or name in NO_PARSE or not any(word in text for word in ITEM_WORDS):
            return None
        tree = _parser().parse(text[1:-1])
        root = tree.root_node
        if root.has_error or not any(c.type in ITEM_KINDS for c in root.named_children):
            return None
        self._trees.append(tree)
        return root, int(tokens.start_point[0])

    def _scan_items(self, body: Node | None, scope: str) -> None:
        """First pass: type names, imports and the free functions of each module."""
        free = self.free.setdefault(scope, set())
        for item, attrs in self._items(body):
            kind = item.type
            name = ts.text(item.child_by_field_name("name"))
            if _is_test(attrs):
                continue
            if kind in ("struct_item", "enum_item", "trait_item", "union_item", "type_item"):
                self.names.setdefault(name, f"{scope}.{name}" if scope else name)
                if kind == "enum_item" and any("Subcommand" in ts.flat(a) for a in attrs):
                    self.commands.add(name)
            elif kind == "impl_item":  # its methods live in this module, so its type is named here
                owner = self._owner(item)
                if owner:
                    self.names.setdefault(owner, f"{scope}.{owner}" if scope else owner)
                    if trait := self.type_str(item.child_by_field_name("trait"), None, {}):
                        self.bases.setdefault(self.names[owner], []).append(trait.lstrip("?"))
            elif kind == "function_item":
                free.add(name)
            elif kind == "mod_item":
                if item.child_by_field_name("body") is None:  # `mod users;` is a file of its own
                    self.imports.setdefault(name, f"self:{name}")
                else:
                    self._scan_items(item.child_by_field_name("body"), f"{scope}.{name}" if scope else name)
            elif kind == "use_declaration":
                self._use(item.child_by_field_name("argument"), [])

    def _owner(self, item: Node) -> str | None:
        """The simple name of the type an `impl` is for; a path to it is told as an import."""
        node = item.child_by_field_name("type")
        while node is not None and node.type in ("reference_type", "generic_type"):
            node = node.child_by_field_name("type")
        if node is None:
            return None
        if node.type == "scoped_type_identifier":
            name = ts.text(node.child_by_field_name("name"))
            self.imports.setdefault(name, _import_value(self._resolved(ts.text(node).split("::"))))
            return name
        if node.type != "type_identifier":
            return None
        name = ts.text(node)
        generics = self.generics(item)
        if name in generics:  # `impl<T: Tr> Other for T`: the methods are the trait's
            return ts.text(item.child_by_field_name("trait")).split("<")[0].split("::")[-1] or None
        return name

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
            if tail[:1] and tail[0] in STD_CRATES:
                return
            self.imports["*" + dotted] = dotted + ":*"

    def _bind(self, segments: list[str], alias: str | None) -> None:
        if segments[-1] == "self" and len(segments) > 1:  # `use a::b::{self}` names the module b
            segments = segments[:-1]
        if alias != "_":
            self.imports[alias or segments[-1]] = _import_value(segments)

    def _resolved(self, segments: list[str]) -> list[str]:
        """The path with its first name replaced by what a `use` makes of it: `use a::b;` then `b::c` is a::b::c."""
        head = self.imports.get(segments[0])
        if not head:
            return segments
        module, _, member = head.partition(":")
        if module == EXTERNAL:
            return [segments[0], *segments[1:]] if segments[0] in STD_CRATES else ["std", *segments]
        return [*(module.split(".") if module else []), *([member] if member else []), *segments[1:]]

    def path_key(self, segments: list[str]) -> str | None:
        """The name for the linker of a type or module written as a path: a plain name, or `a::b` told as an import."""
        if segments == ["Self"]:
            return "self"
        if len(segments) == 1:
            first = segments[0]
            path = self.names.get(first)
            if first in self.imports:
                return first
            if path:
                return path
            if first in KEYWORDS:  # `crate::f()`, `super::f()`
                self.imports[first] = f"{first}:"
            else:
                self.used.add(first)
            return first
        if not all(segments) or "Self" in segments[:1]:
            return None
        base = "::".join(segments)
        if base not in self.imports:
            inline = ".".join(segments)  # a module written in this file
            if inline in self.names.values():
                return inline
            self.imports[base] = _import_value(self._resolved(segments))
        return base

    def generics(self, item: Node) -> dict[str, str]:
        """The type parameters of an item, each with the first bound of the project's kind: `T: Repo` is `Repo`."""
        found: dict[str, str] = {}
        params = item.child_by_field_name("type_parameters")
        for param in params.named_children if params is not None else ():
            if param.type in ("type_parameter", "optional_type_parameter"):
                found[ts.text(param.child_by_field_name("name"))] = self._bound(param.child_by_field_name("bounds"))
        for clause in item.named_children:
            if clause.type == "where_clause":
                for pred in clause.named_children:
                    left = pred.child_by_field_name("left")
                    if left is not None and left.type == "type_identifier" and ts.text(left) in found:
                        found[ts.text(left)] = found[ts.text(left)] or self._bound(pred.child_by_field_name("bounds"))
        return found

    def _bound(self, bounds: Node | None) -> str:
        for bound in bounds.named_children if bounds is not None else ():
            name = ts.text(bound).split("<")[0].split("::")[-1]
            if bound.type in ("type_identifier", "scoped_type_identifier", "generic_type") and name not in STD_TRAITS:
                return self.type_str(bound, None, {})
        return ""

    def type_str(self, node: Node | None, cls: str | None, generics: dict[str, str]) -> str:
        """The type a written type names, for the linker: "Foo", "?Foo" with a layer for a list or an Option, "" if
        it says nothing (`Self::Item`, a tuple, a function type, a type parameter)."""
        layers = 0
        while node is not None:
            kind = node.type
            if kind in ("reference_type", "pointer_type"):
                node = node.child_by_field_name("type")
            elif kind == "array_type":
                layers, node = layers + 1, node.child_by_field_name("element")
            elif kind in ("dynamic_type", "abstract_type"):
                node = node.child_by_field_name("trait")
            elif kind == "bounded_type":
                node = node.named_children[0] if node.named_children else None
            elif kind == "generic_type":
                name = ts.text(node.child_by_field_name("type")).rsplit("::", 1)[-1]
                args = node.child_by_field_name("type_arguments")
                inner = [a for a in args.named_children if a.type != "lifetime"] if args is not None else []
                if name in ITEM_TRAITS:
                    bound = next(
                        (
                            a
                            for a in inner
                            if a.type == "type_binding" and ts.text(a.child_by_field_name("name")) in ITEM_BINDINGS
                        ),
                        None,
                    )
                    layers, node = layers + 1, bound.child_by_field_name("type") if bound is not None else None
                elif name in SAME and inner:
                    node = inner[0]
                elif name in LAYERS and len(inner) > LAYERS[name]:
                    layers, node = layers + 1, inner[LAYERS[name]]
                else:
                    node = node.child_by_field_name("type")
            elif kind == "type_identifier":
                return "?" * layers + self._class(ts.text(node), cls, generics)
            elif kind == "scoped_type_identifier":
                segments = ts.text(node).split("::")
                if segments[0] in ("Self", *generics) or segments[-2:-1] == ["Self"]:
                    return ""
                key = self.path_key(segments)
                return "?" * layers + key if key else ""
            else:
                return ""
        return ""

    def _class(self, name: str, cls: str | None, generics: dict[str, str]) -> str:
        if name == "Self":
            return cls or ""
        if name in generics:
            return generics[name]
        return self.path_key([name]) or ""

    def _read_items(self, body: Node | None, scope: str, cls: str | None = None) -> None:
        """Second pass: every function, with its calls."""
        for item, attrs in self._items(body):
            kind = item.type
            if _is_test(attrs):
                continue
            name = ts.text(item.child_by_field_name("name"))
            if kind in ("function_item", "function_signature_item"):
                self.funcs.append(_Scan(self, item, attrs, scope, cls, {}).func)
            elif kind == "mod_item":
                self._read_items(item.child_by_field_name("body"), f"{scope}.{name}" if scope else name)
            elif kind == "impl_item":
                owner = self._owner(item) or "impl"
                path = self._path(scope, owner)
                self._fields_of_impl = None
                self._read_impl(item, scope, path)
            elif kind == "trait_item":
                self._read_impl(item, scope, self._path(scope, name))
            elif kind in ("struct_item", "enum_item", "union_item"):
                self._fields(item, self._path(scope, name), kind == "enum_item")
            elif kind in ("const_item", "static_item"):
                self._const(item, cls or scope)

    def _read_impl(self, item: Node, scope: str, path: str) -> None:
        generics = self.generics(item)
        for child, attrs in self._items(item.child_by_field_name("body")):
            if _is_test(attrs):
                continue
            if child.type in ("function_item", "function_signature_item"):
                self.funcs.append(_Scan(self, child, attrs, scope, path, generics).func)
            elif child.type in ("const_item", "static_item"):
                self._const(child, path)

    def _fields(self, item: Node, path: str, is_enum: bool) -> None:
        """The types of a struct's fields, and of the values in a variant of an enum."""
        generics = self.generics(item)
        fields = self.fields.setdefault(path, {})
        body = item.child_by_field_name("body")
        if body is None:
            return
        if is_enum:
            for variant in body.named_children:
                if variant.type == "enum_variant":
                    name = ts.text(variant.child_by_field_name("name"))
                    self._members(variant.child_by_field_name("body"), path, fields, f"{name}:", generics)
        else:
            self._members(body, path, fields, "", generics)

    def _members(
        self, body: Node | None, path: str, fields: dict[str, str], prefix: str, generics: dict[str, str]
    ) -> None:
        if body is None:
            return
        if body.type == "field_declaration_list":
            for field in body.named_children:
                if field.type == "field_declaration":
                    kind = self.type_str(field.child_by_field_name("type"), path, generics)
                    fields[prefix + ts.text(field.child_by_field_name("name"))] = kind
        elif body.type == "ordered_field_declaration_list":
            for i, field in enumerate(
                c for c in body.named_children if c.type not in COMMENTS | {"attribute_item", "visibility_modifier"}
            ):
                fields[f"{prefix}{i}"] = (
                    self.type_str(field, path, generics) if field.type != "field_declaration" else ""
                )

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
        children = {name for name, value in imports.items() if value == f"self:{name}"}  # `mod name;`
        for name, value in imports.items():  # `use name::f;` beside `mod name;` is `self::name::f`
            module, _, member = value.rpartition(":")
            if module.partition(".")[0] in children:
                imports[name] = f"self.{module}:{member}"
        if not any(key.startswith("*") for key in imports):  # with a glob, a name may come from it
            for name in self.used:
                if name not in imports:  # a prelude or library type, or a module of this crate
                    imports[name] = f"{EXTERNAL}:{name}" if name[:1].isupper() else f"{name}:"
        members = {path: fields for path, fields in self.fields.items() if fields}
        routes = [
            (
                kind,
                label.replace(" /", f" {self.mounts[owner]}/", 1)
                if owner in self.mounts and kind == "route"
                else label,
                call,
            )
            for (kind, label, call), owner in zip(self.routes, self.owners, strict=True)
        ]
        return Record(imports, ts.merge(self._funcs()), [], self.consts, members, self.bases, routes)

    def _funcs(self) -> list[Func]:
        return self.funcs


class _Scan:
    """One function: its signature, entry point, calls and the types of its names."""

    def __init__(
        self, file: _File, node: Node, attrs: list[Node], scope: str, cls: str | None, generics: dict[str, str]
    ):
        self.file, self.scope, self.cls = file, scope, cls
        self.generics = {**generics, **file.generics(node)}
        self.calls: list[Call] = []
        self.types: dict[str, str] = {}
        self.scopes: list[dict[str, str | None]] = [{}]  # name -> its key in `types`, one scope per block
        self.count: dict[str, int] = {}
        self.plain: set[str] = set()  # names used with no binding in sight: a constant, a module
        self.hints: dict[int, list[str | None]] = {}  # closure node -> the types of its parameters
        self.collect: dict[str, str | None] | None = None
        self.base = file.shift  # rows to add to a line: the tree of a macro starts where its tokens start
        name = self.fname = ts.text(node.child_by_field_name("name"))
        qual = f"{cls or scope}.{name}" if cls or scope else name
        for param in _params(node):
            self._pattern(param.child_by_field_name("pattern"), self._type(param.child_by_field_name("type")))
        body = node.child_by_field_name("body")
        if body is not None:
            self._walk(body)
        first = attrs[0] if attrs else node
        self.func = Func(
            qual=qual,
            cls=cls or scope or None,
            line=ts.line(node.child_by_field_name("name") or node) + self.base,
            digest=_digest(*attrs, node),
            sig=self._sig(node),
            start=ts.line(first) + self.base,
            end=int(node.end_point[0]) + 1 + self.base,
            entry=self._entry(name, attrs, node),
            calls=self.calls,
            types=self._used_types(),
            ret=self._ret(node),
        )

    def _type(self, node: Node | None) -> str:
        return self.file.type_str(node, self.cls, self.generics)

    def _ret(self, node: Node) -> str:
        ret = self._type(node.child_by_field_name("return_type"))
        modifiers = next((c for c in node.named_children if c.type == "function_modifiers"), None)
        return "?" + ret if ret and modifiers is not None and "async" in ts.text(modifiers).split() else ret

    def _sig(self, node: Node) -> str:
        generics = ts.flat(node.child_by_field_name("type_parameters"))
        params = ts.flat(node.child_by_field_name("parameters"))[1:-1]
        ret = ts.flat(node.child_by_field_name("return_type"))
        where = next((ts.flat(c) for c in node.named_children if c.type == "where_clause"), "")
        text = f"{params} -> {ret}" if ret else params
        return " ".join(p for p in (generics, text, where) if p)

    def _used_types(self) -> dict[str, str]:
        """The types of the names some call reads: its receiver, and what that was made from."""
        wanted = [_root(c.base) for c in self.calls if c.base]
        used: dict[str, str] = {}
        while wanted:
            key = wanted.pop()
            if key in self.types and key not in used:
                used[key] = self.types[key]
                wanted.append(_root(self.types[key]))
        return used

    # --- names ----------------------------------------------------------------------------

    def _bind(self, name: str, value: str | None) -> None:
        """A new name in the innermost block; a second binding of a name gets a key of its own."""
        if self.collect is not None:
            self.collect[name] = value
            return
        n = self.count[name] = self.count.get(name, 0) + 1
        key = name if n == 1 and name not in self.plain and name not in self.file.imports else f"{name}#{n}"
        self.scopes[-1][name] = key
        if value:
            self.types[key] = value

    def _lookup(self, name: str) -> str | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def _pattern(self, pat: Node | None, value: str | None) -> None:
        """Bind the names of a pattern to the parts of `value` they take."""
        if pat is None:
            return
        kind = pat.type
        if kind == "identifier":
            if not ts.text(pat)[:1].isupper():
                self._bind(ts.text(pat), value)
        elif kind in ("mut_pattern", "reference_pattern", "ref_pattern", "parenthesized_pattern", "match_pattern"):
            inner = [c for c in pat.named_children if c.type not in ("mutable_specifier", "ref")]
            self._pattern(inner[0] if inner else None, value)
        elif kind == "captured_pattern":
            first, *rest = pat.named_children
            self._pattern(first, value)
            for other in rest:
                self._pattern(other, None)
        elif kind == "tuple_struct_pattern":
            self._tuple_struct(pat, value)
        elif kind == "struct_pattern":
            self._struct_pattern(pat)
        elif kind == "or_pattern":
            self._either(pat, value)
        elif kind in ("tuple_pattern", "slice_pattern"):
            for child in pat.named_children:
                self._pattern(child, None)

    def _tuple_struct(self, pat: Node, value: str | None) -> None:
        path = pat.child_by_field_name("type")
        subs = [c for c in pat.named_children if c != path and c.type not in COMMENTS]
        segments = ts.text(path).split("::") if path is not None else []
        last = segments[-1] if segments else ""
        if last in ("Some", "Ok"):
            inner = [_peel(value)]
        elif last in SAME:  # `State(app)`, `Json(body)`
            inner = [value]
        elif last == "Err" or not last[:1].isupper():
            inner = []
        elif len(segments) > 1 and segments[-2][:1].isupper():  # a variant of an enum
            owner = self.file.path_key(segments[:-1])
            inner = [f"={owner}.{last}:{i}" if owner else None for i in range(len(subs))]
        else:  # a struct of unnamed fields
            owner = self.file.path_key(segments)
            inner = [f"={owner}.{i}" if owner else None for i in range(len(subs))]
        for i, sub in enumerate(subs):
            self._pattern(sub, inner[i] if i < len(inner) else None)

    def _struct_pattern(self, pat: Node) -> None:
        path = pat.child_by_field_name("type")
        segments = ts.text(path).split("::") if path is not None else []
        owner = None
        if len(segments) > 1 and segments[-2][:1].isupper():
            owner = self.file.path_key(segments[:-1])
            prefix = f"{segments[-1]}:"
        elif segments:
            owner, prefix = self.file.path_key(segments), ""
        for field in pat.named_children:
            if field.type != "field_pattern":
                continue
            name = ts.text(field.child_by_field_name("name"))
            value = f"={owner}.{prefix}{name}" if owner else None
            sub = field.child_by_field_name("pattern")
            if sub is not None:
                self._pattern(sub, value)
            else:
                self._bind(name, value)

    def _either(self, pat: Node, value: str | None) -> None:
        """`A(x) | B(x)`: a name keeps its type where every alternative gives it the same."""
        found = []
        saved, self.collect = self.collect, {}
        for alt in pat.named_children:
            self.collect = {}
            self._pattern(alt, value)
            found.append(self.collect)
        self.collect = saved
        for name in found[0] if found else ():
            values = {f.get(name) for f in found}
            self._bind(name, values.pop() if len(values) == 1 else None)

    def _closure(self, node: Node) -> None:
        hints = self.hints.get(node.id, [])
        params = node.child_by_field_name("parameters")
        for i, param in enumerate(params.named_children if params is not None else ()):
            if param.type == "parameter":
                declared = self._type(param.child_by_field_name("type"))
                self._pattern(param.child_by_field_name("pattern"), declared or (hints[i] if i < len(hints) else None))
            else:
                self._pattern(param, hints[i] if i < len(hints) else None)

    # --- values ---------------------------------------------------------------------------

    def _value(self, node: Node | None) -> str | None:
        """What a `types` entry says of the value of an expression: a class, or an expression."""
        expr = self._chain(node)
        if expr is None:
            return None
        return expr if "." not in expr and "(" not in expr and "::" not in expr and expr[:1].isupper() else "=" + expr

    def _chain(self, node: Node | None) -> str | None:
        """The expression `a.b().c`: names, fields and calls, up to what the file cannot say; None past that."""
        if node is None:
            return None
        kind = node.type
        if kind == "identifier":
            name = ts.text(node)
            key = self._lookup(name)
            if key is not None:
                return key if key in self.types else None
            if self.count.get(name):
                return None  # bound, but not in sight here
            self.plain.add(name)
            return name
        if kind == "self":
            return "self"
        if kind == "field_expression":
            inner = self._chain(node.child_by_field_name("value"))
            return f"{inner}.{ts.text(node.child_by_field_name('field'))}" if inner else None
        if kind in ("parenthesized_expression", "reference_expression"):
            return self._chain(
                node.child_by_field_name("value") or (node.named_children[0] if node.named_children else None)
            )
        if kind == "unary_expression" and ts.text(node).startswith("*"):
            return self._chain(node.named_children[0] if node.named_children else None)
        if kind in ("try_expression", "await_expression", "index_expression"):
            inner = self._chain(node.named_children[0] if node.named_children else None)
            return f"{inner}.?" if inner else None
        if kind == "call_expression":
            return self._call_chain(node)
        if kind == "struct_expression":
            written = node.child_by_field_name("name")
            segments = ts.text(written).split("::") if written is not None else []
            return self.file.path_key(segments) if segments and all(segments) else None
        return None

    def _call_chain(self, node: Node) -> str | None:
        func = node.child_by_field_name("function")
        while func is not None and func.type == "generic_function":
            func = func.child_by_field_name("function")
        if func is None:
            return None
        if func.type == "field_expression":
            inner = self._chain(func.child_by_field_name("value"))
            name = ts.text(func.child_by_field_name("field"))
            return f"{inner}.{_mark(name)}{name}()" if inner else None
        if func.type == "identifier":
            name = ts.text(func)
            return None if name[:1].isupper() or self.scope else f"{name}()"
        if func.type == "scoped_identifier":
            name = ts.text(func.child_by_field_name("name"))
            path = func.child_by_field_name("path")
            segments = self._segments(path)
            if not segments or name[:1].isupper():
                return None
            owner = self.file.path_key(segments)
            if owner is None:
                return None
            if segments[-1][:1].isupper() or segments == ["Self"]:
                return f"{owner}.{'~' if name in CTORS else ''}{name}()"
            return f"{owner}::{name}()"
        return None

    def _segments(self, path: Node | None) -> list[str] | None:
        if path is None:
            return None
        if path.type == "generic_type":  # `Vec::<u8>::new()`
            return [ts.text(path.child_by_field_name("type"))]
        if path.type in ("identifier", "scoped_identifier", "self", "crate", "super"):
            return ts.text(path).split("::")
        return None

    def _receiver(self, node: Node | None) -> str | None:
        """The `base` of a call on `node`: a plain name, `self.field`, or an expression."""
        expr = self._chain(node)
        if expr is None:
            return None
        if "." not in expr and "(" not in expr and "::" not in expr:
            return expr
        if expr.count(".") == 1 and expr.startswith("self.") and "(" not in expr and "?" not in expr:
            return expr
        return "=" + expr

    # --- the walk -------------------------------------------------------------------------

    def _walk(self, root: Node) -> None:
        stack: list[Any] = [root]
        while stack:
            item = stack.pop()
            if item is None:
                continue
            if item is PUSH:
                self.scopes.append({})
                continue
            if item is POP:
                self.scopes.pop()
                continue
            if isinstance(item, tuple):
                item[0](*item[1:])
                continue
            kind = item.type
            if kind in SKIP:
                continue
            if kind == "call_expression":
                self._call(item)
            elif kind == "block":
                stack.append(POP)
                self.scopes.append({})
            elif kind == "let_declaration":
                value = item.child_by_field_name("value")
                stack.append((self._let, item.child_by_field_name("pattern"), item.child_by_field_name("type"), value))
                stack.append(item.child_by_field_name("alternative"))
                stack.append(value)
                continue
            elif kind in ("if_expression", "while_expression"):
                stack += [item.child_by_field_name("alternative"), POP]
                stack += [item.child_by_field_name("consequence") or item.child_by_field_name("body")]
                stack += [item.child_by_field_name("condition"), PUSH]
                continue
            elif kind == "let_condition":
                value = item.child_by_field_name("value")
                stack += [(self._pattern, item.child_by_field_name("pattern"), self._value(value)), value]
                continue
            elif kind == "match_expression":
                self._match(item, stack)
                continue
            elif kind == "for_expression":
                value = item.child_by_field_name("value")
                stack += [POP, item.child_by_field_name("body")]
                stack += [(self._pattern, item.child_by_field_name("pattern"), _peel(self._value(value))), PUSH, value]
                continue
            elif kind == "closure_expression":
                stack += [POP, item.child_by_field_name("body"), (self._closure, item), PUSH]
                continue
            elif kind == "macro_invocation":
                self._macro(item, stack)
                continue
            stack.extend(reversed(item.children))
        # a name used before it was bound is not the one bound later: see `_bind`

    def _let(self, pattern: Node | None, kind: Node | None, value: Node | None) -> None:
        declared = self._type(kind)
        self._pattern(pattern, declared or self._value(value))

    def _match(self, node: Node, stack: list[Any]) -> None:
        value = node.child_by_field_name("value")
        found = self._value(value)
        body = node.child_by_field_name("body")
        arms = [a for a in body.named_children if a.type == "match_arm"] if body is not None else []
        for arm in reversed(arms):
            pattern = arm.child_by_field_name("pattern")
            guard = pattern.child_by_field_name("condition") if pattern is not None else None
            stack += [POP, arm.child_by_field_name("value"), guard, (self._pattern, pattern, found), PUSH]
            if (command := self._command(arm)) is not None:
                self.file.routes.append(command)
                self.file.owners.append("")
        stack.append(value)

    def _command(self, arm: Node) -> tuple[str, str, Call] | None:
        """`Command::Check(args) => check(args)` of a command enum: the entry "command check", run by `check`."""
        pattern = arm.child_by_field_name("pattern")
        found = (
            next(
                (
                    p
                    for p in pattern.named_children
                    if p.type in ("tuple_struct_pattern", "struct_pattern", "scoped_identifier")
                ),
                None,
            )
            if pattern is not None
            else None
        )
        path = found.child_by_field_name("type") if found is not None and found.type != "scoped_identifier" else found
        segments = ts.text(path).split("::") if path is not None else []
        if len(segments) < 2 or not (
            segments[-2] in self.file.commands or segments[-2].endswith(("Command", "Commands"))
        ):
            return None
        call = next((c for c in _calls(arm.child_by_field_name("value")) if c is not None), None)
        if call is None:
            return None
        func = call.child_by_field_name("function")
        made = self._call_of(func, ts.line(call) + self.base) if func is not None else None
        label = "command " + CAMEL.sub("-", segments[-1]).lower()
        named = made is not None and (made.kind == "name" or "::" in (made.base or ""))  # not `shell.generate()`
        return ("command", label, made) if made is not None and named else None

    def _call(self, node: Node) -> None:
        func = node.child_by_field_name("function")
        while func is not None and func.type == "generic_function":
            func = func.child_by_field_name("function")
        args = node.child_by_field_name("arguments")
        if func is None:
            return
        self._path_call(func, ts.line(node) + self.base)
        if func.type == "field_expression" and args is not None:
            method = ts.text(func.child_by_field_name("field"))
            if method == "route":
                self._route(args, node)
            elif method in ("nest", "nest_service"):
                self._mount(args, node)
            elif method in ITEMS or method in PAIRS or method == "fold":
                self._hints(func, method, args)

    def _hints(self, func: Node, method: str, args: Node) -> None:
        """What the closures of `items.iter().map(|x| ..)` are given: an item of what it is called on."""
        item = _peel(self._value(func.child_by_field_name("value")))
        if item is None:
            return
        for closure in args.named_children:
            if closure.type == "closure_expression":
                self.hints[closure.id] = (
                    [None, item] if method == "fold" else [item, item] if method in PAIRS else [item]
                )

    def _macro(self, node: Node, stack: list[Any]) -> None:
        """Calls inside a macro's arguments: its tokens parsed as an expression."""
        name = ts.text(node.child_by_field_name("macro")).rsplit("::", 1)[-1]
        tokens = next((c for c in node.named_children if c.type == "token_tree"), None)
        if tokens is None or name not in KNOWN_MACROS or b"(" not in (tokens.text or b""):
            return
        text = tokens.text or b""
        if name in SELECTS:
            text = text.replace(b"=>", b",")
        tree = _parser().parse(b"fn _(){" + text + b"}")
        if tree.root_node.has_error:
            return
        base = self.base
        inner = base + int(tokens.start_point[0])
        stack += [(setattr, self, "base", base), tree.root_node, (setattr, self, "base", inner)]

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
            if method not in BUILTINS or (recv is not None and (recv in self.types or recv.startswith(("=", "self")))):
                return Call("attr", method, recv, line)
        elif kind == "scoped_identifier":
            name = ts.text(func.child_by_field_name("name"))
            segments = self._segments(func.child_by_field_name("path"))
            if name[:1].isupper() or not segments or not all(segments):
                return None
            if segments == ["self"]:  # `self::f()` is `f()` of this module
                return Call("name", name, None, line)
            return Call("attr", name, self.file.path_key(segments), line)
        return None

    def _module(self, scope: str) -> str:
        self.types[f"${scope}"] = scope
        return f"${scope}"

    # --- routes and entry points ------------------------------------------------------------

    def _prefix(self, node: Node) -> str:
        """The path a route sits under: the `web::scope("/api")` it is chained on, and each
        `.nest("/api", router)` whose router it is written in."""
        prefix = ""
        func = node.child_by_field_name("function")
        while func is not None and func.type == "field_expression":  # `scope("/a").route(..)`
            node = func.child_by_field_name("value") or node
            func = node.child_by_field_name("function") if node.type == "call_expression" else None
            if func is not None and ts.text(func).rsplit("::", 1)[-1] == "scope":
                prefix = (_strings(node.child_by_field_name("arguments") or node) or [""])[0] + prefix
        up = node.parent
        while up is not None and up.type not in ("function_item", "closure_expression"):
            call = up.parent
            if up.type == "arguments" and call is not None and call.type == "call_expression":
                func = call.child_by_field_name("function")
                if (
                    func is not None
                    and func.type == "field_expression"
                    and ts.text(func.child_by_field_name("field"))
                    in (
                        "nest",
                        "nest_service",
                    )
                ):
                    prefix = (_strings(up) or [""])[0] + prefix
            up = up.parent
        return prefix

    def _mount(self, args: Node, node: Node) -> None:
        """`.nest("/admin", admin_routes())`: the routes written in `admin_routes` are under `/admin`."""
        strings = _strings(args)
        router = next((c for c in args.named_children if c.type == "call_expression"), None)
        func = router.child_by_field_name("function") if router is not None else None
        if strings and func is not None and func.type == "identifier":
            self.file.mounts.setdefault(ts.text(func), self._prefix(node) + strings[0])

    def _route(self, args: Node, call_node: Node) -> None:
        """`.route("/x", get(handler))` of axum, and `.route("/x", web::get().to(handler))` of actix."""
        strings = _strings(args)
        if not strings:
            return
        prefix = self._prefix(call_node)
        found = []  # (name, handler, call) of each call in the arguments, the outermost first
        stack = [c for c in args.named_children if c.type != "string_literal"]
        while stack:
            node = stack.pop(0)
            stack[0:0] = node.named_children
            if node.type == "call_expression":
                func = node.child_by_field_name("function")
                if func is not None and func.type == "field_expression":
                    func = func.child_by_field_name("field")
                first = (node.child_by_field_name("arguments") or node).named_children
                handler = _handler(first[0]) if first else None
                found.append((ts.text(func).rsplit("::", 1)[-1].removesuffix("_service"), handler, node))
        verb = next((name for name, _, _ in reversed(found) if name in VERBS), "")
        for name, handler, node in found:
            method = name if name in VERBS else verb if name == "to" else ""
            if method and handler is not None:
                call = self._path_call(handler, ts.line(node) + self.base)
                if call is not None:
                    self.file.routes.append(("route", f"{method.upper()} {prefix}{strings[0]}", call))
                    self.file.owners.append(self.fname if not self.cls and not self.scope else "")

    def _entry(self, name: str, attrs: list[Node], node: Node) -> tuple[str, str] | None:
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


def _handler(node: Node) -> Node | None:
    """The function a route names, also where it is wrapped: `list.layer(..).with_state(..)` is `list`."""
    while node.type in ("call_expression", "field_expression", "generic_function"):
        node = node.child_by_field_name("function" if node.type != "field_expression" else "value") or node
        if node.type == "generic_function":
            node = node.child_by_field_name("function") or node
    return node if node.type in ("identifier", "scoped_identifier") else None


def _find(node: Node, kind: str) -> Iterator[Node]:
    for child in node.named_children:
        if child.type == kind:
            yield child
        else:
            yield from _find(child, kind)


def _calls(node: Node | None) -> Iterator[Node]:
    """The calls under a node, the first written first."""
    stack = [node] if node is not None else []
    while stack:
        item = stack.pop()
        if item.type == "call_expression":
            yield item
        stack.extend(reversed(item.named_children))


def _digest(*nodes: Node) -> str:
    """A hash of the code of some nodes that ignores comments and layout; the text is read, not the tree, for speed."""
    text = " ".join(SOURCE.sub(lambda m: m.group("s") or " ", ts.text(node)) for node in nodes)
    return hashlib.sha1(text.strip().encode()).hexdigest()[:10]


def _root(text: str) -> str:
    """The name an expression starts from."""
    return (text[1:] if text.startswith("=") else text).split(".")[0]


def _mark(name: str) -> str:
    return "~" if name in KEEPS else "?" if name in UNWRAPS else ""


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
    builtins: frozenset[str] = BUILTINS
    exact_types = True

    def is_test(self, path: str) -> bool:
        return any(f"/{d}/" in "/" + path for d in ("tests", "benches"))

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

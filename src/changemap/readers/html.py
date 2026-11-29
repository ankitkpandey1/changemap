"""The reader for HTML pages and Jinja-style templates, on tree-sitter and a few template patterns.

HTML has no functions, so the map shows what a reader of a pull request needs to see:

- `page`: the whole file. It holds the links that sit outside any block, and its digest is that of
  the markup without comments and layout, so any edit to the file shows as a change.
- `{% block x %}` and `{% macro x() %}` (also Django blocks), and `<template id="x">`: one entry each.
- the functions of inline `<script>`s, and the class methods in them.

What the entries call:

- `{% extends %}`, `{% include %}`, `{% import %}`, `{% from ... import %}`: the other template's
  `page` or macro, linked by the linker's own `import` rules (the module is the template's path
  with its extension kept: `blog/post.html` is `blog.post_html`).
- `<script src>`: `Call("module", "static.app")` and a star import of that module, so a handler
  such as `onclick="save()"` finds `save` in it.
- links that stay in the app: `<form action>`, `hx-get`/`hx-post`/..., `<a href="/x">`, and
  `fetch("/x")` become `Call("route", "POST /x")`, the label a route handler's entry carries.

Limits: template tags that build a URL (`url_for`, `{% url %}`), `.hbs`, `.vue` and `.j2` files
(Ansible and config templates use `.j2`), custom elements, and which block a child block replaces.
"""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_right
from functools import cache
from typing import TYPE_CHECKING

from changemap.readers import _treesitter as ts
from changemap.readers._treesitter import leaves
from changemap.readers.base import Call, Func, Record

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

SKIP_DIRS = {
    "test", "tests", "fixtures", "snapshots", "__snapshots__", "testdata", "node_modules", "vendor",
    "third_party", "build", "dist", "htmlcov", "coverage",
}  # fmt: skip
HX = {"hx-get": "GET", "hx-post": "POST", "hx-put": "PUT", "hx-patch": "PATCH", "hx-delete": "DELETE"}
COMMENTS = re.compile(r"<!--.*?-->|\{#.*?#\}", re.S)
TAG = re.compile(r"\{%-?\s*(\w+)\s*(.*?)-?%\}", re.S)
EXPR = re.compile(r"\{\{-?(.*?)-?\}\}", re.S)
STRING = re.compile(r"""["']([^"']+)["']""")
METHOD_CALL = re.compile(r"(\w+)\.(\w+)\s*\(")
PLAIN_CALL = re.compile(r"(?<![\w.])(\w+)\s*\(")
STRUCTURAL = {"block", "endblock", "macro", "endmacro", "extends", "include", "import", "from"}


@cache
def _parsers() -> tuple[Parser, Parser]:
    return ts.parser("HTML", "tree_sitter_html"), ts.parser("HTML", "tree_sitter_javascript")


def _norm(text: str) -> str:
    """The markup without comments, and with each run of blanks one space."""
    return re.sub(r"\s*([<>])\s*", r"\1", " ".join(COMMENTS.sub(" ", text).split()))


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


SCRIPTS = ("js", "mjs", "cjs", "jsx", "ts", "mts", "cts", "tsx")  # what a `<script src>` may load


def _module(path: str) -> str:
    """'blog/post.html' is 'blog.post_html'; a script's 'static/app.js' is 'static.app'."""
    *folders, name = path.split("/")
    stem, dot, ext = name.rpartition(".")
    name = stem if dot and ext.lower() in SCRIPTS else name.replace(".", "_")
    return ".".join(p.replace(".", "_") for p in [*folders, name] if p not in ("", ".", ".."))


class _Page:
    """One file: the entries with their line ranges, and the calls with the line they are on."""

    def __init__(self, source: bytes):
        self.src = source
        self.text = source.decode("utf-8", "replace")
        self.masked = COMMENTS.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), self.text)
        self.newlines = [i for i, ch in enumerate(self.text) if ch == "\n"]
        self.lines = self.text.count("\n") + 1
        self.items: list[tuple[str, int, int, str]] = []  # qual, start, end, digest
        self.events: list[tuple[int, Call, str | None]] = []  # line, call, owner when not found by line
        self.imports: dict[str, str] = {}

    def line_of(self, offset: int) -> int:
        return bisect_right(self.newlines, offset - 1) + 1

    def link(self, path: str, line: int) -> None:
        """A call to the `page` of another template."""
        self.imports[path] = _module(path) + ":"
        self.events.append((line, Call("attr", "page", path, line), None))

    # ---- Jinja and Django tags

    def templates(self) -> None:
        open_tags: list[tuple[str, str, int]] = []  # kind, name, line
        for m in TAG.finditer(self.masked):
            word, args, line = m.group(1), m.group(2), self.line_of(m.start())
            string = STRING.search(args)
            if word in ("block", "macro"):
                named = re.match(r"\w+", args)
                name = named.group() if named else ""
                open_tags.append((word, name, line))
                parent = next((t for t in reversed(open_tags[:-1]) if t[1]), None)
                if word == "block" and name and parent:
                    self.events.append((line, Call("name", name, None, line), parent[1]))
            elif word in ("endblock", "endmacro"):
                kind = word[3:]
                for i in range(len(open_tags) - 1, -1, -1):
                    if open_tags[i][0] == kind:
                        _, name, start = open_tags.pop(i)
                        self._item(name, start, line)
                        break
            elif word in ("extends", "include") and string:
                self.link(string.group(1), line)
            elif word == "import" and string:
                alias = re.search(r"\bas\s+(\w+)", args)
                self.imports[alias.group(1) if alias else string.group(1)] = _module(string.group(1)) + ":"
            elif word == "from" and string:
                module = _module(string.group(1))
                for part in args.split(" import ", 1)[-1].split(","):
                    names = part.split()
                    if names:
                        self.imports[names[-1]] = f"{module}:{names[0]}"
            if word not in STRUCTURAL:
                self._expression(args, line)
        for _, name, start in open_tags:
            self._item(name, start, self.lines)
        for m in EXPR.finditer(self.masked):
            self._expression(m.group(1), self.line_of(m.start()))

    def _item(self, name: str, start: int, end: int) -> None:
        if name:
            digest = _sha(_norm("\n".join(self.text.split("\n")[start - 1 : end])))
            self.items.append((name, start, end, digest))

    def _expression(self, code: str, line: int) -> None:
        for base, name in METHOD_CALL.findall(code):
            self.events.append((line, Call("attr", name, base, line), None))
        for name in PLAIN_CALL.findall(code):
            self.events.append((line, Call("name", name, None, line), None))

    # ---- the markup

    def markup(self, root: Node) -> None:
        stack = [root]
        while stack:
            node = stack.pop()
            if node.type in ("start_tag", "self_closing_tag"):
                self._tag(node)
            elif node.type == "script_element":
                self._script(node)
            stack.extend(reversed(node.children))

    def _text(self, node: Node) -> str:
        return self.src[node.start_byte : node.end_byte].decode("utf-8", "replace")

    def _attributes(self, tag: Node) -> dict[str, tuple[str, int]]:
        found = {}
        for attr in tag.children:
            if attr.type != "attribute" or not attr.children:
                continue
            value = next((c for c in attr.children if c.type in ("quoted_attribute_value", "attribute_value")), None)
            text = self._text(value).strip("\"'") if value is not None else ""
            found[self._text(attr.children[0]).lower()] = (text, attr.start_point.row + 1)
        return found

    def _tag(self, tag: Node) -> None:
        name = tag.children[1] if len(tag.children) > 1 else None
        attrs = self._attributes(tag)
        tag_name = self._text(name).lower() if name is not None else ""
        end = tag.parent.end_point.row + 1 if tag.parent else tag.end_point.row + 1
        if tag_name == "template" and attrs.get("id", ("", 0))[0]:
            line = tag.start_point.row + 1
            digest = _sha(_norm("\n".join(self.text.split("\n")[line - 1 : end])))
            self.items.append(("template " + attrs["id"][0], line, end, digest))
        for key, (value, line) in attrs.items():
            if key.startswith("on") and value:
                self._javascript(value.encode(), line - 1, 0)
            elif key in HX:
                self._route(HX[key], value, line)
            elif key == "action" and tag_name == "form":
                self._route(attrs.get("method", ("get", 0))[0].upper(), value, line)
            elif key == "href" and tag_name == "a":
                self._route("GET", value, line)

    def _route(self, method: str, path: str, line: int) -> None:
        path = re.split(r"[?#]", path)[0]
        if path.startswith("/") and not path.startswith("//") and "{" not in path and "." not in path.split("/")[-1]:
            self.events.append((line, Call("route", f"{method} {path}", None, line), None))

    def _script(self, node: Node) -> None:
        start = next((c for c in node.children if c.type == "start_tag"), None)
        src = self._attributes(start).get("src") if start is not None else None
        if src and not re.match(r"([a-z]+:|//)", src[0]):
            module = _module(re.split(r"[?#]", src[0])[0])
            self.imports["*" + module] = module + ":*"
            self.events.append((src[1], Call("module", module, None, src[1]), None))
        body = next((c for c in node.children if c.type == "raw_text"), None)
        if body is not None:
            self._javascript(self.src[body.start_byte : body.end_byte], body.start_point.row, 1)

    def _javascript(self, code: bytes, row: int, defs: int) -> None:
        """The calls in some JavaScript, and (for a script element) its functions."""
        root = _parsers()[1].parse(code).root_node
        stack = [root]
        while stack:
            node = stack.pop()
            kind = node.type
            line = row + node.start_point.row + 1
            if defs and node.parent is not None and node.parent.type == "program":
                self._definitions(node, row, code)
            if kind == "call_expression":
                self._js_call(node, code, line)
            elif kind == "new_expression" and (c := node.child_by_field_name("constructor")) is not None:
                self.events.append((line, Call("name", code[c.start_byte : c.end_byte].decode(), None, line), None))
            stack.extend(reversed(node.children))

    def _js_call(self, node: Node, code: bytes, line: int) -> None:
        fn, args = node.child_by_field_name("function"), node.child_by_field_name("arguments")
        if fn is None:
            return

        def text(n: Node) -> str:
            return code[n.start_byte : n.end_byte].decode("utf-8", "replace")

        if fn.type == "identifier":
            self.events.append((line, Call("name", text(fn), None, line), None))
            first = args.named_children[0] if args and args.named_children else None
            if text(fn) == "fetch" and first is not None and first.type == "string":
                method = re.search(r"method\s*:\s*['\"](\w+)", text(args) if args else "")
                self._route(method.group(1).upper() if method else "GET", text(first).strip("\"'`"), line)
        elif fn.type == "member_expression":
            obj, prop = fn.child_by_field_name("object"), fn.child_by_field_name("property")
            if prop is not None:
                base = "self" if obj is not None and obj.type == "this" else None
                if obj is not None and obj.type == "identifier":
                    base = text(obj)
                self.events.append((line, Call("attr", text(prop), base, line), None))

    def _definitions(self, node: Node, row: int, code: bytes) -> None:
        """The functions and class methods a top-level statement of an inline script defines."""
        found: list[tuple[str, Node]] = []

        def name_of(n: Node | None) -> str:
            return code[n.start_byte : n.end_byte].decode("utf-8", "replace") if n is not None else ""

        if node.type in ("function_declaration", "generator_function_declaration"):
            found.append((name_of(node.child_by_field_name("name")), node))
        elif node.type in ("lexical_declaration", "variable_declaration"):
            for d in node.named_children:
                value = d.child_by_field_name("value")
                if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                    found.append((name_of(d.child_by_field_name("name")), node))
        elif node.type == "class_declaration":
            body = node.child_by_field_name("body")
            for m in body.named_children if body is not None else []:
                if m.type == "method_definition":
                    found.append(
                        (f"{name_of(node.child_by_field_name('name'))}.{name_of(m.child_by_field_name('name'))}", m)
                    )
        for name, item in found:
            digest = _sha(
                "\0".join(code[leaf.start_byte : leaf.end_byte].decode("utf-8", "replace") for leaf in leaves(item))
            )
            self.items.append((name, row + item.start_point.row + 1, row + item.end_point.row + 1, digest))

    # ---- the record

    def funcs(self) -> list[Func]:
        whole = ("page", 1, self.lines, _sha(_norm(self.text)))
        items = [whole, *self.items]
        calls: dict[int, list[Call]] = {i: [] for i in range(len(items))}
        for line, call, owner in sorted(self.events, key=lambda e: e[0]):
            inside = [i for i, (qual, a, b, _) in enumerate(items) if (qual == owner if owner else a <= line <= b)]
            if inside:
                best = inside[0] if owner else min(inside, key=lambda i: items[i][2] - items[i][1])
                calls[best].append(call)
        out = []
        for i, (qual, start, end, digest) in enumerate(items):
            cls = qual.rpartition(".")[0] or None
            out.append(Func(qual, cls, start, digest, "", start, end, None, _unique(calls[i]), {}))
        return out


def _unique(calls: list[Call]) -> list[Call]:
    return list(dict.fromkeys(calls))


def parse_source(source: bytes) -> Record | None:
    """The record of an HTML file or template; None only if it is too large."""
    try:
        page = _Page(source)
        page.templates()
        page.markup(_parsers()[0].parse(source).root_node)
        return Record(page.imports, page.funcs(), [], {})
    except RecursionError:
        return None


class HtmlReader:
    """Reads `.html`, `.htm` and Jinja-style templates. A module keeps its extension: `a.html` is `a_html`."""

    language = "HTML"
    extensions: tuple[str, ...] = (".html", ".htm", ".jinja", ".jinja2", ".njk")
    builtins: frozenset[str] = frozenset()
    exact_types = False
    named_receivers = True

    def is_test(self, path: str) -> bool:
        *folders, name = path.split("/")
        return any(f in SKIP_DIRS for f in folders) or ".min." in name or name.startswith("test_")

    def module_name(self, path: str) -> str:
        return _module(path)

    def is_package(self, path: str) -> bool:
        return False

    def parse(self, source: bytes) -> Record | None:
        return parse_source(source)

    def finish(self, path: str, record: Record) -> Record:
        return record

    def same_but_docs(self, a: str, b: str) -> bool:
        return _norm(a) == _norm(b)

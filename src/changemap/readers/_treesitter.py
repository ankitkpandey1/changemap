"""What the readers that sit on tree-sitter share: loading a grammar, hashing a tree, reading text."""

from __future__ import annotations

import hashlib
import importlib
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from changemap.errors import ChangemapError
from changemap.readers.base import Func

if TYPE_CHECKING:
    from tree_sitter import Node, Parser


def parser(language: str, package: str, entry: str = "language") -> Parser:
    """A parser for a grammar. The packages are imported here, on the first file of that language, so a
    missing wheel stops only the reading of that language."""
    try:
        from tree_sitter import Language, Parser

        return Parser(Language(getattr(importlib.import_module(package), entry)()))
    except (ImportError, AttributeError, ValueError) as problem:
        raise ChangemapError(
            f"Reading {language} needs the {package.replace('_', '-')} package: pip install --upgrade changemap."
        ) from problem


def text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text else ""


def flat(node: Node | None) -> str:
    """The node's text with each run of blanks one space."""
    return " ".join(text(node).split())


def line(node: Node) -> int:
    return int(node.start_point[0]) + 1


def leaves(node: Node) -> Iterator[Node]:
    """The tokens of a tree in order, comments left out."""
    stack = [node]
    while stack:
        item = stack.pop()
        if "comment" in item.type:
            continue
        if item.child_count:
            stack.extend(reversed(item.children))
        else:
            yield item


def digest(*nodes: Node, layout: frozenset[str] = frozenset()) -> str:
    """A hash of the syntax trees that ignores comments, whitespace and the `layout` tokens."""
    hasher = hashlib.sha1()
    for node in nodes:
        cursor = node.walk()
        done = False
        while not done:
            current = cursor.node
            skip = current is None or "comment" in current.type or (not current.is_named and current.type in layout)
            if current is not None and not skip:
                hasher.update(current.type.encode() + b"\0")
                if current.child_count == 0:
                    hasher.update((current.text or b"") + b"\0")
            if not skip and cursor.goto_first_child():
                continue
            while not cursor.goto_next_sibling():
                if not cursor.goto_parent():
                    done = True
                    break
    return hasher.hexdigest()[:10]


def merge(funcs: Iterable[Func]) -> list[Func]:
    """One function per name: overloads and same-named methods are read as one."""
    merged: dict[str, Func] = {}
    for func in funcs:
        old = merged.get(func.qual)
        if old is None:
            merged[func.qual] = func
            continue
        merged[func.qual] = old._replace(
            digest=hashlib.sha1((old.digest + func.digest).encode()).hexdigest()[:10],
            sig=" | ".join(dict.fromkeys([*old.sig.split(" | "), func.sig])),
            shown=" | ".join(dict.fromkeys(s for s in (old.shown, func.shown) if s)),
            start=min(old.start, func.start),
            end=max(old.end, func.end),
            entry=old.entry or func.entry,
            ctor=old.ctor or func.ctor,
            returns=old.returns if old.returns == func.returns else "",  # overloads that differ: unknown
            calls=old.calls + func.calls,
            types={**old.types, **func.types},
        )
    return list(merged.values())

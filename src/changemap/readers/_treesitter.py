"""What the readers that sit on tree-sitter share: loading a grammar, hashing a tree, reading text."""

from __future__ import annotations

import hashlib
import importlib
import time
from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from changemap.errors import ChangemapError
from changemap.readers.base import Func

if TYPE_CHECKING:
    from tree_sitter import Node, Parser

_deadline = 0.0  # time.monotonic() after which a parse gives up; 0 means no limit
BUDGET = 3_000_000  # syntax nodes one file may have hashed (the largest real file measured needs 120,000)
_work = 0  # nodes hashed since `limit` was last called


class TooSlow(BaseException):  # not an Exception: a reader's `except Exception` must not swallow it
    """A file took longer than the time it was given. A last resort: it depends on the machine."""


class TooComplex(BaseException):
    """A file has more syntax nodes than BUDGET. The same on every machine, unlike a time limit."""


def limit(seconds: float | None) -> None:
    """From now on, a parse that runs longer than `seconds` raises TooSlow. None lifts the limit."""
    global _deadline, _work
    _deadline = time.monotonic() + seconds if seconds else 0.0
    _work = 0


def _expired() -> bool:
    return _deadline != 0.0 and time.monotonic() > _deadline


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
    global _work
    parts: list[bytes] = []
    add = parts.append
    stack = list(reversed(nodes))
    seen = 0
    while stack:
        node = stack.pop()
        seen += 1
        kind = node.type
        if "comment" in kind or (kind in layout and not node.is_named):
            continue
        add(kind.encode())
        kids = node.children
        if kids:
            stack.extend(reversed(kids))
        else:
            add(node.text or b"")
        if not seen & 0xFFF:
            if _work + seen > BUDGET:
                raise TooComplex
            if _expired():
                raise TooSlow
    _work += seen
    if _work > BUDGET:
        raise TooComplex
    return hashlib.sha1(b"\0".join(parts)).hexdigest()[:10]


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
            calls=old.calls + func.calls,
            types={**old.types, **func.types},
        )
    return list(merged.values())

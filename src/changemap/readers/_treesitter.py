"""What the readers that sit on tree-sitter share: loading a grammar, hashing a tree, reading text."""

from __future__ import annotations

import hashlib
import importlib
import threading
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


_memo = threading.local()  # the hashes of the subtrees of the tree last hashed: (its root, layout, id -> hash)


def digest(*nodes: Node, layout: frozenset[str] = frozenset()) -> str:
    """A hash of the syntax trees that ignores comments, whitespace and the `layout` tokens.

    The hash of a subtree is made once, from the hashes of its children, and kept while nodes of the same tree
    are hashed, so a function inside a function is not hashed again for each one that holds it."""
    root = nodes[0]
    while root.parent is not None:
        root = root.parent
    kept = getattr(_memo, "kept", None)
    if kept is None or kept[0] != root or kept[1] != layout:  # holding the root keeps its tree, and so its ids, alive
        kept = _memo.kept = (root, layout, {})
    hashes: dict[int, bytes] = kept[2]
    hasher = hashlib.sha1()
    for node in nodes:
        hasher.update(_subtree(node, layout, hashes))
    return hasher.hexdigest()[:10]


_tags: dict[str, tuple[bytes, bool]] = {}  # node type -> its bytes and whether it is a comment


def _subtree(node: Node, layout: frozenset[str], hashes: dict[int, bytes]) -> bytes:
    """What stands for one subtree: its tokens in order, or their hash once they are more than a hash is long.
    Parts that were already made are found in `hashes`."""
    global _work
    tags = _tags
    if (found := hashes.get(node.id)) is not None:
        return found
    seen = 0
    cursor = node.walk()
    open_: list[
        tuple[int, list[bytes]]
    ] = []  # the nodes above the cursor: their ids and what stands for the parts so far
    while True:
        current = cursor.node
        assert current is not None
        done = hashes.get(current.id)
        if done is None:
            seen += 1
            if not seen & 0xFFF:
                _work += 4096
                if _work > BUDGET:
                    raise TooComplex
                if _expired():
                    raise TooSlow
            kind = current.type
            tag = tags.get(kind)
            if tag is None:
                tag = tags[kind] = kind.encode() + b"\0", "comment" in kind
            if tag[1] or (not current.is_named and kind in layout):
                done = b""
            elif current.child_count == 0:
                done = tag[0] + (current.text or b"") + b"\0"
            elif cursor.goto_first_child():
                open_.append((current.id, [tag[0]]))
                continue
            else:
                done = tag[0]
        while True:  # `done` stands for the node the cursor is on: give it to the parent, move on
            if not open_:
                _work += seen & 0xFFF
                if _work > BUDGET:
                    raise TooComplex
                return done
            open_[-1][1].append(done)
            if cursor.goto_next_sibling():
                break
            cursor.goto_parent()
            parent_id, parts = open_.pop()
            done = b"".join(parts)
            if len(done) > 40 or not open_:
                done = hashes[parent_id] = hashlib.sha1(done).digest()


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
            ret=old.ret if old.ret == func.ret else None,
            local=old.local and func.local,
            calls=old.calls + func.calls,
            types={**old.types, **func.types},
        )
    return list(merged.values())

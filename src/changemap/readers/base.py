"""What every language reader produces, and what the rest of the program reads.

Call resolution, the delta, flows and the page data work only on these records, so they know
nothing about any one language. To add a language, write a class with the methods of `Reader`
and register it in `changemap/readers/__init__.py`.
"""

from __future__ import annotations

import json
from typing import Any, NamedTuple, Protocol


class Call(NamedTuple):
    kind: str  # "name" for f(), "attr" for x.f()
    name: str
    base: str | None  # the plain name `x` in x.f(), if the receiver is one
    line: int


class Func(NamedTuple):
    qual: str  # "Class.method" or "function", without the module
    cls: str | None  # the class it sits in, with its parents: "Outer.Inner"
    line: int
    digest: str  # hash of the syntax tree, so comments and layout do not count
    sig: str
    start: int  # first line, decorators included
    end: int
    entry: tuple[str, str] | None  # ("route" | "task" | "event", label)
    calls: list[Call]
    types: dict[str, str]  # local name -> class name, where the code says so


class Record(NamedTuple):
    imports: dict[str, str]  # local name -> "module:name" ("module:" for `import module`)
    funcs: list[Func]
    emits: list[tuple[str, str, int]]  # (function qual, event name, line)
    consts: dict[str, str]  # NAME = literal, shortened


class Reader(Protocol):
    """One language. `parse` must depend only on the bytes it is given."""

    language: str  # shown to people, e.g. "Python"
    extensions: tuple[str, ...]  # e.g. (".py",)

    def is_test(self, path: str) -> bool:
        """Test files are left out of the map."""

    def module_name(self, path: str) -> str:
        """A dotted name for the file, as code in the project would import or name it."""

    def is_package(self, path: str) -> bool:
        """True for a file that stands for its folder (Python's `__init__.py`)."""

    def parse(self, source: bytes) -> Record | None:
        """The file's definitions, calls and imports; None if the file cannot be read."""

    def same_but_docs(self, a: str, b: str) -> bool:
        """True when two versions of a function differ only in comments and documentation."""


def dump(record: Record | None) -> str:
    """The record as JSON text, for the cache."""
    return json.dumps(record, separators=(",", ":"))


def load(text: str) -> Record | None:
    """The record dump() wrote."""
    raw = json.loads(text)
    if raw is None:
        return None
    imports, funcs, emits, consts = raw
    return Record(imports, [_func(row) for row in funcs], [(e[0], e[1], e[2]) for e in emits], consts)


def _func(row: list[Any]) -> Func:
    entry = (row[7][0], row[7][1]) if row[7] else None
    return Func(row[0], row[1], row[2], row[3], row[4], row[5], row[6], entry, [Call(*c) for c in row[8]], row[9])

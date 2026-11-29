"""Language readers, found by file extension."""

from __future__ import annotations

from collections.abc import Iterable

from changemap.readers.base import Reader, Record
from changemap.readers.cpp import CppReader
from changemap.readers.html import HtmlReader
from changemap.readers.java import JavaReader
from changemap.readers.python import PythonReader, scripts
from changemap.readers.rust import RustReader
from changemap.readers.typescript import TypeScriptReader

# In this order a name two files share goes to the first: see `module_names`.
READERS: list[Reader] = [PythonReader(), TypeScriptReader(), CppReader(), JavaReader(), RustReader(), HtmlReader()]


MANIFEST = "pyproject.toml"  # at the root of the repository; it names commands


def commands(text: str) -> list[tuple[str, str, str]]:
    """The commands the manifest names, as (label, module, function)."""
    return scripts(text)


def for_path(path: str) -> Reader | None:
    """The reader for this file, or None if changemap does not read its language."""
    for reader in READERS:
        if path.endswith(reader.extensions):
            return reader
    return None


MAX_BYTES = 2_000_000
MAX_LINE = 2_000  # a longer line means a minified, bundled or generated file


def looks_generated(source: bytes) -> bool:
    """True for a file nobody wrote by hand: too big, or with a line too long to be code. It is not read."""
    return len(source) > MAX_BYTES or any(len(row) > MAX_LINE for row in source.split(b"\n"))


def source_paths(files: dict[str, str]) -> list[str]:
    """The files of a commit that some reader reads, tests left out."""
    found = []
    for path in files:
        reader = for_path(path)
        if reader and not reader.is_test(path):
            found.append(path)
    return found


def is_test(path: str) -> bool:
    reader = for_path(path)
    return reader is None or reader.is_test(path)


def module_name(path: str) -> str:
    reader = for_path(path)
    return reader.module_name(path) if reader else path


def module_names(paths: Iterable[str]) -> dict[str, str]:
    """The module name of each path. Where two paths of one commit have the same name (`a.py` and `a.ts`,
    `a.js` and `a.ts`), the first reader's file, then the first path, keeps it; the other is named
    with its extension: `a_ts`."""
    names: dict[str, str] = {}
    taken: set[str] = set()
    for path in sorted(paths, key=lambda p: (READERS.index(r) if (r := for_path(p)) else len(READERS), p)):
        name = module_name(path)
        while name in taken:
            name += "_" + path.rpartition(".")[2]
        taken.add(name)
        names[path] = name
    return names


def finish(path: str, record: Record) -> Record:
    """The record with what only the file's path can tell."""
    reader = for_path(path)
    return reader.finish(path, record) if reader else record


def is_package(path: str) -> bool:
    reader = for_path(path)
    return bool(reader and reader.is_package(path))


def same_but_docs(path: str, a: str | None, b: str | None) -> bool:
    """True when two versions of a function in this file differ only in comments and documentation."""
    reader = for_path(path)
    return bool(reader and a and b and reader.same_but_docs(a, b))


def languages() -> str:
    """The languages read, for sentences: "Python, Rust and HTML"."""
    names = [r.language for r in READERS]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)

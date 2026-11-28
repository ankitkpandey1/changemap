"""Language readers, found by file extension."""

from __future__ import annotations

from changemap.readers.base import Reader
from changemap.readers.python import PythonReader

READERS: list[Reader] = [PythonReader()]


def for_path(path: str) -> Reader | None:
    """The reader for this file, or None if changemap does not read its language."""
    for reader in READERS:
        if path.endswith(reader.extensions):
            return reader
    return None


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


def is_package(path: str) -> bool:
    reader = for_path(path)
    return bool(reader and reader.is_package(path))


def same_but_docs(path: str, a: str | None, b: str | None) -> bool:
    """True when two versions of a function in this file differ only in comments and documentation."""
    reader = for_path(path)
    return bool(reader and a and b and reader.same_but_docs(a, b))


def languages() -> str:
    """The languages read, for sentences: "Python" or "Python and Rust"."""
    return " and ".join(r.language for r in READERS)

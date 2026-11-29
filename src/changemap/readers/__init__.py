"""Language readers, found by file extension."""

from __future__ import annotations

import functools
import hashlib
import importlib.metadata
import re
import sys
from collections.abc import Iterable
from pathlib import Path

from changemap import __version__
from changemap.readers import _skip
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


def skip_reason(path: str, source: bytes | None = None) -> str | None:
    """Why this file is not read (see `_skip`), or None. Without `source`, only its name is judged."""
    return _skip.of_path(path) or (_skip.of_content(source) if source is not None else None)


def stamp(path: str) -> str:
    """What the parsed form of this file depends on: the changemap and Python versions, the reader's own
    code, the code every reader shares, and the grammar packages the reader names. A parsed file kept
    under another stamp is parsed again, so a changed reader invalidates only its own language."""
    reader = for_path(path)
    return _stamp(type(reader).__module__) if reader else ""


@functools.cache
def _stamp(module: str) -> str:
    here = Path(__file__).parent
    shared = [p.name for p in here.glob("_*.py") if p.name != "__init__.py"]
    hasher = hashlib.sha1(f"{__version__}|{sys.version_info[:2]}".encode(), usedforsecurity=False)
    grammars = {"tree_sitter"}
    for name in sorted({module.rpartition(".")[2] + ".py", "base.py", *shared}):
        try:
            code = (here / name).read_bytes()
        except OSError:
            code = b""
        hasher.update(name.encode() + code)
        grammars.update(m.decode() for m in re.findall(rb"tree_sitter_\w+", code))
    for grammar in sorted(grammars):
        try:
            hasher.update(importlib.metadata.version(grammar.replace("_", "-")).encode())
        except importlib.metadata.PackageNotFoundError:
            continue
    return hasher.hexdigest()[:16]


def globs() -> list[str]:
    """A path pattern for each file ending some reader reads, for `git grep`."""
    return [f"*{ending}" for reader in READERS for ending in reader.extensions]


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
    with its extension: `a_ts`. A folder's own file (`a/index.js` next to `a.js`) is `a.index`."""
    names: dict[str, str] = {}
    taken: set[str] = set()
    for path in sorted(paths, key=lambda p: (READERS.index(r) if (r := for_path(p)) else len(READERS), p)):
        name = module_name(path)
        if name in taken and is_package(path):
            name += "." + path.rpartition("/")[2].rpartition(".")[0]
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

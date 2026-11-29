"""Which files of a very large repository are read and linked.

A full link costs memory in proportion to the files (about 2 GB at 14,000 C files, which include a lot).
Above `FILES` source files only the files that can matter are read, found by walking outwards from the
change: the callers of the changed code, and their callers, up to the entry points; the files the changed
code calls; and the files that all of these include or import. A file is found by the names it contains
(`git grep` on a local repository), or, where files cannot be searched, by sitting in the same folder.

The walk over-includes (a name is matched without asking which file it means) and stops at `CAP` files.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from changemap import parallel
from changemap.readers.base import Record

FILES = int(os.environ.get("CHANGEMAP_SCOPE_FILES", "15000"))  # source files above which only some are read
CAP = 5_000  # the most files read; a wider change is cut short and says so
STEP = 1_250  # the most files one step of the walk adds, so that no step uses up the others' room
HOPS = 8  # steps from the changed code out to its callers' callers

Find = Callable[[set[str], set[str]], set[str]]  # (names, the blobs the walk is at) -> blobs that have a name


@dataclass(frozen=True)
class Scope:
    """What was read, for the page to say."""

    files: int  # source files of the two commits, each blob once
    linked: int  # of them, the files that were read and linked
    capped: bool  # True when CAP cut the walk short
    by_name: bool  # False when files were found by folder alone
    plain: bool = False  # True when git had no Perl patterns and the plain ones searched

    @property
    def said(self) -> str:
        found = (
            "the files that call the changed code, and their callers up to the entry points, and the files it calls"
            if self.by_name
            else "the files in the same folders as the changed files (this server cannot search inside files)"
        )
        text = (
            f"This repository is large, so only {self.linked:,} of its {self.files:,} files were read: the changed"
            f" files, {found}, and the files these include or import."
        )
        if self.plain:
            text += " This git cannot search with Perl patterns, so the plain ones were used."
        if self.capped:
            text += f" The change reaches more files than the limit of {CAP:,}, so the farthest are left out."
        return text


def moved_names(pairs: Iterable[tuple[Record | None, Record | None]]) -> set[str]:
    """The names of the functions that are new, gone or different in these (before, now) pairs of files."""
    names: set[str] = set()
    for before, now in pairs:
        old = {f.qual: f for f in before.funcs} if before else {}
        new = {f.qual: f for f in now.funcs} if now else {}
        for qual in old.keys() | new.keys():
            was, is_ = old.get(qual), new.get(qual)
            if was is None or is_ is None or was.digest != is_.digest:
                names |= parallel.func_names(is_ or was)  # type: ignore[arg-type]
    return names


def walk(
    changed: set[str],
    records: Mapping[str, Record],
    read: Callable[[set[str]], None],
    find: Find,
    pairs: Callable[[], Iterable[tuple[Record | None, Record | None]]],
    includes: Callable[[set[str]], set[str]],
    order: Callable[[set[str], set[str]], list[str]],
) -> tuple[set[str], bool]:
    """The blobs to link, and whether CAP cut the walk short.

    `read(blobs)` makes their records (with calls) appear in `records`; `find` gives the blobs that contain
    any of some names; `pairs` the (before, now) records of the changed files; `includes` the blobs the given
    ones include or import; `order(found, at)` sorts blobs, nearest to the blobs `at` first (names often
    match files far away that cannot be meant).
    """
    read(changed)
    inside, capped = set(changed), False

    def add(found: set[str], at: set[str], most: int = STEP) -> set[str]:
        nonlocal capped
        new = found - inside
        take = set(order(new, at)[: min(most, max(CAP - len(inside), 0))])
        capped |= len(new) > len(take)
        read(take)
        inside.update(take)
        return take

    moved = moved_names(pairs())
    called = {  # what the changed functions call, apart from what the files read so far define
        c.name
        for b in changed & records.keys()
        for f in records[b].funcs
        if parallel.func_names(f) & moved
        for c in f.calls
        if c.kind in ("name", "attr")
    }
    called -= {n for b in inside & records.keys() for n in parallel.names_defined(records[b])}
    names, frontier = moved, set(changed)
    for step in range(HOPS):  # who calls the changed code, who calls them, and so on; first also what it calls
        found = find(names | called if step == 0 else names, frontier)
        frontier = add(found, frontier, 2 * STEP if step == 0 else STEP)
        if not frontier:
            break
        names = {
            name
            for blob in frontier & records.keys()
            for func in records[blob].funcs
            if any(call.name in names for call in func.calls)
            for name in parallel.func_names(func)
        }
    for _ in range(2):  # what all of these include or import, and what that includes
        if not add(includes(inside), changed):
            break
    return inside, capped


def imports(record: Record, stars: bool) -> set[str]:
    """The modules a file imports, as it writes them (and with the name, for `from pkg import mod`). With
    `stars`, also the ones a star import names (and Java's own package, `#include`s)."""
    keys: set[str] = set()
    for value in record.imports.values():
        module, _, name = value.rpartition(":")
        if name == "*" and not stars:
            continue
        keys.add(module)
        keys.add(f"{module}.{name}")
    return keys

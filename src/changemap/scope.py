"""Which files of a very large repository are linked.

Linking costs time and memory in proportion to the number of calls, and a map only draws the modules that
changed and the code next to them. Above `FILES` source files the linker is given the calls of only those
files that can matter, found from what every file says about itself (the names it defines and the names it
calls), which the cache keeps: the changed files; the files that call a name a changed file defines, and
their callers; the files that define a name a changed file calls. Every other file is still known to the
linker by its definitions, so a name that two files offer is as ambiguous as in a full run.

The choice over-includes (a name is matched without asking which file it means) and never reads a file.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from changemap import parallel
from changemap.readers.base import Record

FILES = 1_000  # source files (both commits together, tests left out) above which the choice is made
LIMIT = 3_000  # the most files linked; the rest of a very wide change is left out and said so
BACK = 1  # steps from a changed file to its callers, and their callers


@dataclass(frozen=True)
class Scope:
    """What was linked, for the page to say."""

    files: int  # source files of the two commits, each blob once
    linked: int  # of them, the files whose calls were linked
    capped: bool  # True when LIMIT cut the choice short

    @property
    def said(self) -> str:
        left = self.files - self.linked
        text = (
            f"This repository is large, so only the {self.linked:,} files that can affect the change were linked:"
            f" the changed files, the files that call them or are called by them. {left:,} others were not read."
        )
        if self.capped:
            text += " The change reaches more files than that, so the farthest callers are left out."
        return text

    def data(self) -> dict[str, object]:
        return {"files": self.files, "linked": self.linked, "capped": self.capped, "said": self.said}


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


def pick(
    changed: set[str],
    moved: set[str],
    records: Mapping[str, Record],
    used: Mapping[str, str],
    module_of: Mapping[str, str],
) -> tuple[set[str], bool]:
    """The blobs to link: the blobs that changed, and the blobs next to them.

    `records` holds the definitions of every blob, `used` the names each calls, `module_of` the module name
    of each blob (from one of its paths), `moved` the names of the functions that changed. A file next to a
    changed one calls a name that moved, or is called by it, and the linker could tell which file it means:
    the files see each other through an import, or the name has one definition in the whole project. The
    callers' own callers are looked for through plain imports only.
    """
    defined = {blob: parallel.names_defined(record) for blob, record in records.items()}
    inside = set(changed)
    capped = False
    callers = changed
    wanted = moved
    for hop in range(BACK):
        ends = _ends(module_of[b] for b in callers)
        alone = _alone(wanted, defined)
        found = set()
        for blob, text in used.items():
            if blob in inside:
                continue
            names = text.split("\n")
            if parallel.LATER in names or (
                (hit := wanted.intersection(names)) and (hit & alone or _imports(records[blob], hop == 0) & ends)
            ):
                found.add(blob)
        callers, over = _take(found, inside)
        capped |= over
        inside |= callers
        wanted = set().union(*(defined[b] for b in callers))
    calls = set().union(*(used[b].split("\n") for b in changed))
    keys = set().union(*(_imports(records[b], True) for b in changed))
    alone = _alone(calls, defined)
    found = {
        blob
        for blob, names in defined.items()
        if blob not in inside and (hit := calls & names) and (hit & alone or keys & _ends([module_of[blob]]))
    }
    more, over = _take(found, inside)
    return inside | more, capped or over


def _take(found: set[str], inside: set[str]) -> tuple[set[str], bool]:
    """The first of `found` that fit under LIMIT, in blob order so that a run is the same every time."""
    room = max(LIMIT - len(inside), 0)
    return set(sorted(found)[:room]), len(found) > room


def _alone(wanted: set[str], defined: Mapping[str, frozenset[str]]) -> set[str]:
    """The names of `wanted` that only one file of the project defines."""
    seen: dict[str, int] = {}
    for names in defined.values():
        for name in wanted & names:
            seen[name] = seen.get(name, 0) + 1
    return {name for name, count in seen.items() if count == 1}


def _ends(modules: Iterable[str]) -> set[str]:
    """What an import can say to mean one of these modules or the folder it sits in: each end of the dotted name."""
    ends: set[str] = set()
    for module in modules:
        parts = module.split(".")
        ends.update(".".join(parts[i:]) for i in range(len(parts)))
        ends.update(".".join(parts[i:-1]) for i in range(len(parts) - 1))
    return ends


def _imports(record: Record, stars: bool) -> set[str]:
    """The modules a file imports, as it writes them (and with the name, for `from pkg import mod`). With
    `stars`, also the folders and modules a star import names (and Java's own package, `#include`s)."""
    keys: set[str] = set()
    for value in record.imports.values():
        module, _, name = value.rpartition(":")
        if name == "*" and not stars:
            continue
        module = module.lstrip("/")
        keys.add(module)
        keys.add(f"{module}.{name}")
    return keys

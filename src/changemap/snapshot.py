"""Two commits of a repository, read and indexed, ready to compare."""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field

from changemap import parallel, readers, scope
from changemap.cache import Cache, Entry
from changemap.errors import ChangemapError
from changemap.git import Repo
from changemap.reader import Index
from changemap.readers import _skip
from changemap.readers.base import Record

BATCH = 200  # files handed to the readers together
Skipped = list[dict[str, str]]  # {"path": ..., "why": ...} for each source file that was not read

BATCH = 1500  # files read into memory at a time
PARALLEL_FROM = 40  # files per process: below this, one process parses them all


@dataclass
class Snapshot:
    """One commit: its file list, its index and a way to read any of its files."""

    repo: Repo
    sha: str
    files: dict[str, str]  # path -> blob id
    index: Index
    scope: scope.Scope | None = None  # set when only part of the repository was linked
    _text: dict[str, str | None] = field(default_factory=dict)

    def source_paths(self) -> list[str]:
        """The files some language reader reads, tests left out."""
        return readers.source_paths(self.files)

    def load_text(self, paths: list[str]) -> None:
        """Read these files so that text() can return them. Missing paths read as None."""
        wanted = [p for p in paths if p in self.files and p not in self._text]
        by_blob = dict(self.repo.blobs(sorted({self.files[p] for p in wanted})))
        for path in paths:
            if path in self._text:
                continue
            data = by_blob.get(self.files.get(path, ""))
            self._text[path] = None if data is None else _decode(data)

    def text(self, path: str) -> str | None:
        """The text of a file at this commit, or None if it is not there. Call load_text first."""
        return self._text.get(path)


def _decode(data: bytes) -> str:
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def load(
    repo: Repo, shas: list[str], cache: Cache, need: Callable[[Sequence[str]], object] | None = None
) -> tuple[list[Snapshot], Skipped]:
    """Snapshots of these commits, and the source files that were not read, each with the reason.

    A file that has the same blob id on both sides is read once, and what is read of it is shared by both
    snapshots. Of a repository above `scope.FILES` source files only the files that can matter are read.
    `need(blob ids)` is called before files are read, so a caller whose repository lacks some files (a
    remote one) can fetch them first; with none given, the files are searched for with git.
    """
    trees = [repo.tree(sha) for sha in shas]
    paths = [readers.source_paths(tree) for tree in trees]
    wanted = sorted({t[readers.MANIFEST] for t in trees if readers.MANIFEST in t})
    if need is not None and wanted:
        need(wanted)
    manifests = dict(repo.blobs(wanted))  # the commands the project names
    skipped = {p: why for names in paths for p in names if (why := _skip.of_path(p))}
    paths = [[p for p in names if p not in skipped] for names in paths]
    path_of: dict[str, str] = {}  # one path per blob: what is read of a blob does not depend on its path
    for tree, names in zip(trees, paths, strict=True):
        for path in sorted(names):
            path_of.setdefault(tree[path], path)
    records: dict[str, Record] = {}  # blob -> its definitions and calls
    unread: dict[str, str] = {}  # blob -> why it is not read

    def read(blobs: set[str]) -> None:
        wanted = {b: path_of[b] for b in blobs if b not in records and b not in unread}
        entries, kept = _read(repo, cache, wanted, need)
        calls = _calls(cache, kept, {b for b, e in entries.items() if e.skeleton is not None})
        for blob in list(entries):
            entry = entries.pop(blob)
            if entry.skeleton is None:
                unread[blob] = entry.why or parallel.COULD_NOT
            else:
                records[blob] = parallel.unpack(entry.skeleton, calls.get(blob))

    chosen: scope.Scope | None = None
    if len(shas) == 2 and len(path_of) > scope.FILES:
        before, now = trees
        changed = {
            blob
            for tree, other in ((before, now), (now, before))
            for p, blob in tree.items()
            if blob in path_of and other.get(p) != blob
        }
        find, state = _finder(repo, shas, trees, path_of, local=need is None)
        _, capped = scope.walk(
            changed,
            records,
            read,
            find,
            lambda: (
                (records.get(before.get(p, "")), records.get(now.get(p, "")))
                for p in before.keys() | now.keys()
                if before.get(p) != now.get(p)
            ),
            _includes(records, path_of),
            _nearest(path_of),
        )
        chosen = scope.Scope(
            len(path_of),
            len(records),
            capped,
            state["by_name"],
            repo.grep_engine == "E" and "P" in os.environ.get("CHANGEMAP_NO_GREP", ""),
        )
    else:
        read(set(path_of))
    finished: dict[tuple[str, str], Record] = {}  # (path, blob) -> record; one for both sides when both agree
    snapshots = []
    for sha, tree, names in zip(shas, trees, paths, strict=True):
        good = {}
        for path in names:
            blob = tree[path]
            if blob in unread:
                skipped[path] = unread[blob]
            elif (path, blob) in finished:
                good[path] = finished[(path, blob)]
            elif blob in records:
                good[path] = finished[(path, blob)] = readers.finish(path, records[blob])
        manifest = manifests.get(tree.get(readers.MANIFEST, ""))
        named = readers.commands(_decode(manifest)) if manifest else []
        snapshots.append(Snapshot(repo, sha, tree, Index(good, named), chosen))
    return snapshots, [{"path": p, "why": skipped[p]} for p in sorted(skipped)]


def _finder(
    repo: Repo, shas: list[str], trees: list[dict[str, str]], path_of: dict[str, str], local: bool
) -> tuple[scope.Find, dict[str, bool]]:
    """How the walk finds files: by the names they contain, or, with no way to search, by their folder."""
    by_dir: dict[str, set[str]] = defaultdict(set)
    for blob, path in path_of.items():
        by_dir[path.rpartition("/")[0]].add(blob)

    def by_name(names: set[str], _at: set[str]) -> set[str]:
        # Only the newer commit is searched: a file that calls the changed code and did not change itself reads
        # the same in both, and one that changed is read anyway.
        if not state["by_name"]:
            return by_folder(names, _at)
        try:
            found = repo.grep(shas[-1], sorted(names), readers.globs())
        except ChangemapError:  # git cannot search here: go by folder
            state["by_name"] = False
            return by_folder(names, _at)
        return {trees[-1][p] for p in found if trees[-1].get(p) in path_of}

    def by_folder(_names: set[str], at: set[str]) -> set[str]:
        return {blob for b in at for blob in by_dir[path_of[b].rpartition("/")[0]]}

    state = {"by_name": local}
    return (by_name if local else by_folder), state


def _nearest(path_of: dict[str, str]) -> Callable[[set[str], set[str]], list[str]]:
    """Blobs sorted by how many folders their path shares with the paths of `at`, most first (then by id)."""

    def order(found: set[str], at: set[str]) -> list[str]:
        folders = {f for b in at for f in _folders(path_of[b])}
        return sorted(found, key=lambda b: (-sum(f in folders for f in _folders(path_of[b])), b))

    return order


def _folders(path: str) -> list[str]:
    parts = path.split("/")[:-1]
    return ["/".join(parts[: i + 1]) for i in range(len(parts))]


def _includes(records: dict[str, Record], path_of: dict[str, str]) -> Callable[[set[str]], set[str]]:
    """The files that these include or import, by the module names the imports say (see `Index._modules`)."""
    modules = {blob: readers.module_name(path) for blob, path in path_of.items()}
    exact: dict[str, list[str]] = defaultdict(list)
    ending: dict[str, list[str]] = defaultdict(list)
    for blob, module in modules.items():
        exact[module].append(blob)
        parts = module.split(".")
        for i in range(len(parts)):
            ending[".".join(parts[i:])].append(blob)

    def found(blobs: set[str]) -> set[str]:
        keys = set().union(*(scope.imports(records[b], True) for b in blobs if b in records))
        return {
            blob
            for key in keys
            for blob in (exact.get(key[1:], []) if key.startswith("/") else ending.get(key, []))
            if blob in path_of
        }

    return found


def _calls(cache: Cache, kept: dict[str, bytes], blobs: set[str]) -> dict[str, bytes]:
    """The calls of these blobs: those just read, and the rest from the cache."""
    found = {b: kept[b] for b in blobs if b in kept}
    found.update(cache.calls(b for b in blobs if b not in found))
    return found


def _read(
    repo: Repo, cache: Cache, path_of: dict[str, str], need: Callable[[Sequence[str]], object] | None
) -> tuple[dict[str, Entry], dict[str, bytes]]:
    """The entry of every blob (without its calls), and the calls of those just read when the cache keeps none."""
    stamps = {blob: readers.stamp(path) for blob, path in path_of.items()}
    entries = cache.lookup(stamps)
    missing = sorted(set(path_of) - set(entries))
    kept: dict[str, bytes] = {}
    absent: set[str] = set()
    if missing:
        for done in parallel.read_all(_batches(repo, missing, path_of, absent, need), readers.stamp, len(missing)):
            # A file that ran out of time is not kept: how long it takes depends on how busy the machine is.
            cache.put((blob, stamp, entry) for blob, stamp, entry in done if entry.why != parallel.TOO_SLOW)
            for blob, _stamp, entry in done:
                if entry.calls is not None and not cache.persistent:
                    kept[blob] = entry.calls
                entries[blob] = entry._replace(calls=None)
    entries.update({blob: Entry(parallel.COULD_NOT, None, None) for blob in absent})
    return entries, kept


def _batches(
    repo: Repo,
    blobs: Sequence[str],
    path_of: dict[str, str],
    absent: set[str],
    need: Callable[[Sequence[str]], object] | None,
) -> Iterator[list[parallel.Job]]:
    """The files to read, a few hundred at a time. A blob git does not have is added to `absent`."""
    if need is not None:
        need(blobs)
    batch: list[parallel.Job] = []
    for blob, data in repo.blobs(blobs):
        if data is None:
            absent.add(blob)
            continue
        batch.append((blob, path_of[blob], data))
        if len(batch) >= BATCH:
            yield batch
            batch = []
    if batch:
        yield batch

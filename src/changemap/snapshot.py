"""Two commits of a repository, read and indexed, ready to compare."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from changemap import parallel, readers, scope
from changemap.cache import Cache, Entry
from changemap.git import Repo
from changemap.reader import Index
from changemap.readers import _skip
from changemap.readers.base import Record

BATCH = 200  # files handed to the readers together
Skipped = list[dict[str, str]]  # {"path": ..., "why": ...} for each source file that was not read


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
            data = by_blob.get(self.files.get(path, ""))
            self._text[path] = None if data is None else _decode(data)

    def text(self, path: str) -> str | None:
        """The text of a file at this commit, or None if it is not there. Call load_text first."""
        return self._text.get(path)


def _decode(data: bytes) -> str:
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def load(repo: Repo, shas: list[str], cache: Cache) -> tuple[list[Snapshot], Skipped]:
    """Snapshots of these commits, and the source files that were not read, each with the reason.

    A file that has the same blob id on both sides is read once, and what is read of it is shared by both
    snapshots. Of a repository above `scope.FILES` source files only the files that can matter are linked.
    """
    trees = [repo.tree(sha) for sha in shas]
    paths = [readers.source_paths(tree) for tree in trees]
    skipped = {p: why for names in paths for p in names if (why := _skip.of_path(p))}
    paths = [[p for p in names if p not in skipped] for names in paths]
    path_of: dict[str, str] = {}  # one path per blob: what is read of a blob does not depend on its path
    for tree, names in zip(trees, paths, strict=True):
        for path in sorted(names):
            path_of.setdefault(tree[path], path)
    entries, calls = _read(repo, cache, path_of)
    records: dict[str, Record] = {}  # blob -> its definitions
    used: dict[str, str] = {}
    unread: dict[str, str] = {}  # blob -> why it is not read
    for blob in list(entries):
        entry = entries.pop(blob)
        if entry.skeleton is None:
            unread[blob] = entry.why or parallel.COULD_NOT
        else:
            records[blob] = parallel.unpack(entry.skeleton)
            used[blob] = entry.used
    chosen: scope.Scope | None = None
    inside = set(records)
    if len(shas) == 2 and len(records) > scope.FILES:
        before, now = trees[0], trees[1]
        changed = {
            blob
            for tree, other in ((before, now), (now, before))
            for p, blob in tree.items()
            if blob in records and other.get(p) != blob
        }
        moved = scope.moved_names(
            (records.get(before.get(p, "")), records.get(now.get(p, "")))
            for p in before.keys() | now.keys()
            if before.get(p) != now.get(p)
        )
        modules = {blob: readers.module_name(p) for blob, p in path_of.items()}
        inside, capped = scope.pick(changed, moved, records, used, modules)
        chosen = scope.Scope(len(records), len(inside), capped)
    for blob, packed in _calls(cache, calls, inside).items():
        records[blob] = parallel.with_calls(records[blob], packed)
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
            else:
                good[path] = finished[(path, blob)] = readers.finish(path, records[blob])
        snapshots.append(Snapshot(repo, sha, tree, Index(good), chosen))
    return snapshots, [{"path": p, "why": skipped[p]} for p in sorted(skipped)]


def _calls(cache: Cache, kept: dict[str, bytes], blobs: set[str]) -> dict[str, bytes]:
    """The calls of these blobs: those just read, and the rest from the cache."""
    found = {b: kept[b] for b in blobs if b in kept}
    found.update(cache.calls(b for b in blobs if b not in found))
    return found


def _read(repo: Repo, cache: Cache, path_of: dict[str, str]) -> tuple[dict[str, Entry], dict[str, bytes]]:
    """The entry of every blob (without its calls), and the calls of those just read when the cache keeps none."""
    stamps = {blob: readers.stamp(path) for blob, path in path_of.items()}
    entries = cache.lookup(stamps)
    missing = sorted(set(path_of) - set(entries))
    kept: dict[str, bytes] = {}
    absent: set[str] = set()
    if missing:
        for done in parallel.read_all(_batches(repo, missing, path_of, absent), readers.stamp, len(missing)):
            cache.put((blob, stamp, entry) for blob, stamp, entry in done)
            for blob, _stamp, entry in done:
                if entry.calls is not None and not cache.persistent:
                    kept[blob] = entry.calls
                entries[blob] = entry._replace(calls=None)
    entries.update({blob: Entry(parallel.COULD_NOT, None, None, "") for blob in absent})
    return entries, kept


def _batches(
    repo: Repo, blobs: Sequence[str], path_of: dict[str, str], absent: set[str]
) -> Iterator[list[parallel.Job]]:
    """The files to read, a few hundred at a time. A blob git does not have is added to `absent`."""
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

"""Two commits of a repository, read and indexed, ready to compare."""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from itertools import islice

from changemap import readers
from changemap.cache import Cache
from changemap.git import Repo
from changemap.reader import Index
from changemap.readers import base

BATCH = 1500  # files read into memory at a time
PARALLEL_FROM = 40  # files per process: below this, one process parses them all


@dataclass
class Snapshot:
    """One commit: its file list, its index and a way to read any of its files."""

    repo: Repo
    sha: str
    files: dict[str, str]  # path -> blob id
    index: Index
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


def _parse(job: tuple[str, str, bytes | None]) -> tuple[str, str]:
    """(blob id, the dumped record of that file); a file that cannot be read gives the dump of None."""
    blob, path, data = job
    reader = readers.for_path(path)
    record = reader.parse(data) if reader and data is not None and not readers.looks_generated(data) else None
    return blob, base.dump(record)


def _parse_all(jobs: list[tuple[str, str, bytes | None]]) -> dict[str, str]:
    """Parse every file; a big set is shared out over the processors."""
    workers = min(os.cpu_count() or 1, len(jobs) // PARALLEL_FROM)
    if workers < 2:
        return dict(map(_parse, jobs))
    try:
        with ProcessPoolExecutor(workers) as pool:
            return dict(pool.map(_parse, jobs, chunksize=16))
    except (OSError, BrokenProcessPool):  # no processes here: parse in this one
        return dict(map(_parse, jobs))


def load(repo: Repo, shas: list[str], cache: Cache) -> tuple[list[Snapshot], int]:
    """Snapshots of these commits, and how many source files were not read: unparsable, or looking generated.

    A file that has the same blob id on both sides is parsed once.
    """
    trees = [repo.tree(sha) for sha in shas]
    paths = [readers.source_paths(tree) for tree in trees]
    path_of = {tree[p]: p for tree, names in zip(trees, paths, strict=True) for p in names}  # one path per blob
    manifests = dict(repo.blobs(sorted({t[readers.MANIFEST] for t in trees if readers.MANIFEST in t})))
    blobs = sorted(path_of)
    texts = cache.get(blobs)
    fresh: dict[str, str] = {}
    todo = (  # in batches, so that the sources of a huge repository are not all in memory at once
        (blob, path_of[blob], data) for blob, data in repo.blobs([b for b in blobs if b not in texts])
    )
    while batch := list(islice(todo, BATCH)):
        fresh.update(_parse_all(batch))
    texts.update(fresh)
    cache.put(fresh)
    records = {blob: base.load(text) for blob, text in texts.items()}
    unreadable = set()
    snapshots = []
    for sha, tree, names in zip(shas, trees, paths, strict=True):
        good = {}
        for path in names:
            record = records[tree[path]]
            if record is None:
                unreadable.add(path)
            else:
                good[path] = readers.finish(path, record)  # not cached: one blob can sit at two paths
        manifest = manifests.get(tree.get(readers.MANIFEST, ""))
        named = readers.commands(_decode(manifest)) if manifest else []
        snapshots.append(Snapshot(repo, sha, tree, Index(good, named)))
    return snapshots, len(unreadable)

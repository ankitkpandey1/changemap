"""Two commits of a repository, read and indexed, ready to compare."""

from __future__ import annotations

from dataclasses import dataclass, field

from changemap import readers
from changemap.cache import Cache
from changemap.git import Repo
from changemap.reader import Index
from changemap.readers import base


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


def load(repo: Repo, shas: list[str], cache: Cache) -> tuple[list[Snapshot], int]:
    """Snapshots of these commits, and how many source files were not read: unparsable, or looking generated.

    A file that has the same blob id on both sides is parsed once.
    """
    trees = [repo.tree(sha) for sha in shas]
    paths = [readers.source_paths(tree) for tree in trees]
    path_of = {tree[p]: p for tree, names in zip(trees, paths, strict=True) for p in names}  # one path per blob
    blobs = sorted(path_of)
    texts = cache.get(blobs)
    fresh: dict[str, str] = {}
    for blob, data in repo.blobs([b for b in blobs if b not in texts]):
        reader = readers.for_path(path_of[blob])
        record = reader.parse(data) if reader and data is not None and not readers.looks_generated(data) else None
        texts[blob] = fresh[blob] = base.dump(record)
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
        snapshots.append(Snapshot(repo, sha, tree, Index(good)))
    return snapshots, len(unreadable)

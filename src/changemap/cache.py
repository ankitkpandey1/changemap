"""An on-disk cache of parsed files, keyed by git blob id.

A blob id names the exact bytes of a file, so what was read from it never goes stale. What can go stale
is the reader: each row carries the reader's stamp (`readers.stamp`), so a changed reader makes only the
rows of its own language read again. Per blob the cache keeps the file's definitions (small, needed for
every file of the project), its calls (large, needed only for files that are linked) and the names it
calls (to find the files that call a changed function without reading any of them again).

One SQLite file in WAL mode. Reads are bulk queries; writes are one transaction per batch. The file is
trimmed to a size cap, least recently used rows first. The cache is only a speed-up: if it cannot be
opened or written, the tool carries on without it.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import time
import zlib
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import NamedTuple

FORMAT = 4  # the shape of a stored row; a new number starts a new file
CAP_MB = 1024  # the file is trimmed to this size; CHANGEMAP_CACHE_MAX_MB changes it
TOUCH_AFTER = 3600  # seconds; a row read again within this time is not marked as used again
CHUNK = 20_000 if sqlite3.sqlite_version_info >= (3, 32, 0) else 500  # how many `?` one statement may hold


class Entry(NamedTuple):
    """What is kept of one parsed file."""

    why: str | None  # None when it was read; else the reason it is not (see readers._skip)
    skeleton: bytes | None  # the record without its calls
    calls: bytes | None  # the calls of each function (not returned by `lookup`)
    used: str  # the names the file calls, one per line


def cache_dir() -> Path:
    """The user's cache folder for this tool, the way each system expects it."""
    override = os.environ.get("CHANGEMAP_CACHE_DIR")
    if override:
        return Path(override)
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "changemap" / "Cache"
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "changemap"
    return Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "changemap"


def cache_file() -> Path:
    return cache_dir() / f"parsed-f{FORMAT}.sqlite"


def result_key(*parts: str) -> str:
    """A key for page data: the changemap code that made it (every source file of the package and the Python
    version) and the parts that name the input, such as the two commit ids."""
    hasher = hashlib.sha1(f"{sys.version_info[:2]}".encode(), usedforsecurity=False)
    root = Path(__file__).parent
    for path in sorted(root.rglob("*.py")):
        try:
            hasher.update(path.relative_to(root).as_posix().encode() + path.read_bytes())
        except OSError:
            continue
    for part in parts:
        hasher.update(b"\0" + part.encode())
    return hasher.hexdigest()


def cap_bytes() -> int:
    try:
        return int(float(os.environ.get("CHANGEMAP_CACHE_MAX_MB", CAP_MB)) * 1_000_000)
    except ValueError:
        return CAP_MB * 1_000_000


class Cache:
    """Parsed files by blob id. With `enabled=False` it remembers nothing."""

    def __init__(self, enabled: bool = True):
        self._db: sqlite3.Connection | None = None
        self._stale: list[bytes] = []  # blobs read now that were last marked as used long ago
        self.path = cache_file()
        if not enabled:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=30)
            db.execute("PRAGMA auto_vacuum=INCREMENTAL")  # only takes effect on a new file
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS parsed (blob BLOB PRIMARY KEY, stamp TEXT NOT NULL, why TEXT,"
                " skeleton BLOB, calls BLOB, used TEXT NOT NULL, seen INTEGER NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS results (key TEXT PRIMARY KEY, data BLOB NOT NULL, seen INTEGER NOT NULL)"
            )
            db.commit()
            self._db = db
        except (OSError, sqlite3.Error):
            self._db = None
        else:
            self._drop_old_files()

    @property
    def persistent(self) -> bool:
        """True when what is put here is kept for the next call."""
        return self._db is not None

    def _drop_old_files(self) -> None:
        """Files an older changemap made in this folder are no longer read; remove them."""
        try:
            for old in self.path.parent.glob("index-*.sqlite*"):
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def lookup(self, wanted: Mapping[str, str]) -> dict[str, Entry]:
        """The entries (without calls) of the blobs that are kept under the stamp given for each blob id."""
        found: dict[str, Entry] = {}
        if self._db is None:
            return found
        ids = list(wanted)
        try:
            for part in _chunks(ids):
                marks = ",".join("?" * len(part))
                rows = self._db.execute(
                    f"SELECT blob, stamp, why, skeleton, used, seen FROM parsed WHERE blob IN ({marks})",
                    [bytes.fromhex(b) for b in part],
                )
                horizon = time.time() - TOUCH_AFTER
                for raw, stamp, why, skeleton, used, seen in rows:
                    blob = raw.hex()
                    if stamp != wanted[blob]:
                        continue
                    found[blob] = Entry(why, skeleton, None, used)
                    if seen < horizon:
                        self._stale.append(raw)
        except sqlite3.Error:
            return {}
        return found

    def known(self, stamps: Mapping[str, str]) -> set[str]:
        """The blob ids among `stamps` (blob id -> reader stamp) that are kept and still valid."""
        if self._db is None:
            return set()
        found: set[str] = set()
        try:
            for part in _chunks(list(stamps)):
                marks = ",".join("?" * len(part))
                rows = self._db.execute(
                    f"SELECT blob, stamp FROM parsed WHERE blob IN ({marks})", [bytes.fromhex(b) for b in part]
                )
                found.update(raw.hex() for raw, stamp in rows if stamp == stamps[raw.hex()])
        except sqlite3.Error:
            return set()
        return found

    def get(self, blobs: Iterable[str]) -> set[str]:
        """The blob ids that are kept, under any reader stamp. Only for callers that ask whether a file is kept
        and have no stamp to give; use `known` where the file's path is at hand."""
        if self._db is None:
            return set()
        found: set[str] = set()
        try:
            for part in _chunks(list(blobs)):
                marks = ",".join("?" * len(part))
                rows = self._db.execute(
                    f"SELECT blob FROM parsed WHERE blob IN ({marks})", [bytes.fromhex(b) for b in part]
                )
                found.update(raw.hex() for (raw,) in rows)
        except sqlite3.Error:
            return set()
        return found

    def calls(self, blobs: Iterable[str]) -> dict[str, bytes]:
        """The stored calls of these blobs."""
        found: dict[str, bytes] = {}
        if self._db is None:
            return found
        try:
            for part in _chunks(list(blobs)):
                marks = ",".join("?" * len(part))
                rows = self._db.execute(
                    f"SELECT blob, calls FROM parsed WHERE blob IN ({marks}) AND calls IS NOT NULL",
                    [bytes.fromhex(b) for b in part],
                )
                found.update((raw.hex(), calls) for raw, calls in rows)
        except sqlite3.Error:
            return {}
        return found

    def put(self, rows: Iterable[tuple[str, str, Entry]]) -> None:
        """Keep (blob id, reader stamp, entry) rows, all in one transaction."""
        if self._db is None:
            return
        now = int(time.time())
        try:
            with self._db:
                self._db.executemany(
                    "INSERT OR REPLACE INTO parsed VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ((bytes.fromhex(blob), stamp, e.why, e.skeleton, e.calls, e.used, now) for blob, stamp, e in rows),
                )
        except sqlite3.Error:
            pass

    def result(self, key: str) -> str | None:
        """The page data kept under this key (see `result_key`), as JSON text."""
        if self._db is None:
            return None
        try:
            row = self._db.execute("SELECT data FROM results WHERE key = ?", (key,)).fetchone()
            if row is None:
                return None
            self._db.execute("UPDATE results SET seen = ? WHERE key = ?", (int(time.time()), key))
            self._db.commit()
            return zlib.decompress(row[0]).decode()
        except (sqlite3.Error, zlib.error, UnicodeDecodeError):
            return None

    def put_result(self, key: str, text: str) -> None:
        if self._db is None:
            return
        try:
            with self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO results VALUES (?, ?, ?)",
                    (key, zlib.compress(text.encode(), 1), int(time.time())),
                )
        except sqlite3.Error:
            pass

    def size(self) -> int:
        """Bytes the cache holds on disk (not counting space the file has freed)."""
        if self._db is None:
            return 0
        try:
            pages, size, free = (
                next(self._db.execute(f"PRAGMA {p}"))[0] for p in ("page_count", "page_size", "freelist_count")
            )
        except sqlite3.Error:
            return 0
        return int((pages - free) * size)

    def count(self) -> int:
        if self._db is None:
            return 0
        try:
            return int(next(self._db.execute("SELECT COUNT(*) FROM parsed"))[0])
        except sqlite3.Error:
            return 0

    def clear(self) -> None:
        """Forget everything and give the disk space back."""
        if self._db is None:
            return
        try:
            self._db.execute("DELETE FROM parsed")
            self._db.execute("DELETE FROM results")
            self._db.commit()
            self._db.execute("PRAGMA incremental_vacuum")
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass

    def close(self) -> None:
        if self._db is None:
            return
        try:
            self._mark_used()
            self._trim()
        except sqlite3.Error:
            pass
        finally:
            self._db.close()
            self._db = None

    def _mark_used(self) -> None:
        if self._db is not None and self._stale:
            with self._db:
                self._db.executemany(
                    "UPDATE parsed SET seen = ? WHERE blob = ?", ((int(time.time()), raw) for raw in self._stale)
                )
            self._stale = []

    def _trim(self) -> None:
        """Drop the least recently used rows while the file is over its cap, down to four fifths of it."""
        cap = cap_bytes()
        if self._db is None or self.size() <= cap:
            return
        while self.size() > cap * 0.8:
            with self._db:
                self._db.execute("DELETE FROM results WHERE seen < ?", (int(time.time()) - 7 * 86400,))
                gone = self._db.execute(
                    "DELETE FROM parsed WHERE rowid IN (SELECT rowid FROM parsed ORDER BY seen LIMIT"
                    " MAX(1, (SELECT COUNT(*) FROM parsed) / 10))"
                ).rowcount
            self._db.execute("PRAGMA incremental_vacuum")
            if gone <= 0:
                break
        self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _chunks(ids: list[str]) -> Iterator[list[str]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start : start + CHUNK]

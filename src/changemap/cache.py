"""An on-disk cache of parsed files, keyed by git blob id.

A blob id names the exact bytes of a file, so a record never goes stale. The file name carries
the changemap and Python versions and the record format, because the record's contents depend on them. The cache is
only a speed-up: if it cannot be opened or written, the tool carries on without it.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Iterable
from pathlib import Path

from changemap import __version__

FORMAT = 2  # the shape of a stored record; a new number starts a new file
CHUNK = 500  # SQLite limits how many `?` one statement may hold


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


class Cache:
    """Parsed-file records by blob id. With `enabled=False` it remembers nothing."""

    def __init__(self, enabled: bool = True):
        self._db: sqlite3.Connection | None = None
        if not enabled:
            return
        name = f"index-{__version__}-f{FORMAT}-py{sys.version_info[0]}.{sys.version_info[1]}.sqlite"
        try:
            folder = cache_dir()
            folder.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(folder / name)
            db.execute("CREATE TABLE IF NOT EXISTS records (blob TEXT PRIMARY KEY, record TEXT NOT NULL)")
            self._db = db
        except (OSError, sqlite3.Error):
            self._db = None

    def get(self, blobs: Iterable[str]) -> dict[str, str]:
        """The stored record text for each blob id that has one."""
        found: dict[str, str] = {}
        if self._db is None:
            return found
        ids = list(blobs)
        try:
            for start in range(0, len(ids), CHUNK):
                part = ids[start : start + CHUNK]
                marks = ",".join("?" * len(part))
                rows = self._db.execute(f"SELECT blob, record FROM records WHERE blob IN ({marks})", part)
                found.update(rows)
        except sqlite3.Error:
            return {}
        return found

    def put(self, records: dict[str, str]) -> None:
        if self._db is None or not records:
            return
        try:
            with self._db:
                self._db.executemany("INSERT OR REPLACE INTO records VALUES (?, ?)", records.items())
        except sqlite3.Error:
            pass

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

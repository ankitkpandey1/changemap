"""Read many files at once, and never let one bad file stop the run.

`read_file` turns the bytes of one file into what the cache keeps: its definitions, its calls and the
names it calls, or the reason the file is not read. It catches every error a reader can raise and gives
each file a time limit. `read_all` runs it over many files on all processors (a `ProcessPoolExecutor`
of chunks, so it works with fork and with spawn), and falls back to one process for a small job, where
starting the pool would cost more than it saves.
"""

from __future__ import annotations

import contextlib
import marshal
import os
import signal
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from typing import Any

from changemap import readers
from changemap.cache import Entry
from changemap.errors import ChangemapError
from changemap.readers import _skip
from changemap.readers import _treesitter as ts
from changemap.readers.base import Call, Func, Record

SECONDS = 5.0  # the most one file may take
SMALL = 48  # fewer files than this are read in this process
CHUNK_FILES = 64
CHUNK_BYTES = 1_500_000
LATER = "\x01"  # in `used`: the file makes calls that are matched by more than a name

COULD_NOT = "could not be parsed"
TOO_SLOW = "took too long"

Job = tuple[str, str, bytes]  # blob id, path, content
Done = tuple[str, str, Entry]  # blob id, reader stamp, what is kept


def jobs() -> int:
    """How many processes read at once. CHANGEMAP_JOBS=1 reads in this process only."""
    try:
        wanted = int(os.environ.get("CHANGEMAP_JOBS", "0"))
    except ValueError:
        wanted = 0
    return wanted if wanted > 0 else max(1, min(os.cpu_count() or 1, 16))


# ---- one file


def read_file(path: str, data: bytes) -> Entry:
    """What is kept of one file. Raises ChangemapError only when a grammar package is missing."""
    why = _skip.of_content(data)
    reader = readers.for_path(path)
    if why or reader is None:
        return Entry(why or COULD_NOT, None, None, "")
    try:
        with _time_limit(SECONDS):
            record = reader.parse(data)
            packed = pack(record) if record is not None else None
    except ChangemapError:
        raise
    except ts.TooSlow:
        return Entry(TOO_SLOW, None, None, "")
    except Exception:  # a reader may fail in any way on a file it did not expect
        return Entry(COULD_NOT, None, None, "")
    finally:
        ts.limit(None)
    return Entry(None, *packed) if packed else Entry(COULD_NOT, None, None, "")


@contextlib.contextmanager
def _time_limit(seconds: float) -> Iterator[None]:
    """Raise TooSlow in this thread after `seconds`. Tree-sitter parses stop at the limit by themselves;
    where the system has timer signals (not Windows) Python code is stopped too."""
    ts.limit(seconds)
    armed = hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()
    before = signal.signal(signal.SIGALRM, _alarm) if armed else None
    if armed:
        signal.setitimer(signal.ITIMER_REAL, seconds + 0.5)
    try:
        yield
    finally:
        if armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)


def _alarm(_signal: int, _frame: object) -> None:
    raise ts.TooSlow


# ---- what the cache keeps

# Field positions are looked up by name, so a field added to Func or Record needs no change here.
_CONSTS = Record._fields.index("consts")
_FUNCS = Record._fields.index("funcs")
_ROUTES = Record._fields.index("routes")


def pack(record: Record) -> tuple[bytes, bytes, str]:
    """(definitions, what only linking needs, the names called) of a record, as marshal data and text. What
    linking needs is the calls, the local types and the constants: the bulk of a file, and used only for the
    files that are linked."""
    bare = [tuple(f._replace(calls=[], types={})) for f in record.funcs]
    linking = ([([tuple(c) for c in f.calls], f.types) for f in record.funcs], record.consts)
    fields: list[Any] = list(record)
    fields[_FUNCS] = bare
    fields[_CONSTS] = {}
    fields[_ROUTES] = [(kind, label, tuple(call)) for kind, label, call in record.routes]
    return marshal.dumps(_plain(fields), 4), marshal.dumps(linking, 4), _used(record)


def _plain(value: Any) -> Any:
    """The value with every named tuple a plain tuple, which is what marshal can write."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_plain(v) for v in value)
    return value


def _used(record: Record) -> str:
    """The names this file calls (and the events it emits), one per line, sorted. A call that is matched by
    more than its name (a route, a loaded file) is marked with LATER."""
    names: set[str] = set()
    for func in record.funcs:
        for call in func.calls:
            names.add(call.name if call.kind in ("name", "attr") else LATER)
    names.update(f"event {event}" for _, event, _ in record.emits)
    names.update(call.name for _, _, call in record.routes)
    return "\n".join(sorted(names))


def unpack(skeleton: bytes, calls: bytes | None = None) -> Record:
    """The record from its definitions, with its calls if they are given."""
    fields = marshal.loads(skeleton)
    fields[_FUNCS] = [Func._make(t) for t in fields[_FUNCS]]
    fields[_ROUTES] = [(kind, label, Call(*call)) for kind, label, call in fields[_ROUTES]]
    record = Record(*fields)
    return record if calls is None else with_calls(record, calls)


def with_calls(record: Record, calls: bytes) -> Record:
    """The record with the calls, local types and constants `pack` set aside."""
    each, consts = marshal.loads(calls)
    funcs = [
        f._replace(calls=[Call(*c) for c in found], types=types)
        for f, (found, types) in zip(record.funcs, each, strict=True)
    ]
    return record._replace(funcs=funcs, consts=consts)


def func_names(func: Func) -> set[str]:
    """The names a call can use to reach a function: its own, its class's if it is the constructor, and the
    label of the entry point it is (a route's, an event's)."""
    names = {func.qual.rsplit(".", 1)[-1]}
    if func.ctor and func.cls:
        names.add(func.cls.rsplit(".", 1)[-1])
    if func.entry:
        names.add(func.entry[1])
    return names


def names_defined(record: Record) -> frozenset[str]:
    """The names a call can use to reach this file."""
    return frozenset(name for func in record.funcs for name in func_names(func))


# ---- many files


def read_all(batches: Iterable[Sequence[Job]], stamp: Callable[[str], str], total: int) -> Iterator[list[Done]]:
    """Read every job of every batch, yielding finished files as they come. `total` is the number of files, to
    choose between this process and a pool. Raises ChangemapError if a grammar package is missing."""
    workers = jobs()
    pool = _start(workers) if workers > 1 and total >= SMALL else None
    if pool is None:
        for batch in batches:
            yield [(blob, stamp(path), read_file(path, data)) for blob, path, data in batch]
        return
    yield from _pool(pool, batches, stamp, workers)


def _start(workers: int) -> ProcessPoolExecutor | None:
    """A pool of processes, or None where the system cannot start them."""
    try:
        pool = ProcessPoolExecutor(max_workers=workers)
        pool.submit(len, ()).result()
    except (OSError, ImportError, NotImplementedError, BrokenProcessPool):
        return None
    return pool


def _read_chunk(chunk: list[Job]) -> list[tuple[str, str, Entry]]:
    return [(blob, path, read_file(path, data)) for blob, path, data in chunk]


def _pool(
    pool: ProcessPoolExecutor, batches: Iterable[Sequence[Job]], stamp: Callable[[str], str], workers: int
) -> Iterator[list[Done]]:
    chunks = _chunks(batches)
    pending: dict[Future[list[tuple[str, str, Entry]]], list[Job]] = {}
    later: list[list[Job]] = []  # chunks to read again, one at a time, after a worker died
    try:
        while True:
            while len(pending) < (1 if later else workers * 2):
                chunk = later.pop(0) if later else next(chunks, None)
                if chunk is None:
                    break
                pending[pool.submit(_read_chunk, chunk)] = chunk
                if later:
                    break
            if not pending:
                return
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                chunk = pending.pop(future)
                try:
                    rows = future.result()
                except BrokenProcessPool:
                    # A worker died, which a crash inside a grammar does. Which chunk did it is not known:
                    # read them again one at a time, and split the one that dies alone down to a file.
                    pool.shutdown(wait=False, cancel_futures=True)
                    pool = ProcessPoolExecutor(max_workers=workers)
                    alone = not pending
                    later[:0] = [chunk, *pending.values()] if not alone else []
                    pending.clear()
                    if alone:
                        if len(chunk) == 1:
                            blob, path, _data = chunk[0]
                            yield [(blob, stamp(path), Entry(COULD_NOT, None, None, ""))]
                        else:
                            later[:0] = [[job] for job in chunk]
                    break
                yield [(blob, stamp(path), entry) for blob, path, entry in rows]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _chunks(batches: Iterable[Sequence[Job]]) -> Iterator[list[Job]]:
    """Jobs in groups of about CHUNK_BYTES, so that a worker is kept busy and a pipe is not."""
    chunk: list[Job] = []
    size = 0
    for batch in batches:
        for job in batch:
            chunk.append(job)
            size += len(job[2])
            if len(chunk) >= CHUNK_FILES or size >= CHUNK_BYTES:
                yield chunk
                chunk, size = [], 0
    if chunk:
        yield chunk

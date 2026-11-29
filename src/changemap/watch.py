"""`changemap --watch`: the working tree against a base, redrawn in the browser as files change.

A small web server on 127.0.0.1 serves the page, its data, and a stream of events. A polling
thread watches the source files; after a burst of saves it rebuilds, and tells every open page.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import threading
import time
import webbrowser
from collections.abc import Iterator, Sequence
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, urlsplit

from changemap import page, pipeline, readers
from changemap.cache import Cache
from changemap.errors import ChangemapError
from changemap.git import Repo

POLL = 0.7  # seconds between looks at the files
HEARTBEAT = 15.0  # seconds of silence before a comment line keeps the stream open
MAX_WAIT = 3.0  # a burst of saves is built after this long even if it has not stopped
RECENT = 2.0  # a file changed this recently is hashed again: its time stamp cannot be trusted
WORKTREE = "worktree"  # the name the working tree goes by where a commit id would be
MAX_POST = 1_000_000  # bytes a page may send

Data = dict[str, Any]
Stamp = tuple[int, int]  # (modified time in ns, size)


class WorkingRepo(Repo):
    """A repository whose `WORKTREE` commit is the files on disk, uncommitted and untracked included.

    Every other commit is read from git as usual, so `pipeline.build(repo, base, WORKTREE)` works.
    Only files some language reader reads are in its tree, but every file counts as a change.
    Blob ids follow `git hash-object`, so a file
    that is the same as in a commit hits the parse cache.
    """

    def __init__(self, path: Path):
        super().__init__(path)
        self.files: dict[str, str] = {}  # path -> blob id, as of the last `refresh`
        self._stamps: dict[str, tuple[Stamp, str]] = {}
        self._on_disk: dict[str, str] = {}  # blob id -> path

    def stamps(self) -> dict[str, Stamp]:
        """Time stamp and size of each file now, readable or not. Raises ChangemapError if git fails."""
        done = self.git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        if done.returncode != 0:
            raise ChangemapError("Git could not list the files. If another git command is running, wait for it.")
        found: dict[str, Stamp] = {}
        for raw in done.stdout.split(b"\0"):
            name = os.fsdecode(raw)
            if not name:
                continue
            try:
                info = os.lstat(self.path / name)
            except OSError:
                continue  # deleted but still in the index
            if stat.S_ISREG(info.st_mode):  # not a symlink, not a submodule folder
                found[name] = (info.st_mtime_ns, info.st_size)
        return found

    def refresh(self, stamps: dict[str, Stamp]) -> None:
        """Work out the blob id of each file, reading only files whose stamp moved."""
        now = time.time_ns()
        files: dict[str, str] = {}
        stale: list[str] = []
        for name, stamp in stamps.items():
            if readers.for_path(name) is None:
                continue
            known = self._stamps.get(name)
            if known and known[0] == stamp and now - stamp[0] > RECENT * 1e9:
                files[name] = known[1]
            else:
                stale.append(name)
        files.update(self._hash(stale))
        self.files = files
        self._stamps = {name: (stamps[name], blob) for name, blob in files.items()}
        self._on_disk = {blob: name for name, blob in files.items()}

    def _hash(self, names: Sequence[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        crlf: list[str] = []
        for name in names:
            try:
                data = (self.path / name).read_bytes()
            except OSError:
                continue
            if b"\r\n" in data:
                crlf.append(name)  # git may convert line endings when it stores the file
            else:
                out[name] = _git_hash(data)
        if crlf:
            done = self.git("hash-object", "--stdin-paths", data="".join(n + "\n" for n in crlf).encode())
            ids = done.stdout.decode().split()
            if done.returncode == 0 and len(ids) == len(crlf):
                out.update(zip(crlf, ids, strict=True))
            else:
                out.update({n: _git_hash((self.path / n).read_bytes()) for n in crlf})
        return out

    def _revs(self, base: str, head: str) -> list[str]:
        return [base] if head == WORKTREE else [base, head]  # `git diff BASE` compares the files on disk

    def changed_files(self, base: str, head: str) -> list[tuple[str, str, str, int, int]]:
        rows = super().changed_files(base, head)
        if head != WORKTREE:
            return rows
        done = self.git("ls-files", "-z", "--others", "--exclude-standard")
        for raw in done.stdout.split(b"\0") if done.returncode == 0 else ():
            name = os.fsdecode(raw)
            if not name:
                continue
            try:
                data = (self.path / name).read_bytes()
            except OSError:
                continue
            binary = b"\0" in data[:8000]
            lines = -1 if binary else data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
            rows.append(("A", name, "", lines, 0 if lines >= 0 else -1))
        return rows

    def commit(self, ref: str) -> str:
        return ref if ref == WORKTREE else super().commit(ref)

    def tree(self, sha: str) -> dict[str, str]:
        return dict(self.files) if sha == WORKTREE else super().tree(sha)

    def blobs(self, ids: Sequence[str]) -> Iterator[tuple[str, bytes | None]]:
        elsewhere = dict(super().blobs([i for i in ids if i not in self._on_disk]))
        for blob in ids:
            if blob in self._on_disk:
                try:
                    yield blob, (self.path / self._on_disk[blob]).read_bytes()
                except OSError:
                    yield blob, None
            else:
                yield blob, elsewhere.get(blob)


def _git_hash(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _digest(value: object) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True).encode(), usedforsecurity=False).hexdigest()


def _key(mod: Data) -> str:
    """What names a box across builds. Box ids (n0, n1 ...) are numbered by sorted name, so a new
    file renumbers them; the file path (or the package name, for a box of untouched code) stays."""
    return str(mod["file"] or "pkg:" + mod["name"])


def _print(mod: Data) -> tuple[str, str, dict[str, str]]:
    """A fingerprint of one drawn module: its status, its file text now, each of its functions."""
    text = mod.get("file_now") or ""
    code = {f["name"]: "\n".join(text.split("\n")[f["hstart"] - 1 : f["hend"]]) for f in mod["fns"] if f.get("hstart")}
    return mod["status"], _digest(text), {f["name"]: _digest([f, code.get(f["name"])]) for f in mod["fns"]}


def fresh(before: Data | None, data: Data, files: Sequence[str], at: str) -> Data:
    """What differs between two builds: the boxes and functions to mark as just changed."""
    mods: list[str] = []
    fns: list[list[str]] = []
    if before is not None:
        old = {_key(m): _print(m) for m in before["mods"].values()}
        for mid, mod in data["mods"].items():
            if mod["status"] == "other":
                continue
            now, was = _print(mod), old.get(_key(mod))
            if now != was:
                mods.append(mid)
                fns += [[mid, name] for name, digest in now[2].items() if not was or was[2].get(name) != digest]
    return {"mods": sorted(mods), "fns": sorted(fns), "at": at, "files": sorted(files)}


class _Hub:
    """What the server shares between the polling thread and the request threads."""

    def __init__(self) -> None:
        self.cond = threading.Condition()
        self.version = 0
        self.data: Data = {}
        self.html: str | None = None  # the page for `version`, made on first request
        self.problem: tuple[int, str] | None = None  # (counter, message) while the last build failed
        self.events = 0  # counts builds and problems; a stream compares it to know something is new
        self.streams = 0  # pages that have connected to the stream of events since the start
        self.stopping = False

    def wait_for_news(self, seen: int, timeout: float) -> None:
        """Wait, holding `cond`, until something happened since event count `seen`, or stop."""
        self.cond.wait_for(lambda: self.stopping or self.events != seen, timeout=timeout)

    def page(self) -> str:
        with self.cond:
            data, html = self.data, self.html
        if html is None:
            html = page.render(data)
            with self.cond:
                if data is self.data:
                    self.html = html
        return html


class Watcher:
    """Serve the working tree against `base` and rebuild when source files change."""

    def __init__(
        self,
        repo: Repo,
        base: str,
        *,
        port: int = 0,
        interval: float = POLL,
        heartbeat: float = HEARTBEAT,
        use_cache: bool = True,
        flows: Path | None = None,
    ):
        self.repo = WorkingRepo(repo.path)
        self.flows = flows  # a flows file an agent writes; read again on every build, and may not exist yet
        self.base = self.repo.commit(base)  # fixed now, so a commit made later does not move it
        self.interval, self.heartbeat, self.use_cache = interval, heartbeat, use_cache
        self.hub = _Hub()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._failed: ChangemapError | None = None
        self._threads: list[threading.Thread] = []
        self._server = _make_server(self, port)
        self.port: int = self._server.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def start(self) -> None:
        """Make the first build, then serve and watch in background threads."""
        for target in (self._poll, lambda: self._server.serve_forever(poll_interval=0.1)):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self._threads.append(thread)
        self._ready.wait()
        if self._failed:
            self.stop()
            raise self._failed

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        with self.hub.cond:
            self.hub.stopping = True
            self.hub.cond.notify_all()
        if self._threads:
            self._server.shutdown()
        self._server.server_close()
        for thread in self._threads:
            thread.join(timeout=5)

    def wait(self) -> None:
        """Block until stop() is called or the user presses Ctrl-C."""
        while not self._stop.wait(0.5):
            pass

    def post(self, path: str, body: bytes, token: str) -> tuple[HTTPStatus, Data]:
        """What the page may send. A watch of the working tree takes nothing."""
        return HTTPStatus.NOT_FOUND, {}

    # polling ------------------------------------------------------------------------------

    def _stamps(self) -> dict[str, Stamp]:
        """The source files' stamps, and the flows file's, so a new flows file redraws the page too."""
        found = self.repo.stamps()
        if self.flows:
            try:
                info = os.stat(self.flows)
            except OSError:
                return found
            found[str(self.flows)] = (info.st_mtime_ns, info.st_size)
        return found

    def _poll(self) -> None:
        cache = Cache(enabled=self.use_cache)
        try:
            seen = self._stamps()
            self._rebuild(cache, set(), first=True)
        except ChangemapError as problem:
            self._failed = problem
            return
        finally:
            self._ready.set()
        pending: set[str] = set()
        first_change = 0.0
        broken = False  # the file listing failed last time
        while not self._stop.wait(self.interval):
            try:
                now = self._stamps()
            except ChangemapError as problem:
                self._problem(str(problem))
                broken = True
                continue
            moved = {p for p in now.keys() | seen.keys() if now.get(p) != seen.get(p)}
            seen = now
            if moved and not pending:
                first_change = time.monotonic()
            pending |= moved
            # Build when a whole tick passed with no save, or the burst has gone on too long.
            quiet = not moved and (pending or broken)
            if quiet or (pending and time.monotonic() - first_change > MAX_WAIT):
                self._rebuild(cache, pending)
                pending, broken = set(), False
        cache.close()

    def _rebuild(self, cache: Cache, changed: set[str], first: bool = False) -> None:
        hub = self.hub
        try:
            self.repo.refresh(self.repo.stamps())
            data = pipeline.build(
                self.repo,
                self.base,
                WORKTREE,
                cache=cache,
                title="Working tree",
                url="",
                agent_flows=self.flows,
                watching=True,
            )
        except ChangemapError as problem:
            self._problem(str(problem))
            return
        except Exception as crash:  # keep serving the last good page whatever went wrong
            self._problem(f"changemap could not rebuild ({type(crash).__name__}). Save the file again.")
            return
        data["hsha"] = WORKTREE
        skipped = len(data.get("skipped", ()))
        if not first and skipped > len(hub.data.get("skipped", ())):
            self._problem(self._unreadable(sorted(changed)))
            return
        at = _now()
        before = hub.data or None
        for note in data.get("flow_notes", ()):
            if note not in hub.data.get("flow_notes", ()):
                print(note, file=sys.stderr, flush=True)
        marks = fresh(before, data, sorted(changed), at)
        with hub.cond:
            hub.version += 1
            data["watch"] = {"version": hub.version, "fresh": marks, "live": True}
            hub.data, hub.html, hub.problem = data, None, None
            hub.events += 1
            hub.cond.notify_all()
        if not first:
            print(f"Rebuilt ({len(changed)} file(s) changed).", file=sys.stderr, flush=True)

    def _unreadable(self, changed: list[str]) -> str:
        """Say which of the changed files could not be read, when that can be found out."""
        bad = []
        for name in changed:
            reader = readers.for_path(name)
            try:
                source = (self.repo.path / name).read_bytes()
            except OSError:
                continue
            if reader and reader.parse(source) is None:
                bad.append(name)
        if bad:
            more = f" and {len(bad) - 3} more" if len(bad) > 3 else ""
            return f"Could not read {', '.join(bad[:3])}{more}. Showing the last good map; fix the file and save."
        return "A source file could not be read. Showing the last good map; fix the file and save."

    def _problem(self, message: str) -> None:
        hub = self.hub
        with hub.cond:
            if hub.problem and hub.problem[1] == message:
                return
            hub.events += 1
            hub.problem = (hub.events, message)
            hub.cond.notify_all()
        print(message, file=sys.stderr, flush=True)


# server -----------------------------------------------------------------------------------


class Served(Protocol):
    """What the server needs of the thing it serves: a watch of the working tree, or of a plan."""

    hub: _Hub
    port: int
    heartbeat: float

    def post(self, path: str, body: bytes, token: str) -> tuple[HTTPStatus, Data]: ...


def _make_server(watcher: Served, port: int) -> ThreadingHTTPServer:
    hub = watcher.hub

    class Handler(BaseHTTPRequestHandler):
        server_version = "changemap"

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _ours(self) -> bool:
            # Only this machine, under its own name: a page on another site cannot read the code.
            return self.headers.get("Host", "") in (f"127.0.0.1:{watcher.port}", f"localhost:{watcher.port}")

        def do_POST(self) -> None:
            """The page's own answers to a plan. Anything else, or anything too big, is refused unread."""
            try:
                size = int(self.headers.get("Content-Length", "") or -1)
            except ValueError:
                size = -1
            if not self._ours() or self.headers.get("Content-Type", "") != "application/json":
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if size < 0 or size > MAX_POST:
                self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            try:
                body = self.rfile.read(size)
                status, reply = watcher.post(urlsplit(self.path).path, body, self.headers.get("X-Changemap-Token", ""))
                if status != HTTPStatus.OK:
                    self.send_error(status)
                else:
                    self._send("application/json", json.dumps(reply).encode())
            except (ConnectionError, TimeoutError):
                pass

        def do_GET(self) -> None:
            if not self._ours():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            url = urlsplit(self.path)
            try:
                if url.path == "/":
                    self._send("text/html; charset=utf-8", hub.page().encode("utf-8"))
                elif url.path == "/data.json":
                    with hub.cond:
                        data = hub.data
                    self._send("application/json", json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())
                elif url.path == "/events":
                    since = int((parse_qs(url.query).get("since") or ["0"])[0] or 0)
                    self._events(since)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            except (ConnectionError, TimeoutError, ValueError):
                pass  # the tab went away

        def _send(self, kind: str, body: bytes) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _events(self, since: int) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.wfile.write(b"retry: 2000\n\n")
            with hub.cond:
                hub.streams += 1
            # A page that loaded an older build is told at once; so is one that opens during a problem.
            sent = since
            seen = -1
            while True:
                with hub.cond:
                    if seen >= 0:
                        hub.wait_for_news(seen, watcher.heartbeat)
                    if hub.stopping:
                        return
                    news = seen < 0 or hub.events != seen
                    seen, version, problem = hub.events, hub.version, hub.problem
                    at = hub.data["watch"].get("fresh", {}).get("at") or _now()
                if not news:
                    self.wfile.write(b": still here\n\n")
                else:
                    if version != sent:
                        sent = version
                        self._write("build", {"version": version, "at": at})
                    if problem:
                        self._write("problem", {"message": problem[1], "at": _now()})
                self.wfile.flush()

        def _write(self, name: str, payload: Data) -> None:
            self.wfile.write(f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode())

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def run(
    repo: Repo,
    base: str,
    *,
    port: int = 0,
    open_browser: bool = False,
    use_cache: bool = True,
    flows: Path | None = None,
) -> int:
    """`changemap --watch`: serve until Ctrl-C."""
    try:
        watcher = Watcher(repo, base, port=port, use_cache=use_cache, flows=flows)
    except OSError:
        raise ChangemapError(f"Could not use port {port}. Pick another with --port.") from None
    watcher.start()
    print(f"Watching the working tree against {watcher.base[:7]}. Open {watcher.url}  (Ctrl-C to stop)", flush=True)
    if open_browser:
        webbrowser.open(watcher.url)
    try:
        watcher.wait()
    except KeyboardInterrupt:
        pass
    finally:
        watcher.stop()
    print("Stopped watching.", file=sys.stderr)
    return 0

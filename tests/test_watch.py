"""`changemap --watch`: the server, the change detection and what it marks as just changed."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from changemap import page, watch
from changemap.git import Repo
from conftest import Project

WAIT = 10.0  # the longest any wait may take; a pass is far quicker

HELLO = "def greet(name):\n    return 'hello ' + name\n\n\ndef bye():\n    return 'bye'\n"
LIB = "def helper():\n    return 1\n"


class Client:
    """One open tab: the page, the data and the event stream of a running watcher."""

    def __init__(self, port: int):
        self.port = port

    def get(self, path: str) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            conn.request("GET", path)
            reply = conn.getresponse()
            return reply.status, reply.read()
        finally:
            conn.close()

    def data(self) -> dict[str, Any]:
        status, body = self.get("/data.json")
        assert status == 200
        parsed: dict[str, Any] = json.loads(body)
        return parsed

    def stream(self, since: int = 0) -> Stream:
        return Stream(self.port, since)


class Stream:
    """Server-Sent Events read on a thread, so a test waits with a timeout and never hangs."""

    def __init__(self, port: int, since: int):
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.comments = 0
        self.cond = threading.Condition()
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=WAIT)
        self.conn.request("GET", f"/events?since={since}")
        self.reply = self.conn.getresponse()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        name = ""
        try:
            while line := self.reply.fp.readline():
                text = line.decode().rstrip("\n")
                with self.cond:
                    if text.startswith("event: "):
                        name = text[7:]
                    elif text.startswith("data: "):
                        self.events.append((name, json.loads(text[6:])))
                    elif text.startswith(":"):
                        self.comments += 1
                    self.cond.notify_all()
        except (OSError, ValueError):
            pass

    def wait_for(self, name: str, after: int = 0) -> dict[str, Any]:
        """The payload of the first event called `name` after the first `after` events."""
        with self.cond:
            ok = self.cond.wait_for(lambda: any(n == name for n, _ in self.events[after:]), timeout=WAIT)
            assert ok, f"no '{name}' event within {WAIT}s; got {self.events}"
            return next(p for n, p in self.events[after:] if n == name)

    def close(self) -> None:
        self.conn.close()


@pytest.fixture
def repo(project: Project) -> Project:
    project.commit({"app/__init__.py": "", "app/hello.py": HELLO, "app/lib.py": LIB, ".gitignore": "*.log\nbuild/\n"})
    project.git("checkout", "-q", "-b", "work")
    return project


Start = Callable[..., tuple[watch.Watcher, Client]]


@pytest.fixture
def start(repo: Project) -> Iterator[Start]:
    made: list[watch.Watcher] = []

    def go(**options: Any) -> tuple[watch.Watcher, Client]:
        watcher = watch.Watcher(Repo.open(repo.path), "main", interval=0.05, heartbeat=0.2, **options)
        made.append(watcher)
        watcher.start()
        return watcher, Client(watcher.port)

    yield go
    for watcher in made:
        watcher.stop()


def write(project: Project, name: str, text: str) -> None:
    target = project.path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode())


def module_id(data: dict[str, Any], file: str) -> str:
    return str(next(k for k, m in data["mods"].items() if m["file"] == file))


def test_serves_page_and_data(start: Start) -> None:
    watcher, client = start()
    status, body = client.get("/")
    assert status == 200
    assert page.PLACEHOLDER not in body.decode()
    assert b'"live":true' in body
    data = client.data()
    assert data["watch"] == {
        "version": 1,
        "fresh": {"mods": [], "fns": [], "at": data["watch"]["fresh"]["at"], "files": []},
        "live": True,
    }
    assert data["hsha"] == "worktree"
    assert client.get("/nothing")[0] == 404
    assert watcher._server.server_address[0] == "127.0.0.1"
    assert watcher.url == f"http://127.0.0.1:{watcher.port}/"


def test_refuses_a_page_from_another_host(start: Start) -> None:
    watcher, _ = start()
    conn = http.client.HTTPConnection("127.0.0.1", watcher.port, timeout=WAIT)
    conn.request("GET", "/data.json", headers={"Host": "evil.example"})
    assert conn.getresponse().status == 403


def test_uncommitted_edit_is_built_and_marked(repo: Project, start: Start) -> None:
    _, client = start()
    stream = client.stream(since=1)
    write(repo, "app/hello.py", HELLO.replace("'hello '", "'hi '"))
    event = stream.wait_for("build")
    assert event["version"] == 2
    data = client.data()
    hello = module_id(data, "app/hello.py")
    assert data["watch"]["version"] == 2
    assert data["watch"]["fresh"]["mods"] == [hello]
    assert data["watch"]["fresh"]["fns"] == [[hello, "greet"]]
    assert data["watch"]["fresh"]["files"] == ["app/hello.py"]
    assert [f["name"] for f in data["mods"][hello]["fns"]] == ["greet"]
    stream.close()


def test_new_untracked_file_is_picked_up_and_ids_follow_the_file(repo: Project, start: Start) -> None:
    _, client = start()
    write(repo, "app/hello.py", HELLO + "\n\ndef extra():\n    return 2\n")
    stream = client.stream(since=1)
    stream.wait_for("build")
    before = client.data()
    write(repo, "app/aaa.py", "def first():\n    return 0\n")  # sorts before the others: ids shift
    stream.wait_for("build", after=len(stream.events))
    data = client.data()
    assert "app/aaa.py" in {m["file"] for m in data["mods"].values()}
    assert module_id(before, "app/hello.py") != module_id(data, "app/hello.py")
    new = module_id(data, "app/aaa.py")
    assert data["watch"]["fresh"]["mods"] == [new]  # hello.py moved to another id but did not change
    assert data["mods"][new]["status"] == "new"
    stream.close()


def test_ignored_files_do_not_trigger(repo: Project, start: Start) -> None:
    _, client = start()
    stream = client.stream(since=1)
    write(repo, "debug.log", "x")
    write(repo, "build/gen.py", "def g():\n    return 1\n")  # ignored source file
    time.sleep(0.4)  # many polls; nothing may come of them
    assert client.data()["watch"]["version"] == 1
    assert not [e for e in stream.events if e[0] == "build"]
    stream.close()


def test_files_without_a_reader_are_built_and_listed_as_also_changed(repo: Project, start: Start) -> None:
    repo.commit({"README.md": "one\n", "old.txt": "gone\n"})
    repo.git("branch", "-f", "main")
    _, client = start()
    stream = client.stream(since=1)
    write(repo, "README.md", "one\ntwo\n")
    stream.wait_for("build")
    write(repo, "notes.txt", "a\nb\n")  # untracked
    (repo.path / "old.txt").unlink()  # tracked, deleted
    stream.wait_for("build", after=len(stream.events))
    rows = {r["path"]: (r["state"], r["lines"]) for r in client.data()["other"]}
    assert rows == {"README.md": ("changed", [1, 0]), "notes.txt": ("new", [2, 0]), "old.txt": ("deleted", [0, 1])}
    stream.close()


def test_syntax_error_keeps_last_good_data_then_recovers(repo: Project, start: Start) -> None:
    _, client = start()
    stream = client.stream(since=1)
    write(repo, "app/hello.py", HELLO.replace("'hello '", "'hi '"))
    stream.wait_for("build")
    good = client.data()
    seen = len(stream.events)
    write(repo, "app/hello.py", "def greet(name:\n    return\n")
    problem = stream.wait_for("problem", after=seen)
    assert "app/hello.py" in problem["message"]
    assert client.data() == good
    assert client.get("/")[0] == 200
    late = client.stream(since=good["watch"]["version"])  # a tab opened now hears of the problem too
    assert "app/hello.py" in late.wait_for("problem")["message"]
    late.close()
    seen = len(stream.events)
    write(repo, "app/hello.py", HELLO.replace("'hello '", "'hey '"))
    assert stream.wait_for("build", after=seen)["version"] == good["watch"]["version"] + 1
    assert client.data()["watch"]["fresh"]["fns"]
    stream.close()


def test_many_tabs_and_a_tab_that_leaves(repo: Project, start: Start) -> None:
    _, client = start()
    streams = [client.stream(since=1) for _ in range(4)]
    streams[0].close()
    write(repo, "app/lib.py", LIB.replace("1", "2"))
    for stream in streams[1:]:
        assert stream.wait_for("build")["version"] == 2
    write(repo, "app/lib.py", LIB.replace("1", "3"))  # writing to the closed tab must not hurt the rest
    for stream in streams[1:]:
        assert stream.wait_for("build", after=1)["version"] == 3
        stream.close()


def test_a_tab_that_missed_a_build_is_told_at_once(repo: Project, start: Start) -> None:
    _, client = start()
    first = client.stream(since=1)
    write(repo, "app/lib.py", LIB.replace("1", "2"))
    first.wait_for("build")
    late = client.stream(since=1)  # loaded version 1, connects after version 2 exists
    assert late.wait_for("build")["version"] == 2
    late.close()
    first.close()


def test_heartbeat_keeps_the_stream_open(start: Start) -> None:
    _, client = start()
    stream = client.stream(since=1)
    deadline = time.monotonic() + WAIT
    while stream.comments < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert stream.comments >= 2
    stream.close()


def test_stop_closes_the_port_and_open_streams(start: Start) -> None:
    watcher, client = start()
    stream = client.stream(since=1)
    port = watcher.port
    watcher.stop()
    deadline = time.monotonic() + WAIT
    while stream.reply.fp is not None and not stream.reply.isclosed() and time.monotonic() < deadline:
        if not stream.reply.fp.readline():
            break
    with pytest.raises((ConnectionRefusedError, TimeoutError)):
        socket.create_connection(("127.0.0.1", port), timeout=1)


def test_working_tree_reads_like_git(repo: Project) -> None:
    """Blob ids match `git hash-object`, so unchanged files meet the cache and the base."""
    write(repo, "app/new.py", "def n():\n    return 1\n")
    work = watch.WorkingRepo(repo.path)
    work.refresh(work.stamps())
    for name in ("app/hello.py", "app/new.py"):
        assert work.files[name] == repo.git("hash-object", name)
    assert work.files["app/hello.py"] == work.tree(work.commit("main"))["app/hello.py"]
    assert "debug.log" not in work.files


def test_a_deleted_file_is_gone_from_the_map(repo: Project, start: Start) -> None:
    _, client = start()
    stream = client.stream(since=1)
    (repo.path / "app" / "lib.py").unlink()
    stream.wait_for("build")
    data = client.data()
    gone = module_id(data, "app/lib.py")
    assert data["mods"][gone]["status"] == "gone"
    assert data["watch"]["fresh"]["mods"] == [gone]
    stream.close()


def test_watch_reads_the_flows_file_again_and_survives_a_bad_one(repo: Project, start: Start, tmp_path: Path) -> None:
    flows = tmp_path / "flows.json"  # not there yet
    _, client = start(flows=flows)
    assert client.data()["flows"] == []
    stream = client.stream(since=1)
    flows.write_text(json.dumps({"flows": [{"title": "Greeting", "steps": ["app.hello:greet"]}]}))
    stream.wait_for("build")
    assert [(f["label"], f["by"]) for f in client.data()["flows"]] == [("Greeting", "agent")]
    flows.write_text("{")  # half written
    stream.wait_for("build", after=1)
    data = client.data()
    assert data["flows"] == [] and "not valid JSON" in data["flow_notes"][0]
    stream.close()

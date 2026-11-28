"""Reading a change from a server with no clone. A local bare repository over file:// is the server."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from changemap import remote
from changemap.cache import Cache
from conftest import Project, RunCli

FILTER = ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant")


@pytest.fixture(autouse=True)
def _hermetic_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """No user or system git settings, no password prompt, no helper program: the same on every machine."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    for name in ("GIT_ASKPASS", "SSH_ASKPASS", "GIT_DIR", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)


class Server(NamedTuple):
    project: Project
    bare: Path
    url: str
    base: str
    head: str


@pytest.fixture
def server(project: Project, tmp_path: Path) -> Server:
    """A project with a base and a pull-request head, and a bare copy of it that git reads over file://."""
    base = project.commit({"a.py": "def f():\n    return 1\n", "b.py": "def g():\n    return 2\n", "n.txt": "x\n"})
    project.commit({"main_only.py": "def m():\n    pass\n"}, message="main moves on")
    project.git("checkout", "-q", "-b", "topic", base)
    head = project.commit({"a.py": "from b import g\n\n\ndef f():\n    return g()\n"}, message="f calls g")
    project.git("checkout", "-q", "main")
    bare = tmp_path / "server.git"
    project.git("clone", "-q", "--bare", str(project.path), str(bare))
    subprocess.run(["git", "update-ref", "refs/pull/7/head", head], cwd=bare, check=True)
    for key in FILTER:
        _config(bare, key, "true")
    return Server(project, bare, bare.as_uri(), base, head)


def _config(bare: Path, key: str, value: str) -> None:
    subprocess.run(["git", "config", key, value], cwd=bare, check=True)


def _page(run_cli: RunCli, tmp_path: Path, *args: str) -> dict[str, object]:
    out = tmp_path / "data.json"
    code, _, err = run_cli(*args, "--out", str(tmp_path / "p.html"), "--json", str(out))
    assert code == 0, err
    data: dict[str, object] = json.loads(out.read_text(encoding="utf-8"))
    return data


def test_pull_request_refs_give_the_same_page_data_as_a_local_run(
    server: Server, tmp_path: Path, run_cli: RunCli
) -> None:
    project, _, url, base, head = server
    local = _page(run_cli, tmp_path, base, head, "--repo", str(project.path), "--no-cache")
    far = _page(run_cli, tmp_path, "--remote", url, base, "refs/pull/7/head", "--no-cache")
    assert far == local


def test_only_the_files_a_reader_reads_are_fetched(server: Server) -> None:
    url, base, head = server.url, server.base, server.head
    target = remote.parse([base, head], url)
    assert target is not None
    repo = remote.bare_repo(target)
    remote.fetch(repo, target, Cache(enabled=False))
    # a.py (two versions) and b.py: three source files; the .txt file and main_only.py are never asked for
    assert remote.stats["wanted"] == remote.stats["fetched"] == 3
    absent = remote._absent(repo, sorted(repo.tree(head).values()))
    assert len(absent) == 1  # n.txt, still on the server


def test_a_server_without_filter_support_still_works(server: Server, tmp_path: Path, run_cli: RunCli) -> None:
    project, bare, url, base, head = server
    _config(bare, FILTER[0], "false")
    local = _page(run_cli, tmp_path, base, head, "--repo", str(project.path), "--no-cache")
    far = _page(run_cli, tmp_path, "--remote", url, base, head, "--no-cache")
    assert far == local


def test_a_bad_address_is_one_plain_sentence(tmp_path: Path, run_cli: RunCli) -> None:
    for args in (
        ("--remote", (tmp_path / "nothing.git").as_uri(), "main", "topic"),
        ("https://example.invalid/some/page",),
        ("https://bitbucket.org/team/repo/pull-requests/3",),
        ("--remote", (tmp_path / "nothing.git").as_uri(), "main"),
    ):
        code, out, err = run_cli(*args)
        assert code == 2 and out == ""
        problem = [line for line in err.splitlines() if line.startswith("changemap: ")]
        assert len(problem) == 1 and err.splitlines()[-1] == problem[0] and "Traceback" not in err


def test_web_addresses_are_understood() -> None:
    pull = remote.parse(["https://github.com/o/r/pull/12/files"], None)
    assert pull and (pull.kind, pull.number, pull.url) == ("github", 12, "https://github.com/o/r")
    compare = remote.parse(["https://github.com/o/r/compare/main...topic"], None)
    assert compare and (compare.base, compare.head, compare.since_fork) == ("main", "topic", True)
    merge = remote.parse(["https://gitlab.com/g/sub/p/-/merge_requests/5"], None)
    assert merge and (merge.kind, merge.number, merge.url) == ("gitlab", 5, "https://gitlab.com/g/sub/p")
    assert remote.parse(["main", "topic"], None) is None


def test_a_pull_request_uses_the_servers_answers(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    url, base, head = server.url, server.base, server.head
    monkeypatch.setattr(remote, "_api", lambda host, path: {"title": "Make f call g", "base": {"sha": base}})
    target = remote.Target(url=url, kind="github", number=7, host="github.com", path="o/r")
    repo = remote.bare_repo(target)
    got = remote.fetch(repo, target, Cache(enabled=False))
    assert got[:3] == (base, head, "Make f call g")


def test_the_address_never_shows_a_token() -> None:
    assert remote.clean("https://user:secret@example.com/o/r") == "https://example.com/o/r"

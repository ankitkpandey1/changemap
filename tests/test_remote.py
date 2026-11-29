"""Reading a change from a server with no clone. A local bare repository over file:// is the server."""

from __future__ import annotations

import http.server
import io
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import pytest

from changemap import cli, remote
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
    project.git("checkout", "-q", "-b", "test-merge", "main")
    project.git("merge", "-q", "--no-ff", "-m", "merge", "topic")  # what a site keeps as refs/pull/7/merge
    merge = project.git("rev-parse", "HEAD")
    project.git("checkout", "-q", "main")
    bare = tmp_path / "server.git"
    project.git("clone", "-q", "--bare", str(project.path), str(bare))
    subprocess.run(["git", "update-ref", "refs/pull/7/head", head], cwd=bare, check=True)
    subprocess.run(["git", "update-ref", "refs/pull/7/merge", merge], cwd=bare, check=True)
    subprocess.run(["git", "branch", "-q", "-D", "test-merge"], cwd=bare, check=True)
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


def _problem(err: str) -> str:
    """The one plain sentence a failed run ends with."""
    lines = [line for line in err.splitlines() if line.startswith("changemap: ")]
    assert len(lines) == 1 and err.splitlines()[-1] == lines[0] and "Traceback" not in err, err
    return lines[0]


def _github(server: Server, number: int = 7) -> remote.Target:
    return remote.Target(url=server.url, kind="github", number=number, host="github.com", path="o/r", site="github")


def _api_says(monkeypatch: pytest.MonkeyPatch, base: str) -> None:
    monkeypatch.setattr(remote, "_api", lambda host, path: {"title": "Make f call g", "base": {"sha": base}})


def test_pull_request_refs_give_the_same_page_data_as_a_local_run(
    server: Server, tmp_path: Path, run_cli: RunCli
) -> None:
    local = _page(run_cli, tmp_path, server.base, server.head, "--repo", str(server.project.path), "--no-cache")
    far = _page(run_cli, tmp_path, "--remote", server.url, server.base, "refs/pull/7/head", "--no-cache")
    for page in (local, far):
        page.pop("commits", None)  # a remote read may be shallow: its history is not always listed
    assert far == local


def test_only_the_files_a_reader_reads_are_fetched(server: Server) -> None:
    target = remote.parse([server.base, server.head], server.url)
    assert target is not None
    repo = remote.bare_repo(target)
    remote.fetch(repo, target, Cache(enabled=False))
    # a.py (two versions) and b.py: three source files; the .txt file and main_only.py are never asked for
    assert remote.stats["wanted"] == remote.stats["fetched"] == 3
    assert len(remote._absent(repo, sorted(repo.tree(server.head).values()))) == 1  # n.txt, still on the server


def test_a_server_without_filter_support_still_works(server: Server, tmp_path: Path, run_cli: RunCli) -> None:
    _config(server.bare, FILTER[0], "false")
    local = _page(run_cli, tmp_path, server.base, server.head, "--repo", str(server.project.path), "--no-cache")
    far = _page(run_cli, tmp_path, "--remote", server.url, server.base, server.head, "--no-cache")
    for page in (local, far):
        page.pop("commits", None)  # a remote read may be shallow: its history is not always listed
    assert far == local


def test_a_server_that_refuses_shallow_fetches_is_asked_again_without_depth(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, asked = remote._fetch, []

    def fetch(repo: object, target: remote.Target, source: str, specs: object, options: list[str] = []) -> None:  # noqa: B006
        asked.append(list(options))
        if "--depth=1" in options:
            raise remote.Unclear("no shallow")
        real(repo, target, source, specs, options)  # type: ignore[arg-type]

    monkeypatch.setattr(remote, "_fetch", fetch)
    target = remote.parse([server.base, server.head], server.url)
    assert target is not None
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[:2] == (server.base, server.head) and ["--filter=blob:none"] in asked


def test_a_server_that_gives_no_commit_by_id_is_read_through_its_test_merge(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # protocol 0 + no allowAnySHA1InWant: the base id and the single files cannot be asked for by name
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "protocol.version")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "0")
    _config(server.bare, FILTER[1], "false")
    _api_says(monkeypatch, server.base)
    target = _github(server)
    repo = remote.bare_repo(target)
    got = remote.fetch(repo, target, Cache(enabled=False))
    assert got[:3] == (server.base, server.head, "Make f call g")
    assert repo.git("rev-parse", "--verify", "--quiet", remote.MERGE_REF).returncode == 0  # the way it was found


def test_a_pull_request_with_no_web_api_is_read_through_its_test_merge(
    server: Server, tmp_path: Path, run_cli: RunCli
) -> None:
    target = remote.Target(url=server.url, kind="github", number=7, host="", path="o/r", site="github")
    repo = remote.bare_repo(target)
    got = remote.fetch(repo, target, Cache(enabled=False))
    assert got[:2] == (server.base, server.head)


def test_a_pull_request_uses_the_servers_answers(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    _api_says(monkeypatch, server.base)
    target = _github(server)
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[:3] == (server.base, server.head, "Make f call g")


def test_a_fork_head_is_fetched_from_the_fork(server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fork = tmp_path / "fork.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(server.bare), str(fork)], check=True)
    subprocess.run(["git", "branch", "-q", "-m", "topic", "feature"], cwd=fork, check=True)
    for key in FILTER:
        _config(fork, key, "true")
    server.bare.joinpath("refs", "heads", "topic").unlink(missing_ok=True)
    subprocess.run(["git", "branch", "-q", "-D", "topic"], cwd=server.bare, check=True)
    monkeypatch.setattr(remote, "_api", lambda host, path: {"merge_base_commit": {"sha": server.base}})
    target = remote.Target(
        url=server.url,
        kind="range",
        base="main",
        head="feature",
        since_fork=True,
        head_url=fork.as_uri(),
        site="github",
        host="h",
        path="o/r",
    )
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[:2] == (server.base, server.head)


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("https://github.com/o/r/pull/12/files?w=1#diff", ("github", 12, "https://github.com/o/r")),
        ("https://git.corp.example:8443/o/r/pull/3", ("github", 3, "https://git.corp.example:8443/o/r")),
        ("https://gitlab.com/g/sub/deep/p/-/merge_requests/5/diffs", ("gitlab", 5, "https://gitlab.com/g/sub/deep/p")),
        ("https://gitlab.corp.example/g/p/merge_requests/9", ("gitlab", 9, "https://gitlab.corp.example/g/p")),
        ("https://codeberg.org/o/r/pulls/4/files", ("gitea", 4, "https://codeberg.org/o/r")),
        (
            "https://dev.azure.com/org/proj/_git/repo/pullrequest/8?_a=files",
            ("azure", 8, "https://dev.azure.com/org/proj/_git/repo"),
        ),
        ("https://bitbucket.org/team/repo/pull-requests/3/diff", ("bitbucket", 3, "https://bitbucket.org/team/repo")),
    ],
)
def test_pull_request_addresses_are_understood(address: str, expected: tuple[str, int, str]) -> None:
    target = remote.parse([address], None)
    assert target and (target.kind, target.number, target.url) == expected


@pytest.mark.parametrize(
    ("address", "sides", "forked"),
    [
        ("https://github.com/o/r/compare/main...topic?expand=1", ("main", "topic", True), ("", "")),
        ("https://github.com/o/r/compare/v1.0..v2.0", ("v1.0", "v2.0", False), ("", "")),
        ("https://github.com/o/r/compare/0123abc...4567def.diff", ("0123abc", "4567def", True), ("", "")),
        (
            "https://github.com/o/r/compare/main...someone:fix/x",
            ("main", "fix/x", True),
            ("", "https://github.com/someone/r"),
        ),
        (
            "https://github.com/o/r/compare/main...someone:other:fix",
            ("main", "fix", True),
            ("", "https://github.com/someone/other"),
        ),
        ("https://gitlab.com/g/s/p/-/compare/main...topic", ("main", "topic", True), ("", "")),
    ],
)
def test_compare_addresses_are_understood(address: str, sides: tuple[str, str, bool], forked: tuple[str, str]) -> None:
    target = remote.parse([address], None)
    assert target and (target.base, target.head, target.since_fork) == sides
    assert (target.base_url, target.head_url) == forked


def test_a_bad_address_is_one_plain_sentence(tmp_path: Path, run_cli: RunCli) -> None:
    for args in (
        ("--remote", (tmp_path / "nothing.git").as_uri(), "main", "topic"),
        ("https://example.invalid/some/page",),
        ("https://bitbucket.example/team/repo/pull-requests/3",),
        ("--remote", (tmp_path / "nothing.git").as_uri(), "main"),
    ):
        code, out, err = run_cli(*args)
        assert code == 2 and out == ""
        _problem(err)


def test_the_address_never_shows_a_token() -> None:
    assert remote.clean("https://user:secret@example.com/o/r") == "https://example.com/o/r"
    assert remote.clean("https://ghp_secret@example.com/o/r") == "https://example.com/o/r"
    assert remote.clean("ssh://git:secret@example.com/o/r") == "ssh://git@example.com/o/r"
    assert remote.clean("ssh://git@example.com/o/r") == "ssh://git@example.com/o/r"
    assert remote.clean("git@example.com:o/r.git") == "git@example.com:o/r.git"


class _Locked(http.server.BaseHTTPRequestHandler):
    """A server for a private repository: every request wants a login."""

    def do_GET(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="private"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def test_a_private_repository_without_a_login_is_one_sentence_and_never_waits_for_a_password(
    tmp_path: Path, run_cli: RunCli
) -> None:
    web = http.server.HTTPServer(("127.0.0.1", 0), _Locked)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        address = f"http://tok3n:secret@127.0.0.1:{web.server_port}/o/r.git"
        started = time.monotonic()
        code, out, err = run_cli("--remote", address, "main", "topic")
        assert time.monotonic() - started < 30
    finally:
        web.shutdown()
    assert code == 2 and out == "" and "sign in" in _problem(err)
    assert "tok3n" not in err and "secret" not in err
    _, count, _ = remote.cache_summary()
    for config in remote.remotes_dir().glob("*.git/config"):
        assert "secret" not in config.read_text(encoding="utf-8")
    assert count == 1


def test_without_gh_the_unsigned_web_api_is_asked(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        asked.append(request.full_url)
        return io.BytesIO(json.dumps({"title": "From the API", "base": {"sha": server.base}}).encode())

    monkeypatch.setattr(remote, "_gh", lambda: None)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    target = _github(server)
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[2] == "From the API" and asked[0] == "https://api.github.com/repos/o/r/pulls/7"


@pytest.mark.parametrize(
    ("code", "words"),
    [(404, "private"), (403, "rate limit"), (429, "rate limit"), (500, "did not answer")],
)
def test_an_api_that_says_no_is_one_plain_sentence(
    code: int, words: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        raise urllib.error.HTTPError(request.full_url, code, "no", None, None)  # type: ignore[arg-type]

    monkeypatch.setattr(remote, "_gh", lambda: None)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    empty = tmp_path / "empty.git"
    subprocess.run(["git", "init", "-q", "--bare", str(empty)], check=True)
    target = remote.Target(url=empty.as_uri(), kind="gitea", number=2, host="codeberg.org", path="o/r", site="gitea")
    info = remote._request_info(target)
    assert words in info.problem and "\n" not in info.problem
    assert remote._request_info(replace(target, site="github")).problem == info.problem


def test_two_runs_at_once_on_one_remote_do_not_disturb_each_other(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("head", "merge"):
        subprocess.run(["git", "update-ref", f"refs/pull/8/{name}", f"refs/pull/7/{name}"], cwd=server.bare, check=True)
    results: dict[int, object] = {}

    def read(number: int) -> None:
        target = replace(_github(server, number), host="")
        try:
            got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
            results[number] = got[:2]
        except Exception as problem:
            results[number] = problem

    threads = [threading.Thread(target=read, args=(n,)) for n in (7, 8, 7, 8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert results == {7: (server.base, server.head), 8: (server.base, server.head)}


def test_a_run_waits_while_another_holds_the_remote(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    target = replace(_github(server), host="")
    repo = remote.bare_repo(target)
    done = threading.Event()

    def read() -> None:
        remote.fetch(repo, target, Cache(enabled=False))
        done.set()

    with remote._locked(repo.path):
        thread = threading.Thread(target=read)
        thread.start()
        assert not done.wait(1.5)
    assert done.wait(30)
    thread.join()


def test_what_an_interrupted_run_left_behind_does_not_stop_the_next(server: Server) -> None:
    target = replace(_github(server), host="")
    repo = remote.bare_repo(target)
    left = [repo.path / "shallow.lock", repo.path / "refs" / "changemap" / "head.lock"]
    left[1].parent.mkdir(parents=True, exist_ok=True)
    for lock in left:
        lock.write_text("", encoding="utf-8")
        os.utime(lock, (1, 1))
    (repo.path / "objects" / "pack" / "tmp_pack_x").write_bytes(b"half a pack")
    got = remote.fetch(repo, target, Cache(enabled=False))
    assert got[:2] == (server.base, server.head) and not any(lock.exists() for lock in left)


def test_a_damaged_remote_folder_is_made_again(server: Server) -> None:
    target = replace(_github(server), host="")
    first = remote.bare_repo(target)
    (first.path / "HEAD").write_text("garbage\n", encoding="utf-8")
    again = remote.bare_repo(target)
    assert again.path == first.path
    assert remote.fetch(again, target, Cache(enabled=False))[:2] == (server.base, server.head)


def test_remotes_nobody_read_for_a_month_are_deleted(server: Server) -> None:
    old = remote.remotes_dir() / "old-0123456789ab.git"
    (old / "objects").mkdir(parents=True)
    (old / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    month = time.time() - (remote.CACHE_DAYS + 1) * 86400
    os.utime(old, (month, month))
    remote.bare_repo(_github(server))
    assert not old.exists()
    folder, count, size = remote.cache_summary()
    assert folder.is_dir() and count == 1 and size > 0


def test_a_second_batch_of_files_can_be_asked_for_later(server: Server) -> None:
    target = remote.parse([server.base, server.head], server.url)
    assert target is not None
    repo = remote.bare_repo(target)
    remote.fetch(repo, target, Cache(enabled=False))
    notes = repo.tree(server.head)["n.txt"]
    assert remote.fetch_blobs(repo, target, [notes, notes]) == 1
    assert remote.fetch_blobs(repo, target, [notes]) == 0
    assert repo.git("cat-file", "-p", notes).stdout == b"x\n"


def test_azure_pull_requests_are_read_from_their_test_merge(server: Server) -> None:
    subprocess.run(["git", "update-ref", "refs/pull/9/merge", "refs/pull/7/merge"], cwd=server.bare, check=True)
    subprocess.run(["git", "update-ref", "-d", "refs/pull/7/head"], cwd=server.bare, check=True)
    target = remote.Target(
        url=server.url, kind="azure", number=9, host="dev.azure.com", path="o/p/_git/r", site="azure"
    )
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[:2] == (server.base, server.head)


def test_pr_in_a_clone_without_gh_reads_origin_with_no_web_api(
    server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_cli: RunCli
) -> None:
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", server.url, str(work)], check=True, capture_output=True)
    monkeypatch.setattr(cli, "_has_gh", lambda: False)
    local = _page(run_cli, tmp_path, server.base, server.head, "--repo", str(server.project.path), "--no-cache")
    far = _page(run_cli, tmp_path, "pr", "7", "--repo", str(work), "--no-cache")
    for page in (local, far):
        page.pop("commits", None)  # a remote read may be shallow: its history is not always listed
    assert far == local


def test_a_plan_is_judged_against_a_remote_pull_request(server: Server, tmp_path: Path, run_cli: RunCli) -> None:
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "version": 1,
                "source": "planned",
                "title": "f calls g",
                "base_sha": "",
                "note": "n",
                "entries": [],
                "modules": [{"path": "a.py", "status": "changed", "step": 1, "why": "w", "functions": ["f()"]}],
                "links": [],
            }
        ),
        encoding="utf-8",
    )
    code, _, err = run_cli(
        "--plan", str(plan), "--remote", server.url, server.base, server.head, "--out", str(tmp_path / "p.html")
    )
    assert code == 0 and "Judged the plan 'f calls g'" in err


def test_watch_with_an_address_stays_an_error(server: Server, run_cli: RunCli) -> None:
    code, _, err = run_cli("--watch", "--remote", server.url, server.base, server.head)
    assert code == 2 and "needs a local repository" in _problem(err)


def test_a_head_ref_the_server_does_not_keep_is_asked_for_by_its_id(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = remote.Info(title="T", base=server.base, head=server.head, fork_point=True)
    monkeypatch.setattr(remote, "_request_info", lambda target: info)
    target = remote.Target(url=server.url, kind="gitlab", number=3, host="h", path="g/p", site="gitlab")
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[:3] == (server.base, server.head, "T")


def test_a_branch_that_left_its_base_long_ago_gets_the_whole_history_as_a_last_resort(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = server.project
    project.git("checkout", "-q", "topic")
    for number in range(4):
        project.commit({f"extra{number}.py": f"x = {number}\n"})
    project.git("push", "-q", str(server.bare), "topic:refs/heads/long")
    project.git("checkout", "-q", "main")
    monkeypatch.setattr(remote, "DEEPEN", (1,))
    monkeypatch.setattr(remote, "_api_fork_point", lambda target, base, head: "")
    target = remote.Target(url=server.url, kind="range", base="main", head="long", since_fork=True)
    got = remote.fetch(remote.bare_repo(target), target, Cache(enabled=False))
    assert got[0] == server.base


def test_other_files_of_a_read_without_contents_have_no_line_counts_until_the_files_are_here(
    server: Server,
) -> None:
    from changemap import others

    server.project.git("checkout", "-q", "topic")
    head = server.project.commit({"n.txt": "x\ny\n"}, message="notes")
    server.project.git("push", "-q", str(server.bare), f"{head}:refs/pull/8/head")
    target = remote.parse([server.base, "refs/pull/8/head"], server.url)
    assert target is not None
    repo = remote.bare_repo(target)
    base, head, *_ = remote.fetch(repo, target, Cache(enabled=False))
    data: dict[str, object] = {"mods": {}}

    def notes(need: object) -> dict[str, object]:
        rows = others.collect(repo, base, head, data, need)["other"]  # type: ignore[arg-type]
        return next(r for r in rows if r["path"] == "n.txt")

    assert "lines" not in notes(None)
    assert notes(remote.needs(repo, target))["lines"] == [1, 0]

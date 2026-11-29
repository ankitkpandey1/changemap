"""The command line: what it prints, what it writes, and how it fails."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from changemap import __version__, cli
from changemap.page import PLACEHOLDER, render
from conftest import Project, RunCli


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"changemap {__version__}"


def test_two_commits_write_a_page_and_the_data(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    head = project.commit({"a.py": "def f():\n    return 1\n"}, message="make f return one")
    page, data = tmp_path / "out" / "p.html", tmp_path / "d.json"
    page.parent.mkdir()
    code, out, err = run_cli(base, head, "--repo", str(project.path), "--out", str(page), "--json", str(data))
    assert code == 0
    assert out.strip() == str(page.resolve())
    assert f"Compared {base} ({base[:7]}) with {head} ({head[:7]})." in err
    html = page.read_text(encoding="utf-8")
    assert PLACEHOLDER not in html
    written = json.loads(data.read_text(encoding="utf-8"))
    assert written["title"] == "make f return one"
    assert written["bsha"] == base and written["hsha"] == head
    assert written["counts"] == {"new": 0, "gone": 0, "changed": 1}


def test_no_arguments_compare_with_where_the_branch_left_main(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    fork = project.commit({"a.py": "def f():\n    pass\n"})
    project.git("checkout", "-q", "-b", "feature")
    head = project.commit({"a.py": "def f():\n    return 1\n"})
    project.git("checkout", "-q", "main")
    project.commit({"other.py": "x = 1\n"})  # main moves on; the merge base stays at `fork`
    project.git("checkout", "-q", "feature")
    data = tmp_path / "d.json"
    code, _, err = run_cli("--repo", str(project.path), "--out", str(tmp_path / "p.html"), "--json", str(data))
    assert code == 0
    assert f"Compared where this branch left main ({fork[:7]}) with HEAD ({head[:7]})." in err
    assert json.loads(data.read_text())["bsha"] == fork


def test_no_arguments_on_the_default_branch_say_what_to_do(project: Project, run_cli: RunCli) -> None:
    project.commit({"a.py": "x = 1\n"})
    code, _, err = run_cli("--repo", str(project.path))
    assert code == 2
    assert "nothing to compare" in err and "Traceback" not in err


def test_the_default_branch_can_be_master(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    project.git("branch", "-m", "master")
    fork = project.commit({"a.py": "x = 1\n"})
    project.git("checkout", "-q", "-b", "topic")
    project.commit({"a.py": "x = 2\n"})
    code, _, err = run_cli("--repo", str(project.path), "--out", str(tmp_path / "p.html"))
    assert code == 0 and f"left master ({fork[:7]})" in err


def test_a_folder_that_is_not_a_repository(tmp_path: Path, run_cli: RunCli) -> None:
    code, out, err = run_cli("--repo", str(tmp_path))
    assert code == 2
    assert out == ""
    assert "not inside a git repository" in err
    assert err.count("\n") == 1 and "Traceback" not in err


def test_a_missing_folder(tmp_path: Path, run_cli: RunCli) -> None:
    code, _, err = run_cli("--repo", str(tmp_path / "nope"))
    assert code == 2 and "does not exist" in err


def test_an_unknown_commit(project: Project, run_cli: RunCli) -> None:
    project.commit({"a.py": "x = 1\n"})
    code, _, err = run_cli("nope", "HEAD", "--repo", str(project.path))
    assert code == 2 and "does not know the commit 'nope'" in err


def test_one_commit_alone_is_refused(project: Project, run_cli: RunCli) -> None:
    project.commit({"a.py": "x = 1\n"})
    code, _, err = run_cli("HEAD", "--repo", str(project.path))
    assert code == 2 and "Give two commits" in err


def test_a_repository_without_python_still_gets_a_page(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"notes.txt": "one\n"})
    head = project.commit({"notes.txt": "two\n"})
    page = tmp_path / "p.html"
    code, _, _ = run_cli(base, head, "--repo", str(project.path), "--out", str(page))
    assert code == 0
    assert "No source files were found" in page.read_text(encoding="utf-8")


def test_the_same_commit_twice_says_there_is_nothing_to_compare(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    only = project.commit({"a.py": "def f():\n    pass\n"})
    page = tmp_path / "p.html"
    code, _, err = run_cli(only, only, "--repo", str(project.path), "--out", str(page))
    assert code == 0
    said = "Both names are the same commit, so there is nothing to compare. Give two different commits."
    assert said in err
    assert said in page.read_text(encoding="utf-8")


def test_a_change_with_no_source_file_says_so_in_the_terminal(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    head = project.commit({"README.md": "x\n"})
    code, _, err = run_cli(base, head, "--repo", str(project.path), "--out", str(tmp_path / "p.html"))
    assert code == 0 and "No source files changed between these two commits." in err


def test_stay_without_a_served_plan_says_what_it_goes_with(project: Project, run_cli: RunCli) -> None:
    project.commit({"a.py": "def f():\n    pass\n"})
    code, _, err = run_cli("--stay", "--repo", str(project.path))
    assert code == 2 and "--stay goes with a served plan" in err


def test_unreadable_files_are_mentioned_not_fatal(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"ok.py": "x = 1\n"})
    head = project.commit({"bad.py": "def (:\n", "ok.py": "x = 2\n"})
    code, _, err = run_cli(base, head, "--repo", str(project.path), "--out", str(tmp_path / "p.html"))
    assert code == 0 and "Skipped 1 source file" in err


def test_pull_request_without_gh_or_origin_is_a_plain_sentence(
    project: Project, monkeypatch: pytest.MonkeyPatch, run_cli: RunCli
) -> None:
    project.commit({"a.py": "x = 1\n"})
    monkeypatch.setattr(cli, "_has_gh", lambda: False)
    code, _, err = run_cli("pr", "5", "--repo", str(project.path))
    assert code == 2 and "no `origin`" in err


def test_pull_request_needs_a_number(project: Project, run_cli: RunCli) -> None:
    project.commit({"a.py": "x = 1\n"})
    code, _, err = run_cli("pr", "--repo", str(project.path))
    assert code == 2 and "pull request number" in err


def test_an_unwritable_output_path(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"a.py": "x = 1\n"})
    head = project.commit({"a.py": "x = 2\n"})
    code, _, err = run_cli(base, head, "--repo", str(project.path), "--out", str(tmp_path / "missing" / "p.html"))
    assert code == 2 and "Could not write" in err


def test_the_data_cannot_break_out_of_the_page() -> None:
    page = render({"title": "</script><!-- <script>alert(1)</script>", "mods": {}})
    start = page.index('id="changemap-data"')
    body = page[page.index(">", start) + 1 : page.index("</script>", start)]
    assert "<!--" not in body and "</" not in body
    assert json.loads(body)["title"] == "</script><!-- <script>alert(1)</script>"


def test_the_page_is_made_the_same_every_time(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    head = project.commit({"a.py": "def f():\n    return 2\n"})
    first, second = tmp_path / "1.html", tmp_path / "2.html"
    for out in (first, second):
        assert run_cli(base, head, "--repo", str(project.path), "--out", str(out))[0] == 0
    assert first.read_bytes() == second.read_bytes()


def _fake_gh(sha_base: str, sha_head: str, calls: list[list[str]]) -> Callable[..., subprocess.CompletedProcess[bytes]]:
    answer = {
        "baseRefOid": sha_base,
        "headRefOid": sha_head,
        "title": "Add a thing",
        "url": "https://github.com/o/r/pull/7",
    }

    def fake(
        args: Sequence[str], cwd: Path | None = None, data: bytes | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append(list(args))
        return subprocess.CompletedProcess(list(args), 0, json.dumps(answer).encode(), b"")

    return fake


def test_pull_request_uses_what_gh_says(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_cli: RunCli
) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    head = project.commit({"a.py": "def f():\n    return 1\n"})
    calls: list[list[str]] = []
    monkeypatch.setattr(cli, "run", _fake_gh(base, head, calls))
    monkeypatch.setattr(cli, "_has_gh", lambda: True)
    data = tmp_path / "d.json"
    code, _, err = run_cli(
        "pr", "7", "--repo", str(project.path), "--out", str(tmp_path / "p.html"), "--json", str(data)
    )
    assert code == 0, err
    assert calls == [["gh", "pr", "view", "7", "--json", "baseRefOid,headRefOid,title,url,body"]]
    written = json.loads(data.read_text(encoding="utf-8"))
    assert (written["title"], written["repo"]) == ("Add a thing", "https://github.com/o/r")
    assert (written["bsha"], written["hsha"]) == (base, head)
    assert f"Compared pull request 7 ({base[:7]} to {head[:7]})." in err


def test_pull_request_fetches_commits_it_does_not_have(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_cli: RunCli
) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    work = tmp_path / "work"  # a clone made before the pull request existed
    subprocess.run(["git", "clone", "-q", str(project.path), str(work)], check=True, capture_output=True)
    project.git("checkout", "-q", "-b", "topic")
    head = project.commit({"a.py": "def f():\n    return 1\n"})
    project.git("update-ref", "refs/pull/7/head", head)
    project.git("checkout", "-q", "main")
    monkeypatch.setattr(cli, "run", _fake_gh(base, head, []))
    monkeypatch.setattr(cli, "_has_gh", lambda: True)
    code, _, err = run_cli("pr", "7", "--repo", str(work), "--out", str(tmp_path / "p.html"))
    assert code == 0, err
    assert f"({base[:7]} to {head[:7]})" in err

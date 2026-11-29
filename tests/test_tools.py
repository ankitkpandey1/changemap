"""doctor, feedback and naming."""

from __future__ import annotations

from typing import Any

import pytest

from changemap import __version__, feedback, naming
from conftest import RunCli


def test_doctor_lists_what_a_bug_report_needs(run_cli: RunCli) -> None:
    code, out, _ = run_cli("doctor")
    assert code == 0
    assert out.splitlines()[0].split() == ["changemap", __version__]
    for word in ("python", "platform", "git", "gh", "page"):
        assert any(line.startswith(word) for line in out.splitlines())
    assert "found (" in out


def test_doctor_says_where_the_cache_is_and_can_empty_it(run_cli: RunCli) -> None:
    from changemap.cache import Cache, Entry, cache_file

    cache = Cache()
    cache.put([("ab" * 20, "s", Entry(None, b"s", b"c"))])
    cache.close()
    code, out, _ = run_cli("doctor")
    assert code == 0 and str(cache_file()) in out and "1 files read" in out
    code, out, _ = run_cli("doctor", "--clear-cache")
    assert "cleared" in out
    assert "0 files read" in run_cli("doctor")[1]


def test_doctor_fails_when_git_is_missing(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    monkeypatch.setenv("PATH", "")
    code, out, _ = run_cli("doctor")
    assert code == 1
    assert "NOT FOUND" in out


def test_doctor_gives_one_fix_for_each_problem(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    monkeypatch.setattr("changemap.doctor._version", lambda command: "git version 2.20.1" if command == "git" else None)
    monkeypatch.setattr("changemap.doctor._missing_grammars", lambda: ["Rust"])
    monkeypatch.setattr("changemap.doctor._cache_problem", lambda: "/nowhere/cache")
    code, out, _ = run_cli("doctor")
    fixes = out.split("To fix:\n")[1].splitlines()
    assert code == 1 and len(fixes) == 3
    assert "Update git" in fixes[0] and "Rust" in fixes[1] and "/nowhere/cache" in fixes[2]
    assert "remotes" in out


def test_doctor_says_when_gh_is_missing(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    monkeypatch.setattr("changemap.doctor._version", lambda command: "git version 9" if command == "git" else None)
    code, out, _ = run_cli("doctor")
    assert code == 0
    assert "not found (only needed for `changemap pr` and filing feedback)" in out


def test_feedback_prints_a_draft_and_a_link_and_sends_nothing(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    monkeypatch.setattr(feedback, "send", lambda *a: pytest.fail("must not file without --send"))
    code, out, _ = run_cli("feedback", "--kind", "crash", "--title", "feedback: it crashed")
    assert code == 0
    assert "### Output of `changemap doctor`" in out and __version__ in out
    assert (
        "https://github.com/ankitkpandey1/changemap/issues/new?template=feedback.yml&title=feedback%3A%20it%20crashed"
        in out
    )
    assert "Crash" in out


def test_feedback_uses_the_text_the_user_gives(tmp_path: Any, run_cli: RunCli) -> None:
    body = tmp_path / "body.md"
    body.write_text("A call on an untyped parameter was not followed.\n", encoding="utf-8")
    code, out, _ = run_cli("feedback", "--body-file", str(body))
    assert code == 0 and "untyped parameter" in out and "(one or two sentences)" not in out


def test_feedback_asks_before_filing(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    sent: list[str] = []

    def fake_send(title: str, body: str) -> str:
        sent.append(title)
        return "https://example.invalid/1"

    monkeypatch.setattr(feedback, "send", fake_send)
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    run_cli("feedback", "--send")
    assert sent == []
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    code, out, _ = run_cli("feedback", "--send")
    assert code == 0 and len(sent) == 1 and "https://example.invalid/1" in out


def test_feedback_with_yes_does_not_ask(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    sent: list[str] = []

    def fake_send(title: str, body: str) -> str:
        sent.append(title)
        return "done"

    monkeypatch.setattr(feedback, "send", fake_send)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("must not ask"))
    run_cli("feedback", "--send", "--yes")
    assert len(sent) == 1


def test_feedback_without_a_terminal_counts_as_no(monkeypatch: pytest.MonkeyPatch, run_cli: RunCli) -> None:
    def closed(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr(feedback, "send", lambda *a: pytest.fail("must not file"))
    monkeypatch.setattr("builtins.input", closed)
    assert run_cli("feedback", "--send")[0] == 0


def test_the_draft_holds_no_paths_from_the_machine() -> None:
    text, _ = feedback.draft("idea", None)
    import os

    from changemap.cache import cache_dir

    assert os.path.expanduser("~") not in text and str(cache_dir()) not in text


def test_names_drop_a_nested_source_folder() -> None:
    module = "providers.apache.polaris.src.airflow.providers.apache.polaris.hooks.polaris"
    assert naming.parts(module)[0] == "airflow"
    assert naming.short(module) == "hooks.polaris"
    assert naming.top("src.py.app.lib.deps") == "src"  # a top-level src is the project's own folder
    assert naming.parts("app.app.x") == ["x"]


def test_a_packages_own_file_shows_the_package_name() -> None:
    assert naming.short("lib.auth.__init__") == "lib.auth" and naming.leaf("lib.auth.__init__") == "auth"
    assert naming.short("pkg.__init__") == "pkg" and naming.short("app.app.__init__") == "app"
    assert naming.short("lib.response") == "lib.response"


def test_files_straight_in_a_projects_src_are_grouped_under_the_project() -> None:
    labels = naming.group_labels(["web.src.App", "web.src.Panel", "src.changemap.cli", "src.changemap.plan", "setup"])
    assert labels == {
        "web.src.App": "web",
        "web.src.Panel": "web",
        "src.changemap.cli": "changemap",
        "src.changemap.plan": "changemap",
        "setup": None,
    }
    assert naming.group_labels(["web.src.App", "top"]) == {"web.src.App": None, "top": None}


def test_group_labels_are_folders() -> None:
    labels = naming.group_labels(["a.hooks.one", "b.hooks.two", "a.hooks.__init__", "top"])
    assert labels["a.hooks.one"] == labels["b.hooks.two"] == labels["a.hooks.__init__"] == "hooks"
    assert labels["top"] is None


def test_a_module_alone_in_its_folder_joins_the_folder_above_only_if_that_is_a_group() -> None:
    labels = naming.group_labels(["p.a.one", "p.a.two", "p.docs.conf", "q.b.one", "q.c.solo", "p.x.y.deep"])
    assert labels["p.docs.conf"] is None  # nothing above it holds a group named p
    labels = naming.group_labels(["p.m1", "p.m2", "p.docs.conf", "q.b.one", "q.c.solo"])
    assert labels["p.docs.conf"] == "p"
    assert labels["q.c.solo"] is None and labels["q.b.one"] is None

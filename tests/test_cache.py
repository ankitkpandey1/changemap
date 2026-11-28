"""One parse per blob, and the on-disk cache."""

from __future__ import annotations

from pathlib import Path

import pytest

from changemap import cache as cache_module
from changemap.readers import base, python
from conftest import Project, compare


@pytest.fixture
def parsed(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """The sources handed to the parser, in order."""
    seen: list[bytes] = []
    real = python.PythonReader.parse

    def spy(self: python.PythonReader, source: bytes) -> base.Record | None:
        seen.append(source)
        return real(self, source)

    monkeypatch.setattr(python.PythonReader, "parse", spy)
    return seen


def test_a_file_that_is_the_same_on_both_sides_is_parsed_once(project: Project, parsed: list[bytes]) -> None:
    same = "def same():\n    pass\n"
    base = project.commit({"same.py": same, "also_same.py": same, "edit.py": "x = 1\n"})
    head = project.commit({"edit.py": "x = 2\n"})
    compare(project, base, head)
    assert sorted(parsed) == sorted([same.encode(), b"x = 1\n", b"x = 2\n"])  # three blobs, not five files


def test_the_cache_skips_parsing_on_the_next_run(project: Project, parsed: list[bytes]) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n", "b.py": "def g():\n    pass\n"})
    head = project.commit({"a.py": "def f():\n    return 1\n"})
    first = compare(project, base, head, cache=True)
    assert len(parsed) == 3
    parsed.clear()
    assert compare(project, base, head, cache=True) == first
    assert parsed == []


def test_a_new_blob_is_parsed_and_the_old_ones_are_not(project: Project, parsed: list[bytes]) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    head = project.commit({"a.py": "def f():\n    return 1\n"})
    compare(project, base, head, cache=True)
    parsed.clear()
    later = project.commit({"a.py": "def f():\n    return 2\n"})
    compare(project, head, later, cache=True)
    assert parsed == [b"def f():\n    return 2\n"]


def test_unreadable_files_are_remembered_too(project: Project, parsed: list[bytes]) -> None:
    base = project.commit({"ok.py": "x = 1\n"})
    head = project.commit({"bad.py": "def (:\n"})
    skipped = [{"path": "bad.py", "why": "could not be parsed"}]
    assert compare(project, base, head, cache=True)["skipped"] == skipped
    parsed.clear()
    assert compare(project, base, head, cache=True)["skipped"] == skipped
    assert parsed == []


def test_no_cache_leaves_nothing_on_disk(project: Project, tmp_path: Path) -> None:
    base = project.commit({"a.py": "x = 1\n"})
    head = project.commit({"a.py": "x = 2\n"})
    compare(project, base, head, cache=False)
    assert not any(cache_module.cache_dir().glob("*.sqlite"))


def test_a_cache_that_cannot_be_opened_does_not_stop_the_run(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    monkeypatch.setenv("CHANGEMAP_CACHE_DIR", str(blocker / "inside"))
    base = project.commit({"a.py": "x = 1\n"})
    head = project.commit({"a.py": "x = 2\n"})
    assert compare(project, base, head, cache=True)["counts"]["changed"] == 1


@pytest.mark.parametrize(
    ("platform", "env", "expected"),
    [
        ("linux", {"XDG_CACHE_HOME": "/xdg"}, "/xdg/changemap"),
        ("linux", {}, "~/.cache/changemap"),
        ("darwin", {}, "~/Library/Caches/changemap"),
        ("win32", {"LOCALAPPDATA": "/local"}, "/local/changemap/Cache"),
    ],
)
def test_cache_folder_follows_each_system(
    monkeypatch: pytest.MonkeyPatch, platform: str, env: dict[str, str], expected: str
) -> None:
    for name in ("CHANGEMAP_CACHE_DIR", "XDG_CACHE_HOME", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("sys.platform", platform)
    monkeypatch.setattr(Path, "home", lambda: Path("/home/someone"))
    assert cache_module.cache_dir() == Path(expected.replace("~", "/home/someone"))


def test_the_cache_is_trimmed_to_its_cap_and_keeps_what_was_used_last(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHANGEMAP_CACHE_MAX_MB", "0.3")
    cache = cache_module.Cache()
    payload = b"x" * 2_000
    rows = [(f"{i:040x}", "s", cache_module.Entry(None, payload, payload, "")) for i in range(400)]
    cache.put(rows)
    assert cache.size() > 600_000
    cache.close()
    cache = cache_module.Cache()
    assert 0 < cache.count() < 400 and cache.size() <= 300_000
    cache.close()

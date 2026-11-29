"""What the author wrote (title, commits, description) and the changed files the map does not draw."""

from __future__ import annotations

import json
from typing import Any

import pytest

from changemap import others, pipeline
from changemap.git import Repo
from conftest import Project


def run(project: Project, base: str, head: str, **options: Any) -> dict[str, Any]:
    data = pipeline.build(Repo.open(project.path), base, head, **options)
    read: dict[str, Any] = json.loads(json.dumps(data))
    return read


def test_a_range_is_named_by_its_commit_count_and_lists_the_authors_subjects(project: Project) -> None:
    base = project.commit({"a.py": "def f():\n    return 1\n"})
    second = project.commit({"a.py": "def f():\n    return 2\n"}, message="make f return two")
    head = project.commit({"b.py": "def g():\n    return 1\n"}, message="add g")
    data = run(project, base, head)
    assert data["title"] == "2 commits"
    assert [(c["subject"], len(c["id"])) for c in data["commits"]] == [("make f return two", 7), ("add g", 7)]
    assert "commits_more" not in data and "about" not in data
    assert (
        run(project, base, head, title="Add things", about="<!-- template -->\r\nWhy.\n\n\n\nHow.  ")["title"]
        == "Add things"
    )
    assert run(project, base, head, about="<!-- template -->\r\nWhy.\n\n\n\nHow.  ")["about"] == "Why.\n\nHow."
    one = run(project, second, head)
    assert one["title"] == "add g" and len(one["commits"]) == 1  # one commit: its subject


def test_files_outside_the_map_are_listed_by_kind_and_a_test_names_the_functions_it_uses(project: Project) -> None:
    base = project.commit(
        {
            "pkg/a.py": "def compute():\n    return 1\n",
            "tests/test_a.py": "from pkg.a import compute\n\ndef test_it():\n    assert compute() == 1\n",
            "README.md": "# one\n",
            "old.txt": "gone\n",
        }
    )
    head = project.commit(
        {
            "pkg/a.py": "def compute():\n    return 2\n",
            "tests/test_a.py": "from pkg.a import compute\n\ndef test_it():\n    assert compute() == 2\n",
            "tests/test_b.py": "def test_other():\n    assert True\n",
            "README.md": "# two\n\nmore\n",
            "pyproject.toml": "[project]\nname = 'x'\n",
            ".github/workflows/ci.yml": "on: push\n",
        },
        remove=("old.txt",),
    )
    data = run(project, base, head)
    rows = [(r["kind"], r["path"], r["state"], r["lines"]) for r in data["other"]]
    assert rows == [
        ("ci", ".github/workflows/ci.yml", "new", [1, 0]),
        ("dependencies", "pyproject.toml", "new", [2, 0]),
        ("docs", "README.md", "changed", [3, 1]),
        ("docs", "old.txt", "deleted", [0, 1]),
        ("test", "tests/test_a.py", "changed", [1, 1]),
        ("test", "tests/test_b.py", "new", [2, 0]),
    ]
    names = {r["path"]: r.get("names") for r in data["other"] if r["kind"] == "test"}
    assert names == {"tests/test_a.py": ["pkg.a:compute"], "tests/test_b.py": []}  # a plain fact, no verdict
    assert not any(r["path"] == "pkg/a.py" for r in data["other"])  # the map draws it


def test_a_command_whose_first_branches_are_long_still_shows_the_changed_code(project: Project) -> None:
    def code(n: int) -> str:
        quiet = "".join(f"def quiet{i}():\n    return {i}\n\n" for i in range(20))
        calls = "".join(f"    quiet{i}()\n" for i in range(20))
        tail = f"def changed():\n    return {n}\n\ndef main():\n{calls}    changed()\n\n"
        return quiet + tail + 'if __name__ == "__main__":\n    main()\n'

    base, head = project.commit({"cli.py": code(1)}), project.commit({"cli.py": code(2)})
    data = run(project, base, head)
    flow = next(f for f in data["flows"] if f["kind"] != "group")
    ids = [s["id"] for s in flow["now"]]
    assert len(ids) == 16 and "cli:changed" in ids and ids[0] == "cli:__main__"  # the changed step is not cut off


def test_every_changed_function_has_its_tests_even_past_fifty_or_says_it_is_unknown(project: Project) -> None:
    funcs = "".join(f"def unit_{i}():\n    return {{n}}\n\n" for i in range(51))
    base = project.commit({"pkg/a.py": funcs.format(n=1), "pkg/__init__.py": ""})
    tests = "from pkg.a import *\n" + "".join(f"unit_{i}()\n" for i in range(51))
    head = project.commit({"pkg/a.py": funcs.format(n=2) + "def ab():\n    return 1\n", "tests/test_a.py": tests})
    data = run(project, base, head)
    row = next(r for r in data["other"] if r["kind"] == "test")
    assert len(row["names"]) == 51 and "pkg.a:unit_50" in row["names"] and "names_more" not in row
    assert data["tests_unknown"] == ["pkg.a:ab"]  # too short a name to look for


def test_the_data_carries_true_totals_beside_the_listed_rows(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(others, "MAX_FILES", 2)
    base = project.commit({"a.md": "x\n"})
    head = project.commit({f"d{i}.md": "x\n" for i in range(4)} | {"cfg.toml": "a = 1\n"})
    data = run(project, base, head)
    assert data["other_total"] == {"files": 5, "kinds": {"config": 1, "docs": 4}}
    assert len(data["other"]) == 2 and data["other_more"] == 3


def test_a_binary_file_has_no_line_count_but_a_pure_rename_keeps_zero(project: Project) -> None:
    base = project.commit({"img.png": b"\0one", "keep.md": "same\nlines\n"})
    project.git("mv", "keep.md", "kept.md")
    head = project.commit({"img.png": b"\0two"})
    rows = {r["path"]: r for r in run(project, base, head)["other"]}
    assert "lines" not in rows["img.png"] and rows["img.png"]["state"] == "changed"
    assert rows["kept.md"]["lines"] == [0, 0] and rows["kept.md"]["state"] == "renamed"

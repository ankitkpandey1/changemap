"""Shared helpers: tiny git repositories built in temporary folders."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from changemap import pipeline
from changemap.cache import Cache
from changemap.cli import main
from changemap.git import Repo

IDENTITY = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


RunCli = Callable[..., tuple[int, str, str]]


class Project:
    """A git repository in a temporary folder."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", *args],
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **IDENTITY},
        )
        return done.stdout.strip()

    def commit(self, files: Mapping[str, str | bytes], remove: tuple[str, ...] = (), message: str = "change") -> str:
        """Write and delete files, commit, and return the new commit id."""
        for name in remove:
            (self.path / name).unlink()
        for name, content in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            # Bytes, never text mode, so that Windows does not turn \n into \r\n.
            target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def _cache_dir(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the tests away from the user's real cache."""
    monkeypatch.setenv("CHANGEMAP_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "repo")


def compare(project: Project, base: str, head: str, cache: bool = False) -> dict[str, Any]:
    """The page's data for two commits of a test project."""
    data = pipeline.build(Repo.open(project.path), base, head, cache=Cache(enabled=cache), title="title", url="")
    read: dict[str, Any] = json.loads(json.dumps(data))  # as the page will read it
    return read


def module(data: dict[str, Any], file: str) -> dict[str, Any]:
    """The module of the data whose file is `file`."""
    return next(m for m in data["mods"].values() if m["file"] == file)


def function(data: dict[str, Any], file: str, name: str) -> dict[str, Any]:
    return next(f for f in module(data, file)["fns"] if f["name"] == name)


def links(data: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Every arrow as (from file, to file, when). Boxes for untouched code show as pkg:NAME."""
    ids = {k: m["file"] or "pkg:" + m["name"] for k, m in data["mods"].items()}
    return sorted((ids[e["a"]], ids[e["b"]], e["when"]) for e in data["edges"].values())


@pytest.fixture
def run_cli(capsys: pytest.CaptureFixture[str]) -> RunCli:
    """Run the command with these arguments; returns (exit code, stdout, stderr)."""

    def run(*args: str) -> tuple[int, str, str]:
        code = main(list(args))
        out, err = capsys.readouterr()
        return code, out, err

    return run

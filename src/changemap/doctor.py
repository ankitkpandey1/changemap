"""`changemap doctor`: check the set-up and print what a bug report needs."""

from __future__ import annotations

import platform
from importlib import resources

from changemap import __version__
from changemap.errors import ChangemapError
from changemap.git import run

NO_GH = "not found (only needed for `changemap pr` and filing feedback)"


def _version(command: str) -> str | None:
    try:
        done = run([command, "--version"])
    except ChangemapError:
        return None
    lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
    return lines[0] if done.returncode == 0 and lines else None


def _page_size() -> int | None:
    try:
        return len(resources.files("changemap").joinpath("page.html").read_bytes())
    except (FileNotFoundError, OSError):
        return None


def report() -> tuple[str, bool]:
    """The text `doctor` prints, and whether everything needed is there."""
    git, gh, size = _version("git"), _version("gh"), _page_size()
    rows = [
        ("changemap", __version__),
        ("python", platform.python_version()),
        ("platform", platform.platform()),
        ("git", git or "NOT FOUND. Install git from https://git-scm.com and try again."),
        ("gh", gh or NO_GH),
        (
            "page",
            f"found ({size / 1_000_000:.1f} MB)" if size else "NOT FOUND inside the package. Reinstall changemap.",
        ),
    ]
    text = "\n".join(f"{name:<10}{value}" for name, value in rows)
    return text, bool(git and size)

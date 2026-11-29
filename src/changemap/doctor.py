"""`changemap doctor`: check the set-up and print what a bug report needs, with one fix per problem."""

from __future__ import annotations

import importlib
import platform
import re
import tempfile
from importlib import resources

from changemap import __version__, remote
from changemap.cache import Cache, cache_dir, cache_file
from changemap.errors import ChangemapError
from changemap.git import run

NO_GH = "not found (only needed for `changemap pr` and filing feedback)"
MIN_GIT = (2, 29)  # `git fetch --no-write-fetch-head`, which reading a server with no clone needs
GRAMMARS = {  # the packages that read each language other than Python
    "tree_sitter": "the parser",
    "tree_sitter_typescript": "TypeScript",
    "tree_sitter_javascript": "JavaScript",
    "tree_sitter_java": "Java",
    "tree_sitter_rust": "Rust",
    "tree_sitter_c": "C",
    "tree_sitter_cpp": "C++",
    "tree_sitter_html": "HTML",
}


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


def _git_too_old(version: str) -> bool:
    found = re.search(r"(\d+)(?:\.(\d+))?", version)
    return found is not None and (int(found.group(1)), int(found.group(2) or 0)) < MIN_GIT


def _missing_grammars() -> list[str]:
    missing = []
    for module, name in GRAMMARS.items():
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(name)
    return missing


def _cache_problem() -> str:
    """Why the cache folder cannot be written, or an empty string."""
    folder = cache_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError:
        return str(folder)
    return ""


def _cache(clear: bool, paths: bool) -> str:
    """Where the parsed-file cache is, how big, and that it was cleared if it was."""
    path = cache_file()
    shown = str(path) if paths else "the parsed-file cache"
    if not path.exists():
        return f"{shown} (empty)"
    cache = Cache()
    try:
        if clear:
            cache.clear()
        size, count = cache.size(), cache.count()
    finally:
        cache.close()
    state = "cleared" if clear else f"{size / 1_000_000:.0f} MB, {count:,} files read"
    return f"{shown} ({state}; `changemap doctor --clear-cache` empties it)"


def report(paths: bool = True, clear_cache: bool = False) -> tuple[str, bool]:
    """The text `doctor` prints, and whether everything needed is there. `paths=False` leaves folder names out."""
    git, gh, size = _version("git"), _version("gh"), _page_size()
    missing, unwritable = _missing_grammars(), _cache_problem()
    folder, count, used = remote.cache_summary()
    fixes = []
    if not git:
        fixes.append("Install git from https://git-scm.com, then run changemap again.")
    elif _git_too_old(git):
        fixes.append(
            f"Update git to {MIN_GIT[0]}.{MIN_GIT[1]} or newer (https://git-scm.com); "
            "older versions cannot read a pull request with no clone."
        )
    if not size:
        fixes.append("Reinstall changemap: pip install --force-reinstall changemap")
    if missing:
        fixes.append(
            f"Reinstall changemap to get the {', '.join(missing)} reader: pip install --force-reinstall changemap"
        )
    if unwritable:
        where = unwritable if paths else "the cache folder"
        fixes.append(f"Make {where} writable, or point CHANGEMAP_CACHE_DIR at a folder you can write.")
    where_kept = f" in {folder}" if paths else ""
    rows = [
        ("changemap", __version__),
        ("python", platform.python_version()),
        ("platform", platform.platform()),
        ("git", git or "NOT FOUND"),
        ("gh", gh or NO_GH),
        ("page", f"found ({size / 1_000_000:.1f} MB)" if size else "NOT FOUND inside the package"),
        ("languages", "all installed" if not missing else f"MISSING: {', '.join(missing)}"),
        ("cache", (str(cache_dir()) if paths else "folder") + (" (NOT WRITABLE)" if unwritable else " (writable)")),
        (
            "remotes",
            f"{count} kept, {used / 1_000_000:.1f} MB{where_kept}, deleted after {remote.CACHE_DAYS} days unused",
        ),
        ("parsed", _cache(clear_cache, paths)),
    ]
    text = "\n".join(f"{name:<10}{value}" for name, value in rows)
    if fixes:
        text += "\n\nTo fix:\n" + "\n".join(f"  - {fix}" for fix in fixes)
    return text, not fixes

"""Changed files the map does not draw: tests, docs, configuration, dependencies and the like.

Counts come from `git diff`; a test file also says which changed functions it names. No source is run or
judged: it is the list of what else changed, so that a change outside functions is not invisible.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath
from typing import Any

from changemap import readers
from changemap.git import Repo

Data = dict[str, Any]
MAX_FILES = 1000  # files listed; the data says how many more (test files that name a function are always listed)
MIN_NAME = 3  # shorter function names are too common to say anything
STATES = {"A": "new", "D": "deleted", "M": "changed", "R": "renamed", "T": "changed"}
DOCS = {".md", ".rst", ".txt", ".adoc", ".markdown"}
DOC_NAMES = {"readme", "license", "licence", "changelog", "changes", "authors", "contributing", "notice", "copying"}
DEPENDENCIES = {
    "pyproject.toml", "setup.py", "setup.cfg", "pipfile", "pipfile.lock", "poetry.lock", "uv.lock", "package.json",
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.toml", "cargo.lock", "go.mod", "go.sum", "pom.xml",
    "build.gradle", "build.gradle.kts", "gemfile", "gemfile.lock", "composer.json", "composer.lock",
}  # fmt: skip
CONFIG_EXT = {".toml", ".ini", ".cfg", ".conf", ".yaml", ".yml", ".properties", ".env"}
CONFIG_NAMES = {"dockerfile", "makefile", ".gitignore", ".gitattributes", ".editorconfig", "tsconfig.json", ".npmrc"}
SOURCE_EXT = {
    ".go", ".rb", ".php", ".cs", ".kt", ".swift", ".scala", ".sh", ".bash", ".pl", ".lua", ".ex", ".exs", ".dart",
    ".vue", ".svelte", ".css", ".scss", ".sql", ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".java", ".rs",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".html",
}  # fmt: skip
TEST_FOLDERS = {"test", "tests", "__tests__", "spec", "specs"}


def kind_of(path: str) -> str:
    """test, ci, migration, docs, dependencies, config, source or data: by the path and name, from a short table."""
    p = PurePosixPath(path)
    name, ext, folders = p.name.lower(), p.suffix.lower(), {d.lower() for d in p.parts[:-1]}
    reader = readers.for_path(path)
    if (reader and reader.is_test(path)) or (not reader and folders & TEST_FOLDERS):
        return "test"
    if ".github" in folders or ".circleci" in folders or name in {".gitlab-ci.yml", "jenkinsfile", ".travis.yml"}:
        return "ci"
    if folders & {"migrations", "migrate", "alembic"}:
        return "migration"
    if ext in DOCS or "docs" in folders or p.stem.lower() in DOC_NAMES:
        return "docs"
    if name in DEPENDENCIES or re.fullmatch(r"requirements.*\.(txt|in)", name):
        return "dependencies"
    if ext in CONFIG_EXT or name in CONFIG_NAMES or name.startswith("."):
        return "config"
    return "source" if ext in SOURCE_EXT else "data"


def collect(repo: Repo, base: str, head: str, data: Data, need: Callable[[Sequence[str]], object] | None) -> Data:
    """`other`: the changed files that the map does not draw, by kind then path. `other_total` counts them all
    (files and per kind), `other_more` how many are not listed, `tests_unknown` the functions that a name search
    cannot answer for."""
    drawn = {m["file"] for m in data["mods"].values() if m.get("file")}
    files = repo.changed_files(base, head)
    if need is not None:  # a repository that does not hold every file: ask for the changed ones first
        trees = repo.tree(base), repo.tree(head)
        need(sorted({t[p] for t in trees for _, a, b, _, _ in files for p in (a, b) if p in t}))
        if any(row[3] < 0 for row in files):  # with the files here, git can count lines and find renames
            files = repo.changed_files(base, head)
    rows: list[Data] = []
    for status, path, old, added, removed in files:
        if path in drawn or old in drawn:
            continue
        row: Data = {
            "path": path,
            "kind": kind_of(path),
            "state": STATES.get(status, "changed"),
        }
        if added >= 0:
            row["lines"] = [added, removed]
        if old:
            row["from"] = old
        rows.append(row)
    rows.sort(key=lambda r: (r["kind"], r["path"]))
    out: Data = {}
    unknown: list[str] = []
    if rows:
        unknown = _name_functions(
            [r for r in rows if r["kind"] == "test" and r["state"] != "deleted"], repo, head, data, need
        )
        kinds = Counter(r["kind"] for r in rows)
        listed = rows[:MAX_FILES] + [r for r in rows[MAX_FILES:] if r.get("names")]
        out["other"] = listed
        out["other_total"] = {"files": len(rows), "kinds": dict(sorted(kinds.items()))}
        if len(rows) > len(listed):
            out["other_more"] = len(rows) - len(listed)
        if unknown:
            out["tests_unknown"] = unknown
    return out


def _name_functions(
    tests: list[Data], repo: Repo, head: str, data: Data, need: Callable[[Sequence[str]], object] | None
) -> list[str]:
    """Give each test file `names`: all the changed functions (of its language) whose name it uses as a word.
    Return the ids of the functions whose tests cannot be told: a name too short to match, or a test file of
    their language that could not be read."""
    if not tests:
        return []
    changed: dict[str, list[tuple[str, str]]] = {}  # reader name -> [(simple name, function id)]
    unknown: dict[str, set[str]] = {}  # reader name -> function ids that no name search can answer for
    for mod in data["mods"].values():
        reader = readers.for_path(mod["file"]) if mod.get("file") and mod.get("module") else None
        if not reader:
            continue
        language = type(reader).__name__
        for fn in mod["fns"]:
            simple = fn["name"].rsplit(".", 1)[-1]
            ident = f"{mod['module']}:{fn['name']}"
            if len(simple) < MIN_NAME:
                unknown.setdefault(language, set()).add(ident)
            elif not fn["docs_only"]:
                changed.setdefault(language, []).append((simple, ident))
    tree = repo.tree(head)
    blobs = {t["path"]: tree[t["path"]] for t in tests if t["path"] in tree and readers.for_path(t["path"])}
    text = dict(repo.blobs(sorted(set(blobs.values()))))
    unread: set[str] = set()  # languages with a test file that was not read
    for t in tests:
        reader = readers.for_path(t["path"])
        body = text.get(blobs.get(t["path"], ""))
        if not reader:
            continue
        language = type(reader).__name__
        if body is None:
            unread.add(language)
            continue
        words = set(re.findall(r"[A-Za-z_]\w*", body.decode("utf-8", "replace")))
        t["names"] = sorted({ident for simple, ident in changed.get(language, []) if simple in words})
    return sorted(
        {i for lang, ids in unknown.items() for i in ids}
        | {ident for lang in unread for _, ident in changed.get(lang, [])}
    )

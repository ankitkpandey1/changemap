"""Read a git repository without checking anything out.

Everything goes through `git ls-tree` and `git cat-file --batch`, so the working tree is never
read or changed.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from changemap.errors import ChangemapError

# `git cat-file --batch` is fed this many object names per call. It bounds memory on huge repos.
BATCH = 400
GREP_NAMES = 1_200  # names in one `git grep` pattern (a pattern over about 40 KB is refused)


def run(
    args: Sequence[str],
    cwd: Path | None = None,
    data: bytes | None = None,
    env: Mapping[str, str | None] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command and capture its output. Raises ChangemapError if the program is missing.

    `env` changes the environment for this one call: a name set to None is removed."""
    try:
        return subprocess.run(
            list(args),
            cwd=cwd,
            input=data,
            capture_output=True,
            check=False,
            env=_env(env),
        )
    except FileNotFoundError:
        raise ChangemapError(f"Could not run `{args[0]}`. Install it and try again.") from None


def _env(extra: Mapping[str, str | None] | None = None) -> dict[str, str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    for name, value in (extra or {}).items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return env


class Repo:
    """A git repository on disk."""

    def __init__(self, path: Path):
        self.path = path
        self.grep_engine = ""  # the search `grep` last used: "E" (extended patterns) or "P" (Perl ones)

    @classmethod
    def open(cls, folder: Path) -> Repo:
        """The repository that holds `folder`, or a plain error when there is none."""
        if not folder.is_dir():
            raise ChangemapError(f"The folder {folder} does not exist. Check the --repo path.")
        done = run(["git", "rev-parse", "--show-toplevel"], cwd=folder)
        if done.returncode != 0:
            raise ChangemapError(
                f"{folder} is not inside a git repository. Run changemap in a repository or pass --repo DIR."
            )
        return cls(Path(done.stdout.decode("utf-8", "replace").strip()))

    def git(self, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        return run(["git", *args], cwd=self.path, data=data)

    def _out(self, *args: str) -> str | None:
        done = self.git(*args)
        return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None

    def commit(self, ref: str) -> str:
        """The full commit id a ref names."""
        sha = self._out("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if not sha:
            raise ChangemapError(f"Git does not know the commit '{ref}'. Check the name or fetch it first.")
        return sha

    def has_commit(self, sha: str) -> bool:
        return self.git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0

    def default_branch(self) -> str:
        """The default branch: where origin/HEAD points, else main, else master."""
        pointed = self._out("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
        candidates = [pointed] if pointed else []
        candidates += ["refs/heads/main", "refs/heads/master", "refs/remotes/origin/main", "refs/remotes/origin/master"]
        for ref in candidates:
            if self._out("rev-parse", "--verify", "--quiet", ref):
                return re.sub(r"^refs/(heads|remotes)/", "", ref)
        raise ChangemapError(
            "Could not find the default branch (origin/HEAD, main or master). Give two commits: changemap BASE HEAD."
        )

    def merge_base(self, a: str, b: str) -> str:
        sha = self._out("merge-base", a, b)
        if not sha:
            raise ChangemapError(f"'{a}' and HEAD share no history. Give two commits: changemap BASE HEAD.")
        return sha

    def subject(self, sha: str) -> str:
        return self._out("log", "-1", "--format=%s", sha) or ""

    def commits(self, base: str, head: str, keep: int = 200) -> tuple[list[tuple[str, str]], int]:
        """The commits after `base` up to `head`, oldest first, as (short id, subject); at most `keep` of them
        (the oldest) and how many more there are. Nothing when the history is cut short (a shallow clone)."""
        if self._out("rev-parse", "--is-shallow-repository") == "true":
            return [], 0
        total = int(self._out("rev-list", "--count", f"{base}..{head}") or 0)
        rows = self._out("log", "--reverse", f"--skip={max(0, total - keep)}", "--format=%H%x00%s", f"{base}..{head}")
        found = [(row.partition("\0")[0][:7], row.partition("\0")[2]) for row in (rows or "").splitlines()]
        return found, max(0, total - len(found))

    def changed_files(self, base: str, head: str) -> list[tuple[str, str, str, int, int]]:
        """Every file that differs, as (status, path, old path, lines added, lines removed). Status is A, D, M or R.

        The lines are -1 when they are not known (a binary file, or a read without file contents)."""
        revs = self._revs(base, head)
        names = self._out_raw("diff", "--name-status", "-z", "-M", *revs)
        counts = self._out_raw("diff", "--numstat", "-z", "-M", *revs)
        if not names:  # a copy without file contents (a remote read) cannot look for renames or count lines
            names = self._out_raw("diff", "--name-status", "-z", "--no-renames", *revs)
            counts = ""  # the counts are then -1: not known
        rows: list[tuple[str, str, str, int, int]] = []
        words = names.split("\0")
        sums = counts.split("\0")
        i = j = 0
        while i < len(words) - 1:
            status = words[i][:1]
            old = words[i + 1] if status in "RC" else ""
            path = words[i + 2] if status in "RC" else words[i + 1]
            i += 3 if status in "RC" else 2
            head_row = sums[j] if j < len(sums) else None
            j += 3 if (head_row or "").endswith("\t") else 1  # a rename is "a\tr\t", old path, new path
            added, _, rest = (head_row or "").partition("\t")
            removed = rest.partition("\t")[0]
            rows.append(
                (
                    "R" if status == "C" else status,
                    path,
                    old,
                    int(added) if added.isdigit() else -1,  # git prints "-" for a binary file
                    int(removed) if removed.isdigit() else -1,
                )
            )
        return rows

    def _revs(self, base: str, head: str) -> list[str]:
        """The revisions `git diff` compares."""
        return [base, head]

    def _out_raw(self, *args: str) -> str:
        done = self.git(*args)
        return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""

    def remote_url(self) -> str:
        """The origin URL as a plain https link, without any user name or token. Empty if unknown."""
        raw = self._out("remote", "get-url", "origin") or ""
        ssh = re.match(r"^(?:ssh://)?git@([^:/]+)[:/](.+?)(?:\.git)?/?$", raw)
        if ssh:
            return f"https://{ssh.group(1)}/{ssh.group(2)}"
        web = re.match(r"^https?://(?:[^@/]*@)?([^/]+)/(.+?)(?:\.git)?/?$", raw)
        return f"https://{web.group(1)}/{web.group(2)}" if web else ""

    def tree(self, sha: str) -> dict[str, str]:
        """Every file of a commit as {path: blob id}. Submodules and symlinks are left out."""
        done = self.git("ls-tree", "-r", "-z", "--full-tree", sha)
        if done.returncode != 0:
            raise ChangemapError("Git could not list the files of that commit. Is the repository complete?")
        files: dict[str, str] = {}
        for entry in done.stdout.split(b"\0"):
            if not entry:
                continue
            meta, _, path = entry.partition(b"\t")
            mode, kind, blob = meta.decode().split()
            if kind == "blob" and mode != "120000":
                files[path.decode("utf-8", "replace")] = blob
        return files

    def blobs(self, ids: Sequence[str]) -> Iterator[tuple[str, bytes | None]]:
        """Yield (blob id, content) for each id; content is None if git does not have it."""
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            done = self.git("cat-file", "--batch", data=("\n".join(batch) + "\n").encode())
            if done.returncode != 0:
                raise ChangemapError("Git could not read the files of that commit. Is the repository complete?")
            out, pos = done.stdout, 0
            for blob in batch:
                eol = out.index(b"\n", pos)
                header = out[pos:eol].split()
                if header[-1] == b"missing":
                    yield blob, None
                    pos = eol + 1
                else:
                    size = int(header[2])
                    yield blob, out[eol + 1 : eol + 1 + size]
                    pos = eol + 1 + size + 1

    def grep(self, sha: str, names: Sequence[str], globs: Sequence[str]) -> set[str]:
        """The paths of the files of a commit (named by `globs`) that contain one of the names as a whole word.
        Git searches the stored files directly, so this takes seconds even on the Linux kernel. Names are
        searched together, as one pattern, a thousand at a time (git is slow with many separate patterns).
        Extended patterns with `-w` are used first (the kernel's 60,000 files take about 4 s for a thousand
        names where Perl patterns take about 19 s; a plain word list takes minutes), else Perl ones.
        Raises ChangemapError when git cannot search at all."""
        found: set[str] = set()
        words = [n for n in names if re.fullmatch(r"\w{4,}", n)]
        for start in range(0, len(words), GREP_NAMES):
            alternatives = "|".join(words[start : start + GREP_NAMES])
            found.update(self._search(sha, globs, alternatives))
        return found

    def _search(self, sha: str, globs: Sequence[str], alternatives: str) -> set[str]:
        for engine in [e for e in "EP" if e not in os.environ.get("CHANGEMAP_NO_GREP", "")]:
            pattern = rf"\b({alternatives})\b" if engine == "P" else alternatives
            flags = ["-P"] if engine == "P" else ["-E", "-w"]
            done = self.git("grep", "-I", "-l", "-z", *flags, "-e", pattern, sha, "--", *globs)
            if done.returncode <= 1:  # 1 only means that nothing matched
                self.grep_engine = engine
                return {e.decode("utf-8", "replace").partition(":")[2] for e in done.stdout.split(b"\0") if e}
        raise ChangemapError("Git could not search the files of that commit.")

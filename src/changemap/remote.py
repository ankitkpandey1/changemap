"""Read a pull request, or two commits, on a server, with no clone.

A throwaway bare repository (one per remote, in the cache folder, reused between runs) is filled
with as little as git can fetch:

1. the two commits, shallow, with their folders but no file contents (`--depth=1 --filter=blob:none`);
2. the commit where the branch left its base, found with one small question to the server's web API,
   else by deepening the two commits a little at a time until git can name it;
3. exactly the files some language reader will read, all in one request.

After that the ordinary pipeline runs on the bare repository. Contacted: the git server (always),
and, for a GitHub pull request or compare link or a GitLab merge request, its web API once or twice
(through `gh` if installed, else a plain unsigned request) to learn the title and the base.
Nothing else leaves the machine. Private repositories work through the user's own git credentials.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from changemap import readers
from changemap.cache import Cache, cache_dir
from changemap.errors import ChangemapError
from changemap.git import Repo, run

DEEPEN = (50, 250, 1000, 5000)  # how far to deepen, in turn, when the web API cannot name the base
API_SECONDS = 10
SCHEMES = ("http://", "https://", "ssh://", "git://", "file://")
HEAD_REF, BASE_REF, FORK_REF = "refs/changemap/head", "refs/changemap/base", "refs/changemap/fork"

GITHUB_PULL = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?/pull/(\d+)(?:/.*)?$")
GITHUB_RANGE = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?/compare/(.+?)(\.\.\.?)(.+?)/?$")
GITLAB_MR = re.compile(r"^/(.+?)/-/merge_requests/(\d+)(?:/.*)?$")
GITLAB_RANGE = re.compile(r"^/(.+?)/-/compare/(.+?)(\.\.\.?)(.+?)/?$")
BITBUCKET = re.compile(r"^/[^/]+/[^/]+/pull-requests?/\d+")


@dataclass(frozen=True)
class Target:
    """What to read: a server's git address, and which change on it."""

    url: str  # what git fetches from
    kind: str  # "github" or "gitlab" (a pull or merge request), or "range" (two refs)
    number: int = 0
    base: str = ""
    head: str = ""
    since_fork: bool = False  # compare from where HEAD left BASE (three dots), not BASE itself
    host: str = ""
    path: str = ""  # owner/repo on the host


def is_address(text: str) -> bool:
    return text.startswith(SCHEMES)


def parse(refs: Sequence[str], remote: str | None) -> Target | None:
    """The remote change the command line asks for, or None when it asks for a local one."""
    if remote:
        if len(refs) != 2:
            raise ChangemapError("Give two commits after the address: changemap --remote URL BASE HEAD.")
        return Target(url=remote, kind="range", base=refs[0], head=refs[1], host=_host(remote))
    if not refs or not is_address(refs[0]):
        return None
    if len(refs) != 1:
        raise ChangemapError("Give one web address alone, or two commits after it: changemap --remote URL BASE HEAD.")
    return _from_web(refs[0])


def _host(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or ""


def _from_web(text: str) -> Target:
    parts = urllib.parse.urlsplit(text)
    host = parts.hostname or ""
    path = urllib.parse.unquote(parts.path)
    root = f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")
    if m := GITHUB_PULL.match(path):
        owner, name = m.group(1), m.group(2)
        return Target(f"{root}/{owner}/{name}", "github", int(m.group(3)), host=host, path=f"{owner}/{name}")
    if m := GITHUB_RANGE.match(path):
        owner, name = m.group(1), m.group(2)
        return Target(
            f"{root}/{owner}/{name}",
            "range",
            base=m.group(3),
            head=m.group(5),
            since_fork=m.group(4) == "...",
            host=host,
            path=f"{owner}/{name}",
        )
    if m := GITLAB_MR.match(path):
        return Target(f"{root}/{m.group(1)}", "gitlab", int(m.group(2)), host=host, path=m.group(1))
    if m := GITLAB_RANGE.match(path):
        return Target(
            f"{root}/{m.group(1)}",
            "range",
            base=m.group(2),
            head=m.group(4),
            since_fork=m.group(3) == "...",
            host=host,
            path=m.group(1),
        )
    if BITBUCKET.match(path):
        raise ChangemapError(
            "Bitbucket does not publish its pull requests to git. Give the two commits: "
            "changemap --remote URL BASE HEAD."
        )
    raise ChangemapError(
        "changemap cannot read that address. Give a GitHub pull request or compare link, a GitLab merge request, "
        "or: changemap --remote URL BASE HEAD."
    )


def clean(url: str) -> str:
    """The address with any user name or token removed, safe to print."""
    return re.sub(r"(://)[^/@]*@", r"\1", url)


def bare_repo(target: Target) -> Repo:
    """The throwaway repository for this remote. Creates it on first use; touches no network."""
    key = hashlib.sha256(clean(target.url).encode()).hexdigest()[:12]
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", (target.path or Path(urllib.parse.urlsplit(target.url).path).name))[-40:]
    folder = cache_dir() / "remotes" / f"{label.strip('-') or 'repo'}-{key}.git"
    try:
        if not (folder / "HEAD").exists():
            folder.mkdir(parents=True, exist_ok=True)
            _git(Repo(folder), "init", "--bare", "--quiet", what="make a folder to hold the files")
    except OSError:
        raise ChangemapError(f"Could not use {folder}. Check that the cache folder can be written.") from None
    repo = Repo(folder)
    _git(repo, "config", "remote.origin.url", target.url, what="set up the remote folder")
    # A file the server did not send must read as missing, never as one more request.
    os.environ["GIT_NO_LAZY_FETCH"] = "1"
    return repo


def fetch(repo: Repo, target: Target, cache: Cache) -> tuple[str, str, str, str, str]:
    """Fetch what the page needs. Returns (base sha, head sha, title, repo url, one line saying what is compared)."""
    shown = clean(target.url)
    _say(f"Reading {shown} without a clone.")
    title = ""
    if target.kind == "range":
        head_spec, base_spec, base_sha = target.head, target.base, ""
        _pull(repo, target, head_spec, base_spec)
        head = repo.commit(HEAD_REF)
        base = repo.commit(BASE_REF)
        if target.since_fork:
            base = _fork_point(repo, target, base, head, [f"+{head_spec}:{HEAD_REF}", f"+{base_spec}:{BASE_REF}"])
        said = f"Compared {target.base} ({base[:7]}) with {target.head} ({head[:7]}) on {shown}."
    else:
        head_ref = (
            f"refs/pull/{target.number}/head"
            if target.kind == "github"
            else (f"refs/merge-requests/{target.number}/head")
        )
        info = _request_info(target)
        title = str(info.get("title") or "")
        base_sha = str(info.get("base") or "")
        if not base_sha:
            base_sha = _base_from_merge_ref(repo, target)
        _pull(repo, target, head_ref, base_sha)
        head = repo.commit(HEAD_REF)
        base = repo.commit(BASE_REF)
        if not info.get("is_fork_point"):
            base = _fork_point(repo, target, base, head, [f"+{head_ref}:{HEAD_REF}", f"+{base_sha}:{BASE_REF}"])
        said = f"Compared pull request {target.number} ({base[:7]} to {head[:7]}) on {shown}, with no clone."
    _blobs(repo, [base, head], cache)
    return base, head, title or repo.subject(head), repo.remote_url(), said


def _say(text: str) -> None:
    print(text, file=sys.stderr)


def _git(repo: Repo, *args: str, data: bytes | None = None, what: str) -> subprocess.CompletedProcess[bytes]:
    done = repo.git(*args, data=data)
    if done.returncode != 0:
        raise ChangemapError(f"Git could not {what}.")
    return done


def _pull(repo: Repo, target: Target, head_spec: str, base_spec: str) -> None:
    """Both commits and their folders, shallow, without file contents."""
    _fetch(
        repo,
        target,
        f"+{head_spec}:{HEAD_REF}",
        f"+{base_spec}:{BASE_REF}",
        options=["--depth=1", "--filter=blob:none"],
    )


def _fetch(repo: Repo, target: Target, *specs: str, options: Sequence[str] = ()) -> None:
    done = repo.git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", *options, "origin", *specs)
    if done.returncode != 0:
        raise _fetch_error(done.stderr.decode("utf-8", "replace"), target, specs)


def _fetch_error(message: str, target: Target, specs: Sequence[str]) -> ChangemapError:
    shown = clean(target.url)
    low = message.lower()
    if any(w in low for w in ("authentication", "could not read username", "permission denied", "403", "401")):
        return ChangemapError(
            f"Git could not sign in to {shown}. Check that you may read it and that your git login works there."
        )
    missing = ("repository not found", "does not appear to be a git repository", "not found")
    if any(w in low for w in missing) and "couldn't find remote ref" not in low:
        return ChangemapError(f"Git could not find the repository {shown}. Check the address.")
    if any(w in low for w in ("couldn't find remote ref", "not our ref", "unadvertised", "no such remote ref")):
        names = ", ".join(s.lstrip("+").split(":")[0] for s in specs)
        return ChangemapError(f"The server at {shown} does not have {names}. Check the names.")
    if any(w in low for w in ("could not resolve host", "unable to access", "connection", "timed out")):
        return ChangemapError(f"Could not reach {shown}. Check the address and your network.")
    return ChangemapError(f"Git could not fetch from {shown}.")


def _fork_point(repo: Repo, target: Target, base: str, head: str, specs: Sequence[str]) -> str:
    """The commit where HEAD left BASE: asked of the web API, else found by deepening both a little at a time."""
    found = _api_fork_point(target, base, head) or _local_fork_point(repo, base, head)
    if not found:
        for depth in DEEPEN:
            _deepen(repo, target, depth, specs)
            found = _local_fork_point(repo, base, head)
            if found:
                break
    if not found:
        raise ChangemapError(
            f"Could not find where the branch left {target.base or 'its base'}. "
            "Give the commits yourself: changemap --remote URL BASE HEAD."
        )
    if repo.git("cat-file", "-e", f"{found}^{{tree}}").returncode != 0:
        _fetch(repo, target, f"+{found}:{FORK_REF}", options=["--depth=1", "--filter=blob:none"])
    return found


def _deepen(repo: Repo, target: Target, depth: int, specs: Sequence[str]) -> None:
    """Deepen the two shallow commits. Their names are given again: a bare fetch has no default branch to deepen."""
    _fetch(repo, target, *specs, options=["--filter=blob:none", f"--deepen={depth}"])


def _local_fork_point(repo: Repo, a: str, b: str) -> str:
    done = repo.git("merge-base", a, b)
    return done.stdout.decode().strip() if done.returncode == 0 else ""


def _api_fork_point(target: Target, base: str, head: str) -> str:
    if target.kind == "gitlab":
        return ""  # a merge request's own record already names its fork point: see _request_info
    path = f"repos/{target.path}/compare/{base}...{head}?per_page=1"
    reply = _api(target.host, path)
    commit = reply.get("merge_base_commit") if isinstance(reply, dict) else None
    sha = commit.get("sha") if isinstance(commit, dict) else None
    return sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) else ""


def _request_info(target: Target) -> dict[str, object]:
    """Title and base of a pull or merge request, from the web API. Empty when the API cannot say."""
    if target.kind == "github":
        reply = _api(target.host, f"repos/{target.path}/pulls/{target.number}")
        base = reply.get("base") if isinstance(reply, dict) else None
        sha = base.get("sha") if isinstance(base, dict) else None
        if isinstance(reply, dict) and isinstance(sha, str):
            return {"title": reply.get("title"), "base": sha}
        return {}
    quoted = urllib.parse.quote(target.path, safe="")
    reply = _get_json(f"https://{target.host}/api/v4/projects/{quoted}/merge_requests/{target.number}")
    refs = reply.get("diff_refs") if isinstance(reply, dict) else None
    sha = refs.get("base_sha") if isinstance(refs, dict) else None
    if isinstance(reply, dict) and isinstance(sha, str):
        return {"title": reply.get("title"), "base": sha, "is_fork_point": True}
    return {}


def _base_from_merge_ref(repo: Repo, target: Target) -> str:
    """With no web API: the server's own test merge of the request has the base branch as its first parent."""
    ref = (
        f"refs/pull/{target.number}/merge" if target.kind == "github" else f"refs/merge-requests/{target.number}/merge"
    )
    done = repo.git(
        "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--depth=2", "--filter=blob:none", "origin",
        f"+{ref}:refs/changemap/merge",
    )  # fmt: skip
    parents = repo.git("rev-list", "--parents", "-n1", "refs/changemap/merge").stdout.decode().split()
    if done.returncode != 0 or len(parents) != 3:
        raise ChangemapError(
            f"Could not find the base of pull request {target.number}: the server's web API did not answer. "
            "Give the commits yourself: changemap --remote URL BASE HEAD."
        )
    return parents[1]


def _api(host: str, path: str) -> object:
    """One read-only web API call: through `gh` when it is installed, else unsigned. None if it fails."""
    try:
        have_gh = run(["gh", "--version"]).returncode == 0
    except ChangemapError:
        have_gh = False
    if have_gh:
        extra = [] if host == "github.com" else ["--hostname", host]
        done = run(["gh", "api", *extra, path])
        if done.returncode == 0:
            try:
                return json.loads(done.stdout)
            except ValueError:
                pass
    if host == "github.com":
        return _get_json(f"https://api.github.com/{path}")
    return None


def _get_json(url: str) -> object:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "changemap"})
    try:
        with urllib.request.urlopen(request, timeout=API_SECONDS) as reply:
            return json.loads(reply.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _blobs(repo: Repo, shas: list[str], cache: Cache) -> None:
    """Fetch, in one request, every file a reader will read that is neither here nor in the parse cache."""
    trees = [repo.tree(sha) for sha in shas]
    wanted = sorted({tree[p] for tree in trees for p in readers.source_paths(tree)})
    known = cache.get(wanted)
    wanted = [b for b in wanted if b not in known]
    absent = _absent(repo, wanted)
    stats.update(tree=len({b for t in trees for b in t.values()}), wanted=len(wanted), fetched=len(absent))
    if not absent:
        return
    _say(f"Fetching {len(absent)} source files in one request.")
    done = repo.git(
        "-c", "fetch.negotiationAlgorithm=noop", "fetch", "--quiet", "--no-tags", "--no-write-fetch-head",
        "--recurse-submodules=no", "--filter=blob:none", "origin", "--stdin",
        data=("\n".join(absent) + "\n").encode(),
    )  # fmt: skip
    if done.returncode != 0:
        raise ChangemapError(
            "Git could not fetch the source files from the server. Try again, or use a clone of the repository."
        )


stats: dict[str, int] = {}  # for tests and measurements: how many files were wanted and fetched


def _absent(repo: Repo, ids: list[str]) -> list[str]:
    if not ids:
        return []
    done = _git(repo, "cat-file", "--batch-check", data=("\n".join(ids) + "\n").encode(), what="check the files")
    return [line.split()[0] for line in done.stdout.decode().splitlines() if line.endswith(" missing")]

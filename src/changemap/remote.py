"""Read a pull request, or two commits, on a server, with no clone.

A throwaway bare repository (one per remote, in the cache folder, reused between runs) is filled
with as little as git can fetch:

1. the two commits, shallow, with their folders but no file contents (`--depth=1 --filter=blob:none`);
2. the commit where the branch left its base, found with one small question to the server's web API,
   else by deepening the two commits a little at a time until git can name it;
3. exactly the files some language reader will read, all in one request (`fetch_blobs`).

After that the ordinary pipeline runs on the bare repository. Contacted: the git server (always),
and, for a pull request or compare link, that site's web API once or twice (through `gh` if installed,
else a plain unsigned request) to learn the title and the base. Nothing else leaves the machine.
Private repositories work through the user's own git credentials; git never stops to ask for a password.

Safe to run twice at once: every change to a remote's repository happens under a lock that the system
drops by itself if the run is killed. Remotes unused for CACHE_DAYS are deleted.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from changemap import readers, scope
from changemap.cache import Cache, cache_dir
from changemap.errors import ChangemapError
from changemap.git import Repo, run

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

DEEPEN = (50, 250, 1000, 5000)  # how far to deepen, in turn, when the web API cannot name the base
API_SECONDS = 10
CACHE_DAYS = 30  # a remote nobody read for this long is deleted
BLOB_BATCH = 20_000  # file ids asked for in one request
LOCK_SECONDS = 900  # how long to wait for another run on the same remote
STALE_LOCK_SECONDS = 120  # a git lock file this old, found while we hold ours, was left by a killed run
SCHEMES = ("http://", "https://", "ssh://", "git://", "file://")
HEAD_REF, BASE_REF, FORK_REF, MERGE_REF = (f"refs/changemap/{n}" for n in ("head", "base", "fork", "merge"))

# Where each site keeps the head of a request, and its test merge (whose first parent is the base).
HEAD_REFS = {"github": "refs/pull/{}/head", "gitea": "refs/pull/{}/head", "gitlab": "refs/merge-requests/{}/head"}
MERGE_REFS = {"github": "refs/pull/{}/merge", "azure": "refs/pull/{}/merge", "gitlab": "refs/merge-requests/{}/merge"}

GITHUB_PULL = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?/pull/(\d+)(?:/.*)?$")
GITHUB_RANGE = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?/compare/(.+?)(\.\.\.?)(.+?)(?:\.diff|\.patch)?/?$")
GITLAB_MR = re.compile(r"^/(.+?)(?:/-)?/merge_requests/(\d+)(?:/.*)?$")
GITLAB_RANGE = re.compile(r"^/(.+?)/-/compare/(.+?)(\.\.\.?)(.+?)/?$")
GITEA_PULL = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?/pulls/(\d+)(?:/.*)?$")
AZURE_PULL = re.compile(r"^(/.+?/_git/[^/]+)/pullrequest/(\d+)(?:/.*)?$")
BITBUCKET = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?/pull-requests?/(\d+)(?:/.*)?$")


class Refused(ChangemapError):
    """The server answered, but will not give those names (a commit by id, a ref that does not exist)."""


class Unclear(ChangemapError):
    """A fetch failed for a reason that a simpler request may get round."""


class ApiError(Exception):
    """A web API call failed; the text is one plain sentence a person can act on."""


@dataclass(frozen=True)
class Target:
    """What to read: a server's git address, and which change on it."""

    url: str  # what git fetches from
    kind: str  # a site ("github", "gitlab", "gitea", "azure", "bitbucket": a request) or "range" (two refs)
    number: int = 0
    base: str = ""
    head: str = ""
    since_fork: bool = False  # compare from where HEAD left BASE (three dots), not BASE itself
    host: str = ""
    path: str = ""  # owner/repo on the host
    site: str = ""  # which kind of server, for its web API
    head_url: str = ""  # where HEAD lives when it is another repository (a fork)
    base_url: str = ""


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


def _side(text: str, root: str, owner: str, name: str) -> tuple[str, str]:
    """A compare link's side as (git address, ref): `topic`, `someone:topic` or `someone:repo:topic`."""
    parts = text.split(":")
    if len(parts) == 2:
        return f"{root}/{parts[0]}/{name}", parts[1]
    if len(parts) == 3:
        return f"{root}/{parts[0]}/{parts[1]}", parts[2]
    return f"{root}/{owner}/{name}", text


def _from_web(text: str) -> Target:
    parts = urllib.parse.urlsplit(text)
    host = parts.hostname or ""
    path = urllib.parse.unquote(parts.path)
    root = f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")
    if m := GITHUB_PULL.match(path):
        full = f"{m.group(1)}/{m.group(2)}"
        return Target(f"{root}/{full}", "github", int(m.group(3)), host=host, path=full, site="github")
    if m := GITHUB_RANGE.match(path):
        owner, name = m.group(1), m.group(2)
        home = f"{root}/{owner}/{name}"
        base_url, base = _side(m.group(3), root, owner, name)
        head_url, head = _side(m.group(5), root, owner, name)
        return Target(
            home,
            "range",
            base=base,
            head=head,
            since_fork=m.group(4) == "...",
            host=host,
            path=f"{owner}/{name}",
            site="github",
            base_url="" if base_url == home else base_url,
            head_url="" if head_url == home else head_url,
        )
    if m := GITLAB_MR.match(path):
        return Target(f"{root}/{m.group(1)}", "gitlab", int(m.group(2)), host=host, path=m.group(1), site="gitlab")
    if m := GITLAB_RANGE.match(path):
        return Target(
            f"{root}/{m.group(1)}",
            "range",
            base=m.group(2),
            head=m.group(4),
            since_fork=m.group(3) == "...",
            host=host,
            path=m.group(1),
            site="gitlab",
        )
    if m := GITEA_PULL.match(path):
        full = f"{m.group(1)}/{m.group(2)}"
        return Target(f"{root}/{full}", "gitea", int(m.group(3)), host=host, path=full, site="gitea")
    if m := AZURE_PULL.match(parts.path):
        return Target(
            f"{root}{m.group(1)}", "azure", int(m.group(2)), host=host, path=m.group(1).strip("/"), site="azure"
        )
    if (m := BITBUCKET.match(path)) and host == "bitbucket.org":
        full = f"{m.group(1)}/{m.group(2)}"
        return Target(f"{root}/{full}", "bitbucket", int(m.group(3)), host=host, path=full, site="bitbucket")
    raise ChangemapError(
        "changemap cannot read that address. Give a pull request or compare link (GitHub, GitLab, Gitea, Forgejo, "
        "Codeberg, Azure DevOps, Bitbucket Cloud), or: changemap --remote URL BASE HEAD."
    )


def clean(url: str) -> str:
    """The address with any token or password removed, safe to print and to keep in a file."""
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*://)([^/@]*)@(.*)$", url, re.S)
    if not match:
        return url
    scheme, user, rest = match.groups()
    if scheme in ("http://", "https://"):
        return scheme + rest
    return f"{scheme}{user.partition(':')[0]}@{rest}"  # an ssh login name is not a secret, its password is


# --- the bare repository -------------------------------------------------------------------------------------------


class Bare(Repo):
    """The throwaway repository: git here never prompts and never fetches a missing file one by one."""

    def git(self, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
        env: dict[str, str | None] = {
            "GIT_NO_LAZY_FETCH": "1",
            "GCM_INTERACTIVE": "never",
            "GIT_ASKPASS": None,
            "SSH_ASKPASS": None,
        }
        if "GIT_SSH_COMMAND" not in os.environ and "GIT_SSH" not in os.environ:
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
        return run(["git", *args], cwd=self.path, data=data, env=env)


def remotes_dir() -> Path:
    return cache_dir() / "remotes"


def bare_repo(target: Target) -> Bare:
    """The throwaway repository for this remote. Creates it on first use; touches no network."""
    key = hashlib.sha256(clean(target.url).encode()).hexdigest()[:12]
    name = target.path or Path(urllib.parse.urlsplit(target.url).path).name
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", name)[-24:].strip("-.") or "repo"
    folder = remotes_dir() / f"{label}-{key}.git"
    repo = Bare(folder)
    try:
        folder.parent.mkdir(parents=True, exist_ok=True)
        with _locked(folder):
            _prune(folder.parent, keep=folder)
            if not _healthy(folder):
                _forget(folder)
                folder.mkdir(parents=True, exist_ok=True)
                _git(repo, "init", "--bare", "--quiet", what="make a folder to hold the files")
            os.utime(folder)
            for setting, value in (
                ("remote.origin.url", clean(target.url)),
                ("gc.auto", "0"),  # nothing may delete objects another run is about to read
                ("maintenance.auto", "false"),
                ("core.longpaths", "true"),
            ):
                _git(repo, "config", setting, value, what="set up the remote folder")
    except OSError:
        raise ChangemapError(f"Could not use {folder}. Check that the cache folder can be written.") from None
    return repo


def _healthy(folder: Path) -> bool:
    """A repository that git can open. A half-made or damaged one is thrown away and made again."""
    if not (folder / "HEAD").exists() or not (folder / "objects").is_dir():
        return False
    return run(["git", "rev-parse", "--git-dir"], cwd=folder).returncode == 0


def _forget(folder: Path) -> None:
    """Delete a remote's folder, including the read-only pack files Windows will not delete otherwise."""
    if not folder.exists():
        return

    def unlock(function: Callable[[str], object], name: str, _error: object) -> None:
        os.chmod(name, stat.S_IWRITE)
        function(name)

    if sys.version_info >= (3, 12):
        shutil.rmtree(folder, onexc=unlock)
    else:
        shutil.rmtree(folder, onerror=unlock)


def _prune(root: Path, keep: Path) -> None:
    """Delete remotes that nobody has read for CACHE_DAYS, unless a run is using them right now."""
    cutoff = time.time() - CACHE_DAYS * 86400
    for folder in root.glob("*.git"):
        try:
            if folder == keep or folder.stat().st_mtime > cutoff:
                continue
            with _locked(folder, wait=False) as got:
                if got:
                    _forget(folder)
            _lock_path(folder).unlink(missing_ok=True)
        except OSError:
            continue


def cache_summary() -> tuple[Path, int, int]:
    """(the remotes folder, how many remotes it keeps, their size in bytes), for `changemap doctor`."""
    root = remotes_dir()
    folders = list(root.glob("*.git")) if root.is_dir() else []
    size = 0
    for folder in folders:
        for entry in folder.rglob("*"):
            with contextlib.suppress(OSError):
                size += entry.stat().st_size if entry.is_file() else 0
    return root, len(folders), size


def _lock_path(folder: Path) -> Path:
    return folder.with_name(folder.name + ".lock")


def _try_lock(handle: IO[bytes]) -> bool:
    handle.seek(0)
    try:
        if sys.platform == "win32":
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle: IO[bytes]) -> None:
    handle.seek(0)
    with contextlib.suppress(OSError):
        if sys.platform == "win32":
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def _locked(folder: Path, wait: bool = True) -> Iterator[bool]:
    """Hold the one lock of this remote. The system drops it when the process ends, even if it is killed."""
    with _lock_path(folder).open("a+b") as handle:
        start, told = time.monotonic(), False
        while not _try_lock(handle):
            if not wait:
                yield False
                return
            waited = time.monotonic() - start
            if waited > LOCK_SECONDS:
                raise ChangemapError("Another changemap run is still using this remote. Try again in a minute.")
            if waited > 1 and not told:
                _say("Another changemap run is reading this server. Waiting for it.")
                told = True
            time.sleep(0.2)
        try:
            yield True
        finally:
            _unlock(handle)


def _clear_stale_locks(folder: Path) -> None:
    """Git lock files left by a run that was killed. Called only while we hold the remote's own lock."""
    cutoff = time.time() - STALE_LOCK_SECONDS
    for lock in folder.rglob("*.lock"):
        with contextlib.suppress(OSError):
            if lock.stat().st_mtime < cutoff:
                lock.unlink()


# --- fetching ------------------------------------------------------------------------------------------------------

Want = tuple[str, str, str]  # (git address, name on the server, our name for it)
STEPS: tuple[list[str], ...] = (["--depth=1", "--filter=blob:none"], ["--filter=blob:none"], [])
NET = ("-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60")  # a stalled transfer ends in a minute


def fetch(repo: Repo, target: Target, cache: Cache) -> tuple[str, str, str, str, str, str]:
    """Fetch what the page needs. Returns (base sha, head sha, title, repo url, one line saying what is compared,
    description). The title and description are empty unless the site's web API gave them."""
    shown = clean(target.url)
    _say(f"Reading {shown} without a clone.")
    with _locked(repo.path):
        _clear_stale_locks(repo.path)
        title = about = ""
        if target.kind == "range":
            wants: list[Want] = [
                (target.head_url or target.url, target.head, HEAD_REF),
                (target.base_url or target.url, target.base, BASE_REF),
            ]
            _get(repo, target, wants)
            head, base = repo.commit(HEAD_REF), repo.commit(BASE_REF)
            if target.since_fork:
                base = _fork_point(repo, target, base, head, wants)
            said = f"Compared {target.base} ({base[:7]}) with {target.head} ({head[:7]}) on {shown}."
        else:
            info = _request_info(target)
            title, about = info.title, info.about
            wants = _request_commits(repo, target, info)
            head, base = repo.commit(HEAD_REF), repo.commit(BASE_REF)
            if not info.fork_point:
                base = _fork_point(repo, target, base, head, wants)
            said = f"Compared pull request {target.number} ({base[:7]} to {head[:7]}) on {shown}, with no clone."
        _blobs(repo, target, [base, head], cache, wants)
    return base, head, title, repo.remote_url(), said, about


def _say(text: str) -> None:
    print(text, file=sys.stderr)


def _git(repo: Repo, *args: str, data: bytes | None = None, what: str) -> subprocess.CompletedProcess[bytes]:
    done = repo.git(*args, data=data)
    if done.returncode != 0:
        raise ChangemapError(f"Git could not {what}.")
    return done


def _request_commits(repo: Repo, target: Target, info: Info) -> list[Want]:
    """Fetch both commits of a pull request. Returns what to ask the server for again to go deeper."""
    named = HEAD_REFS[target.site].format(target.number) if target.site in HEAD_REFS else ""
    merge_name = MERGE_REFS[target.site].format(target.number) if target.site in MERGE_REFS else ""
    head_url = info.head_url or target.url
    names = [name for name in dict.fromkeys((named, info.head)) if name]  # the server's name for it, else its id
    if info.base:
        for head_name in names:
            wants: list[Want] = [(head_url, head_name, HEAD_REF), (target.url, info.base, BASE_REF)]
            try:
                _get(repo, target, wants)
                return wants
            except Refused:
                continue  # a name the server lost, or a commit it will not give by its id: try the next way
    lost = info.problem or _gave_up(target, "the base of the pull request")
    if not merge_name:
        raise ChangemapError(lost)
    head_name = ""
    for name in names:
        try:
            _get(repo, target, [(head_url, name, HEAD_REF)])
            head_name = name
            break
        except Refused:
            continue
    try:
        _get(repo, target, [(target.url, merge_name, MERGE_REF)], steps=[["--depth=2", "--filter=blob:none"]])
    except Refused:
        raise ChangemapError(lost) from None
    parents = repo.git("rev-list", "--parents", "-n1", MERGE_REF).stdout.decode().split()
    if len(parents) != 3:
        raise ChangemapError(lost)
    _git(repo, "update-ref", BASE_REF, parents[1], what="note the base")
    if not head_name:
        _git(repo, "update-ref", HEAD_REF, parents[2], what="note the head")
    return [(target.url, merge_name, MERGE_REF), *([(head_url, head_name, HEAD_REF)] if head_name else [])]


def _gave_up(target: Target, what: str) -> str:
    return f"Could not find {what} on {clean(target.url)}. Give the commits yourself: changemap --remote URL BASE HEAD."


def _get(repo: Repo, target: Target, wants: Sequence[Want], steps: Sequence[list[str]] = STEPS) -> None:
    """Fetch these names, each into ours; with simpler options when the server cannot do the full request."""
    groups: dict[str, list[str]] = {}
    for source, name, ours in wants:
        groups.setdefault(source, []).append(f"+{name}:{ours}")
    last: ChangemapError | None = None
    for options in steps:
        try:
            for source, specs in groups.items():
                _fetch(repo, target, source, specs, options)
            return
        except Unclear as problem:
            last = problem
    raise last or ChangemapError(f"Git could not fetch from {clean(target.url)}.")


def _fetch(repo: Repo, target: Target, source: str, specs: Sequence[str], options: Sequence[str] = ()) -> None:
    shown = clean(source)
    login = [] if shown == source else ["-c", f"url.{source}.insteadOf={shown}"]  # the token stays off disk
    origin = "origin" if source == target.url else shown
    done = repo.git(*NET, *login, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", *options, origin, *specs)
    if done.returncode != 0:
        raise _fetch_error(done.stderr.decode("utf-8", "replace"), shown, specs)


def _fetch_error(message: str, shown: str, specs: Sequence[str]) -> ChangemapError:
    low = message.lower()
    signin = ("authentication", "could not read username", "could not read password", "permission denied")
    if any(w in low for w in signin) or re.search(r"\b40[13]\b", low):
        return ChangemapError(
            f"Git could not sign in to {shown}. Check that the repository exists and that you may read it, "
            "and that your git login works there (changemap never asks for a password)."
        )
    refused = ("couldn't find remote ref", "not our ref", "unadvertised", "no such remote ref", "invalid refspec")
    if any(w in low for w in refused):
        names = ", ".join(s.lstrip("+").split(":")[0] for s in specs) or "that"
        return Refused(f"The server at {shown} does not have {names}. Check the names.")
    if any(w in low for w in ("repository not found", "does not appear to be a git repository", "not found")):
        return ChangemapError(f"Git could not find the repository {shown}. Check the address.")
    if any(w in low for w in ("could not resolve host", "unable to access", "connection", "timed out", "unreachable")):
        return ChangemapError(f"Could not reach {shown}. Check the address and your network.")
    return Unclear(f"Git could not fetch from {shown}.")


def _fork_point(repo: Repo, target: Target, base: str, head: str, wants: Sequence[Want]) -> str:
    """The commit where HEAD left BASE: asked of the web API, else found by deepening both a little at a time."""
    found = _api_fork_point(target, base, head) or _local_fork_point(repo, base, head)
    if not found and _is_shallow(repo):
        for depth in (*DEEPEN, 0):  # then, as a last resort, the whole history (still without file contents)
            if depth == 0:
                _say("The branch left its base long ago. Fetching the whole history; this can take a while.")
            more = [f"--deepen={depth}"] if depth else ["--unshallow"]
            try:
                _get(repo, target, wants, steps=[["--filter=blob:none", *more]])
            except ChangemapError:
                break  # a server that cannot deepen: say so below
            found = _local_fork_point(repo, base, head)
            if found:
                break
    if not found:
        raise ChangemapError(
            f"Could not find where the branch left {target.base or 'its base'}. "
            "Give the commits yourself: changemap --remote URL BASE HEAD."
        )
    if repo.git("cat-file", "-e", f"{found}^{{tree}}").returncode != 0:
        _get(repo, target, [(target.url, found, FORK_REF)], steps=[["--depth=1", "--filter=blob:none"]])
    return found


def _is_shallow(repo: Repo) -> bool:
    return (repo.path / "shallow").exists()


def _local_fork_point(repo: Repo, a: str, b: str) -> str:
    done = repo.git("merge-base", a, b)
    return done.stdout.decode().strip() if done.returncode == 0 else ""


def _api_fork_point(target: Target, base: str, head: str) -> str:
    if target.site != "github" or target.base_url or target.head_url:
        return ""  # the other sites' own records already name the fork point; a fork is not in this repository
    try:
        reply = _api(target.host, f"repos/{target.path}/compare/{base}...{head}?per_page=1")
    except ApiError:
        return ""
    return _sha(_dig(reply, "merge_base_commit", "sha"))


# --- the sites' web APIs -------------------------------------------------------------------------------------------


@dataclass
class Info:
    """What a site's web API says about a pull request. Every field may be empty."""

    title: str = ""
    about: str = ""  # the description, as written
    base: str = ""  # a commit id
    head: str = ""
    head_url: str = ""  # git address of the head when it is a fork
    fork_point: bool = False  # `base` is already where the branch left its base
    problem: str = ""  # one plain sentence about why the API did not answer


def _request_info(target: Target) -> Info:
    """Title and base of a pull or merge request, from the site's web API. Empty when the API cannot say."""
    parts = urllib.parse.urlsplit(target.url)
    root = f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}"
    if not target.host:
        return Info()  # a local folder or file:// address has no web API
    try:
        if target.site == "github":
            reply = _api(target.host, f"repos/{target.path}/pulls/{target.number}")
            title, base = _text(_dig(reply, "title")), _sha(_dig(reply, "base", "sha"))
            return Info(title=title, about=_text(_dig(reply, "body")), base=base, head=_sha(_dig(reply, "head", "sha")))
        if target.site == "gitlab":
            quoted = urllib.parse.quote(target.path, safe="")
            reply = _get_json(f"{root}/api/v4/projects/{quoted}/merge_requests/{target.number}", target.host)
            title, base = _text(_dig(reply, "title")), _sha(_dig(reply, "diff_refs", "base_sha"))
            return Info(
                title=title,
                about=_text(_dig(reply, "description")),
                base=base,
                head=_sha(_dig(reply, "diff_refs", "head_sha")),
                fork_point=True,
            )
        if target.site == "gitea":
            reply = _get_json(f"{root}/api/v1/repos/{target.path}/pulls/{target.number}", target.host)
            title, base = _text(_dig(reply, "title")), _sha(_dig(reply, "merge_base"))
            return Info(
                title=title,
                about=_text(_dig(reply, "body")),
                base=base,
                head=_sha(_dig(reply, "head", "sha")),
                fork_point=True,
            )
        if target.site == "bitbucket":
            return _bitbucket(target)
    except ApiError as problem:
        return Info(problem=str(problem))
    return Info()  # Azure DevOps: its pull requests are read from its test merge alone


def _bitbucket(target: Target) -> Info:
    """Bitbucket Cloud keeps no refs for pull requests: its public API names both commits (short, so asked in full)."""
    api = "https://api.bitbucket.org/2.0/repositories"
    reply = _get_json(f"{api}/{target.path}/pullrequests/{target.number}", target.host)
    full = []
    for side in ("destination", "source"):
        short = _text(_dig(reply, side, "commit", "hash"))
        where = _text(_dig(reply, side, "repository", "full_name")) or target.path
        found = _get_json(f"{api}/{where}/commit/{short}", target.host)
        full.append((_sha(_dig(found, "hash")), where))
    (base, _), (head, head_repo) = full
    return Info(
        title=_text(_dig(reply, "title")),
        about=_text(_dig(reply, "description")),
        base=base,
        head=head,
        head_url=f"https://bitbucket.org/{head_repo}" if head_repo != target.path else "",
    )


def _dig(value: object, *keys: str) -> object:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _sha(value: object) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) else ""


def _gh() -> str | None:
    return shutil.which("gh")


def _api(host: str, path: str) -> object:
    """One read-only GitHub API call: through `gh` when it is installed, else unsigned."""
    problem = ""
    if _gh():
        extra = [] if host == "github.com" else ["--hostname", host]
        done = run(["gh", "api", *extra, path])
        if done.returncode == 0:
            with contextlib.suppress(ValueError):
                return json.loads(done.stdout)
        else:
            problem = _gh_problem(done.stderr.decode("utf-8", "replace"), host)
    base = "https://api.github.com" if host == "github.com" else f"https://{host}/api/v3"
    try:
        return _get_json(f"{base}/{path}", host)
    except ApiError as unsigned:
        raise ApiError(problem or str(unsigned)) from None


def _gh_problem(message: str, host: str) -> str:
    low = message.lower()
    if "404" in low:
        return _api_sentence(404, host)
    if "rate limit" in low:
        return _api_sentence(429, host)
    return ""  # gh itself is not signed in or not usable: the unsigned request is the answer then


def _api_sentence(code: int, host: str) -> str:
    if code == 404:
        return (
            f"{host} does not know that, or the repository is private and changemap is not signed in. "
            "Install gh and run `gh auth login`, or give the commits: changemap --remote URL BASE HEAD."
        )
    if code in (403, 429):
        return (
            f"{host} has stopped answering unsigned requests for now (its rate limit). "
            "Install gh and run `gh auth login`, or wait and try again."
        )
    return (
        f"{host}'s web API did not answer ({code}). Try again, or give the commits: changemap --remote URL BASE HEAD."
    )


def _get_json(url: str, host: str) -> object:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "changemap"})
    try:
        with urllib.request.urlopen(request, timeout=API_SECONDS) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as problem:
        raise ApiError(_api_sentence(problem.code, host)) from None
    except (urllib.error.URLError, OSError, ValueError):
        raise ApiError(f"Could not reach {host}'s web API. Check your network.") from None


# --- file contents -------------------------------------------------------------------------------------------------


def _blobs(repo: Repo, target: Target, shas: list[str], cache: Cache, wants: Sequence[Want]) -> None:
    """Fetch, in one request, every file a reader will read that is neither here nor in the parse cache.

    Which files: the selection the pipeline makes (`readers.source_paths`), made on the folders alone,
    before any file is downloaded. Their size is not known until they arrive (a server sends a file it was
    asked for whatever its size), so the 2 MB cap of `readers.looks_generated` still applies afterwards.
    """
    trees = [repo.tree(sha) for sha in shas]
    path_of = {tree[p]: p for tree in trees for p in readers.source_paths(tree)}
    if len(path_of) > scope.FILES:  # too many to read: the reading asks for the files it needs (`fetch_blobs`)
        return
    known = cache.known({blob: readers.stamp(path) for blob, path in path_of.items()})
    wanted = sorted(b for b in path_of if b not in known)
    absent = _absent(repo, wanted)
    stats.update(tree=len({b for t in trees for b in t.values()}), wanted=len(wanted), fetched=len(absent))
    if not absent:
        return
    _say(f"Fetching {len(absent)} source files in one request.")
    try:
        _download(repo, target, absent)
    except Unclear:
        # A server that will not send files by id: take the two commits whole, and every file is here.
        _say("This server cannot send single files, so it sends the whole commits.")
        _get(repo, target, wants, steps=[["--depth=1"], []])


def needs(repo: Repo, target: Target) -> Callable[[Sequence[str]], object]:
    """What the reading calls to have files made local before it reads them."""
    return lambda oids: fetch_blobs(repo, target, oids)


def fetch_blobs(repo: Repo, target: Target, oids: Sequence[str]) -> int:
    """Make these file contents local, in as few requests as possible. Returns how many were downloaded.

    Ids already here are not asked for again. Safe to call again and again with more ids (a second batch
    after reading the first), also while another run uses the same remote. Raises ChangemapError, with one
    plain sentence, when the server will not send single files.
    """
    with _locked(repo.path):
        absent = _absent(repo, list(dict.fromkeys(oids)))
        try:
            _download(repo, target, absent)
        except Unclear:
            raise ChangemapError(
                f"{clean(target.url)} will not send single files. Try again, or use a clone of the repository."
            ) from None
        return len(absent)


def _download(repo: Repo, target: Target, absent: Sequence[str]) -> None:
    shown = clean(target.url)
    login = [] if shown == target.url else ["-c", f"url.{target.url}.insteadOf={shown}"]
    for start in range(0, len(absent), BLOB_BATCH):
        batch = absent[start : start + BLOB_BATCH]
        done = repo.git(
            *NET, *login, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "--quiet", "--no-tags",
            "--no-write-fetch-head", "--recurse-submodules=no", "--filter=blob:none", "origin", "--stdin",
            data=("\n".join(batch) + "\n").encode(),
        )  # fmt: skip
        if done.returncode != 0:
            error = _fetch_error(done.stderr.decode("utf-8", "replace"), shown, [])
            raise Unclear(str(error)) if isinstance(error, Refused) else error


stats: dict[str, int] = {}  # for tests and measurements: how many files were wanted and fetched


def _absent(repo: Repo, ids: list[str]) -> list[str]:
    if not ids:
        return []
    done = _git(repo, "cat-file", "--batch-check", data=("\n".join(ids) + "\n").encode(), what="check the files")
    return [line.split()[0] for line in done.stdout.decode().splitlines() if line.endswith(" missing")]


def target_for_origin(repo: Repo, number: int) -> Target:
    """The pull request `number` on this clone's `origin`, to read with no sign-in to a web API."""
    done = repo.git("remote", "get-url", "origin")
    url = done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""
    scp = re.match(r"^(?:[^@/]+@)?([^:/]+):(.+?)(?:\.git)?/?$", url)  # git@host:owner/repo
    if scp and "://" not in url:
        host, path = scp.group(1), scp.group(2)
    else:
        parts = urllib.parse.urlsplit(url)
        host, path = parts.hostname or "", parts.path.strip("/").removesuffix(".git")
    if not path or not (host or url.startswith("file://")):
        raise ChangemapError("This folder has no `origin` to read the pull request from. Give a pull request link.")
    site = "gitlab" if "gitlab" in host else ("gitea" if host == "codeberg.org" else "github")
    return Target(url, site, number, host=host, path=path, site=site)

"""The whole job as functions: two commits in, the page's data out.

`--watch` calls `build` again and again; the blob cache makes each repeat run read only what changed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from changemap import delta, flows, others, plan, scope, snapshot
from changemap.cache import Cache, result_key
from changemap.git import Repo

ABOUT_MAX = 2000  # characters of a pull request description kept


def _is_commit(sha: str) -> bool:
    """True for a commit id; false for the working tree, which changes between runs."""
    return bool(re.fullmatch(r"[0-9a-f]{40,64}", sha))


def build(
    repo: Repo,
    base: str,
    head: str,
    *,
    cache: Cache | None = None,
    title: str | None = None,
    url: str | None = None,
    agent_flows: Path | None = None,
    watching: bool = False,
    need: Callable[[Sequence[str]], object] | None = None,
    about: str = "",
) -> dict[str, Any]:
    """The data the page draws for the change from `base` to `head`.

    `base` and `head` are commits or refs, read straight from git objects. Pass the same `cache`
    on every call to make repeat runs fast; with none, nothing is kept between calls. `need(blob ids)` is
    called before files are read, for a repository that does not hold them all (a remote one).
    `agent_flows` is a flows file an agent wrote (see flows.py); `watching` lets it be missing or wrong.
    """
    agent = flows.read(agent_flows, watching)
    own = cache is None
    store = Cache(enabled=False) if cache is None else cache
    try:
        base_sha, head_sha = repo.commit(base), repo.commit(head)
        log, more = repo.commits(base_sha, head_sha)
        title = title or (f"{len(log) + more} commits" if len(log) + more > 1 else repo.subject(head_sha))
        url = url or repo.remote_url()
        key = (
            result_key(base_sha, head_sha, title, url, str(scope.FILES), about)
            if _is_commit(base_sha) and _is_commit(head_sha) and agent is None  # a flows file changes the result
            else ""
        )
        if agent:  # the flows an agent wrote are not in the kept page data
            key = ""
        if key and (kept := store.result(key)) is not None:
            return dict(json.loads(kept))  # the same two commits, read by the same code, as the last time
        snaps, skipped = snapshot.load(repo, [base_sha, head_sha], store, need)
        data: dict[str, Any] = delta.build(snaps[0], snaps[1], title, url, skipped, agent)
        if log:
            data["commits"] = [{"id": sha, "subject": subject} for sha, subject in log]
            if more:
                data["commits_more"] = more
        if text := _plain(about):
            data["about"] = text
        data.update(others.collect(repo, base_sha, head_sha, data, need))
        if snaps[1].scope:
            data["reader"]["partial"] = snaps[1].scope.said
            data["reader"]["read"] = [snaps[1].scope.linked, snaps[1].scope.files]
        if key:
            store.put_result(key, json.dumps(data))
        return data
    finally:
        if own:
            store.close()


def _plain(text: str) -> str:
    """A pull request description as plain text: comments and extra blank lines gone, at most ABOUT_MAX characters."""
    text = re.sub(r"<!--.*?-->", "", text.replace("\r\n", "\n"), flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in text.split("\n"))).strip()
    return text if len(text) <= ABOUT_MAX else text[: ABOUT_MAX - 1].rstrip() + "…"


def draw_plan(
    repo: Repo, plan_path: Path, *, cache: Cache | None = None, url: str | None = None
) -> tuple[dict[str, Any], list[str]]:
    """A plan file checked against the code at HEAD and drawn on it. Returns the data and the check's warnings."""
    store = Cache(enabled=False) if cache is None else cache
    try:
        snaps, _ = snapshot.load(repo, [repo.commit("HEAD")], store)
        checked, warnings = plan.load(plan_path, snaps[0])
        return plan.build(checked, snaps[0], "", repo.remote_url() if url is None else url), warnings
    finally:
        if cache is None:
            store.close()


def build_against_plan(
    repo: Repo,
    plan_path: Path,
    base: str,
    head: str,
    *,
    cache: Cache | None = None,
    url: str | None = None,
    need: Callable[[Sequence[str]], object] | None = None,
    agent_flows: Path | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """The plan judged against what was built from `base` to `head`: built, not found, never planned.

    The plan is checked against the code at `base`, which is the code it was written for."""
    agent = flows.read(agent_flows)
    store = Cache(enabled=False) if cache is None else cache
    try:
        base_sha, head_sha = repo.commit(base), repo.commit(head)
        snaps, _ = snapshot.load(repo, [base_sha, head_sha], store, need)
        checked, warnings = plan.load(plan_path, snaps[0])
        data: dict[str, Any] = plan.against_built(checked, snaps[0], snaps[1], "", url or repo.remote_url(), agent)
        return data, warnings
    finally:
        if cache is None:
            store.close()

"""The whole job as functions: two commits in, the page's data out.

`--watch` calls `build` again and again; the blob cache makes each repeat run read only what changed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from changemap import delta, flows, plan, snapshot
from changemap.cache import Cache
from changemap.git import Repo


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
) -> dict[str, Any]:
    """The data the page draws for the change from `base` to `head`.

    `base` and `head` are commits or refs, read straight from git objects. Pass the same `cache`
    on every call to make repeat runs fast; with none, nothing is kept between calls.
    `agent_flows` is a flows file an agent wrote (see flows.py); `watching` lets it be missing or wrong.
    """
    agent = flows.read(agent_flows, watching)
    own = cache is None
    store = Cache(enabled=False) if cache is None else cache
    try:
        base_sha, head_sha = repo.commit(base), repo.commit(head)
        snaps, skipped = snapshot.load(repo, [base_sha, head_sha], store)
        data: dict[str, Any] = delta.build(
            snaps[0],
            snaps[1],
            title if title is not None else repo.subject(head_sha),
            url or repo.remote_url(),
            skipped,
            agent,
        )
        return data
    finally:
        if own:
            store.close()


def build_against_plan(
    repo: Repo,
    plan_file: dict[str, Any],
    base: str,
    head: str,
    *,
    cache: Cache | None = None,
    url: str | None = None,
    agent_flows: Path | None = None,
) -> dict[str, Any]:
    """The plan judged against what was built from `base` to `head`: built, not found, never planned."""
    agent = flows.read(agent_flows)
    store = Cache(enabled=False) if cache is None else cache
    try:
        base_sha, head_sha = repo.commit(base), repo.commit(head)
        snaps, _ = snapshot.load(repo, [base_sha, head_sha], store)
        data: dict[str, Any] = plan.against_built(plan_file, snaps[0], snaps[1], "", url or repo.remote_url(), agent)
        return data
    finally:
        if cache is None:
            store.close()

"""The public litestar-fullstack pull request: the output must match the stored sample.

Needs a clone of https://github.com/litestar-org/litestar-fullstack; point CHANGEMAP_FULLSTACK_CLONE
at it. Skipped otherwise. The sample is what the page's developers draw from (`web/sample/data.json`);
make it again, after a change that is meant to change the output, with `python tests/test_example.py CLONE`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from changemap import pipeline
from changemap.cache import Cache
from changemap.git import Repo

SAMPLE = Path(__file__).resolve().parent.parent / "web" / "sample" / "data.json"
CLONE = os.environ.get("CHANGEMAP_FULLSTACK_CLONE", "")


def build(clone: str) -> dict[str, Any]:
    data = pipeline.build(Repo.open(Path(clone)), "ce750ec~1", "ce750ec", cache=Cache(enabled=False))
    return dict(json.loads(json.dumps(data)))


@pytest.mark.skipif(
    not (CLONE and Path(CLONE).is_dir() and SAMPLE.exists()),
    reason="needs CHANGEMAP_FULLSTACK_CLONE and web/sample/data.json",
)
def test_the_litestar_pull_request_matches_the_sample() -> None:
    assert build(CLONE) == json.loads(SAMPLE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    SAMPLE.write_text(json.dumps(build(sys.argv[1]), separators=(",", ":")) + "\n", encoding="utf-8")

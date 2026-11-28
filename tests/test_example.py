"""The public litestar-fullstack pull request: the output must match the known-good sample.

Needs a clone of https://github.com/litestar-org/litestar-fullstack; point CHANGEMAP_FULLSTACK_CLONE
at it. Skipped otherwise.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from changemap import delta, snapshot
from changemap.cache import Cache
from changemap.git import Repo

SAMPLE = Path(__file__).resolve().parent.parent / "web" / "sample" / "data.json"
CLONE = os.environ.get("CHANGEMAP_FULLSTACK_CLONE", "")

pytestmark = pytest.mark.skipif(
    not (CLONE and Path(CLONE).is_dir() and SAMPLE.exists()),
    reason="needs CHANGEMAP_FULLSTACK_CLONE and web/sample/data.json",
)

# Where the old prototype was wrong and this tool is not. Everything else must be equal.
PATH_INIT_EMAIL = "src/py/app/lib/email/__init__.py"
PATH_INIT_DOMAIN = "src/py/app/utils/domain/__init__.py"
STATE = "src/py/app/utils/domain/_state.py"


def canonical(data: dict[str, Any]) -> dict[str, Any]:
    """The data with box and arrow ids replaced by file paths, so that numbering does not matter."""
    box = {k: m["file"] or "pkg:" + m["name"] for k, m in data["mods"].items()}
    arrow = {k: f"{box[e['a']]} -> {box[e['b']]}" for k, e in data["edges"].items()}

    def reach(side: dict[str, Any]) -> dict[str, Any]:
        return {"nodes": sorted(box[n] for n in side["nodes"]), "edges": sorted(arrow[e] for e in side["edges"])}

    def routes(rows: list[Any]) -> list[Any]:
        return [[r[0], r[1], box.get(r[2]), {k: reach(v) for k, v in r[3].items()}] for r in rows]

    flows = json.loads(json.dumps(data["flows"]))
    for flow in flows:
        for step in flow["before"] + flow["now"]:
            step["m"] = box.get(step["m"])
    return {
        "mods": {box[k]: m for k, m in data["mods"].items()},
        "edges": {arrow[k]: {**e, "a": box[e["a"]], "b": box[e["b"]]} for k, e in data["edges"].items()},
        "gone": routes(data["gone_routes"]),
        "new": routes(data["new_routes"]),
        "touched": routes(data["touched_routes"]),
        "flows": flows,
        "rest": {k: v for k, v in data.items() if k not in ("mods", "edges", "flows") and not k.endswith("_routes")},
    }


def test_the_litestar_pull_request_matches_the_sample() -> None:
    repo = Repo.open(Path(CLONE))
    base, head = repo.commit("ce750ec~1"), repo.commit("ce750ec")
    snaps, skipped = snapshot.load(repo, [base, head], Cache(enabled=False))
    ours = canonical(
        json.loads(json.dumps(delta.build(snaps[0], snaps[1], repo.subject(head), repo.remote_url(), skipped)))
    )
    theirs = canonical(json.loads(SAMPLE.read_text(encoding="utf-8")))

    # 1. Only calls inside drawn functions are counted now (the sample counted the whole repository).
    total = ours["rest"].pop("reader")
    assert total.pop("languages") == ["Python", "TypeScript/JavaScript", "HTML"]
    assert theirs["rest"].pop("reader") == {"followed": 243, "guessed": 71, "missed": 13}
    assert total == {"followed": 136, "guessed": 63, "missed": 10, "refs": 0}
    # 2. A package's __init__.py that existed before is "changed", not "new".
    assert theirs["mods"][PATH_INIT_EMAIL].pop("status") == "new"
    assert ours["mods"][PATH_INIT_EMAIL].pop("status") == "changed"
    assert theirs["rest"]["counts"] == {"new": 8, "gone": 2, "changed": 15}
    assert ours["rest"]["counts"] == {"new": 7, "gone": 2, "changed": 16}
    del theirs["rest"]["counts"], ours["rest"]["counts"]
    # 3. Functions defined in a package's __init__.py are listed (the sample listed none).
    assert theirs["mods"][PATH_INIT_DOMAIN]["fns"] == []
    assert [f["name"] for f in ours["mods"][PATH_INIT_DOMAIN]["fns"]] == ["clear_discovery_cache"]
    ours["mods"][PATH_INIT_DOMAIN]["fns"] = []
    # 4. ... so the call from it into _state.py now starts at that module, not at the package "src".
    old = theirs["edges"].pop(f"pkg:src -> {STATE}")
    new = ours["edges"].pop(f"{PATH_INIT_DOMAIN} -> {STATE}")
    assert {k: v for k, v in old.items() if k not in ("a", "b")} == {
        k: v for k, v in new.items() if k not in ("a", "b")
    }
    for side in ("gone", "new", "touched"):
        for rows in (theirs[side], ours[side]):
            for row in rows:
                for reach in row[3].values():
                    reach["edges"] = [
                        e.replace("pkg:src -> " + STATE, PATH_INIT_DOMAIN + " -> " + STATE) for e in reach["edges"]
                    ]
                    reach["nodes"] = sorted(set(reach["nodes"]))

    # 5. A function's code is not sent: the page cuts it from the module's whole file by line numbers.
    for mod in ours["mods"].values():
        for fn in mod["fns"]:
            for side, key, text in (("before", "b", mod["file_before"]), ("now", "h", mod["file_now"])):
                first, last = fn.pop(f"{key}start"), fn.pop(f"{key}end")
                fn[f"src_{side}"] = None if first is None else "\n".join(text.split("\n")[first - 1 : last])
    # 6. icons.tsx has a line of over 2,000 characters (inline SVG paths), so it looks generated and is not read.
    assert ours["rest"].pop("skipped") == 1
    assert ours == theirs

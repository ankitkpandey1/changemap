"""Draw a plan file on today's code (`changemap --plan plan.json`).

A plan is a model's claim about work not yet done, so nothing here is computed from the plan
except where it meets the real code at HEAD: which planned files exist today, what they hold,
and which planned links already exist as calls. The result has the page's data shape, plus the
`plan` key and `planned` marks on modules and links.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from changemap import naming, readers
from changemap.errors import ChangemapError
from changemap.readers import is_package, module_name
from changemap.snapshot import Snapshot

Data = dict[str, Any]
PLAN_STATUS = {"new": "new", "deleted": "gone", "changed": "changed"}


def load(path: Path) -> Data:
    """Read a plan file and check it has the parts the drawing needs."""
    try:
        plan: Data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise ChangemapError(f"Could not read the plan file {path}. Check the path.") from None
    except ValueError:
        raise ChangemapError(f"The plan file {path} is not valid JSON. Fix it and try again.") from None
    modules = plan.get("modules") if isinstance(plan, dict) else None
    if not isinstance(modules, list) or not all(
        isinstance(m, dict) and isinstance(m.get("path"), str) for m in modules
    ):
        raise ChangemapError(f"The plan file {path} needs a list called modules, each with a path. See plan/plan.json.")
    return plan


def build(plan: Data, today: Snapshot, title: str, repo_url: str) -> Data:
    """The data for a plan, drawn on the code at `today`."""
    planned = {m["path"]: m for m in plan["modules"]}
    links = [
        (link["from"], link["to"], link.get("status"))
        for link in plan.get("links", [])
        if isinstance(link, dict) and isinstance(link.get("from"), str) and isinstance(link.get("to"), str)
    ]
    entries = [e for e in plan.get("entries", []) if isinstance(e, dict)]
    # Modules the plan does not list are drawn only when something planned links to them.
    others = {p for a, b, _ in links for p in (a, b) if isinstance(p, str) and p not in planned and p in today.files}
    others |= {e["module"] for e in entries if e.get("module") in today.files and e["module"] not in planned}
    paths = sorted(set(planned) | others)
    today.load_text(paths)
    computed = naming.group_labels(_display(p) for p in paths)
    wanted = {p: planned.get(p, {}).get("group") or computed[_display(p)] for p in paths}
    size = Counter(label for label in wanted.values() if label)
    nid = {p: f"n{i}" for i, p in enumerate(paths)}

    mods: Data = {}
    for path in paths:
        mod = _display(path)
        item = planned.get(path)
        label = wanted[path]
        status = PLAN_STATUS.get(item.get("status", ""), "changed") if item else "other"
        mods[nid[path]] = {
            "name": naming.short(mod),
            "leaf": naming.leaf(mod),
            "group": label if label and size[label] > 1 else None,
            "file": path,
            "status": status,
            "fns": _functions(item, status, today.text(path)) if item else [],
            "consts": [],
            "file_before": today.text(path),
            "file_now": None,
            "planned": item is not None,
        }
        if item:
            mods[nid[path]]["why"] = item.get("why", "")
            mods[nid[path]]["step"] = _step(item)

    gone_paths = {p for p, item in planned.items() if PLAN_STATUS.get(item.get("status", "")) == "gone"}
    existing = _existing_links(today)
    edges: Data = {}
    seen: set[tuple[str, str]] = set()
    for a, b, how in sorted(links, key=lambda x: (x[0], x[1])):
        if a not in nid or b not in nid or (a, b) in seen:
            continue
        seen.add((a, b))
        if how == "removed" or a in gone_paths or b in gone_paths:
            when = "before"
        elif (module_name(a), module_name(b)) in existing:
            when = "both"
        else:
            when = "now"
        edges[f"e{len(edges)}"] = {
            "a": nid[a],
            "b": nid[b],
            "when": when,
            "first": False,
            "before": [],
            "now": [],
            "planned": True,
        }

    kinds = [PLAN_STATUS.get(m.get("status", ""), "changed") for m in planned.values()]
    steps = sorted({_step(x) for x in [*planned.values(), *entries]})
    return {
        "mods": mods,
        "edges": edges,
        "gone_routes": [],
        "new_routes": [],
        "touched_routes": [],
        "repo": repo_url,
        "bsha": today.sha,
        "hsha": "plan",
        "hidden": 0,
        "flows": [],
        "counts": {k: kinds.count(k) for k in ("new", "gone", "changed")},
        "title": title or plan.get("title", ""),
        "plan": {
            "title": plan.get("title", ""),
            "note": plan.get("note", ""),
            "base_sha": plan.get("base_sha", ""),
            "steps": steps,
            "entries": [
                {
                    "label": e.get("label", ""),
                    "kind": e.get("kind", ""),
                    "status": e.get("status", ""),
                    "module_id": nid.get(e.get("module", "")),
                    "step": _step(e),
                    "why": e.get("why", ""),
                }
                for e in entries
            ],
        },
    }


def _display(path: str) -> str:
    """A file's module name as the box shows it: `pkg.__init__` for a package's __init__.py."""
    return module_name(path) + (".__init__" if is_package(path) else "")


def _step(item: Data) -> int:
    step = item.get("step", 1)
    return step if isinstance(step, int) else 1


def _functions(item: Data, status: str, text: str | None) -> list[Data]:
    """The functions a plan lists for a module. A changed module's function is `body` if it exists today."""
    reader = readers.for_path(item["path"])
    record = reader.parse(text.encode()) if text and reader else None
    existing = {f.qual for f in record.funcs} if record else set()
    out: list[Data] = []
    for written in item.get("functions", []):
        if not isinstance(written, str):
            continue
        name = written.split("(")[0].strip()
        kind = "gone" if status == "gone" else "body" if status == "changed" and name in existing else "new"
        out.append(
            {
                "name": name,
                "kind": kind,
                "route": None,
                "main": True,
                "before": None,
                "now": None,
                "bline": None,
                "hline": None,
                "cb": [],
                "ch": [],
                "src_before": None,
                "src_now": None,
            }
        )
    return out


def _existing_links(today: Snapshot) -> set[tuple[str, str]]:
    """Pairs of modules where today's code already has a call from one into the other."""
    pairs: set[tuple[str, str]] = set()
    for caller, callees in today.index.calls.items():
        a = caller.split(":")[0]
        pairs.update((a, c.split(":")[0]) for c in callees)
    return pairs

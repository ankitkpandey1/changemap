"""Draw a plan file on today's code (`changemap --plan plan.json`).

A plan is a model's claim about work not yet done, so nothing here is computed from the plan
except where it meets the real code at HEAD: which planned files exist today, what they hold,
and which planned links already exist as calls. The result has the page's data shape, plus the
`plan` key and `planned` marks on modules and links.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from changemap import delta, flows, naming, readers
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
            "group": label if label and (size[label] > 1 or (item and item.get("group"))) else None,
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


def against_built(
    plan: Data, base: Snapshot, head: Snapshot, title: str, repo_url: str, agent: flows.Agent | None = None
) -> Data:
    """The plan drawn on `base`, judged against what really changed from `base` to `head`."""
    data = build(plan, base, title, repo_url)
    real = delta.build(base, head, title, repo_url, agent=agent)
    data.update(built=True, hsha=head.sha, **{k: real[k] for k in ("loose", "unclaimed", "flow_notes") if k in real})
    where = _merge_modules(data["mods"], real["mods"])
    _judge_links(data, _existing_links(head))
    edge_where = _add_unplanned_links(data, real["edges"], where)
    _judge_entries(data, base, head, where)
    _carry_routes(data, real, where, edge_where)
    return data


def _normal(label: str) -> str:
    """An entry's label with path parameters written one way: `/a/{id}`, `/a/<id>` and `/a/:id` match."""
    return re.sub(r"\{[^}/]*\}|<[^>/]*>|(?<=/):[\w]+", "{}", " ".join(label.split())).lower()


def _judge_entries(data: Data, base: Snapshot, head: Snapshot, where: dict[str, str]) -> None:
    """A planned entry is built when HEAD has an entry with its label (gone, if the plan removes it).

    Entries that are new at HEAD and not in the plan are added with `unplanned: true`.
    """
    entries = data["plan"]["entries"]
    now = {_normal(label) for _, label in head.index.entries.values()}
    for entry in entries:
        entry["built"] = "yes" if (_normal(entry["label"]) in now) != (entry["status"] == "removed") else "no"
    named = {_normal(e["label"]) for e in entries}
    before = {_normal(label) for _, label in base.index.entries.values()}
    by_file = {m["file"]: i for i, m in data["mods"].items()}
    for qual, (kind, label) in sorted(head.index.entries.items(), key=lambda x: x[1][1]):
        if _normal(label) not in named | before:
            named.add(_normal(label))
            file = head.index.paths.get(qual.split(":")[0])
            entries.append(
                {
                    "label": label,
                    "kind": kind,
                    "status": "added",
                    "module_id": by_file.get(file),
                    "step": None,
                    "why": "",
                    "unplanned": True,
                }
            )


def _carry_routes(data: Data, real: Data, where: dict[str, str], edge_where: dict[str, str]) -> None:
    """The real routes and flows at HEAD, with their box and arrow ids changed to this page's ids."""

    def reach(r: Data) -> Data:
        return {
            "nodes": [where[n] for n in r["nodes"] if n in where],
            "edges": [edge_where[e] for e in r["edges"] if e in edge_where],
        }

    for key in ("gone_routes", "new_routes", "touched_routes"):
        data[key] = [
            [label, fn, where.get(mod or ""), {side: reach(r) for side, r in span.items()}]
            for label, fn, mod, span in real[key]
        ]

    def steps(rows: list[Data]) -> list[Data]:
        return [{**s, "m": where.get(s["m"])} for s in rows]

    data["flows"] = [{**f, "before": steps(f["before"]), "now": steps(f["now"])} for f in real["flows"]]


def _merge_modules(mods: Data, real: Data) -> dict[str, str]:
    """Judge every planned module against the real one with the same file; add what the plan never named.

    Returns where each real module sits in `mods`.
    """
    by_file = {m["file"]: i for i, m in mods.items()}
    where: dict[str, str] = {}
    for rid, r in real.items():
        mine = by_file.get(r["file"]) if r["file"] else None
        if mine is None or not mods[mine]["planned"]:
            # real code the plan did not list; a box for untouched code (no file) is only copied
            mine = mine or f"u{len(where)}"
            mods[mine] = {**r, "unplanned": True} if r["file"] else dict(r)
        else:
            _judge_module(mods[mine], r)
        where[rid] = mine
    for mod in mods.values():
        if mod.get("planned") and "built" not in mod:
            _mark(mod, "no")
    return where


def _judge_module(mod: Data, real: Data) -> None:
    """A planned module is built when its file is deleted if planned so, and not deleted if not."""
    if (real["status"] == "gone") != (mod["status"] == "gone"):
        return
    fns = _judge_functions(mod["fns"], real["fns"])
    keep = {k: mod[k] for k in ("name", "leaf", "group", "planned", "why", "step")}
    mod.update({**real, **keep, "fns": fns, "built": "yes"})


def _judge_functions(planned: list[Data], real: list[Data]) -> list[Data]:
    """Planned functions found by name in the real change are built; real ones left over were never planned."""
    unused = {f["name"]: f for f in real}
    out: list[Data] = []
    for fn in planned:
        found = unused.get(fn["name"])
        if found and (found["kind"] == "gone") == (fn["kind"] == "gone"):
            del unused[fn["name"]]
            out.append({**found, **({"sig": fn["sig"]} if "sig" in fn else {}), "built": "yes"})
        else:
            out.append({**fn, "built": "no"})
    return out + [{**f, "unplanned": True} for f in unused.values()]


def _mark(mod: Data, built: str) -> None:
    mod["built"] = built
    for fn in mod["fns"]:
        fn["built"] = built


def _judge_links(data: Data, calls: set[tuple[str, str]]) -> None:
    """A planned link is built when the call is there now; a link to remove is built when the call is gone."""
    for edge in data["edges"].values():
        pair = (module_name(data["mods"][edge["a"]]["file"]), module_name(data["mods"][edge["b"]]["file"]))
        edge["built"] = "yes" if (pair in calls) != (edge["when"] == "before") else "no"


def _add_unplanned_links(data: Data, real: Data, where: dict[str, str]) -> dict[str, str]:
    """Real calls added or removed between modules, where the plan has no link for the pair.

    Returns where each real link sits in `data["edges"]`; calls that did not change are left out.
    """
    planned = {(e["a"], e["b"]): i for i, e in data["edges"].items()}
    placed: dict[str, str] = {}
    for rid, edge in real.items():
        pair = (where[edge["a"]], where[edge["b"]])
        if pair in planned:
            placed[rid] = planned[pair]
        elif edge["when"] != "both":
            placed[rid] = f"x{len(data['edges'])}"
            data["edges"][placed[rid]] = {**edge, "a": pair[0], "b": pair[1], "unplanned": True}
    return placed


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
                "sig": written.strip(),  # as written, so an exported plan reads back unchanged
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

"""`changemap --plan FILE BASE HEAD`: the plan judged against what was really built."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import Project, RunCli

PLAN = {
    "title": "Add invoices",
    "modules": [
        {"path": "billing/api.py", "status": "new", "functions": ["create(request)", "promised()"]},
        {"path": "billing/promised.py", "status": "new", "functions": ["later()"]},
        {"path": "billing/service.py", "status": "changed", "functions": ["total(items)", "tax(x)"]},
        {"path": "billing/old.py", "status": "deleted", "functions": ["legacy()"]},
        {"path": "billing/stale.py", "status": "deleted", "functions": ["keep()"]},
    ],
    "links": [
        {"from": "billing/api.py", "to": "billing/service.py"},
        {"from": "billing/service.py", "to": "billing/promised.py"},
        {"from": "billing/service.py", "to": "billing/old.py", "status": "removed"},
    ],
}

BEFORE = {
    "billing/service.py": (
        "from billing.old import legacy\n\ndef total(items):\n    legacy()\n    return 1\n\ndef tax(x):\n    return x\n"
    ),
    "billing/old.py": "def legacy():\n    pass\n",
    "billing/stale.py": "def keep():\n    pass\n",
}
AFTER = {
    "billing/api.py": "from billing.service import total\n\ndef create(request):\n    return total([])\n",
    "billing/service.py": (
        "def total(items):\n    return len(items)\n\ndef tax(x):\n    return x\n\ndef extra():\n    pass\n"
    ),
    "billing/extra.py": "def helper():\n    pass\n",
}


@pytest.fixture
def judged(project: Project, tmp_path: Path, run_cli: RunCli) -> dict[str, Any]:
    base = project.commit(BEFORE)
    head = project.commit(AFTER, remove=("billing/old.py",))
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(PLAN), encoding="utf-8")
    out = tmp_path / "data.json"
    args = ("--plan", str(plan_file), base, head, "--repo", str(project.path), "--out", str(tmp_path / "p.html"))
    code, _, err = run_cli(*args, "--json", str(out))
    assert code == 0, err
    data: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return data


def mod(data: dict[str, Any], file: str) -> dict[str, Any]:
    return next(m for m in data["mods"].values() if m["file"] == file)


def fn(data: dict[str, Any], file: str, name: str) -> dict[str, Any]:
    return next(f for f in mod(data, file)["fns"] if f["name"] == name)


def link(data: dict[str, Any], a: str, b: str) -> dict[str, Any]:
    ids = {k: m["file"] for k, m in data["mods"].items()}
    return next(e for e in data["edges"].values() if (ids[e["a"]], ids[e["b"]]) == (a, b))


def test_a_planned_module_that_exists_is_built_with_its_real_code(judged: dict[str, Any]) -> None:
    assert judged["plan"]["title"] == "Add invoices" and judged["built"] is True
    api = mod(judged, "billing/api.py")
    assert api["built"] == "yes" and api["planned"] is True and "def create" in api["file_now"]
    created = fn(judged, "billing/api.py", "create")  # its code is cut from the whole file by line numbers
    assert api["file_now"].split("\n")[created["hstart"] - 1].startswith("def create")


def test_a_planned_module_that_does_not_exist_is_missing(judged: dict[str, Any]) -> None:
    promised = mod(judged, "billing/promised.py")
    assert promised["built"] == "no" and promised["file_now"] is None
    assert fn(judged, "billing/promised.py", "later")["built"] == "no"


def test_real_modules_the_plan_never_named_are_unplanned(judged: dict[str, Any]) -> None:
    extra = mod(judged, "billing/extra.py")
    assert extra["unplanned"] is True and "planned" not in extra and "built" not in extra


def test_planned_functions_are_built_or_missing(judged: dict[str, Any]) -> None:
    assert fn(judged, "billing/service.py", "total")["built"] == "yes"  # its code changed
    assert fn(judged, "billing/service.py", "tax")["built"] == "no"  # planned to change, untouched
    assert fn(judged, "billing/api.py", "promised")["built"] == "no"
    assert fn(judged, "billing/api.py", "create")["sig"] == "create(request)"


def test_real_functions_the_plan_never_named_are_unplanned(judged: dict[str, Any]) -> None:
    extra = fn(judged, "billing/service.py", "extra")
    assert extra["unplanned"] is True and "built" not in extra


def test_planned_links_are_built_when_the_call_exists(judged: dict[str, Any]) -> None:
    assert link(judged, "billing/api.py", "billing/service.py")["built"] == "yes"
    assert link(judged, "billing/service.py", "billing/promised.py")["built"] == "no"
    assert link(judged, "billing/service.py", "billing/old.py")["built"] == "yes"  # a link to remove, and it is gone


def test_a_planned_delete_is_built_when_the_file_is_gone(judged: dict[str, Any]) -> None:
    assert mod(judged, "billing/old.py")["built"] == "yes" and mod(judged, "billing/old.py")["status"] == "gone"
    stale = mod(judged, "billing/stale.py")
    assert stale["built"] == "no" and fn(judged, "billing/stale.py", "keep")["built"] == "no"


def test_real_calls_the_plan_never_named_are_unplanned_links(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n", "b.py": "def g():\n    pass\n"})
    head = project.commit({"a.py": "from b import g\n\ndef f():\n    g()\n", "b.py": "def g():\n    return 1\n"})
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"modules": [{"path": "a.py", "status": "changed"}]}), encoding="utf-8")
    out = tmp_path / "d.json"
    code, _, err = run_cli("--plan", str(plan_file), base, head, "--repo", str(project.path), "--json", str(out))
    assert code == 0, err
    data = json.loads(out.read_text(encoding="utf-8"))
    assert link(data, "a.py", "b.py")["unplanned"] is True
    assert "planned" not in link(data, "a.py", "b.py")


def test_a_plan_takes_no_commits_or_two(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    project.commit(BEFORE)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(PLAN), encoding="utf-8")
    code, _, err = run_cli("--plan", str(plan_file), "a", "--repo", str(project.path))
    assert code == 2 and "two" in err


ROUTES = (
    "from litestar import get, post\n\nfrom shop.db import save\n\n"
    '@get("/items/{item_id}")\ndef show(item_id):\n    pass\n\n'
    '@post("/orders")\ndef order():\n    save()\n\n'
    '@post("/extra")\ndef extra():\n    pass\n'
)


def test_entries_are_judged_and_routes_and_flows_are_carried(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"shop/db.py": "def save():\n    pass\n"})
    head = project.commit({"shop/api.py": ROUTES})
    plan: dict[str, Any] = {
        "modules": [{"path": "shop/api.py", "status": "new", "functions": ["show(item_id)"]}],
        "entries": [
            {"label": "GET /items/<id>", "kind": "route", "status": "added", "module": "shop/api.py"},
            {"label": "POST /orders", "kind": "route", "status": "added", "module": "shop/api.py"},
            {"label": "DELETE /orders", "kind": "route", "status": "added", "module": "shop/api.py"},
        ],
    }
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    out = tmp_path / "d.json"
    code, _, err = run_cli("--plan", str(plan_file), base, head, "--repo", str(project.path), "--json", str(out))
    assert code == 0, err
    data = json.loads(out.read_text(encoding="utf-8"))
    got = {e["label"]: (e.get("built"), e.get("unplanned")) for e in data["plan"]["entries"]}
    assert got == {
        "GET /items/<id>": ("yes", None),  # the code says {item_id}
        "POST /orders": ("yes", None),
        "DELETE /orders": ("no", None),
        "POST /extra": (None, True),
    }
    assert sorted(r[0] for r in data["new_routes"]) == ["GET /items/{item_id}", "POST /extra", "POST /orders"]
    flow = next(f for f in data["flows"] if f["label"] == "POST /orders")
    assert all(s["m"] in data["mods"] for s in flow["now"]) and len(flow["now"]) == 2


def test_an_exported_plan_reads_back_unchanged(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    project.commit({"billing/other.py": "def f():\n    pass\n"})
    plan: dict[str, Any] = {
        "modules": [
            {"path": "billing/api.py", "group": "billing", "status": "new", "functions": ["Api.create", "run(x)"]},
        ],
        "links": [{"from": "billing/api.py", "to": "billing/other.py"}],
    }
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    out = tmp_path / "d.json"
    code, _, err = run_cli("--plan", str(plan_file), "--repo", str(project.path), "--json", str(out))
    assert code == 0, err
    data = json.loads(out.read_text(encoding="utf-8"))
    (mod,) = (m for m in data["mods"].values() if m["planned"])
    # a planned function keeps its signature as written, else its name
    assert [f.get("sig", f["name"] + "()") for f in mod["fns"]] == plan["modules"][0]["functions"]
    assert mod["group"] == "billing"


def test_the_agents_flows_are_carried_into_a_plan_judged_against_the_built_code(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    base = project.commit(BEFORE)
    head = project.commit(AFTER, remove=("billing/old.py",))
    plan_file, flows, out = tmp_path / "plan.json", tmp_path / "flows.json", tmp_path / "data.json"
    plan_file.write_text(json.dumps(PLAN), encoding="utf-8")
    flows.write_text(
        json.dumps({"flows": [{"title": "Create bills", "steps": ["billing.api:create", "billing.service:total"]}]})
    )
    args = ("--plan", str(plan_file), base, head, "--repo", str(project.path), "--out", str(tmp_path / "p.html"))
    code, _, err = run_cli(*args, "--flows", str(flows), "--json", str(out))
    assert code == 0, err
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [f["label"] for f in data["flows"] if f.get("by") == "agent"] == ["Create bills"]
    assert data["flows"][0]["label"] == "Create bills"  # the agent's flows come first
    assert data["unclaimed"] == ["billing.extra:helper", "billing.old:legacy", "billing.service:extra"]
    # `legacy` was called by a step of the flow, so it is not left over
    assert data["loose"] == ["billing.extra:helper", "billing.service:extra"]

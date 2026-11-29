"""`changemap --plan`: a plan drawn on the code at HEAD."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import Project, RunCli

PLAN = {
    "version": 1,
    "source": "planned",
    "title": "Add invoices",
    "base_sha": "abc1234",
    "note": "Written by a model before any code. Every item here is a claim.",
    "entries": [
        {
            "label": "POST /invoices",
            "kind": "route",
            "status": "added",
            "module": "billing/api.py",
            "step": 1,
            "why": "Makes an invoice.",
        }
    ],
    "modules": [
        {
            "path": "billing/api.py",
            "group": "billing",
            "status": "new",
            "step": 1,
            "why": "The route.",
            "functions": ["create_invoice(request)"],
        },
        {
            "path": "billing/service.py",
            "group": "billing",
            "status": "changed",
            "step": 2,
            "why": "Does the work.",
            "functions": ["total(items)", "brand_new(x)"],
        },
        {
            "path": "billing/old.py",
            "group": "billing",
            "status": "deleted",
            "step": 2,
            "why": "Not needed.",
            "functions": ["legacy()"],
        },
        {"path": "docs/notes.md", "status": "changed", "step": 3, "why": "Say so.", "functions": []},
    ],
    "links": [
        {"from": "billing/api.py", "to": "billing/service.py"},
        {"from": "billing/service.py", "to": "billing/old.py"},
        {"from": "billing/service.py", "to": "billing/util.py"},
        {"from": "billing/cli.py", "to": "billing/service.py"},
    ],
}

TODAY = {
    "billing/service.py": "from billing.util import clean\n\ndef total(items):\n    return clean(items)\n",
    "billing/util.py": "def clean(x):\n    return x\n",
    "billing/old.py": "def legacy():\n    pass\n",
    "billing/cli.py": "from billing.service import total\n\ndef main():\n    total([])\n",
    "docs/notes.md": "notes\n",
}


def draw(project: Project, tmp_path: Path, run_cli: RunCli, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    project.commit(TODAY)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(plan or PLAN), encoding="utf-8")
    out = tmp_path / "data.json"
    code, _, err = run_cli(
        "--plan", str(plan_file), "--repo", str(project.path), "--out", str(tmp_path / "p.html"), "--json", str(out)
    )
    assert code == 0, err
    data: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return data


def by_file(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["file"]: m for m in data["mods"].values()}


def test_a_plan_is_drawn_in_the_pages_data_shape(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    data = draw(project, tmp_path, run_cli)
    assert data["hsha"] == "plan" and data["bsha"] == project.git("rev-parse", "HEAD")
    assert "reader" not in data
    assert data["counts"] == {"new": 1, "gone": 1, "changed": 2}
    plan = data["plan"]
    assert (plan["title"], plan["note"], plan["base_sha"], plan["steps"]) == (
        "Add invoices",
        PLAN["note"],
        "abc1234",
        [1, 2, 3],
    )
    (entry,) = plan["entries"]
    assert {k: entry[k] for k in ("label", "kind", "status", "step", "why", "key")} == {
        "label": "POST /invoices",
        "kind": "route",
        "status": "added",
        "step": 1,
        "why": "Makes an invoice.",
        "key": "e:POST /invoices",
    }
    assert entry["module_id"] == next(k for k, m in data["mods"].items() if m["file"] == "billing/api.py")
    # nothing answered yet: round 1, and every function the drawn files will have is offered for "call this instead"
    assert plan["round"] == {"n": 1, "state": "draft", "answers": {}, "earlier": {}, "fresh": {}, "gone": []}
    assert "billing/util.py:clean" in plan["names"] and "billing/api.py:create_invoice" in plan["names"]
    assert "billing/old.py:legacy" not in plan["names"]  # the plan deletes it


def test_a_plan_with_no_parts_gets_one_for_each_build_step(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    data = draw(project, tmp_path, run_cli)
    flows = data["flows"]
    assert [f["label"] for f in flows] == ["Step 1: api", "Step 2: service, old"]  # step 3 has no functions
    assert all(f["by"] == "agent" and f["derived"] is True for f in flows)
    assert [s["id"] for s in flows[0]["now"]] == ["billing.api:create_invoice"]
    assert data["loose"] == []


def test_planned_modules_carry_the_plan_and_todays_text(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    mods = by_file(draw(project, tmp_path, run_cli))
    api, service, old = mods["billing/api.py"], mods["billing/service.py"], mods["billing/old.py"]
    assert (api["status"], service["status"], old["status"]) == ("new", "changed", "gone")
    assert api["planned"] is True and api["why"] == "The route." and api["step"] == 1
    assert api["file_before"] is None and api["file_now"] is None
    assert service["file_before"] == TODAY["billing/service.py"]
    assert api["group"] == "billing"
    assert mods["docs/notes.md"]["group"] is None


def test_planned_functions(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    mods = by_file(draw(project, tmp_path, run_cli))
    blank: dict[str, Any] = {"route": None, "main": True, "before": None, "now": None, "bline": None, "hline": None}
    blank.update({"cb": [], "ch": [], "src_before": None, "src_now": None})
    (made,) = mods["billing/api.py"]["fns"]
    assert {k: v for k, v in made.items() if k not in ("key", "dig", "bstart", "bend")} == {
        "name": "create_invoice",
        "sig": "create_invoice(request)",
        "kind": "new",
        **blank,
    }
    assert made["key"] == "f:billing/api.py:create_invoice" and len(made["dig"]) == 10
    assert [(f["name"], f["kind"]) for f in mods["billing/service.py"]["fns"]] == [
        ("total", "body"),
        ("brand_new", "new"),
    ]
    assert [(f["name"], f["kind"]) for f in mods["billing/old.py"]["fns"]] == [("legacy", "gone")]


def test_unplanned_modules_appear_only_when_a_planned_one_links_to_them(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    mods = by_file(draw(project, tmp_path, run_cli))
    assert mods["billing/util.py"]["status"] == "other" and mods["billing/util.py"]["planned"] is False
    assert mods["billing/cli.py"]["status"] == "other"  # it links to a planned module


def test_links_say_whether_they_are_new_removed_or_already_there(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    data = draw(project, tmp_path, run_cli)
    ids = {k: m["file"] for k, m in data["mods"].items()}
    found = {(ids[e["a"]], ids[e["b"]]): e for e in data["edges"].values()}
    assert found[("billing/api.py", "billing/service.py")]["when"] == "now"
    assert found[("billing/service.py", "billing/old.py")]["when"] == "before"  # the plan deletes old.py
    assert found[("billing/service.py", "billing/util.py")]["when"] == "both"  # service already calls util
    assert found[("billing/cli.py", "billing/service.py")]["when"] == "both"
    for edge in found.values():
        assert edge["planned"] is True and edge["first"] is False and edge["before"] == edge["now"] == []
        assert edge["key"] == f"l:{ids[edge['a']]}>{ids[edge['b']]}"  # the plan names the link, so it can be answered


def test_a_plan_file_that_is_not_json_or_has_no_modules(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    project.commit(TODAY)
    broken = tmp_path / "plan.json"
    broken.write_text("{nope", encoding="utf-8")
    code, _, err = run_cli("--plan", str(broken), "--repo", str(project.path))
    assert code == 2 and "not valid JSON" in err
    broken.write_text('{"title": "x"}', encoding="utf-8")
    code, _, err = run_cli("--plan", str(broken), "--repo", str(project.path))
    assert code == 2 and "needs a list called modules" in err
    code, _, err = run_cli("--plan", str(tmp_path / "gone.json"), "--repo", str(project.path))
    assert code == 2 and "Could not read the plan file" in err


def test_a_plan_does_not_take_commits(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    project.commit(TODAY)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(PLAN), encoding="utf-8")
    code, _, err = run_cli("--plan", str(plan_file), "a", "--repo", str(project.path))
    assert code == 2 and "takes no commits" in err


def test_the_repos_own_plan_is_drawn(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    own = Path(__file__).resolve().parent.parent / "plan" / "plan.json"
    if not own.exists():
        return
    # the code the plan was written on: the files it says it changes or deletes were there
    plan = json.loads(own.read_text(encoding="utf-8"))
    project.commit({m["path"]: "x\n" for m in plan["modules"] if m["status"] in ("changed", "deleted")})
    out = tmp_path / "d.json"
    code, _, err = run_cli(
        "--plan", str(own), "--repo", str(project.path), "--out", str(tmp_path / "p.html"), "--json", str(out)
    )
    assert code == 0, err
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["plan"]["title"] == "Build the changemap tool"
    assert len(data["mods"]) == 26 and data["plan"]["steps"] == [1, 2, 3, 4]
    assert [f["label"].split(":")[0] for f in data["flows"]] == ["Step 1", "Step 2", "Step 3"]


def test_the_repos_plan_for_the_plan_loop_is_drawn(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    own = Path(__file__).resolve().parent.parent / "plan" / "plan-loop.json"
    if not own.exists():
        return
    # the code the plan was written on: every function it says it changes was there
    plan = json.loads(own.read_text(encoding="utf-8"))
    files = {}
    for m in plan["modules"]:
        names = [f["sig"].split("(")[0] for f in m["functions"] if isinstance(f, dict) and f.get("status") == "changed"]
        if m["status"] == "changed":
            python = m["path"].endswith(".py")
            stub = "def {}():\n    pass\n" if python else "export function {}() {{}}\n"
            files[m["path"]] = "\n".join(stub.format(n) for n in names) or "x = 1\n"
    project.commit(files)
    out = tmp_path / "d.json"
    code, _, err = run_cli(
        "--plan", str(own), "--repo", str(project.path), "--out", str(tmp_path / "p.html"), "--json", str(out)
    )
    assert code == 0, err
    assert "in no part" not in err
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [f["label"] for f in data["flows"]] == [p["title"] for p in plan["parts"]]
    assert all(f["by"] == "agent" for f in data["flows"]) and data["loose"] == []

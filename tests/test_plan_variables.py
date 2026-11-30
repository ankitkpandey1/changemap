"""A plan can name variables to add, change or delete (Python only): the check, the drawing, built or not."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import Project, RunCli

SETTINGS = 'RATE = 0.2\nCURRENCY = "EUR"\nDEBUG = False\n'
ORDERS = (
    "from shop import settings\n\n\ndef total(x):\n    return x * (1 + settings.RATE)\n"
    "\n\ndef other(x):\n    return x\n"
)
VARIABLES: list[dict[str, Any]] = [
    {
        "name": "RATE",
        "status": "changed",
        "value": "RATE = 0.25",
        "does": "The new rate.",
        "used_by": ["shop/orders.py:total"],
    },
    {"name": "FEE", "status": "new", "value": "FEE = 1"},
    {"name": "CURRENCY", "status": "deleted"},
]


def plan_of(variables: list[dict[str, Any]], tmp_path: Path) -> Path:
    plan = {
        "version": 2,
        "title": "Rate",
        "modules": [
            {"path": "shop/settings.py", "variables": variables},
            {"path": "shop/orders.py", "functions": ["total(x)"]},
        ],
    }
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def draw(project: Project, tmp_path: Path, run_cli: RunCli, *commits: str) -> dict[str, Any]:
    out = tmp_path / "data.json"
    code, _, err = run_cli(
        "--plan", str(plan_of(VARIABLES, tmp_path)), *commits, "--repo", str(project.path), "--json", str(out)
    )
    assert code == 0, err
    data: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return data


def var(data: dict[str, Any], name: str) -> dict[str, Any]:
    return next(f for m in data["mods"].values() for f in m["fns"] if f["name"] == name)


def test_the_check_refuses_a_variable_that_does_not_fit_the_code(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    project.commit({"shop/settings.py": SETTINGS, "shop/orders.py": ORDERS})
    wrong: list[dict[str, Any]] = [
        {"name": "RATE", "status": "new", "value": "RATE = 1"},
        {"name": "NOPE", "status": "changed", "value": "NOPE = 1"},
        {"name": "DEBUG", "status": "deleted"},
        {"name": "FEE", "status": "new", "value": "FEE = 1", "used_by": ["shop/orders.py:missing"]},
    ]
    code, _, err = run_cli("--plan", str(plan_of(wrong, tmp_path)), "--repo", str(project.path))
    assert code == 2 and "has 3 problems" in err
    assert "RATE: is marked new, but today's file has a variable" in err
    assert "NOPE: is marked changed, but today's file has no variable" in err
    assert "orders.py has no function missing" in err


def test_a_planned_variable_is_drawn_as_a_variable_that_is_used(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    project.commit({"shop/settings.py": SETTINGS, "shop/orders.py": ORDERS})
    data = draw(project, tmp_path, run_cli)
    rate = var(data, "RATE")
    assert rate["var"] and rate["kind"] == "body" and rate["before"] == "RATE = 0.2" and rate["now"] == "RATE = 0.25"
    assert rate["used_now"] == ["shop.orders · total"] and var(data, "FEE")["kind"] == "new"
    (edge,) = (e for e in data["edges"].values() if e.get("uses"))
    assert edge["uses"] == [["total", "RATE"]] and ["total", "RATE"] in edge["now"]


def test_plan_against_built_says_built_missing_or_never_planned(
    project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    base = project.commit({"shop/settings.py": SETTINGS, "shop/orders.py": ORDERS})
    head = project.commit({"shop/settings.py": 'RATE = 0.25\nCURRENCY = "EUR"\nDEBUG = True\n'})
    data = draw(project, tmp_path, run_cli, base, head)
    assert var(data, "RATE")["built"] == "yes"
    assert var(data, "FEE")["built"] == "no"
    assert var(data, "CURRENCY")["built"] == "no"
    assert var(data, "DEBUG")["unplanned"] is True


def test_a_use_is_never_an_unplanned_call(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    base = project.commit({"shop/settings.py": SETTINGS, "shop/orders.py": ORDERS})
    head = project.commit(
        {"shop/settings.py": SETTINGS.replace("0.2", "0.25"), "shop/orders.py": ORDERS.replace("1 +", "2 +")}
    )
    plan = {"modules": [{"path": "shop/settings.py", "variables": [{"name": "RATE", "value": "RATE = 0.25"}]}]}
    plan_file, out = tmp_path / "plan.json", tmp_path / "data.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    code, _, err = run_cli("--plan", str(plan_file), base, head, "--repo", str(project.path), "--json", str(out))
    assert code == 0, err
    data = json.loads(out.read_text(encoding="utf-8"))
    total = var(data, "total")
    assert total["unplanned"] and "extra" not in total  # the function was edited and the plan never named it
    assert all(not e.get("unplanned") for e in data["edges"].values() if e.get("uses"))
    assert all("extra" not in f for m in data["mods"].values() for f in m["fns"])

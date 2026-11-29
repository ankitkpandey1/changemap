"""Flows: groups where no entry point reaches, their order, the agent's flows file, and the outline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from changemap import flows, outline, pipeline
from changemap.git import Repo
from conftest import Project, RunCli, compare

CLASSES = "class One:\n    def work(self):\n        pass\n\nclass Two:\n    def work(self):\n        pass\n"


@pytest.fixture
def chain(project: Project) -> tuple[str, str]:
    """top calls mid calls leaf, all changed; an unchanged function calls top; `alone` changes by itself."""
    base = project.commit(
        {
            "pkg/a.py": "from pkg.b import mid\n\ndef top():\n    mid()\n",
            "pkg/b.py": "from pkg.c import leaf\n\ndef mid():\n    leaf()\n",
            "pkg/c.py": "def leaf():\n    return 1\n",
            "pkg/caller.py": "from pkg.a import top\n\ndef run():\n    top()\n",
            "pkg/ones.py": CLASSES,
            "pkg/alone.py": "from pkg.ones import One, Two\n\ndef alone(s):\n    return 1\n",
        }
    )
    head = project.commit(
        {
            "pkg/a.py": "from pkg.b import mid\n\ndef top():\n    mid()\n    mid()\n",
            "pkg/b.py": "from pkg.c import leaf\n\ndef mid():\n    leaf()\n    leaf()\n    leaf()\n    leaf()\n",
            "pkg/c.py": "def leaf():\n    return 2\n",
            "pkg/alone.py": "from pkg.ones import One, Two\n\ndef alone(s):\n    s.work()\n    return 1\n",
        }
    )
    return base, head


def build(project: Project, refs: tuple[str, str], flows: Path | None = None, **options: Any) -> dict[str, Any]:
    data = pipeline.build(Repo.open(project.path), *refs, title="t", url="", agent_flows=flows, **options)
    read: dict[str, Any] = json.loads(json.dumps(data))
    return read


def test_changed_functions_that_call_each_other_are_a_group_flow(project: Project, chain: tuple[str, str]) -> None:
    data = compare(project, *chain)
    (flow,) = data["flows"]
    assert (flow["label"], flow["kind"], flow["state"], flow["changed"]) == ("b, c: top", "group", "touched", 3)
    assert [(s["id"], s["d"]) for s in flow["now"]] == [("pkg.a:top", 0), ("pkg.b:mid", 1), ("pkg.c:leaf", 2)]
    assert [s["id"] for s in flow["before"]] == ["pkg.a:top", "pkg.b:mid", "pkg.c:leaf"]
    assert flow["lines"] == [5, 1]
    assert flow["spans"] == ["pkg.b", "pkg.c", "pkg.a"]  # most changed lines first
    assert flow["reached"] == 1  # `run` calls into it and did not change
    assert data["loose"] == ["pkg.alone:alone"]  # changed, and no changed neighbour
    assert "unclaimed" not in data and "flow_notes" not in data


def test_flows_are_ordered_entry_first_then_groups_by_size_then_label(project: Project) -> None:
    def code(n: int) -> str:
        calls = {"x": "untouched()", "y": "y2()", "g1": "g2()", "g2": "g3()", "h1": "h2()", "k1": "k2()"}
        names = ["x", "y", "y2", "g1", "g2", "g3", "h1", "h2", "k1", "k2", "alone"]
        routes = {"x": '@get("/x")\n', "y": '@post("/y")\n'}
        body = "".join(f"{routes.get(f, '')}def {f}():\n    {calls.get(f, 'pass')}\n    return {n}\n\n" for f in names)
        return "from litestar import get, post\n\ndef untouched():\n    return 0\n\n" + body

    base = project.commit({"pkg/m.py": code(1)})
    head = project.commit({"pkg/m.py": code(2)})
    data = compare(project, base, head)
    assert [(f["label"], f["kind"], f["changed"]) for f in data["flows"]] == [
        ("POST /y", "route", 2),  # entry flows first, the one with more changed functions first
        ("GET /x", "route", 1),
        ("m: g1", "group", 3),  # then groups: larger first, equal sizes by label
        ("m: h1", "group", 2),
        ("m: k1", "group", 2),
    ]
    assert data["loose"] == ["pkg.m:alone"]


def test_agent_flows_come_first_and_are_checked(project: Project, chain: tuple[str, str], tmp_path: Path) -> None:
    flows = tmp_path / "flows.json"
    flows.write_text(
        json.dumps(
            {
                "flows": [
                    {"title": "Top reaches the leaf", "why": "one line", "steps": ["pkg.a:top", "pkg.c:leaf"]},
                    {"title": "Middle", "skim": True, "steps": ["pkg.b:mid", "pkg.b:midd"]},
                ]
            }
        )
    )
    data = build(project, chain, flows)
    agent, skim, computed = data["flows"]
    assert (agent["label"], agent["by"], agent["why"], "skim" in agent) == (
        "Top reaches the leaf",
        "agent",
        "one line",
        False,
    )
    assert [(s["id"], s.get("claimed")) for s in agent["now"]] == [
        ("pkg.a:top", None),
        ("pkg.c:leaf", True),
    ]  # no arrow
    assert skim["skim"] is True and skim["unknown"] == ["pkg.b:midd"]
    assert [s["id"] for s in skim["now"]] == ["pkg.b:mid"]  # the unknown step is dropped from the path
    (note,) = data["flow_notes"]
    assert "pkg.b:midd" in note and "closest id is pkg.b:mid" in note
    assert computed["label"] == "b, c: top" and computed["covered"] is True  # all three are on agent flows
    assert data["unclaimed"] == data["loose"] == ["pkg.alone:alone"]


def test_an_agent_group_is_ordered_by_the_real_calls_and_claims_nothing(
    project: Project, chain: tuple[str, str], tmp_path: Path
) -> None:
    flows = tmp_path / "flows.json"
    flows.write_text(
        json.dumps(
            {
                "flows": [
                    {"title": "The chain", "functions": ["pkg.c:leaf", "pkg.alone:alone", "pkg.a:top", "pkg.b:mid"]}
                ]
            }
        )
    )
    data = build(project, chain, flows)
    group = data["flows"][0]
    assert (group["label"], group["by"]) == ("The chain", "agent")
    assert [s["id"] for s in group["now"]] == ["pkg.a:top", "pkg.b:mid", "pkg.c:leaf", "pkg.alone:alone"]
    assert not any(s.get("claimed") for s in group["now"] + group["before"])
    assert data["unclaimed"] == [] and not any(x.endswith("(not found)") for x in outline.render(data).splitlines())
    flows.write_text(json.dumps({"flows": [{"title": "Both", "functions": [], "steps": []}]}))
    with pytest.raises(Exception, match="not both"):
        build(project, chain, flows)


def test_a_function_on_an_agent_flow_is_unclaimed_no_more_but_loose_means_no_flow_at_all(
    project: Project, chain: tuple[str, str], tmp_path: Path
) -> None:
    flows = tmp_path / "flows.json"
    flows.write_text(json.dumps({"flows": [{"title": "Alone", "steps": ["pkg.alone:alone"]}]}))
    data = build(project, chain, flows)
    assert data["unclaimed"] == ["pkg.a:top", "pkg.b:mid", "pkg.c:leaf"] and data["loose"] == []
    assert "covered" not in data["flows"][1]


@pytest.mark.parametrize(
    ("text", "said"),
    [("{", "not valid JSON"), ('{"flows": [{"title": "x"}]}', "needs `functions`"), (None, "Could not find")],
)
def test_a_bad_flows_file_is_one_plain_error(
    project: Project, chain: tuple[str, str], tmp_path: Path, run_cli: RunCli, text: str | None, said: str
) -> None:
    flows, page = tmp_path / "flows.json", tmp_path / "p.html"
    if text:
        flows.write_text(text)
    code, out, err = run_cli(*chain, "--repo", str(project.path), "--out", str(page), "--flows", str(flows))
    assert code == 2 and not out and not page.exists()
    assert err.startswith("changemap: ") and said in err and err.count("\n") == 1


def test_outline_is_the_same_every_time_and_says_what_the_agent_needs(
    project: Project, chain: tuple[str, str], tmp_path: Path
) -> None:
    def run(seed: str) -> tuple[bytes, bytes]:
        json_file, text_file = tmp_path / f"{seed}.json", tmp_path / f"{seed}.txt"
        env = {**os.environ, "PYTHONHASHSEED": seed}
        args = [
            sys.executable,
            "-m",
            "changemap",
            *chain,
            "--repo",
            str(project.path),
            "--out",
            str(tmp_path / "p.html"),
        ]
        subprocess.run(
            [*args, "--json", str(json_file), "--outline", str(text_file)], check=True, env=env, capture_output=True
        )
        return json_file.read_bytes(), text_file.read_bytes()

    data, text = run("0")
    assert run("1") == (data, text)
    lines = text.decode().splitlines()
    assert "1  b, c: top  [group]  3 changed +5 -1  in pkg.b, pkg.c, pkg.a  reached from 1 other places" in lines
    assert (
        " ~pkg.a:top  :3  +1 -0" in lines
        and "  ~pkg.b:mid  :3  +3 -0" in lines
        and "   ~pkg.c:leaf  :1  +1 -1" in lines
    )
    assert "~pkg.alone:alone  :3  +1 -0  ?work" in lines  # the call it makes that was not followed
    assert "files  pkg.a  pkg/a.py" in lines
    assert not any("def " in line or "return" in line for line in lines[7:])  # names and counts, no source text


def test_outline_keeps_what_has_most_changed_lines_when_over_the_cap(
    project: Project, chain: tuple[str, str], monkeypatch: pytest.MonkeyPatch, run_cli: RunCli, tmp_path: Path
) -> None:
    page, data = tmp_path / "p.html", tmp_path / "d.json"
    code, out, err = run_cli(
        *chain, "--repo", str(project.path), "--out", str(page), "--json", str(data), "--outline", "-"
    )
    assert code == 0 and out.startswith("changemap outline") and "~pkg.alone:alone" in out
    assert err.strip().endswith("p.html")  # standard output holds the outline, so the page's path goes to the other
    monkeypatch.setattr(outline, "CAP", 2300)
    cut = outline.render(json.loads(data.read_text(encoding="utf-8")))
    assert len(cut.encode()) <= 2300
    assert "pkg.b:mid" in cut and "pkg.alone:alone" not in cut  # one changed line against six: it goes first
    assert cut.splitlines()[-1].startswith("Left out to stay under") and "1 function(s) in no flow" in cut


def share(n: int) -> str:
    body = "def helper():\n    return {n}\n\ndef own():\n    return {n}\n\n"
    body += "def one():\n    own()\n    helper()\n    return {n}\n\ndef two():\n    helper()\n    return {n}\n"
    return body.replace("{n}", str(n))


def test_two_roots_sharing_a_helper_are_two_parts_and_one_shared_part(project: Project) -> None:
    base, head = project.commit({"pkg/m.py": share(1)}), project.commit({"pkg/m.py": share(2)})
    data = compare(project, base, head)
    rows = {f["label"]: f for f in data["flows"]}
    assert set(rows) == {"m: one", "m: two", "m: helper"}
    assert [s["id"] for s in rows["m: one"]["now"]] == ["pkg.m:one", "pkg.m:own"]  # the shared helper is not a step
    assert [s["id"] for s in rows["m: two"]["now"]] == ["pkg.m:two"]
    assert rows["m: one"]["uses"] == rows["m: two"]["uses"] == ["m: helper"]
    assert rows["m: helper"]["shared"] == 2 and "uses" not in rows["m: helper"]
    assert data["loose"] == []


def test_a_part_over_the_size_limit_is_cut_again_below_its_root(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(flows, "BIG_PART", 1)
    base, head = project.commit({"pkg/m.py": share(1)}), project.commit({"pkg/m.py": share(2)})
    rows = {f["label"]: f for f in compare(project, base, head)["flows"]}
    assert rows["m: one"]["parts"] == ["m: own"] and rows["m: own"]["of"] == "m: one"
    assert [s["id"] for s in rows["m: one"]["now"]] == [
        "pkg.m:one",
        "pkg.m:own",
    ]  # the whole part


def scripts(n: int) -> dict[str, str]:
    """Three scripts that each define `run` (calling a helper of their own), and one that defines `main`."""
    files = {
        f"tools/{name}.py": f"def helper():\n    return {n}\n\ndef run():\n    helper()\n    return {n}\n"
        for name in "abc"
    }
    files["more/a.py"] = files["tools/a.py"]  # a second module called `a`, with a `run` of its own
    files["tools/d.py"] = f"def main():\n    return {n}\n\ndef extra():\n    return {n}\n"
    return files


def test_parts_are_named_by_where_they_live_first_and_no_two_are_named_alike(project: Project) -> None:
    base = project.commit(scripts(1))
    head = project.commit(scripts(2))
    data = compare(project, base, head)
    parts = [f for f in data["flows"] if f["kind"] == "group"]
    labels = [f["label"] for f in parts]
    assert len(set(labels)) == len(labels)
    assert {"b: run", "c: run", "more.a: run", "tools.a: run"} <= set(
        labels
    )  # the place leads, spelled longer on a clash
    assert next(f["title"] for f in parts if f["label"] == "b: run") == "b: run and 1 more"


def test_changed_functions_with_no_call_between_them_are_grouped_by_module(project: Project) -> None:
    files = {
        "tools/d.py": "".join(f"def f{k}():\n    return {{n}}\n\n" for k in range(3)),
        "tools/e.py": "def only():\n    return {n}\n",
    }
    base = project.commit({k: v.replace("{n}", "1") for k, v in files.items()})
    head = project.commit({k: v.replace("{n}", "2") for k, v in files.items()})
    data = compare(project, base, head)
    (group,) = data["flows"]
    assert (group["label"], group["kind"], group["together"], group["changed"]) == (
        "d: 3 separate edits",
        "group",
        "module",
        3,
    )
    assert group["title"] == "d: 3 separate edits"
    assert data["loose"] == ["tools.e:only"]  # alone in its module: still on no flow


def test_a_call_reversed_by_the_change_is_nested_the_right_way_on_each_side(project: Project) -> None:
    base = project.commit({"pkg/m.py": "def a():\n    b()\n\ndef b():\n    return 1\n"})
    head = project.commit({"pkg/m.py": "def a():\n    return 2\n\ndef b():\n    a()\n"})
    data = compare(project, base, head)
    (flow,) = [f for f in data["flows"] if f["kind"] == "group"]
    assert [(s["id"], s["d"]) for s in flow["before"]] == [("pkg.m:a", 0), ("pkg.m:b", 1)]
    assert [(s["id"], s["d"]) for s in flow["now"]] == [("pkg.m:b", 0), ("pkg.m:a", 1)]

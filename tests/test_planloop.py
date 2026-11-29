"""The plan loop: a richer plan file that is checked, the developer's answers, and the server that takes them."""

from __future__ import annotations

import copy
import http.client
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from changemap import answers, pipeline, planwatch
from changemap.git import Repo
from conftest import Project, RunCli

SHOP = {
    "shop/__init__.py": "",
    "shop/api.py": "from shop import orders\n\ndef get_order(request, order_id):\n    return orders.find(order_id)\n",
    "shop/orders.py": (
        "from shop import store\nfrom shop.legacy import old_total\n\n"
        "def find(order_id):\n    return store.load(order_id)\n\n"
        "def total(order):\n    return old_total(order)\n"
    ),
    "shop/store.py": "def load(key):\n    return {}\n\ndef save(key, value):\n    pass\n",
    "shop/legacy.py": "def old_total(order):\n    return 0\n",
}

PLAN: dict[str, Any] = {
    "version": 2,
    "title": "Add invoices",
    "note": "An order can be turned into an invoice.",
    "parts": [
        {
            "title": "Make an invoice",
            "why": "A new route makes the invoice and saves it.",
            "steps": [
                "shop/api.py:create_invoice",
                "shop/invoices.py:make",
                "shop/orders.py:total",
                "shop/store.py:save",
            ],
        },
        {
            "title": "Drop the old total",
            "why": "Nothing calls it.",
            "skim": True,
            "steps": ["shop/legacy.py:old_total"],
        },
    ],
    "modules": [
        {
            "path": "shop/api.py",
            "status": "changed",
            "functions": [
                {
                    "sig": "create_invoice(request, order_id)",
                    "does": "Makes an invoice for one order.",
                    "steps": ["Answer 404 when the order is not found", {"call": "shop/invoices.py:make"}],
                }
            ],
        },
        {
            "path": "shop/invoices.py",
            "status": "new",
            "functions": [
                {
                    "sig": "make(order_id)",
                    "does": "Builds the invoice and saves it.",
                    "calls": ["shop/orders.py:total", "shop/store.py:save"],
                }
            ],
        },
        {
            "path": "shop/orders.py",
            "status": "changed",
            "functions": [{"sig": "total(order)", "status": "changed", "does": "Adds up the lines."}],
        },
        {"path": "shop/legacy.py", "status": "deleted", "functions": ["old_total(order)"]},
    ],
    "links": [{"from": "shop/orders.py", "to": "shop/legacy.py", "status": "removed"}],
}


@pytest.fixture
def shop(project: Project) -> Project:
    project.commit(SHOP)
    return project


def put(tmp_path: Path, plan: Any) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(plan if isinstance(plan, str) else json.dumps(plan), encoding="utf-8")
    return path


def drawn(shop: Project, tmp_path: Path, plan: Any = PLAN) -> dict[str, Any]:
    data, _ = pipeline.draw_plan(Repo.open(shop.path), put(tmp_path, plan))
    read: dict[str, Any] = json.loads(json.dumps(data))
    return read


def fn(data: dict[str, Any], file: str, name: str) -> dict[str, Any]:
    mod = next(m for m in data["mods"].values() if m["file"] == file)
    found: dict[str, Any] = next(f for f in mod["fns"] if f["name"] == name)
    return found


# the plan file ------------------------------------------------------------------------------------


def test_a_planned_function_says_what_it_does_step_by_step(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    made = fn(data, "shop/api.py", "create_invoice")
    assert made["kind"] == "new" and made["does"] == "Makes an invoice for one order."
    words, call = made["steps"]
    assert words["text"] == "Answer 404 when the order is not found" and "call" not in words
    assert call["call"] == "shop/invoices.py:make" and call["fn"] == "make"
    assert data["mods"][call["m"]]["file"] == "shop/invoices.py"
    # a step that is a call is also one of the function's calls, and a call the plan adds is not there today
    (planned,) = made["calls"]
    assert (planned["to"], planned["when"]) == ("shop/invoices.py:make", "now")
    assert planned["key"] == "c:shop/api.py:create_invoice>shop/invoices.py:make"


def test_a_function_that_exists_today_is_changed_and_carries_todays_lines(shop: Project, tmp_path: Path) -> None:
    total = fn(drawn(shop, tmp_path), "shop/orders.py", "total")
    assert total["kind"] == "body" and total["before"] == "total(order)"
    assert (total["bstart"], total["bend"]) == (7, 8)


def test_planned_calls_are_drawn_as_calls_between_functions(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    file = {k: m["file"] for k, m in data["mods"].items()}
    edges = {(file[e["a"]], file[e["b"]]): e for e in data["edges"].values()}
    assert edges[("shop/invoices.py", "shop/orders.py")]["now"] == [["make", "total"]]
    assert edges[("shop/invoices.py", "shop/orders.py")]["when"] == "now"
    assert "key" not in edges[("shop/invoices.py", "shop/orders.py")]  # answered call by call
    removed = edges[("shop/orders.py", "shop/legacy.py")]
    assert removed["when"] == "before" and removed["key"] == "l:shop/orders.py>shop/legacy.py"


def test_the_parts_of_a_plan_are_its_flows(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    first, second = data["flows"]
    assert (first["label"], first["by"], first["why"]) == (
        "Make an invoice",
        "agent",
        "A new route makes the invoice and saves it.",
    )
    assert first["key"] == "part:Make an invoice" and first["state"] == "touched"
    # a step is set under the step that the plan says calls it; one the plan does not change reads "same"
    assert [(s["fn"], s["d"], s["st"]) for s in first["now"]] == [
        ("create_invoice", 0, "only"),
        ("make", 1, "only"),
        ("total", 2, "changed"),
        ("save", 2, "same"),
    ]
    assert [s["fn"] for s in first["before"]] == ["total", "save"]
    assert second["skim"] is True and second["state"] == "removed"
    assert second["now"] == [] and [s["st"] for s in second["before"]] == ["only"]
    assert data["loose"] == []


def test_the_same_plan_gives_the_same_bytes(shop: Project, tmp_path: Path) -> None:
    assert json.dumps(drawn(shop, tmp_path), sort_keys=True) == json.dumps(drawn(shop, tmp_path), sort_keys=True)


def changed(**edits: Any) -> dict[str, Any]:
    plan = copy.deepcopy(PLAN)
    for where, value in edits.items():
        holder: Any = plan
        *path, last = where.split("__")
        for key in path:
            holder = holder[int(key) if key.isdigit() else key]
        holder[int(last) if last.isdigit() else last] = value
    return plan


BAD = [
    (changed(modules__1__status="maybe"), "`status`"),
    (changed(modules__1__status="changed"), "is marked changed, but there is no such file today"),
    (changed(modules__2__status="new"), "is marked new, but the file exists today"),
    (changed(modules__3__path="shop/legacyy.py"), "The closest is shop/legacy.py"),
    (changed(modules__2__functions=[{"sig": "totl(order)", "status": "changed"}]), "The closest is total"),
    (changed(modules__1__functions__0__calls=["shop/store.py:sav"]), "shop/store.py has no function sav"),
    (changed(parts__0__steps=["shop/api.py"]), "does not name a function. Write path:function"),
    (changed(parts__1__title="Make an invoice"), "two parts have this title"),
    (changed(links__0__from="shop/api.py"), "is marked removed, but today's code has no call"),
    (changed(version=3), "This changemap reads versions 1 and 2"),
    (
        changed(links=[{"from": "shop/api.py", "to": "shop/nope.py"}]),
        "shop/nope.py is not in the plan and not in today's code",
    ),
]


@pytest.mark.parametrize(("plan", "said"), BAD, ids=[said for _, said in BAD])
def test_a_plan_that_does_not_fit_the_code_is_refused_with_the_reason(
    shop: Project, tmp_path: Path, run_cli: RunCli, plan: dict[str, Any], said: str
) -> None:
    page = tmp_path / "p.html"
    code, _, err = run_cli("--plan", str(put(tmp_path, plan)), "--repo", str(shop.path), "--out", str(page))
    assert code == 2 and said in err, err
    assert "has 1 problem. Nothing was drawn." in err and not page.exists()


def test_a_plan_that_is_already_being_built_is_pointed_at_the_comparison(
    shop: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    plan_file = put(tmp_path, PLAN)
    data = drawn(shop, tmp_path)
    answers.attach(data, None)
    approved = sent(data, {}, state="approved")
    answers.write(answers.file_for(plan_file), approved)
    base = shop.git("rev-parse", "HEAD")
    assert approved["on"] == base
    assert f"changemap --plan {plan_file} {base[:7]} HEAD" in answers.say(approved, plan_file)
    shop.commit({"shop/invoices.py": "def make(order_id):\n    return 1\n"})
    code, _, err = run_cli("--plan", str(plan_file), "--repo", str(shop.path))
    assert code == 2 and "is marked new, but the file exists today" in err
    assert err.strip().endswith(f"see the plan against it: changemap --plan {plan_file} {base[:7]} HEAD.")
    # and that command works
    args = ("--plan", str(plan_file), base[:7], "HEAD", "--repo", str(shop.path), "--out", str(tmp_path / "b.html"))
    code, _, err = run_cli(*args)
    assert code == 0, err


def test_every_problem_of_a_plan_is_listed_at_once(shop: Project, tmp_path: Path, run_cli: RunCli) -> None:
    plan = changed(modules__1__status="maybe", modules__3__path="shop/legacyy.py", version=3)
    code, _, err = run_cli("--plan", str(put(tmp_path, plan)), "--repo", str(shop.path))
    assert code == 2 and "has 3 problems" in err
    assert len(err.strip().splitlines()) == 4  # the count, then one line for each problem


def test_ways_of_writing_a_path_and_a_status_that_mean_the_same(shop: Project, tmp_path: Path) -> None:
    plan = changed(modules__0__path="./shop/api.py", modules__1__status="added", modules__3__status="removed")
    plan["modules"][2]["path"] = "shop\\orders.py"
    data = drawn(shop, tmp_path, plan)
    by_file = {m["file"]: m["status"] for m in data["mods"].values() if m["planned"]}
    assert by_file == {
        "shop/api.py": "changed",
        "shop/invoices.py": "new",
        "shop/orders.py": "changed",
        "shop/legacy.py": "gone",
    }


def test_a_plan_is_warned_about_but_drawn(shop: Project, tmp_path: Path, run_cli: RunCli) -> None:
    plan = changed(base_sha="abc1234", parts__1__steps=["shop/orders.py:total"])
    code, _, err = run_cli(
        "--plan", str(put(tmp_path, plan)), "--repo", str(shop.path), "--out", str(tmp_path / "p.html")
    )
    assert code == 0, err
    assert "The plan says it was written on commit abc1234. It is drawn on" in err
    assert "1 planned function in no part of the plan: shop/legacy.py:old_total" in err
    assert "Drew the plan 'Add invoices' on HEAD" in err


def test_the_outline_of_a_plan_names_functions_as_the_plan_file_does(
    shop: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    code, out, err = run_cli(
        "--plan",
        str(put(tmp_path, PLAN)),
        "--repo",
        str(shop.path),
        "--out",
        str(tmp_path / "p.html"),
        "--outline",
        "-",
    )
    assert code == 0, err
    lines = out.splitlines()
    assert lines[0] == "changemap outline of a plan"
    at = lines.index("1  Make an invoice")
    assert lines[at - 4 : at] == [
        f"plan: Add invoices  (drawn on {shop.git('rev-parse', 'HEAD')[:7]}, round 1)",
        "files: 1 to add, 2 to change, 1 to delete",
        "functions: 2 to add, 1 to change, 1 to delete, 0 in no part",
        "parts: 2, numbered as the page shows them",
    ]
    assert lines[at:] == [
        "1  Make an invoice",
        " +shop/api.py:create_invoice  Makes an invoice for one order.",
        "  +shop/invoices.py:make  Builds the invoice and saves it.",
        "   ~shop/orders.py:total  Adds up the lines.",
        "   =shop/store.py:save",
        "2  Drop the old total  [skim]",
        " -shop/legacy.py:old_total",
    ]


def test_a_version_1_plan_is_still_drawn(shop: Project, tmp_path: Path) -> None:
    plan = {
        "title": "Old style",
        "modules": [{"path": "shop/invoices.py", "status": "new", "functions": ["make(order_id)"]}],
        "links": [{"from": "shop/invoices.py", "to": "shop/store.py"}],
    }
    data = drawn(shop, tmp_path, plan)
    assert fn(data, "shop/invoices.py", "make")["sig"] == "make(order_id)"
    assert data["flows"] == []  # one build step: nothing to split into parts


# the answers ---------------------------------------------------------------------------------------

MAKE = "f:shop/invoices.py:make"
CALL = "c:shop/invoices.py:make>shop/store.py:save"
TOTAL = "f:shop/orders.py:total"


def sent(data: dict[str, Any], given: dict[str, Any], state: str = "sent", saved: Any = None) -> dict[str, Any]:
    return answers.take({"state": state, "answers": given}, data, saved)


def test_everything_the_plan_says_can_be_answered(shop: Project, tmp_path: Path) -> None:
    items = answers.items(drawn(shop, tmp_path))
    kinds = sorted({item["what"] for item in items.values()})
    assert kinds == ["call", "file", "function", "link", "part", "step"]
    assert items[CALL]["name"] == "shop/invoices.py:make -> shop/store.py:save"
    # a step in plain words is answered as a step; a step that is a call is answered as the call
    steps = [item["name"] for item in items.values() if item["what"] == "step"]
    assert steps == ["shop/api.py:create_invoice step 1: Answer 404 when the order is not found"]


def test_answers_the_page_sends_are_checked(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    answers.attach(data, None)
    kept = sent(
        data,
        {
            MAKE: {"verdict": "ask", "note": "  why not reuse?  "},
            CALL: {"verdict": "reject", "instead": "shop/store.py:load"},
            "f:nothing:here": {"verdict": "reject"},
            TOTAL: {"verdict": "love it"},
        },
    )
    assert sorted(kept["answers"]) == sorted([MAKE, CALL])
    assert kept["answers"][MAKE]["note"] == "why not reuse?" and kept["answers"][MAKE]["what"] == "function"
    assert kept["answers"][CALL]["instead"] == "shop/store.py:load"
    assert (kept["state"], kept["round"], kept["plan"]) == ("sent", 1, "Add invoices")
    assert set(kept["seen"]) == set(answers.items(data))  # what the plan said when the answers were sent
    wrongs: list[Any] = [None, [], {"state": "sent"}, {"state": "later", "answers": {}}]
    for wrong in wrongs:
        with pytest.raises(ValueError, match="not answers"):
            answers.take(wrong, data, None)


def test_a_draft_does_not_start_a_new_round(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    answers.attach(data, None)
    draft = sent(data, {MAKE: {"verdict": "reject"}}, state="draft")
    assert draft["seen"] == {}
    again = drawn(shop, tmp_path, changed(modules__2__functions__0__does="Adds the lines and the tax."))
    answers.attach(again, draft)
    assert again["plan"]["round"]["n"] == 1 and again["plan"]["round"]["fresh"] == {}
    assert again["plan"]["round"]["answers"] == {MAKE: {"verdict": "reject"}}


def test_the_next_round_keeps_answers_that_still_hold_and_marks_what_changed(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    answers.attach(data, None)
    saved = sent(
        data,
        {MAKE: {"verdict": "more"}, TOTAL: {"verdict": "ask", "note": "tax?"}, CALL: {"verdict": "reject"}},
    )
    # the same plan again: still round 1, and it reads as sent
    answers.attach(data, saved)
    assert (data["plan"]["round"]["n"], data["plan"]["round"]["state"]) == (1, "sent")

    plan = changed(modules__1__functions__0__calls=["shop/orders.py:total"])  # the call to save is dropped
    plan["modules"][1]["functions"][0]["does"] = "Builds the invoice. The route saves it."
    plan["modules"][1]["functions"].append({"sig": "number(invoice)", "does": "The next number."})
    plan["parts"][0]["steps"].insert(2, "shop/invoices.py:number")
    plan["parts"][0]["steps"].remove("shop/store.py:save")
    revised = drawn(shop, tmp_path, plan)
    answers.attach(revised, saved)
    rnd = revised["plan"]["round"]
    assert (rnd["n"], rnd["state"]) == (2, "draft")
    assert rnd["answers"] == {TOTAL: {"verdict": "ask", "note": "tax?"}}  # nothing about it changed
    assert rnd["fresh"]["f:shop/invoices.py:number"] == "new" and rnd["fresh"][MAKE] == "changed"
    assert TOTAL not in rnd["fresh"]
    assert [g["key"] for g in rnd["gone"]] == [CALL]
    # the answers to what changed or went are shown as earlier ones, and no longer count
    assert set(rnd["earlier"]) == {MAKE, CALL} and rnd["earlier"][CALL]["name"].endswith("store.py:save")


def test_what_the_agent_reads(shop: Project, tmp_path: Path) -> None:
    data = drawn(shop, tmp_path)
    answers.attach(data, None)
    plan_file = tmp_path / "plan.json"
    given = {
        MAKE: {"verdict": "more"},
        TOTAL: {"verdict": "ask", "note": "tax\nhere?"},
        CALL: {"verdict": "reject", "instead": "shop/store.py:load"},
        "part:Drop the old total": {"verdict": "accept"},
    }
    lines = answers.say(sent(data, given), plan_file).splitlines()
    assert lines[0] == f"changes asked  round 1  {plan_file}"
    assert lines[1:4] == [
        "call instead  call  shop/invoices.py:make -> shop/store.py:save  use shop/store.py:load",
        "question  function  shop/orders.py:total  note: tax here?",
        "more detail  function  shop/invoices.py:make",
    ]
    assert lines[4] == f"accepted 1  no answer {len(answers.items(data)) - 4} (no objection)"
    assert answers.say(sent(data, {}, state="approved"), plan_file).startswith("approved  round 1")
    assert answers.say(sent(data, given, state="approved"), plan_file).startswith("approved with changes")
    assert answers.say(sent(data, {}), plan_file).startswith("sent with nothing to change")


def test_the_answers_file_sits_beside_the_plan_and_a_broken_one_is_ignored(tmp_path: Path) -> None:
    path = answers.file_for(tmp_path / "my.plan.json")
    assert path == tmp_path / "my.plan.answers.json"
    assert answers.read(path) is None
    path.write_text('{"answers": [], "round": "one"}', encoding="utf-8")
    assert answers.read(path) is None


def test_the_command_prints_the_last_answers(shop: Project, tmp_path: Path, run_cli: RunCli) -> None:
    plan_file = put(tmp_path, PLAN)
    code, out, err = run_cli("--plan", str(plan_file), "--answers", "--repo", str(shop.path))
    assert code == 0 and "no answers yet" in (out + err).lower()
    data = drawn(shop, tmp_path)
    answers.attach(data, None)
    answers.write(answers.file_for(plan_file), sent(data, {MAKE: {"verdict": "reject", "note": "not needed"}}))
    code, out, _ = run_cli("--plan", str(plan_file), "--answers", "--repo", str(shop.path))
    assert code == 0 and "not needed  function  shop/invoices.py:make  note: not needed" in out
    code, _, err = run_cli("--answers", "--repo", str(shop.path))
    assert code == 2 and "--plan" in err


# the server ----------------------------------------------------------------------------------------


class Page:
    """What the plan's page does: read the data, and post answers with the token it was given."""

    def __init__(self, watcher: planwatch.PlanWatcher):
        self.watcher = watcher

    def data(self) -> dict[str, Any]:
        conn = http.client.HTTPConnection("127.0.0.1", self.watcher.port, timeout=10)
        try:
            conn.request("GET", "/data.json")
            read: dict[str, Any] = json.loads(conn.getresponse().read())
            return read
        finally:
            conn.close()

    def post(self, body: Any, **headers: str) -> int:
        conn = http.client.HTTPConnection("127.0.0.1", self.watcher.port, timeout=10)
        send = {"Content-Type": "application/json", "X-Changemap-Token": self.watcher.token, **headers}
        try:
            conn.request("POST", "/answers", body if isinstance(body, bytes) else json.dumps(body).encode(), send)
            reply = conn.getresponse()
            reply.read()
            return reply.status
        finally:
            conn.close()


@pytest.fixture
def serve(shop: Project, tmp_path: Path) -> Iterator[Any]:
    made: list[planwatch.PlanWatcher] = []

    def go(plan: Any = PLAN, **options: Any) -> Page:
        watcher = planwatch.PlanWatcher(Repo.open(shop.path), put(tmp_path, plan), interval=0.05, **options)
        made.append(watcher)
        watcher.start()
        return Page(watcher)

    yield go
    for watcher in made:
        watcher.stop()


def test_the_page_is_told_it_can_send_answers(serve: Any) -> None:
    page = serve()
    data = page.data()
    assert data["watch"]["plan"] is True and data["watch"]["live"] is False
    assert data["watch"]["token"] == page.watcher.token
    assert data["plan"]["round"]["n"] == 1


def test_a_draft_is_saved_and_the_command_goes_on(serve: Any, tmp_path: Path) -> None:
    page = serve()
    assert page.post({"state": "draft", "answers": {MAKE: {"verdict": "ask", "note": "why?"}}}) == 200
    saved = json.loads((tmp_path / "plan.answers.json").read_text(encoding="utf-8"))
    assert saved["state"] == "draft" and saved["answers"][MAKE]["note"] == "why?"
    assert page.watcher.said == []
    # a page opened now starts from what was saved
    assert page.data()["plan"]["round"]["answers"] == {MAKE: {"verdict": "ask", "note": "why?"}}


def test_sending_prints_the_answers_and_ends_the_command(serve: Any, capsys: pytest.CaptureFixture[str]) -> None:
    page = serve()
    assert page.post({"state": "sent", "answers": {CALL: {"verdict": "reject"}}}) == 200
    page.watcher.wait()  # returns, because the answers were sent
    out = capsys.readouterr().out
    assert out.startswith("changes asked  round 1") and "not needed  call  shop/invoices.py:make" in out
    assert "Change the plan file to answer each line, then run the same command again." in out


def test_with_stay_the_command_goes_on_after_the_answers(serve: Any) -> None:
    page = serve(stay=True)
    assert page.post({"state": "approved", "answers": {}}) == 200
    assert len(page.watcher.said) == 1 and page.watcher.said[0].startswith("approved  round 1")
    assert page.data()["plan"]["round"]["state"] == "approved"


def test_only_its_own_page_may_write(serve: Any, tmp_path: Path) -> None:
    page = serve()
    good = {"state": "draft", "answers": {}}
    assert page.post(good, **{"X-Changemap-Token": "guess"}) == 403
    assert page.post(good, Host="evil.example") == 403
    assert page.post(good, **{"Content-Type": "text/plain"}) == 403  # what a form on another site can send
    assert page.post(b"{nope") == 400
    assert page.post({"state": "sent"}) == 400
    assert page.post(b"{}", **{"Content-Length": "1000001"}) == 413  # refused by its size, before it is read
    assert not (tmp_path / "plan.answers.json").exists()
    assert page.watcher.said == []


def test_a_changed_plan_file_is_drawn_again_as_the_next_round(serve: Any, tmp_path: Path) -> None:
    page = serve(stay=True)
    first = page.data()["watch"]["version"]
    assert page.post({"state": "sent", "answers": {MAKE: {"verdict": "more"}}}) == 200
    plan = changed(modules__1__functions__0__does="Builds the invoice from the order's total and saves it.")
    put(tmp_path, plan)
    for _ in range(200):
        data = page.data()
        if data["watch"]["version"] > first and data["plan"]["round"]["n"] == 2:
            break
        page.watcher._stop.wait(0.05)
    assert data["plan"]["round"]["n"] == 2 and data["plan"]["round"]["fresh"][MAKE] == "changed"
    assert data["plan"]["round"]["earlier"][MAKE]["verdict"] == "more"


def test_a_broken_plan_file_keeps_the_last_good_plan(
    serve: Any, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    page = serve(stay=True)
    put(tmp_path, changed(modules__1__status="changed"))
    for _ in range(200):
        if page.watcher.hub.problem:
            break
        page.watcher._stop.wait(0.05)
    assert page.watcher.hub.problem and "plan as it was" in page.watcher.hub.problem[1]
    assert "is marked changed, but there is no such file today" in capfd.readouterr().err
    assert page.data()["plan"]["title"] == "Add invoices"


def test_the_same_plan_file_gets_the_same_port(tmp_path: Path) -> None:
    one, other = tmp_path / "plan.json", tmp_path / "other.json"
    assert planwatch.port_for(one) == planwatch.port_for(one)
    assert planwatch.port_for(one) != planwatch.port_for(other)
    assert planwatch.FIRST_PORT <= planwatch.port_for(one) < planwatch.FIRST_PORT + planwatch.PORTS


def test_a_plan_is_not_watched_with_commits_or_a_flows_file(shop: Project, tmp_path: Path, run_cli: RunCli) -> None:
    plan_file = put(tmp_path, PLAN)
    code, _, err = run_cli("--plan", str(plan_file), "HEAD", "--watch", "--repo", str(shop.path))
    assert code == 2 and "--watch" in err


# the plan against what was built --------------------------------------------------------------------

BUILT = {
    "shop/api.py": SHOP["shop/api.py"]
    + "\ndef create_invoice(request, order_id):\n    audit.log(order_id)\n    return invoices.make(order_id, 'DE')\n",
    "shop/invoices.py": (
        "from shop import orders, store\n\n"
        "def make(order_id, country):\n    return store.save(order_id, orders.total(orders.find(order_id)))\n"
    ),
    "shop/orders.py": SHOP["shop/orders.py"].replace("return old_total(order)", "return sum(order)"),
    "shop/audit.py": "def log(what):\n    print(what)\n",
}


def test_a_built_plan_is_read_by_its_parts_with_what_the_code_has(shop: Project, tmp_path: Path) -> None:
    base = shop.git("rev-parse", "HEAD")
    built = dict(BUILT)
    built["shop/api.py"] = "from shop import audit, invoices\n" + built["shop/api.py"]
    head = shop.commit(built)
    data, _ = pipeline.build_against_plan(Repo.open(shop.path), put(tmp_path, PLAN), base, head)
    data = json.loads(json.dumps(data))
    assert data["built"] is True
    # the numbers are of the code: legacy.py was planned to go and is still there
    assert data["counts"] == {"new": 2, "gone": 0, "changed": 2}
    assert fn(data, "shop/invoices.py", "make")["built"] == "yes"
    assert fn(data, "shop/invoices.py", "make")["now"] == "make(order_id, country)"  # the plan said make(order_id)
    assert fn(data, "shop/legacy.py", "old_total")["built"] == "no"
    # code the plan never named is marked on the file and on each of its functions
    audit = next(m for m in data["mods"].values() if m["file"] == "shop/audit.py")
    assert audit["unplanned"] is True and [f["unplanned"] for f in audit["fns"]] == [True]
    # the parts are the plan's, and a planned deletion that did not happen stays in its part
    first, second = (f for f in data["flows"] if f.get("planned"))
    assert (first["label"], second["label"]) == ("Make an invoice", "Drop the old total")
    assert first["by"] == "agent" and first["key"] == "part:Make an invoice"
    legacy = next(k for k, m in data["mods"].items() if m["file"] == "shop/legacy.py")
    assert [(s["m"], s["fn"]) for s in second["before"]] == [(legacy, "old_total")]
    # every step of a part points at a box the page has
    for flow in data["flows"]:
        assert all(s["m"] in data["mods"] for s in flow["before"] + flow["now"] if s["m"])


def test_a_planned_function_that_was_not_built_stays_in_its_part(shop: Project, tmp_path: Path) -> None:
    base = shop.git("rev-parse", "HEAD")
    plan = copy.deepcopy(PLAN)
    plan["modules"][1]["functions"].append({"sig": "render(invoice)", "does": "The invoice as text."})
    plan["parts"][0]["steps"].append("shop/invoices.py:render")
    built = dict(BUILT)
    built["shop/api.py"] = "from shop import audit, invoices\n" + built["shop/api.py"]
    head = shop.commit(built)
    data, _ = pipeline.build_against_plan(Repo.open(shop.path), put(tmp_path, plan), base, head)
    assert fn(data, "shop/invoices.py", "render")["built"] == "no"
    first = next(f for f in data["flows"] if f["label"] == "Make an invoice")
    assert "render" in [s["fn"] for s in first["now"]]
    assert "render" not in [s["fn"] for s in first["before"]]

"""What the reader says about two commits, on tiny repositories written for these tests."""

from __future__ import annotations

from typing import Any

from conftest import Project, compare, function, links, module


def reader(data: dict[str, Any]) -> dict[str, Any]:
    """The reader totals without the sentence that says what they count."""
    return {k: v for k, v in data["reader"].items() if k != "scope"}


A = "pkg/a.py"
B = "pkg/b.py"


def test_new_deleted_and_changed_modules(project: Project) -> None:
    base = project.commit({"pkg/keep.py": "def f():\n    return 1\n", "pkg/old.py": "def g():\n    return 1\n"})
    head = project.commit(
        {"pkg/keep.py": "def f():\n    return 2\n", "pkg/fresh.py": "def h():\n    return 1\n"},
        remove=("pkg/old.py",),
    )
    data = compare(project, base, head)
    assert module(data, "pkg/keep.py")["status"] == "changed"
    assert module(data, "pkg/old.py")["status"] == "gone"
    assert module(data, "pkg/fresh.py")["status"] == "new"
    assert data["counts"] == {"new": 1, "gone": 1, "changed": 1}
    assert function(data, "pkg/fresh.py", "h")["kind"] == "new"
    assert function(data, "pkg/old.py", "g")["kind"] == "gone"


def test_package_init_is_a_module_of_its_own(project: Project) -> None:
    base = project.commit({"pkg/__init__.py": "X = 1\n", "pkg/m.py": "def f():\n    pass\n"})
    head = project.commit({"pkg/__init__.py": "X = 2\n"})
    data = compare(project, base, head)
    assert module(data, "pkg/__init__.py")["status"] == "changed"
    assert module(data, "pkg/__init__.py")["name"] == "pkg"


def test_a_folders_index_file_is_named_for_the_folder_and_stays_apart_from_a_file_of_that_name(
    project: Project,
) -> None:
    files = {
        "lib/auth/index.js": "exports.a = 1;\n",
        "lib/auth.js": "exports.b = 1;\n",
        "lib/response.js": "exports.c = 1;\n",
    }
    base = project.commit(files)
    head = project.commit(
        {path: text.replace("1", "2") for path, text in files.items()} | {"lib/solo/index.js": "x();\n"}
    )
    data = compare(project, base, head)
    assert [module(data, path)["name"] for path in files] == ["auth.index", "lib.auth", "lib.response"]
    assert module(data, "lib/solo/index.js")["name"] == "lib.solo"


def lines_of(data: dict[str, Any], file: str, name: str) -> str:
    """The function's code before, cut from the module's whole file by its line numbers, as the page does."""
    fn, text = function(data, file, name), module(data, file)["file_before"]
    return "\n".join(text.split("\n")[fn["bstart"] - 1 : fn["bend"]])


def test_function_body_change_is_not_a_signature_change(project: Project) -> None:
    base = project.commit(
        {A: "def body(x):\n    return x\n\ndef sig(x):\n    return x\n\ndef same(x):\n    return x\n"}
    )
    head = project.commit(
        {A: "def body(x):\n    return x + 1\n\ndef sig(x, y):\n    return x\n\ndef same(x):\n    return x\n"}
    )
    data = compare(project, base, head)
    assert [f["name"] for f in module(data, A)["fns"]] == ["body", "sig"]
    assert function(data, A, "body")["kind"] == "body"
    assert function(data, A, "sig")["kind"] == "sig"
    assert function(data, A, "sig")["now"] == "sig(x, y)"
    assert lines_of(data, A, "body") == "def body(x):\n    return x"


def test_docs_only_change_is_marked(project: Project) -> None:
    base = project.commit({A: 'def f():\n    """Old words."""\n    return 1\n\ndef g():\n    return 1\n'})
    head = project.commit({A: 'def f():\n    """New words."""\n    return 1\n\ndef g():\n    return 2\n'})
    data = compare(project, base, head)
    assert function(data, A, "f")["docs_only"] is True
    assert function(data, A, "g")["docs_only"] is False


def test_call_followed_through_an_import(project: Project) -> None:
    base = project.commit({A: "def run():\n    pass\n", B: "def helper():\n    pass\n"})
    head = project.commit({A: "from pkg.b import helper\n\ndef run():\n    helper()\n"})
    data = compare(project, base, head)
    assert function(data, A, "run")["ch"] == ["pkg.b · helper"]
    assert links(data) == [(A, "pkg:pkg", "now")]


def test_call_through_self(project: Project) -> None:
    base = project.commit({A: "class K:\n    def go(self):\n        pass\n"})
    head = project.commit(
        {A: "class K:\n    def go(self):\n        self.step()\n\n    def step(self):\n        pass\n"}
    )
    data = compare(project, base, head)
    assert function(data, A, "K.go")["ch"] == ["pkg.a · K.step"]
    assert function(data, A, "K.go")["guessed"] == []


def test_call_through_a_typed_parameter(project: Project) -> None:
    files = {B: "class Svc:\n    def work(self):\n        pass\n\nclass Other:\n    def work(self):\n        pass\n"}
    base = project.commit({**files, A: "def run(s):\n    pass\n"})
    head = project.commit({A: "from pkg.b import Svc\n\ndef run(s: Svc):\n    s.work()\n"})
    data = compare(project, base, head)
    fn = function(data, A, "run")
    assert fn["ch"] == ["pkg.b · Svc.work"]
    assert fn["guessed"] == [] and fn["missed"] == []


def test_call_guessed_by_a_unique_method_name(project: Project) -> None:
    base = project.commit({B: "class Svc:\n    def unique_name(self):\n        pass\n", A: "def run(s):\n    pass\n"})
    head = project.commit({A: "from pkg.b import Svc\n\ndef run(s):\n    s.unique_name()\n"})
    data = compare(project, base, head)
    fn = function(data, A, "run")
    assert fn["ch"] == ["pkg.b · Svc.unique_name"]
    assert fn["guessed"] == ["pkg.b · Svc.unique_name"]
    assert reader(data) == {"followed": 0, "guessed": 1, "missed": 0, "refs": 0, "languages": ["Python"]}
    assert next(iter(data["edges"].values()))["guessed"] == [["run", "Svc.unique_name"]]


def test_a_receiver_named_like_a_class_is_a_guess_for_it(project: Project) -> None:
    classes = "class Svc:\n    def work(self):\n        pass\n\nclass Other:\n    def work(self):\n        pass\n"
    base = project.commit({B: classes + "def unique_name():\n    pass\n", A: "def run(s):\n    pass\n"})
    head = project.commit({A: "def run(s, svc, other):\n    s.work()\n    svc.work()\n    other.work()\n"})
    fn = function(compare(project, base, head), A, "run")
    # a receiver named like a class is a guess for it; `s` could be either of the two, so it is missed
    assert fn["guessed"] == ["pkg.b · Other.work", "pkg.b · Svc.work"] and fn["missed"] == ["s.work()"]


def test_call_that_cannot_be_followed_is_counted_as_missed(project: Project) -> None:
    classes = "class One:\n    def work(self):\n        pass\n\nclass Two:\n    def work(self):\n        pass\n"
    base = project.commit({B: classes, A: "def run(s):\n    pass\n"})
    head = project.commit({A: "from pkg.b import One, Two\n\ndef run(s):\n    s.work()\n"})
    data = compare(project, base, head)
    fn = function(data, A, "run")
    assert fn["missed"] == ["s.work()"]
    assert fn["ch"] == []
    assert reader(data) == {"followed": 0, "guessed": 0, "missed": 1, "refs": 0, "languages": ["Python"]}


def test_calls_into_libraries_and_builtins_are_not_counted(project: Project) -> None:
    base = project.commit({A: "def run():\n    pass\n"})
    head = project.commit({A: "import os\n\ndef run(x):\n    os.getcwd()\n    len(x)\n    x.get('k')\n"})
    assert reader(compare(project, base, head)) == {
        "followed": 0,
        "guessed": 0,
        "missed": 0,
        "refs": 0,
        "languages": ["Python"],
    }


def test_emitting_an_event_runs_its_listener(project: Project) -> None:
    listeners = (
        'from litestar.events import listener\n\n@listener("user_created")\ndef on_created(user_id):\n    pass\n'
    )
    base = project.commit({A: "def signup():\n    pass\n", B: listeners})
    head = project.commit({A: 'def signup(app):\n    app.emit("user_created", 1)\n'})
    data = compare(project, base, head)
    assert function(data, A, "signup")["ch"] == ["pkg.b · on_created"]
    assert links(data) == [(A, "pkg:pkg", "now")]


def test_route_entry_point_and_its_ordered_flow(project: Project) -> None:
    base = project.commit(
        {
            A: (
                "from litestar import get\nfrom pkg.b import load, render\n\n"
                '@get("/items")\ndef items():\n    load()\n    render()\n'
            ),
            B: "def load():\n    pass\n\ndef render():\n    pass\n\ndef audit():\n    pass\n",
        }
    )
    head = project.commit(
        {
            A: (
                "from litestar import get\nfrom pkg.b import audit, load, render\n\n"
                '@get("/items")\ndef items():\n    render()\n    audit()\n    load()\n'
            )
        }
    )
    data = compare(project, base, head)
    assert function(data, A, "items")["route"] == "GET /items"
    (flow,) = data["flows"]
    assert (flow["label"], flow["kind"], flow["state"]) == ("GET /items", "route", "touched")
    assert [(s["fn"], s["d"]) for s in flow["before"]] == [("items", 0), ("load", 1), ("render", 1)]
    assert [(s["fn"], s["d"], s["st"]) for s in flow["now"]] == [
        ("items", 0, "changed"),
        ("render", 1, "same"),
        ("audit", 1, "same"),
        ("load", 1, "same"),
    ]
    assert [r[0] for r in data["touched_routes"]] == ["GET /items"]


def test_two_handlers_of_one_route_are_two_flows(project: Project) -> None:
    def server(body: str) -> str:
        return f'from litestar import get\n\n@get("/items")\ndef items():\n    {body}\n'

    base = project.commit({A: server("pass"), B: server("pass")})
    head = project.commit({A: server("return 1")})
    data = compare(project, base, head)
    assert [(f["label"], f["state"]) for f in data["flows"]] == [("GET /items · pkg.a", "touched")]


def test_added_route_is_a_flow_and_a_new_route(project: Project) -> None:
    base = project.commit({A: "def f():\n    pass\n"})
    head = project.commit({B: 'from litestar import post\n\n@post("/make")\ndef make():\n    pass\n'})
    data = compare(project, base, head)
    assert [(f["label"], f["state"]) for f in data["flows"]] == [("POST /make", "added")]
    assert [r[0] for r in data["new_routes"]] == ["POST /make"]


def test_reader_totals_count_only_drawn_functions(project: Project) -> None:
    quiet = "def one():\n    pass\n\n" + "".join(f"def call{i}():\n    one()\n    one()\n" for i in range(10))
    base = project.commit({"pkg/quiet.py": quiet, A: "def run():\n    pass\n"})
    head = project.commit({A: "from pkg.quiet import one\n\ndef run():\n    one()\n    one()\n    one()\n"})
    data = compare(project, base, head)
    # The 20 calls inside the untouched module are not drawn, so they are not counted.
    assert reader(data) == {"followed": 3, "guessed": 0, "missed": 0, "refs": 0, "languages": ["Python"]}


def test_reader_totals_say_what_they_count(project: Project) -> None:
    base = project.commit({A: "def f():\n    pass\n"})
    head = project.commit({A: "def f():\n    g()\n\ndef g():\n    pass\n"})
    scope = compare(project, base, head)["reader"]["scope"]
    assert "functions this map draws" in scope


def test_reader_totals_add_up_and_use_before_side_for_deleted_functions(project: Project) -> None:
    base = project.commit(
        {
            A: "from pkg.b import helper\n\ndef gone():\n    helper()\n    helper()\n",
            B: "def helper():\n    pass\n",
        }
    )
    head = project.commit({}, remove=(A,))
    data = compare(project, base, head)
    assert reader(data) == {"followed": 2, "guessed": 0, "missed": 0, "refs": 0, "languages": ["Python"]}


def test_flow_steps_count_towards_the_totals(project: Project) -> None:
    base = project.commit({"pkg/deep.py": "def leaf():\n    pass\n\ndef mid():\n    leaf()\n    leaf()\n"})
    head = project.commit(
        {
            A: 'from litestar import get\nfrom pkg.deep import mid\n\n@get("/x")\ndef x():\n    mid()\n',
        }
    )
    data = compare(project, base, head)
    assert [s["fn"] for s in data["flows"][0]["now"]] == ["x", "mid", "leaf"]
    assert reader(data) == {"followed": 3, "guessed": 0, "missed": 0, "refs": 0, "languages": ["Python"]}


def test_test_files_are_left_out(project: Project) -> None:
    base = project.commit({A: "def f():\n    pass\n"})
    head = project.commit({"tests/test_a.py": "def test_f():\n    pass\n", "pkg/test_b.py": "def t():\n    pass\n"})
    data = compare(project, base, head)
    assert data["mods"] == {}


def test_a_repository_without_python_gets_a_page_that_says_so(project: Project) -> None:
    base = project.commit({"README.md": "one\n"})
    head = project.commit({"README.md": "two\n"})
    data = compare(project, base, head)
    assert data["mods"] == {} and data["edges"] == {}
    assert "No source files were found" in data["notice"]


def test_python_exists_but_none_changed(project: Project) -> None:
    base = project.commit({A: "def f():\n    pass\n"})
    head = project.commit({"README.md": "x\n"})
    assert "No source files changed" in compare(project, base, head)["notice"]


def test_unreadable_files_are_skipped_and_counted(project: Project) -> None:
    base = project.commit({A: "def f():\n    pass\n"})
    head = project.commit(
        {
            "pkg/syntax.py": "def broken(:\n",
            "pkg/latin.py": b"# coding: utf-8\nname = '\xff\xfe'\n",
            "pkg/zero_byte.py": b"x = 1\0\n",
            A: "def f():\n    return 1\n",
        }
    )
    data = compare(project, base, head)
    assert [s["path"] for s in data["skipped"]] == ["pkg/latin.py", "pkg/syntax.py", "pkg/zero_byte.py"]
    assert {s["why"] for s in data["skipped"]} == {"could not be parsed"}
    assert module(data, A)["status"] == "changed"
    assert not any(m["file"] in ("pkg/syntax.py", "pkg/latin.py", "pkg/zero_byte.py") for m in data["mods"].values())


def test_same_input_gives_the_same_data(project: Project) -> None:
    base = project.commit({A: "def f():\n    pass\n", B: "def g():\n    pass\n"})
    head = project.commit({A: "from pkg.b import g\n\ndef f():\n    g()\n"})
    assert compare(project, base, head) == compare(project, base, head)


def test_typed_receiver_follows_the_one_class_that_implements_the_method(project: Project) -> None:
    repo = "export interface Repo { find(): void }\nexport class Mem implements Repo { find() {} }\n"
    other = "export class Lib2 { go() {} }\nexport class Mine extends Parent {}\n"
    base = project.commit({"src/repo.ts": repo, "src/other.ts": other, "src/run.ts": "export function run() {}\n"})
    head = project.commit(
        {
            "src/run.ts": 'import { Repo } from "./repo";\nimport { Mine } from "./other";\n'
            "export function run(r: Repo, m: Mine) { r.find(); m.go(); }\n"
        }
    )
    counts = compare(project, base, head)["reader"]
    # `find` is defined by the one class that implements `Repo`; `Mine` may inherit `go` from a library parent
    assert (counts["followed"], counts["guessed"], counts["missed"]) == (1, 0, 0)


def test_a_field_that_shares_a_method_name_with_its_own_class_is_not_a_recursion(project: Project) -> None:
    base = project.commit({A: "class App:\n    def param(self, x):\n        pass\n"})
    head = project.commit({A: "class App:\n    def param(self, x):\n        self.router.param(x)\n"})
    assert reader(compare(project, base, head)) == {
        "followed": 0,
        "guessed": 0,
        "missed": 0,
        "refs": 0,
        "languages": ["Python"],
    }


def test_a_class_imported_through_a_barrel_is_found_where_it_is_declared(project: Project) -> None:
    files = {
        "src/svc/impl.ts": "export class Svc { work() {} }\n",
        "src/svc/index.ts": 'export * from "./impl";\n',
        "src/run.ts": "export function run() {}\n",
    }
    base = project.commit(files)
    head = project.commit({"src/run.ts": 'import { Svc } from "./svc";\nexport function run(s: Svc) { s.work(); }\n'})
    counts = compare(project, base, head)["reader"]
    assert (counts["followed"], counts["guessed"], counts["missed"]) == (1, 0, 0)


def test_an_untouched_file_sits_in_the_folder_box_of_the_changed_files_beside_it(project: Project) -> None:
    files = {
        "web/src/App.ts": "import { size } from './lens';\nexport function app() {\n  return 1;\n}\n",
        "web/src/Panel.ts": "export function panel() {\n  return 1;\n}\n",
        "web/src/lens.ts": "export function size() {\n  return 1;\n}\n",
        "lib/tool.ts": "export function tool() {\n  return 1;\n}\n",
    }
    base = project.commit(files)
    head = project.commit(
        {
            "web/src/App.ts": "import { size } from './lens';\nexport function app() {\n  return size();\n}\n",
            "web/src/Panel.ts": "export function panel() {\n  return 2;\n}\n",
        }
    )
    data = compare(project, base, head)
    lens = next(m for m in data["mods"].values() if m["name"] == "lens")
    assert lens["status"] == "other" and lens["group"] == "web"
    assert {m["group"] for m in data["mods"].values() if m["file"]} == {"web"}

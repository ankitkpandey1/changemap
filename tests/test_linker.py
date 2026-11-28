"""The linker's general rules, on records written by hand: no language is needed to say what each rule does."""

from __future__ import annotations

import json

from changemap import readers
from changemap.reader import Index, Tally
from changemap.readers.base import Call, Func, Record
from conftest import Project, compare


def func(
    qual: str,
    calls: tuple[Call, ...] = (),
    cls: str | None = None,
    entry: tuple[str, str] | None = None,
    types: dict[str, str] | None = None,
    ctor: bool = False,
    returns: str = "",
) -> Func:
    return Func(qual, cls, 1, qual, "", 1, 2, entry, list(calls), types or {}, ctor=ctor, returns=returns)


def record(
    *funcs: Func, imports: dict[str, str] | None = None, members: dict[str, dict[str, str]] | None = None
) -> Record:
    return Record(imports or {}, list(funcs), [], {}, members or {})


def name(n: str) -> Call:
    return Call("name", n, None, 1)


def attr(n: str, base: str) -> Call:
    return Call("attr", n, base, 1)


def test_a_constructor_is_what_a_call_to_its_class_runs() -> None:
    index = Index(
        {
            "Foo.java": record(func("Foo.Foo", cls="Foo", ctor=True), func("Foo.make", cls="Foo")),
            "Use.java": record(func("Use.run", (name("Foo"),), cls="Use"), imports={"Foo": "Foo:Foo"}),
        }
    )
    assert index.calls["Use:Use.run"] == {"Foo:Foo.Foo"}
    assert index.tally["Use:Use.run"].guessed == 0


def test_the_default_export_is_the_function_the_importer_names() -> None:
    index = Index(
        {
            "m.ts": record(func("Widget")),
            "use.ts": record(func("go", (name("Widget"),)), imports={"Widget": "/m:default"}),
        }
    )
    assert index.calls["use:go"] == {"m:Widget"}


def test_a_star_import_sees_the_module_and_what_it_includes_and_who_implements_it() -> None:
    index = Index(
        {
            "net/client.h": record(imports={"*base": "net.base_h:*"}),
            "net/base.h": record(func("helper")),
            "net/client.cpp": record(
                func("Client.send", (name("helper"),), cls="Client"), imports={"*c": "net.client_h:*"}
            ),
            "app/main.cpp": record(func("main", (name("helper"),)), imports={"*c": "net.client_h:*"}),
        }
    )
    assert index.calls["app.main:main"] == {"net.base_h:helper"}  # one star after another
    assert index.calls["net.client:Client.send"] == {"net.base_h:helper"}


def test_a_name_two_star_imports_offer_is_not_followed() -> None:
    index = Index(
        {
            "a.h": record(func("dup")),
            "b.h": record(func("dup")),
            "m.cpp": record(func("run", (name("dup"),)), imports={"*a": "a_h:*", "*b": "b_h:*"}),
        }
    )
    assert not index.calls["m:run"] and index.tally["m:run"].missed == 1


def test_a_receiver_typed_by_a_library_is_not_counted_and_never_guessed() -> None:
    index = Index(
        {
            "Repo.java": record(func("Repo.save", cls="Repo")),
            "Use.java": record(
                func("Use.run", (attr("save", "r"),), cls="Use", types={"r": "List"}),
                imports={"List": "java.util.List:List"},
            ),
        }
    )
    assert not index.calls["Use:Use.run"] and not index.tally["Use:Use.run"].missed and not index.guessed


def test_members_of_one_class_are_merged_across_its_files() -> None:
    index = Index(
        {
            "a.cpp": record(func("A.run", (attr("read", "conn_"),), cls="A"), imports={"*a": "a_h:*"}),
            "a.h": record(members={"A": {"conn_": "Conn"}}),
            "conn.cpp": record(func("Conn.read", cls="Conn"), imports={"*a": "a_h:*"}),
        }
    )
    assert index.calls["a:A.run"] == {"conn:Conn.read"} and not index.guessed


def test_a_parent_class_supplies_the_methods_of_its_child() -> None:
    index = Index(
        {
            "base.java": record(func("Base.save", cls="Base")),
            "kid.java": Record(
                {"Base": "base:Base"},
                [func("Kid.run", (attr("save", "self"),), cls="Kid")],
                [],
                {},
                bases={"Kid": ["Base"]},
            ),
        }
    )
    assert index.calls["kid:Kid.run"] == {"base:Base.save"} and not index.guessed


def test_a_request_runs_the_function_with_that_route_whatever_its_language() -> None:
    index = Index(
        {
            "api.py": record(func("show", entry=("route", "GET /users/<id>"))),
            "page.html": record(func("load", (Call("route", "GET /users/{id}", None, 1),))),
        }
    )
    assert index.calls["page_html:load"] == {"api:show"}


def test_a_script_tag_runs_the_top_level_of_that_file() -> None:
    index = Index(
        {
            "static/app.js": record(func("<module>")),
            "page.html": record(func("load", (Call("module", "static.app", None, 1),))),
        }
    )
    assert index.calls["page_html:load"] == {"static.app:<module>"}


def test_routes_named_away_from_their_handler_make_it_an_entry() -> None:
    router = Record({}, [func("router")], [], {}, routes=[("route", "GET /x", name("list_x"))])
    index = Index({"app.rs": router, "list.rs": record(func("list_x")), "z.rs": record()})
    assert index.entries == {}  # `list_x` is in another file and nothing imports it
    router = router._replace(imports={"list_x": "/list:list_x"})
    assert Index({"app.rs": router, "list.rs": record(func("list_x"))}).entries == {"list:list_x": ("route", "GET /x")}


def test_two_files_of_one_name_in_two_languages_are_two_modules() -> None:
    names = readers.module_names(["a.py", "a.ts", "a.js"])
    assert names["a.py"] == "a" and len({*names.values()}) == 3


def test_flows_start_at_main_and_command_entries_and_name_the_module_when_they_clash(project: Project) -> None:
    base = project.commit(
        {
            "tools/a.rs": "fn main() { work(); }\nfn work() {}\n",
            "tools/b.rs": "fn main() { other(); }\nfn other() {}\n",
        }
    )
    head = project.commit(
        {
            "tools/a.rs": "fn main() { work(); }\nfn work() { 1; }\n",
            "tools/b.rs": "fn main() { other(); }\nfn other() { 2; }\n",
        }
    )
    flows = compare(project, base, head)["flows"]
    assert sorted(f["label"] for f in flows) == ["main · tools.a", "main · tools.b"]
    assert {f["kind"] for f in flows} == {"main"}


def test_generated_files_are_not_read(project: Project) -> None:
    base = project.commit({"a.py": "def f():\n    pass\n"})
    head = project.commit({"a.py": "def f():\n    pass\n", "bundle.py": "x = [" + "1, " * 2_000 + "]\n"})
    data = compare(project, base, head)
    assert data["counts"]["new"] == 0 and data["skipped"] == 1
    assert readers.looks_generated(b"a" * 2_001) and not readers.looks_generated(b"a\n" * 100)
    assert json.dumps(data).count("1, 1, 1, 1") == 0


def test_the_display_is_the_declaration_as_the_language_writes_it() -> None:
    f = func("A.f")._replace(sig="a", shown="f(a: A): R")
    assert f.display() == "f(a: A): R" and func("A.f")._replace(sig="a").display() == "A.f(a)"


def test_what_a_call_gives_back_is_the_class_it_declares() -> None:
    """`make().run()` and `y = make(); y.run()` reach Thing.run; a library's result is never guessed."""
    index = Index(
        {
            "thing.java": record(
                func("Thing.run", cls="Thing"), func("Other.run", cls="Other"), members={"Thing": {}, "Other": {}}
            ),
            "use.java": record(
                func("make", returns="Thing"),
                func("Use.go", (attr("run", "=make"), attr("run", "x"), attr("run", "=lib.open")), cls="Use"),
                func("Use.keep", (attr("run", "y"),), types={"y": "=make"}, cls="Use"),
                imports={"Thing": "thing:Thing"},
            ),
        }
    )
    assert index.calls["use:Use.go"] == {"thing:Thing.run"}  # only the call on what make() gives back
    assert index.tally["use:Use.go"] == Tally(followed=1, guessed=0, missed=1)  # `x` has no class: two candidates
    assert index.calls["use:Use.keep"] == {"thing:Thing.run"} and not index.guessed


def test_a_capitalised_receiver_that_no_file_declares_is_a_library() -> None:
    index = Index(
        {
            "a.java": record(func("A.max", cls="A"), members={"A": {}}),
            "b.java": record(func("B.go", (attr("max", "Math"),), cls="B")),
        }
    )
    assert index.tally["b:B.go"] == Tally()  # not guessed to be A.max

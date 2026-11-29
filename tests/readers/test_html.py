"""The HTML reader: what it records for small invented pages and templates."""

from __future__ import annotations

import pytest

from changemap import readers
from changemap.reader import Index
from changemap.readers.base import Call, Func
from changemap.readers.html import HtmlReader, parse_source

READER = HtmlReader()


def funcs(source: str) -> dict[str, Func]:
    record = parse_source(source.encode())
    assert record is not None
    return {f.qual: f for f in record.funcs}


def kinds(source: str, qual: str = "page") -> list[tuple[str, str, str | None]]:
    return [(c.kind, c.name, c.base) for c in funcs(source)[qual].calls]


def test_module_names_keep_the_extension() -> None:
    assert READER.module_name("templates/blog/post.html") == "templates.blog.post_html"
    assert READER.module_name("static/index.html") != "static.index"


def test_page_digest_ignores_comments_and_layout() -> None:
    a = funcs("<p>hi</p>")["page"].digest
    assert a == funcs("<!-- x -->\n<p>\n  hi {# note #}\n</p>")["page"].digest
    assert a != funcs("<p>ho</p>")["page"].digest
    assert READER.same_but_docs("<p>hi</p>", "<!-- x --><p>  hi</p>")


def test_blocks_macros_and_templates_are_entries() -> None:
    found = funcs(
        "{% block content %}\n{% block inner %}x{% endblock %}\n{% endblock %}\n"
        "{% macro field(f) %}\n<i></i>\n{% endmacro %}\n"
        '<template id="row"><td></td></template>\n'
    )
    assert set(found) == {"page", "content", "inner", "field", "template row"}
    assert (found["content"].start, found["content"].end) == (1, 3)
    assert ("name", "inner", None) in kinds("{% block a %}{% block inner %}{% endblock %}{% endblock %}", "a")


def test_template_links_use_import_rules_of_the_linker() -> None:
    record = parse_source(
        b'{% extends "base.html" %}{% import "forms.html" as forms %}{% from "m.html" import card as c %}\n'
        b'{% block b %}{% include "part.html" %}{{ forms.input(x) }}{{ c(y) }}{% endblock %}'
    )
    assert record is not None
    assert record.imports == {
        "base.html": "base_html:", "forms": "forms_html:", "c": "m_html:card", "part.html": "part_html:",
    }  # fmt: skip
    assert Call("attr", "page", "base.html", 1) in record.funcs[0].calls
    block = next(f for f in record.funcs if f.qual == "b")
    assert [(c.kind, c.name, c.base) for c in block.calls] == [
        ("attr", "page", "part.html"), ("attr", "input", "forms"), ("name", "c", None),
    ]  # fmt: skip


def test_commented_out_tags_are_ignored() -> None:
    assert kinds('<!-- {% include "x.html" %} -->{# {% include "y.html" %} #}') == []


def test_script_src_and_handlers() -> None:
    record = parse_source(b'<script src="../js/app.js"></script><button onclick="save(); return false">x</button>')
    assert record is not None
    assert record.imports == {"*js.app": "js.app:*"}
    assert [(c.kind, c.name) for c in record.funcs[0].calls] == [("module", "js.app"), ("name", "save")]


def test_remote_scripts_are_libraries() -> None:
    assert kinds('<script src="https://cdn.example/x.js"></script><script src="//cdn/y.js"></script>') == []


def test_inline_script_functions() -> None:
    found = funcs(
        "<script>\nfunction save() { helper(); }\nconst helper = () => { api.go(); };\n"
        "class A { m() { this.n(); } }\ninit();\n</script>"
    )
    assert set(found) == {"page", "save", "helper", "A.m"}
    assert (found["save"].start, found["save"].end) == (2, 2)
    assert kinds("", "page") == []
    assert [c.name for c in found["save"].calls] == ["helper"]
    assert [(c.name, c.base) for c in found["helper"].calls] == [("go", "api")]
    assert [(c.name, c.base) for c in found["A.m"].calls] == [("n", "self")]
    assert [c.name for c in found["page"].calls] == ["init"]


def test_routes_the_page_calls() -> None:
    got = kinds(
        '<form action="/save" method="post"></form><a href="/users?x=1">u</a><a href="/static/a.css">c</a>'
        '<a href="https://x.example/a">x</a><div hx-delete="/item"></div>'
        "<script>fetch('/api/x', {method: 'PUT'}); fetch('/api/y');</script>"
    )
    assert [n for k, n, _ in got if k == "route"] == [
        "POST /save", "GET /users", "DELETE /item", "PUT /api/x", "GET /api/y",
    ]  # fmt: skip


def test_is_test() -> None:
    assert READER.is_test("app/tests/page.html")
    assert READER.is_test("static/vendor/a.html")
    assert not READER.is_test("app/templates/page.html")


@pytest.mark.parametrize("source", [b"", b"\xff\xfe<<{% block", b"<div><p></div>{{ ( "])
def test_bad_input_does_not_raise(source: bytes) -> None:
    assert parse_source(source) is not None


def test_linker_follows_template_includes_and_macros(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(readers, "READERS", [*readers.READERS, READER])
    files = {
        "t/page.html": '{% extends "base.html" %}\n{% block c %}\n{% include "part.html" %}\n{% endblock %}',
        "t/base.html": "<p></p>",
        "t/part.html": "<i></i>",
    }
    records = {p: parse_source(s.encode()) for p, s in files.items()}
    index = Index({p: r for p, r in records.items() if r})
    assert index.calls["t.page_html:page"] == {"t.base_html:page"}
    assert index.calls["t.page_html:c"] == {"t.part_html:page"}


def test_a_vite_page_loads_the_module_of_a_typescript_file() -> None:
    assert READER.module_name("src/main.tsx") == "src.main"
    assert kinds('<script type="module" src="/src/main.tsx"></script>') == [("module", "src.main", None)]

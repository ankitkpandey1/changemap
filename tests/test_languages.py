"""Each language through the real command, on small invented repositories of two commits."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from conftest import Project, RunCli

Files = dict[str, str]


def draw(project: Project, tmp_path: Path, run_cli: RunCli, before: Files, after: Files) -> dict[str, Any]:
    base = project.commit(before)
    head = project.commit(after)
    out = tmp_path / "d.json"
    code, _, err = run_cli(
        base, head, "--repo", str(project.path), "--out", str(tmp_path / "p.html"), "--json", str(out)
    )
    assert code == 0, err
    data: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return data


def flow(data: dict[str, Any], label: str) -> dict[str, Any]:
    return next(f for f in data["flows"] if f["label"] == label)


def steps(side: list[dict[str, Any]]) -> list[str]:
    return [s["name"] for s in side]


def edit(files: Files, path: str, old: str, new: str) -> Files:
    assert old in files[path]
    return {**files, path: files[path].replace(old, new)}


JAVA: Files = {
    "src/main/java/com/acme/web/Ctl.java": (
        "package com.acme.web;\nimport com.acme.users.UserService;\n@RestController\nclass Ctl {\n"
        '  @GetMapping("/users/{id}")\n'
        "  String show(String id) { UserService s = new UserService(); return s.find(id); }\n}\n"
    ),
    "src/main/java/com/acme/users/UserService.java": (
        "package com.acme.users;\nclass UserService {\n  int n;\n  UserService() { n = 1; }\n"
        "  String find(String id) { return id; }\n}\n"
    ),
}
TS: Files = {
    "src/routes.ts": (
        "import { Router } from 'express';\nimport { UserService } from './service';\nconst router = Router();\n"
        "export function show(req: any) { const s = new UserService(); return s.find(req.params.id); }\n"
        "router.get('/users/:id', show);\n"
    ),
    "src/service.ts": (
        "export class UserService {\n  n = 0;\n  constructor() { this.n = 1; }\n  find(id: string) { return id; }\n}\n"
    ),
}
RUST: Files = {
    "src/main.rs": "mod routes;\nfn main() { routes::serve(); }\n",
    "src/routes.rs": (
        "use crate::service;\nuse axum::{routing::get, Router};\n"
        'pub fn serve() { let _r = Router::new().route("/u", get(list)); }\n'
        "async fn list() { let r = service::Repo::new(); r.all(); }\n"
    ),
    "src/service.rs": (
        "pub struct Repo { n: u8 }\nimpl Repo {\n  pub fn new() -> Repo { Repo { n: 1 } }\n"
        "  pub fn all(&self) -> u8 { self.n }\n}\n"
    ),
}
CPP: Files = {
    "net/client.h": "#pragma once\nclass Client {\n public:\n  Client(int p);\n  int send(int n);\n};\n",
    "net/client.cpp": '#include "client.h"\nClient::Client(int p) {}\nint Client::send(int n) { return n; }\n',
    "app/main.cpp": '#include "net/client.h"\nint main() { Client c(1); return c.send(2); }\n',
}
HTML: Files = {
    "templates/page.html": '<form action="/users" method="post"><button>go</button></form>\n',
    "app.py": "@app.post('/users')\ndef make():\n    return save()\ndef save():\n    return 1\n",
}
AFTER: dict[str, Files] = {
    "java": edit(
        edit(JAVA, "src/main/java/com/acme/users/UserService.java", "n = 1;", "n = 2;"),
        "src/main/java/com/acme/users/UserService.java",
        "return id;",
        "return id + 1;",
    ),
    "ts": edit(
        edit(TS, "src/service.ts", "this.n = 1;", "this.n = 2;"), "src/service.ts", "return id;", "return id + 1;"
    ),
    "rust": edit(edit(RUST, "src/service.rs", "{ n: 1 }", "{ n: 2 }"), "src/service.rs", "self.n }", "self.n + 1 }"),
    "cpp": edit(
        edit(CPP, "net/client.cpp", "Client::Client(int p) {}", "Client::Client(int p) { p; }"),
        "net/client.cpp",
        "return n;",
        "return n + 1;",
    ),
    "html": edit(edit(HTML, "app.py", "return 1", "return 2"), "templates/page.html", "go", "save"),
}
BEFORE = {"java": JAVA, "ts": TS, "rust": RUST, "cpp": CPP, "html": HTML}
# language -> (flow label, kind, the functions it draws that changed)
EXPECTED = {
    "java": ("GET /users/{id}", "route", ["UserService.UserService", "UserService.find"]),
    "ts": ("GET /users/:id", "route", ["UserService.constructor", "UserService.find"]),
    "rust": ("GET /u", "route", ["Repo.all", "Repo.new"]),
    "cpp": ("main", "main", ["Client.Client", "Client.send"]),
    "html": ("POST /users", "route", ["save"]),
}


@pytest.mark.parametrize("language", sorted(EXPECTED))
def test_a_flow_follows_calls_across_files_and_constructors(
    language: str, project: Project, tmp_path: Path, run_cli: RunCli
) -> None:
    data = draw(project, tmp_path, run_cli, BEFORE[language], AFTER[language])
    label, kind, changed = EXPECTED[language]
    found = flow(data, label)
    assert found["kind"] == kind
    assert sorted(s["fn"] for s in found["now"] if s["st"] == "changed") == changed
    assert (
        data["reader"]["guessed"] == 0 and data["reader"]["missed"] == 0 and data["reader"]["followed"] >= len(changed)
    )


def test_rust_main_is_a_flow_of_its_own(project: Project, tmp_path: Path, run_cli: RunCli) -> None:
    data = draw(project, tmp_path, run_cli, RUST, AFTER["rust"])
    assert flow(data, "main")["kind"] == "main" and "Repo.new" in [s["fn"] for s in flow(data, "main")["now"]]


def test_a_missing_grammar_wheel_stops_only_its_language(monkeypatch: pytest.MonkeyPatch) -> None:
    from changemap.errors import ChangemapError
    from changemap.readers import _treesitter as ts
    from changemap.readers.python import parse_source

    real = importlib.import_module

    def without_java(name: str, *rest: Any) -> Any:
        if name == "tree_sitter_java":
            raise ImportError(name)
        return real(name, *rest)

    monkeypatch.setattr(importlib, "import_module", without_java)
    with pytest.raises(ChangemapError, match="tree-sitter-java"):
        ts.parser("Java", "tree_sitter_java")
    assert parse_source(b"def f():\n    return 1\n") is not None

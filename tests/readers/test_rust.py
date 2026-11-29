"""The Rust reader: what it writes for each rule, and that the linker can follow it."""

from __future__ import annotations

import pytest

from changemap.reader import Index
from changemap.readers.base import Func, Record
from changemap.readers.rust import RustReader

READER = RustReader()


def read(source: str) -> Record:
    record = READER.parse(source.encode())
    assert record is not None
    return record


def funcs(source: str) -> dict[str, Func]:
    return {f.qual: f for f in read(source).funcs}


def calls(func: Func) -> set[tuple[str, str, str | None]]:
    return {(c.kind, c.name, c.base) for c in func.calls}


def test_names_of_functions_methods_traits_and_modules() -> None:
    found = funcs(
        """
        fn free() {}
        struct S;
        impl S { fn new() -> S { S } }
        impl Drop for S { fn drop(&mut self) {} }
        trait Tr { fn d(&self) {} fn e(&self); }
        mod inner { pub fn g() {} struct T; impl T { fn h(&self) {} } }
        """
    )
    assert set(found) == {"free", "S.new", "S.drop", "Tr.d", "Tr.e", "inner.g", "inner.T.h"}
    assert found["inner.g"].cls == "inner" and found["free"].cls is None


def test_methods_with_one_name_become_one_function() -> None:
    found = funcs("struct S;\nimpl A for S {\n fn fmt(&self) { x(); }\n}\nimpl B for S {\n fn fmt(&self) { y(); }\n}")
    f = found["S.fmt"]
    assert len(found) == 1 and (f.start, f.end) == (3, 6) and {c.name for c in f.calls} == {"x", "y"}


def test_test_code_is_left_out() -> None:
    found = funcs("fn a() {}\n#[test] fn t() {}\n#[cfg(test)] mod tests { fn u() {} }\n#[cfg(not(test))] fn b() {}")
    assert set(found) == {"a", "b"}


def test_calls_and_types() -> None:
    src = """
    struct S { db: Db }
    impl S {
        fn run(&self, svc: &Arc<Svc>, State(app): State<App>) {
            self.go();
            Self::make();
            self.db.query();
            svc.find();
            app.start();
            let r = Repo::build();
            r.save();
            util::help();
            crate::users::all();
            plain();
            Some(1);
            vec.clone();
        }
    }
    struct Repo;
    """
    f = funcs(src)["S.run"]
    assert calls(f) == {
        ("attr", "go", "self"), ("attr", "make", "self"), ("attr", "query", "self.db"), ("attr", "find", "svc"),
        ("attr", "start", "app"), ("attr", "build", "Repo"), ("attr", "save", "r"), ("attr", "help", "util"),
        ("attr", "all", "crate::users"), ("name", "plain", None),
    }  # fmt: skip
    assert f.types == {"svc": "Svc", "app": "App", "r": "=Repo.build()"}  # `db` is a member of S
    assert read(src).members == {"S": {"db": "Db"}}


def test_calls_in_closures_and_arguments_belong_to_the_function() -> None:
    f = funcs('fn f() { let c = |a: u8| inner(a); tokio::spawn(work(1)); println!("{}", hidden()); }')["f"]
    assert calls(f) == {
        ("name", "inner", None), ("attr", "spawn", "tokio"), ("name", "work", None), ("name", "hidden", None),
    }  # fmt: skip  # a macro's arguments are read too


def test_functions_of_an_inline_module_call_each_other_by_name() -> None:
    found = funcs("mod m { fn a() { b(); } fn b() {} }\nfn c() { m::b(); }")
    assert calls(found["m.a"]) == {("attr", "b", "self")}
    assert calls(found["c"]) == {("attr", "b", "m")}


def test_use_declarations() -> None:
    record = read(
        "use crate::users::{self, Service as Svc, repo::Repo};\nuse super::util;\nuse a::b::*;\nuse std::io::Read as _;"
    )
    assert record.imports == {
        "users": "crate:users",
        "Svc": "crate.users:Service",
        "Repo": "crate.users.repo:Repo",
        "util": "super:util",
        "*a.b": "a.b:*",
    }
    # `finish` makes the crate-relative ones exact names, and leaves a bare crate name alone
    found = READER.finish("crates/app/src/api/v1.rs", record).imports
    assert found["Svc"] == "/app.users:Service" and found["util"] == "/app.api:util" and found["*a.b"] == "a.b:*"
    assert READER.finish("src/main.rs", read("use self::db::Pool;")).imports == {"Pool": "/db:Pool"}


@pytest.mark.parametrize(
    ("source", "entry"),
    [
        ('#[get("/users/{id}")]\nasync fn f() {}', ("route", "GET /users/{id}")),
        ('#[rocket::post("/x?<q>")]\nfn f() {}', ("route", "POST /x")),
        ('#[route("/x", method = "PUT")]\nfn f() {}', ("route", "PUT /x")),
        ("#[tauri::command]\nfn f() {}", ("command", "command f")),
        ("#[tokio::main]\nasync fn main() {}", ("main", "main")),
        ("fn f() {}", None),
    ],
)
def test_entry_points(source: str, entry: tuple[str, str] | None) -> None:
    found = funcs(source)
    assert found["main" if "main" in found else "f"].entry == entry


def test_axum_route_is_recorded_for_the_linker() -> None:
    record = read(
        'fn router() -> Router { Router::new().route("/u", get(list).post(users::make)) }\n'
        "async fn list() {}\nasync fn make() {}"
    )
    assert sorted((kind, label, call.name) for kind, label, call in record.routes) == [
        ("route", "GET /u", "list"),
        ("route", "POST /u", "make"),
    ]
    assert {c.name for c in funcs('fn r() { Router::new().route("/u", get(list)); }\nfn list() {}')["r"].calls} >= {
        "list"
    }


def test_consts() -> None:
    record = read('const MAX: u32 = 10;\nstatic NAME: &str = "x";\nconst F: u32 = f();\nimpl S { const K: u8 = 1; }')
    assert record.consts == {"MAX": "10", "NAME": '"x"', "S.K": "1"}


def test_digest_and_signature_ignore_comments_and_layout() -> None:
    one = funcs("/// doc\nfn f<T: Clone>(a: T, b: u8) -> bool { a }")["f"]
    two = funcs("fn f<T: Clone>(a: T, b: u8) -> bool {\n // why\n a\n}")["f"]
    assert one.digest == two.digest != funcs("fn f<T: Clone>(a: T, b: u8) -> bool { b }")["f"].digest
    assert one.sig == "<T: Clone> a: T, b: u8 -> bool"


def test_attributes_count_in_the_digest_and_the_range() -> None:
    plain, routed = funcs("fn f() {}")["f"], funcs('\n#[get("/a")]\nfn f() {}')["f"]
    assert plain.digest != routed.digest and routed.start == 2 and routed.line == 3


def test_same_but_docs() -> None:
    assert READER.same_but_docs("fn f() {\n    g();\n}", "/// Runs g.\nfn f() {\n    // go\n    g();\n}")
    assert not READER.same_but_docs("fn f() { g(); }", "fn f() { h(); }")
    assert not READER.same_but_docs("fn f() { g(); }", "fn f( {")


@pytest.mark.parametrize("source", [b"", b"\xff\xfe\x00 fn {{{", b"fn f( { (((", b"@@@ ;;; }}}"])
def test_bad_input_never_raises(source: bytes) -> None:
    READER.parse(source)


def test_deeply_nested_expression_does_not_raise() -> None:
    READER.parse(("fn f() -> u8 { " + "1 + " * 5000 + "1 }").encode())


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/users/service.rs", "users.service"),
        ("src/users/mod.rs", "users"),
        ("crates/app/src/lib.rs", "app"),
        ("crates/app/src/users/mod.rs", "app.users"),
        ("crates/app/src/users/service.rs", "app.users.service"),
        ("crates/axum-core/src/body.rs", "axum_core.body"),
        ("crates/app/src/main.rs", "app.main"),
        ("src/main.rs", "main"),
    ],
)
def test_module_name(path: str, module: str) -> None:
    assert READER.module_name(path) == module


@pytest.mark.parametrize(
    ("path", "test"),
    [("tests/api.rs", True), ("crates/a/benches/b.rs", True), ("examples/x.rs", False), ("src/tests.rs", False)],
)
def test_is_test(path: str, test: bool) -> None:
    assert READER.is_test(path) is test


def test_linker_follows_calls_across_files() -> None:
    files = {
        "crates/web/src/main.rs": "use crate::routes;\nfn app() -> Router { routes::router() }",
        "crates/web/src/routes.rs": """
            use users::service::UserService;
            pub fn router() -> Router { Router::new().route("/users", get(list_users)) }
            pub async fn list_users(State(svc): State<UserService>) { svc.all(); }
        """,
        "crates/users/src/service.rs": """
            use crate::repo::Repo;
            pub struct UserService { repo: Repo }
            impl UserService {
                pub fn all(&self) { self.audit(); self.repo.load(); Repo::open(); }
                fn audit(&self) {}
            }
        """,
        "crates/users/src/repo.rs": "pub struct Repo;\nimpl Repo { pub fn load(&self) {} pub fn open() {} }",
    }
    index = Index({path: READER.finish(path, read(src)) for path, src in files.items()})
    handler = "web.routes:list_users"
    all_users = "users.service:UserService.all"
    assert index.entries[handler] == ("route", "GET /users")
    assert index.calls["web.main:app"] == {"web.routes:router"}  # through a use of the same crate
    assert index.calls["web.routes:router"] == {handler}  # a route wires its handler
    assert index.calls[handler] == {all_users}  # through a typed parameter and a use of another crate
    assert index.calls[all_users] == {
        "users.service:UserService.audit",  # self
        "users.repo:Repo.load",  # a typed field
        "users.repo:Repo.open",  # Type::assoc()
    }
    assert not index.guessed


def test_linker_follows_what_values_are_made_of() -> None:
    files = {
        "crates/app/src/lib.rs": "mod db;\nmod svc;\npub use db::Db;",
        "crates/app/src/db.rs": """
            pub struct Db { pool: Pool }
            pub struct Conn;
            impl Db { pub fn conn(&self) -> Option<Conn> { None } pub fn raw(&self) {} }
            impl Conn { pub fn run(&self) {} }
        """,
        "crates/app/src/ext.rs": "use crate::Db;\nimpl Db { pub fn extra(&self) {} }",
        "crates/app/src/svc.rs": """
            use crate::Db;
            mod raw;
            struct Svc { db: Arc<Db>, jobs: Vec<Db> }
            impl Svc {
                fn go(&self) {
                    if let Some(c) = self.db.conn() { c.run(); }
                    self.db.extra();
                    for d in &self.jobs { d.raw(); }
                    let raw = self.db.clone();
                    raw.raw();
                    let t = std::time::Instant::now(); t.elapsed();
                    tracing::Span::none();
                }
            }
        """,
    }
    index = Index({path: READER.finish(path, read(src)) for path, src in files.items()})
    assert index.calls["app.svc:Svc.go"] == {
        "app.db:Db.conn",  # a field of `Arc<Db>`
        "app.db:Conn.run",  # `Some(c)` of a returned `Option`
        "app.ext:Db.extra",  # an `impl` in another file, a type re-exported by `lib.rs`
        "app.db:Db.raw",  # a loop over a list of them, and a local that hides the module `raw`
    }
    assert not index.guessed


def test_digest_ignores_comments_and_layout_but_not_strings() -> None:
    def digest(source: str) -> str:
        return funcs(source)["f"].digest

    assert digest('fn f() { g("a // b"); /* x */ }') == digest('fn f() {\n    g("a // b");  // x\n}')
    assert digest('fn f() { g("a  b"); }') != digest('fn f() { g("a b"); }')


def test_routes_under_nest_and_scope_and_command_enums() -> None:
    record = read(
        """
        fn app() -> Router {
            Router::new().nest("/api", Router::new().route("/users", get(list))).route("/", get(home))
        }
        fn top() -> Router { Router::new().nest("/admin", admin()) }
        fn admin() -> Router { Router::new().route("/keys", delete(wipe)) }
        fn act() { App::new().service(web::scope("/v1").route("/y", web::get().to(why))) }
        #[derive(Subcommand)]
        enum Command { Check(CheckArgs), RunAll { x: u8 } }
        fn dispatch(cmd: Command) {
            match cmd { Command::Check(args) => check(args), Command::RunAll { x } => run_all(x) }
        }
        """
    )
    assert {label for kind, label, _ in record.routes if kind == "route"} == {
        "GET /api/users", "GET /", "GET /v1/y", "DELETE /admin/keys"
    }  # fmt: skip
    assert {(label, call.name) for kind, label, call in record.routes if kind == "command"} == {
        ("command check", "check"), ("command run-all", "run_all")
    }  # fmt: skip


def test_a_use_beside_its_mod_is_a_path_from_this_file() -> None:
    files = {
        "crates/a/src/lib.rs": "mod task;\npub use task::spawn;",
        "crates/a/src/task.rs": "pub fn spawn() {}",
        "crates/b/src/task.rs": "pub fn spawn() {}",
        "examples/x.rs": "use a;\nfn main() { a::spawn(); }",
    }
    index = Index({path: READER.finish(path, read(src)) for path, src in files.items()})
    assert index.calls["examples.x:main"] == {"a.task:spawn"}

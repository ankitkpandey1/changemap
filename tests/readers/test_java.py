"""The Java reader: what it writes for each rule, and that the linker can follow it."""

from __future__ import annotations

import pytest

from changemap.reader import Index
from changemap.readers import finish
from changemap.readers.base import Func, Record
from changemap.readers.java import JavaReader

READER = JavaReader()


def read(source: str) -> Record:
    record = READER.parse(source.encode())
    assert record is not None
    return record


def funcs(source: str) -> dict[str, Func]:
    return {f.qual: f for f in read(source).funcs}


def calls(func: Func) -> set[tuple[str, str, str | None]]:
    return {(c.kind, c.name, c.base) for c in func.calls}


def test_names_of_methods_constructors_and_nested_types() -> None:
    found = funcs(
        """
        class Outer {
            Outer() {}
            void run() {}
            class Inner { void go() {} }
            interface Rule { default void check() {} void apply(); }
            enum Mode { ON; void flip() {} }
            record Pair(int a) { void show() {} }
        }
        """
    )
    assert set(found) == {
        "Outer.Outer", "Outer.run", "Outer.Inner.go", "Outer.Rule.check", "Outer.Rule.apply",
        "Outer.Mode.flip", "Outer.Pair.show",
    }  # fmt: skip
    assert found["Outer.Inner.go"].cls == "Outer.Inner"


def test_overloads_become_one_function() -> None:
    found = funcs("class A {\n void f(int a) { x(); }\n void f(String s) { y(); }\n}")
    f = found["A.f"]
    assert len(found) == 1 and f.sig == "int a -> void | String s -> void"
    assert (f.start, f.end) == (2, 3) and {c.name for c in f.calls} == {"x", "y"}


def test_calls_through_this_super_fields_and_types() -> None:
    src = """
    class A extends Base {
        private final Repo repo;
        void run(Mailer mailer) {
            helper();
            this.helper();
            super.go();
            this.repo.save(1);
            mailer.send();
            new Foo(1).bar();
            Util.make();
            inherited();
        }
        void helper() {}
    }
    """
    run = funcs(src)["A.run"]
    assert calls(run) >= {
        ("attr", "helper", "self"), ("attr", "go", "super"), ("attr", "save", "repo"),
        ("attr", "send", "mailer"), ("name", "Foo", None), ("attr", "bar", "new Foo"),
        ("attr", "make", "Util"), ("attr", "inherited", "self"),
    }  # fmt: skip
    assert run.types == {"super": "Base", "mailer": "Mailer", "new Foo": "Foo"}  # `repo` is a member of A
    assert read(src).members == {"A": {"repo": "Repo"}} and read(src).bases == {"A": ["Base"]}


def test_calls_in_lambdas_and_anonymous_classes_belong_to_the_method() -> None:
    src = "class A { void f() { Runnable r = () -> a(); new T() { void run() { b(); } }; list.forEach(Foo::c); } }"
    found = funcs(src)
    assert list(found) == ["A.f"]
    assert {c.name for c in found["A.f"].calls} >= {"a", "b", "c"}


def test_nested_class_is_named_by_its_path_in_the_file() -> None:
    f = funcs("class A { class B { void m() {} } void f() { new B(); B.m(); B b = null; b.m(); } }")["A.f"]
    assert ("name", "A.B", None) in calls(f) and f.types["B"] == "A.B" and f.types["b"] == "A.B"


def test_imports() -> None:
    record = read(
        "package com.acme.web;\nimport com.acme.users.UserService;\nimport static com.acme.Util.helper;\n"
        "import com.acme.db.*;\nclass A { Repo r; void f() { new Local(); } }"
    )
    assert record.imports["UserService"] == "com.acme.users.UserService:UserService"
    assert record.imports["helper"] == "com.acme.Util:Util.helper"
    assert record.imports["*com.acme.db"] == "com.acme.db:*"
    assert record.imports["*com.acme.web"] == "com.acme.web:*"  # a package sees its own classes


def test_static_import_is_a_name_call() -> None:
    f = funcs("import static com.acme.Util.helper;\nclass A { void f() { helper(); } }")["A.f"]
    assert calls(f) == {("name", "helper", None)}


@pytest.mark.parametrize(
    ("source", "entry"),
    [
        ('@RequestMapping("/api") class A { @GetMapping("/u/{id}") void f() {} }', ("route", "GET /api/u/{id}")),
        ('class A { @PostMapping(path = "/u") void f() {} }', ("route", "POST /u")),
        (
            'class A { @RequestMapping(value = "/a" + "/b", method = RequestMethod.PUT) void f() {} }',
            ("route", "PUT /a/b"),
        ),
        ('class A { static final String P = "/p"; @GetMapping(P) void f() {} }', ("route", "GET /p")),
        ("class A { @GetMapping(Paths.X) void f() {} }", ("route", "GET /(computed)")),
        ('@Path("/r") class A { @GET @Path("{id}") void f() {} }', ("route", "GET /r/{id}")),
        ('@FeignClient("x") interface A { @GetMapping("/u") void f(); }', None),
        ("class A { @Scheduled(fixedRate = 5) void f() {} }", ("task", "scheduled A.f")),
        ('class A { @KafkaListener(topics = "orders") void f() {} }', ("task", "kafka orders")),
        ("class A { @EventListener void f(OrderPlaced e) {} }", ("event", "event OrderPlaced")),
        ("class A { public static void main(String[] args) {} }", ("main", "main")),
    ],
)
def test_entry_points(source: str, entry: tuple[str, str] | None) -> None:
    assert funcs(source)["A.f" if "main" not in source else "A.main"].entry == entry


def test_publish_event_is_an_emit() -> None:
    record = read("class A { void f() { publisher.publishEvent(new OrderPlaced(1)); } }")
    assert record.emits == [("A.f", "OrderPlaced", 1)]


def test_consts() -> None:
    record = read('class A { static final int N = 3; static final String S = "x"; final int m = 1; static int k = 2; }')
    assert record.consts == {"A.N": "3", "A.S": '"x"'}


def test_digest_and_signature_ignore_comments_and_layout() -> None:
    one = funcs("class A { /** doc */ int f(int a) { return a + 1; } }")["A.f"]
    two = funcs("class A {\n int f(int a) {\n // why\n return a   +  1;\n }\n}")["A.f"]
    other = funcs("class A { int f(int a) { return a + 2; } }")["A.f"]
    assert one.digest == two.digest != other.digest
    assert one.sig == "int a -> int"


def test_same_but_docs() -> None:
    plain = "void f() {\n  g();\n}"
    assert READER.same_but_docs(plain, "/** Runs g. */\nvoid f() {\n  // go\n  g();\n}")
    assert not READER.same_but_docs(plain, "void f() {\n  h();\n}")
    assert not READER.same_but_docs(plain, "void f( {")


@pytest.mark.parametrize("source", [b"", b"\xff\xfe\x00 class {{{", b"class A { void f( { ((( }", b"@@@ ;;; }}}"])
def test_bad_input_never_raises(source: bytes) -> None:
    READER.parse(source)


def test_deeply_nested_expression_does_not_raise() -> None:
    READER.parse(("class A { int f() { return " + "1 + " * 5000 + "1; } }").encode())


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/main/java/com/acme/users/UserService.java", "com.acme.users.UserService"),
        ("core/api/src/main/java/com/acme/A.java", "com.acme.A"),
        ("src/com/acme/A.java", "com.acme.A"),
        ("A.java", "A"),
    ],
)
def test_module_name(path: str, module: str) -> None:
    assert READER.module_name(path) == module


@pytest.mark.parametrize(
    ("path", "test"),
    [
        ("m/src/test/java/a/B.java", True),
        ("src/main/java/a/BTest.java", True),
        ("src/main/java/a/BIT.java", True),
        ("src/main/java/a/B.java", False),
    ],
)
def test_is_test(path: str, test: bool) -> None:
    assert READER.is_test(path) is test


def test_linker_follows_calls_across_files() -> None:
    files = {
        "src/main/java/com/acme/web/UserController.java": """
            package com.acme.web;
            import com.acme.users.UserService;
            @RestController @RequestMapping("/users")
            class UserController {
                private final UserService service;
                @PostMapping("/{id}")
                void rename(String id) { this.service.rename(id); }
            }
        """,
        "src/main/java/com/acme/users/UserService.java": """
            package com.acme.users;
            class UserService {
                private final UserRepo repo;
                void rename(String id) { check(id); repo.save(id); new Audit().log(); }
                void check(String id) {}
            }
        """,
        "src/main/java/com/acme/users/UserRepo.java": "package com.acme.users;\ninterface UserRepo { void save(); }",
        "src/main/java/com/acme/users/Audit.java": "package com.acme.users;\nclass Audit { Audit() {} void log() {} }",
    }
    index = Index({path: read(src) for path, src in files.items()})
    handler = "com.acme.web.UserController:UserController.rename"
    service = "com.acme.users.UserService:UserService"
    assert index.entries[handler] == ("route", "POST /users/{id}")
    assert index.calls[handler] == {f"{service}.rename"}  # through a typed field and an import
    assert index.calls[f"{service}.rename"] == {
        f"{service}.check",  # this
        "com.acme.users.UserRepo:UserRepo.save",  # typed field, same package, no import
        "com.acme.users.Audit:Audit.Audit",  # new Audit(): a constructor
        "com.acme.users.Audit:Audit.log",  # new Audit().log()
    }
    assert not index.guessed


def test_chains_take_the_declared_return_type_and_var_takes_the_call() -> None:
    found = funcs(
        """
        class A {
            B make() { return null; }
            void f() { make().go(); var x = make(); x.go(); new B().go(); }
        }
        """
    )
    assert found["A.make"].returns == "B"
    assert ("attr", "go", "=self.make") in calls(found["A.f"])
    assert ("attr", "go", "x") in calls(found["A.f"]) and found["A.f"].types["x"] == "=self.make"


def test_static_blocks_and_field_initialisers_are_a_function_of_their_own() -> None:
    found = funcs(
        """
        class A {
            static final Map<String, B> ALL = build();
            static { register(); }
            C c = new C();
            void f() {}
        }
        """
    )
    assert set(found) == {"A.f", "A (static setup)", "A (field setup)"}
    assert {c.name for c in found["A (static setup)"].calls} == {"build", "register"}


def test_runners_and_functional_routes_are_entry_points() -> None:
    record = read(
        """
        class App implements CommandLineRunner {
            public void run(String... args) {}
            RouterFunction<ServerResponse> routes(Handler h) {
                return route().GET("/items", h::list).build();
            }
        }
        """
    )
    assert {f.qual: f.entry for f in record.funcs}["App.run"] == ("command", "command App")
    assert [(k, label, c.name) for k, label, c in record.routes] == [("route", "GET /items", "list")]


def test_overloads_that_return_different_things_have_no_return_type() -> None:
    found = funcs("class A { B tags() { return null; } A tags(int n) { return this; } C one() { return null; } }")
    assert found["A.tags"].returns == "" and found["A.one"].returns == "C"


def test_a_long_builder_chain_is_followed_to_its_end() -> None:
    steps = ".set()" * 30
    path = "a/src/main/java/m/B.java"
    use = "a/src/main/java/m/U.java"
    index = Index(
        {
            path: finish(path, read("package m; class B { B set() { return this; } }")),
            use: finish(use, read(f"package m; class U {{ void f() {{ new B(){steps}; }} }}")),
        }
    )
    assert index.tally["m.U:U.f"].followed == 30 and index.tally["m.U:U.f"].guessed == 0


def test_a_field_of_an_anonymous_class_is_typed() -> None:
    found = funcs(
        "class A { Object f() { return new Thing() { final AtomicLong n = make(); void g() { n.add(); } }; } }"
    )
    assert found["A.f"].types.get("n") == "AtomicLong"


def test_calls_on_untyped_lambda_parameters_are_never_guessed() -> None:
    path, use = "a/src/main/java/m/T.java", "a/src/main/java/m/U.java"
    index = Index(
        {
            path: finish(path, read("package m; class T { void setPort(int p) {} }")),
            use: finish(
                use, read("package m; class U { void f(Hub h) { h.on(c -> c.setPort(1)); Foo.class.setPort(2); } }")
            ),
        }
    )
    assert index.tally["m.U:U.f"].guessed == 0 and index.tally["m.U:U.f"].missed == 1

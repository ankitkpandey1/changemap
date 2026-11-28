"""The C and C++ reader: what it records for small invented sources."""

from __future__ import annotations

import pytest

from changemap.reader import Index
from changemap.readers.base import Call, Func
from changemap.readers.cpp import CppReader, parse_source

READER = CppReader()


def funcs(source: str) -> dict[str, Func]:
    record = parse_source(source.encode())
    assert record is not None
    return {f.qual: f for f in record.funcs}


def calls(source: str, qual: str) -> list[tuple[str, str, str | None]]:
    return [(c.kind, c.name, c.base) for c in funcs(source)[qual].calls]


def test_names_follow_the_linker() -> None:
    found = funcs(
        """
namespace net {
class Client {
 public:
  Client(int p) : port_(p) {}
  ~Client();
  void send(int n) const { flush(); }
  bool operator==(const Client& o) const { return true; }
  template <typename T> T get() { return T(); }
};
void Client::put(int v) {}
static int helper(int x) { return x; }
}
"""
    )
    assert set(found) == {
        "Client.Client", "Client.send", "Client.operator==", "Client.get", "Client.put", "helper",
    }  # fmt: skip
    assert found["Client.send"].cls == "Client"
    assert found["Client.send"].sig == "int n -> void [const]"
    assert found["helper"].cls is None
    assert found["helper"].sig == "int x -> int [static]"


def test_destructor_and_out_of_line_constructor() -> None:
    found = funcs("Client::Client(int p) {}\nClient::~Client() {}\n")
    assert set(found) == {"Client.Client", "Client.~Client"}


def test_overloads_are_one_entry() -> None:
    found = funcs("void f(int a) { a; }\nvoid f(double a) { a; }\n")
    assert list(found) == ["f"]
    assert found["f"].sig == "int a -> void | double a -> void"
    assert (found["f"].start, found["f"].end) == (1, 2)


def test_digest_ignores_comments_and_layout_only() -> None:
    a = funcs("int f() { return 1; }")["f"].digest
    assert a == funcs("int f()\n{\n  // one\n  return /* x */ 1;\n}")["f"].digest
    assert a != funcs("int f() { return 2; }")["f"].digest


def test_declarations_are_not_entries_but_branches_of_ifdef_are_read() -> None:
    found = funcs("int f();\n#ifdef X\nint g() { return 1; }\n#else\nint h() { return 2; }\n#endif\n")
    assert set(found) == {"g", "h"}


def test_call_forms() -> None:
    source = """
void Box::run(Foo& a, Foo* p) {
  go(); util::go2(); Other::make(); a.f(); p->g(); this->h(); next();
  new Bar(1); Baz z(2); Baz y{3}; auto w = Qux(4); auto u = std::make_unique<Zed>(5);
  std::move(a); auto fn = [&] { inner(); };
}
void Box::next() {}
"""
    got = calls(source, "Box.run")
    assert ("name", "go", None) in got
    assert ("name", "go2", None) in got  # `util` is a namespace: lower case, no class of that name
    assert ("attr", "make", "Other") in got
    assert ("attr", "f", "a") in got
    assert ("attr", "g", "p") in got
    assert ("attr", "h", "self") in got
    assert ("attr", "next", "self") in got  # `next()` names a method of the class: it is `this->next()`
    assert ("name", "go", None) in got
    assert {("name", n, None) for n in ("Bar", "Baz", "Qux", "Zed", "inner")} <= set(got)
    assert not any(name == "move" for _, name, _ in got)


def test_types_of_parameters_locals_and_members() -> None:
    source = """
class A {
  Conn* conn_; std::unique_ptr<Cache> cache_; std::vector<Conn> all_;
  void run(const Client& c, std::shared_ptr<Pipe> p) { Local l; auto m = Made(1); all_.push_back(c); }
};
"""
    found = funcs(source)["A.run"]
    assert found.types == {"c": "Client", "p": "Pipe", "l": "Local", "m": "Made"}
    assert parse_source(source.encode()).members["A"] == {"conn_": "Conn", "cache_": "Cache", "all_": ""}  # type: ignore[union-attr]
    assert found.calls[:2] == [Call("name", "Local", None, 4), Call("name", "Made", None, 4)]


def test_includes_are_star_imports_by_dotted_name() -> None:
    record = parse_source(
        b'#include "net/client.h"\n#include <sys/socket.h>\n#include <vector>\n#include "../util.hpp"\n'
    )
    assert record is not None
    assert record.imports == {
        "*net.client_h": "net.client_h:*", "*sys.socket_h": "sys.socket_h:*", "*util_hpp": "util_hpp:*",
    }  # fmt: skip


def test_header_and_source_are_two_modules() -> None:
    assert READER.module_name("src/net/client.cpp") == "src.net.client"
    assert READER.module_name("src/net/client.h") == "src.net.client_h"
    assert READER.module_name("a/b.min.c") == "a.b_min"


def test_entry_points() -> None:
    found = funcs(
        """
void onsig(int) {}
void worker() {}
void hello() {}
int main() { signal(SIGINT, onsig); std::thread t(worker, 1); svr.Get("/hi", hello); }
"""
    )
    assert found["main"].entry == ("main", "main")
    assert found["onsig"].entry == ("task", "signal SIGINT")
    assert found["worker"].entry == ("task", "thread worker")
    assert found["hello"].entry == ("route", "GET /hi")
    assert ("name", "onsig", None) in calls("void f() { signal(SIGINT, onsig); }", "f")


def test_consts() -> None:
    record = parse_source(b'#define MAX 5\n#define F(x) (x)\nconst int kN = 3;\nconstexpr auto S = "hi";\nint n = 4;\n')
    assert record is not None
    assert record.consts == {"MAX": "5", "kN": "3", "S": '"hi"'}


@pytest.mark.parametrize(
    ("path", "test"),
    [
        ("src/a_test.cc", True),
        ("src/test_a.c", True),
        ("tests/a.cpp", True),
        ("third_party/z/a.c", True),
        ("src/api.pb.cc", True),
        ("src/a.cpp", False),
        ("include/latest.h", False),
    ],
)
def test_is_test(path: str, test: bool) -> None:
    assert READER.is_test(path) is test


def test_same_but_docs() -> None:
    assert READER.same_but_docs("int f() { return 1; }", "int f() {\n // why\n return 1; }")
    assert not READER.same_but_docs("int f() { return 1; }", "int f() { return 2; }")


def test_c_that_is_not_c_plus_plus_is_read_as_c() -> None:
    assert "new" in funcs("int new(int class) { return class; }")


@pytest.mark.parametrize("source", [b"", b"\xff\xfe\x00{{{ ((", b"int f( {"])
def test_bad_input_does_not_raise(source: bytes) -> None:
    assert parse_source(source) is not None


@pytest.fixture
def project():  # type: ignore[no-untyped-def]
    def build(files: dict[str, str]) -> Index:
        records = {p: parse_source(s.encode()) for p, s in files.items()}
        return Index({p: r for p, r in records.items() if r})

    return build


def test_linker_follows_this_and_members_in_one_file(project) -> None:  # type: ignore[no-untyped-def]
    index = project(
        {
            "a.cpp": "class Conn { public: void read() {} };\n"
            "class A { Conn* conn_; void run() { this->step(); conn_->read(); } void step() {} };\n"
        }
    )
    assert index.calls["a:A.run"] == {"a:A.step", "a:Conn.read"}
    assert index.tally["a:A.run"].followed == 2


def test_linker_follows_a_call_to_a_method_declared_in_a_header(project) -> None:  # type: ignore[no-untyped-def]
    index = project(
        {
            "net/client.h": "class Client { public: void send(int n); };\n",
            "net/client.cpp": '#include "client.h"\nvoid Client::send(int n) {}\n',
            "app/main.cpp": '#include "net/client.h"\nint main() { Client c; c.send(1); }\n',
        }
    )
    assert index.tally["app.main:main"].followed >= 1

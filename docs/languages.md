# Languages

changemap reads six kinds of file. Python uses the standard library's `ast`. The others use
[tree-sitter](https://tree-sitter.github.io/) grammars that install as ordinary wheels, so no
compiler is needed. A repository that mixes languages gives one map; files in any other
language are ignored.

In every language: tests, generated and vendored code are left out, and a function's hash
ignores comments and layout. How calls are linked is the same for all of them: see
[`how-it-works.md`](how-it-works.md).

## Python

Files: `.py`.

- Reads functions, methods, classes, imports (relative ones are resolved from the file's place,
  and standard library modules are never taken for project files), named constants, and what
  each name holds: annotated parameters, `x = Class()`, `self.attr` set in `__init__` or
  annotated in the class, module-level variables, dataclass and NamedTuple fields, `with`
  targets, `for` targets over a typed list, and a name checked with `isinstance`. A function's
  declared return type, or the class a function plainly returns, types what `f()` gives back.
- Followed through: `self`, `cls`, `super()`, class and static methods, properties,
  `module.Class`, and imported variables. A name given two different classes is not typed.
- Entry points: HTTP decorators with a path (`get`, `post`, `put`, `patch`, `delete`, `route`,
  `websocket`, `head`, with the prefix of a router made in the same file); Django `path()` and
  `re_path()` (also `.as_view()`) and DRF `router.register()`; management commands (named from
  their file); `task` and `shared_task`; Django signals (`@receiver`, `.connect`); click and typer
  commands; `if __name__ == "__main__":`. `emit("name")` calls are recorded as emitted events.
- Module-level code is one function, `<module>`.
- Left out as tests: `tests/`, `test_*` and `conftest` files.
- Misses: calls on untyped values, dynamic attributes and managers, and the prefix of a router
  or `include()` that lives in another file (a file is read on its own). `[project.scripts]` is
  not read.

## TypeScript and JavaScript

Files: `.ts .tsx .mts .cts .js .jsx .mjs .cjs`.

- Reads functions, arrow functions and function expressions, classes and constructors, React
  components (also inside `memo`, `forwardRef`, `observer`), ES and CommonJS imports (relative
  and bare), `this` calls through fields.
- Entry points: `app.get("/x", handler)` style routes on `app`, `router`, `server`, `fastify`,
  `hono`, `koa`; NestJS `@Get`, `@Post` and friends with the controller prefix, `@OnEvent`,
  `@Cron`, `@Interval`, `@Timeout`, `@Process`; Next.js `app/**/route.ts`; `emitter.on("name")`
  handlers; queue workers.
- Left out: test and spec files and folders, `.d.ts`, `.min.` files, generated folders.
  Files over 2 MB, or with a line over 2,000 characters, are skipped.
- Misses: dynamic `require`, calls through values whose type is not written.

## Java

Files: `.java`.

- Reads classes, interfaces, enums, records, constructors, fields (their types resolve calls made
  through them), parents and interfaces. Overloads are one entry; if they return different
  things, the return type is left unknown.
- Types: declared types, `var` from `new`, a cast or a call, and the declared return type of a
  method, so `a.b().c()` and builder chains are followed. A capitalised name that no file
  declares (`System.out`, `List.of`) is a library, not a guess.
- Class setup: static blocks, enum constants and static field values are one function named
  `Class (static setup)`; instance field values and instance initialisers are `Class (field setup)`.
- Entry points: Spring `@GetMapping` and friends and `@RequestMapping`, functional routes
  (`route().GET("/x", h::list)`), JAX-RS verbs with `@Path`, `@EventListener`, Kafka, Rabbit and
  JMS listeners, `@Scheduled`, `@Async`, `CommandLineRunner` and `ApplicationRunner`, picocli
  `@Command` classes, and `public static void main(String[])`.
- Left out: `src/test`, and files ending `Test.java`, `Tests.java`, `IT.java`.
- Misses: reflection, wiring done in configuration files, lambda parameters, and calls on
  values whose type is a type variable.

## Rust

Files: `.rs`.

- Reads functions, `impl Type` and `impl Trait for Type` methods, trait methods, inline `mod`
  blocks, struct fields, `use` paths (`crate`, `self`, `super`), `mod x;`. A module is named by
  its crate and its path inside `src`.
- Entry points: `.route("/x", get(handler))` registrations, `#[tauri::command]`, `main`.
- Left out: `tests`, `benches` and `examples` folders, and items marked `#[test]`, `#[bench]` or
  `#[cfg(test)]`.
- Misses: calls made through macros, and trait objects whose type is not written.

## C and C++

Files: `.c .h .cc .cpp .cxx .hpp .hh .hxx .ipp .inl`.

- Reads functions, classes and methods, constructors and destructors, overloads (one entry),
  `#include` of project headers. A header and its source file are two modules whose members are
  joined, so a call into `x.h` finds the definition in `x.cpp`.
- Entry points: `main`, `wmain`, `WinMain`; route registrations like `svr.Get("/x", handler)`;
  callbacks given to `signal`, `atexit` and threads.
- Left out: `test`, `tests`, `third_party`, `vendor`, `external`, `build` and `generated` folders,
  files named `*_test.*`, `test_*`, `*.pb.*`, `moc_*`.
- Misses: calls through function pointers, operators written as `a + b`, and functions made by
  macros (except `TEST(...)`-like definitions).

## HTML templates

Files: `.html .htm .jinja .jinja2 .njk`.

HTML has no functions, so the map shows what a reviewer of a pull request needs:

- the page itself (the whole file, so any edit shows as a change), each `{% block %}` and
  `{% macro %}`, each `<template id>`, and the functions in inline `<script>` blocks;
- links between them: `{% extends %}`, `{% include %}`, `{% import %}`, `<script src>`;
- links that leave to a route: `<form action>`, `hx-get`/`hx-post` and the like, `<a href="/x">`,
  `fetch("/x")`. They link to the handler that carries that route label, in any language.
- Left out: `test`, `fixtures`, `snapshots`, `node_modules`, `vendor`, `build`, `dist` folders,
  `.min.` files, `test_*` files.
- Misses: template tags that build a URL (`url_for`, `{% url %}`), `.hbs`, `.vue` and `.j2`
  files, custom elements, and which block a child block replaces.

## Add a language

A language is one adapter file. See "Add a language" in
[`CONTRIBUTING.md`](../CONTRIBUTING.md).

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

- Reads functions, methods, classes, imports, named constants, and types from annotated
  parameters and `x = Class()`.
- Entry points: HTTP decorators with a path (`get`, `post`, `put`, `patch`, `delete`, `route`,
  `websocket`, `head`), `task` and `shared_task`, `listener("name")` event handlers. `emit("name")`
  calls are recorded as emitted events.
- Left out as tests: `tests/`, `test_*` and `conftest` files.
- Misses: calls on untyped values, decorators that wrap or register in ways the patterns above
  do not cover.

## TypeScript and JavaScript

Files: `.ts .tsx .mts .cts .js .jsx .mjs .cjs`.

- Reads functions, arrow functions and function expressions, classes and constructors, React
  components (also inside `memo`, `forwardRef`, `observer`), ES and CommonJS imports (relative,
  bare, and `@scope/pkg` or `#alias` ones, found by the folder they end in), `this` calls
  through fields, and `export *` barrels.
- Types it uses: annotations, `new X()`, `typeof X`, `A | null`, generics, `implements`
  and interfaces, and in JavaScript the JSDoc ones: `@param {T} x`, `@type {T}`, `@typedef`
  and `@import`. A call on a value of a class declared in the project is followed to the
  method, to the one subclass or implementation that has it, or not counted when the class
  may inherit it from a library.
- Library and language objects (`Object`, `Math`, `JSON`, `Promise`, `console`, `process`,
  string, array and stream methods) are not counted as calls.
- Entry points: `app.get("/x", handler)` style routes on `app`, `router`, `server`, `fastify`,
  `hono`, `koa`, with middleware before the handler as its first calls; `router.route("/x")
  .get(a).post(b)`; a router mounted with `app.use("/api", router)` in the same file takes the
  prefix; NestJS `@Get`, `@Post` and friends with the controller prefix, `@SubscribeMessage`,
  `@MessagePattern`, `@EventPattern`, GraphQL `@Query`, `@Mutation`, `@ResolveField`,
  `@OnEvent`, `@Cron`, `@Interval`, `@Timeout`, `@Process`; Next.js `app/**/route.ts`,
  `pages/api/**` and `"use server"` actions; React Router `<Route path element>` and TanStack
  `createFileRoute("/x")`; `emitter.on("name")` handlers; queue workers; a file with a `#!`
  line under `bin/` is a command; a script with a `require.main === module` guard, and files
  named `main` or `server`, are "Program start".
- Requests: `fetch("/x")`, `axios.post("/x")`, and generated clients such as
  `client.post({ url: "/api/v1/items" })` link to the handler that carries that route, in any
  language. `${...}` in a template path is read as a path parameter.
- Left out: test, spec, story and fixture files and folders, `.d.ts`, `.min.` files, generated
  folders. Files over 2 MB, or with a line over 2,000 characters, are skipped.
- Misses: dynamic `require` and `import()`, routers mounted from another file (the prefix is
  not added), `tsconfig` `paths` and `package.json` `imports` (a `@scope/pkg` is matched by
  folder name only), values typed only by inference (`const x = a.b`, return types), objects
  built by mixins (`Object.assign(app, proto)`), and functions passed by name to another call.

## Java

Files: `.java`.

- Reads classes, interfaces, enums, records, constructors, fields (their types resolve calls made
  through them), parents and interfaces. Overloads are one entry.
- Entry points: Spring `@GetMapping` and friends and `@RequestMapping`, JAX-RS verbs with
  `@Path`, `@EventListener`, Kafka, Rabbit and JMS listeners, `@Scheduled`, `@Async`, and
  `public static void main(String[])`.
- Left out: `src/test`, and files ending `Test.java`, `Tests.java`, `IT.java`.
- Misses: reflection, and wiring done in configuration files.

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
- `<script src="/src/main.tsx">` links to the top level of that script, whatever its extension
  (`.js .mjs .cjs .jsx .ts .mts .cts .tsx`).
- Left out: `test`, `fixtures`, `snapshots`, `node_modules`, `vendor`, `build`, `dist` folders,
  `.min.` files, `test_*` files.
- Misses: template tags that build a URL (`url_for`, `{% url %}`), `.hbs`, `.vue` and `.j2`
  files, custom elements, and which block a child block replaces.

## Add a language

A language is one adapter file. See "Add a language" in
[`CONTRIBUTING.md`](../CONTRIBUTING.md).

# Examples

`litestar-fullstack-pr237.html` is the prototype's output for a public pull request:
[litestar-org/litestar-fullstack #237](https://github.com/litestar-org/litestar-fullstack/pull/237),
"feat: domain discovery and email event listeners" (about 1,900 changed lines of Python).
That project is MIT licensed. The page shows names and signatures from it, no function bodies.

Made with:

    prototype/run.sh <clone of litestar-fullstack> ce750ec^ ce750ec examples/litestar-fullstack-pr237.html https://github.com/litestar-org/litestar-fullstack

Open the file in a browser. No server and no network are needed.

When the real tool exists, regenerate this file with it. It is the acceptance example in SPEC.md.

## `litestar-fullstack-react.html`

The same change and the same data, drawn by the React page in `web/`. This is the direction for
the real tool. The map starts at packages; click one to open it into modules, a module into
functions, a function to see its diff. "How it runs" lists routes and event listeners with their
steps before and now. To make it again: `npm run build` in `web/`, then put `web/sample/data.json` in
place of `__CHANGEMAP_DATA__` in `web/dist/index.html`.

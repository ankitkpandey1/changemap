# Examples

Both pages are made from one public pull request:
[litestar-org/litestar-fullstack #237](https://github.com/litestar-org/litestar-fullstack/pull/237),
"feat: domain discovery and email event listeners" (about 1,900 changed lines of Python).
That project is MIT licensed. The pages show names, signatures and the code of changed
functions from it. Open either file in a browser. No server and no network are needed.

## `litestar-fullstack-react.html`

The current page, drawn by the React page in `web/`. The map starts at packages; click one to
open it into modules, a module into functions, a function to see its diff. "How it runs" lists
routes and event listeners with their steps before and now.

To make it again, from a clone of this repository:

    cd web && npm ci && npm run build

Then put the contents of `web/sample/data.json` in place of `__CHANGEMAP_DATA__` in
`web/dist/index.html` and save the result here. Once the `changemap` command exists, make it
with the command instead:

    changemap ce750ec^ ce750ec --repo path/to/litestar-fullstack --out examples/litestar-fullstack-react.html

(`ce750ec` is the commit of the pull request.) Not built yet: that command.

## `litestar-fullstack-pr237.html`

The old page, made by the prototype's scripts. Kept for comparison; it is not the reference
any more. It was made with:

    prototype/run.sh <clone of litestar-fullstack> ce750ec^ ce750ec examples/litestar-fullstack-pr237.html https://github.com/litestar-org/litestar-fullstack

The prototype needs `git`, Python 3.9+ and Graphviz (`dot`).

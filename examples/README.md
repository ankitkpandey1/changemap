# Examples

Open either page in a browser. No server and no network are needed. On GitHub, use the Download
button on the file's page, then open the downloaded file.

## `litestar-fullstack-react.html`

A page made from a public pull request:
[litestar-org/litestar-fullstack #237](https://github.com/litestar-org/litestar-fullstack/pull/237),
"feat: domain discovery and email event listeners" (about 1,900 changed lines of Python). That
project is MIT licensed. The page shows names, signatures and the code of changed functions
from it.

The map starts at packages. Click one to open it into modules, a module into functions, a
function to see its diff. "Summary" lists the parts of the change and "How it runs" lists the
routes and event listeners with their steps, before and now. The reader totals on it are 243
calls followed, 71 matched by name and 13 not followed.

To make it again, from a clone of litestar-fullstack:

    changemap ce750ec^ ce750ec --repo path/to/litestar-fullstack --out litestar-fullstack-react.html

(`ce750ec` is the last commit of the pull request.) Or with no clone, which reads the pull
request's current head and so may differ:

    changemap https://github.com/litestar-org/litestar-fullstack/pull/237

## `plan.html`

The plan view. It draws [`plan/plan.json`](../plan/plan.json), the plan this repository was
built from, written before the code existed, on this repository's code at an early commit
(`c010aae`). Dashed boxes are planned; green is to add, red to delete, amber to change. Open a
box to accept, reject or ask a question about it, and turn on "Edit the plan" to change it.

    changemap --plan plan/plan.json

(Run on today's code the plan draws differently, because much of it now exists.)

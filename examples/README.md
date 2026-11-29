# Examples

Open any page in a browser. No server and no network are needed. On GitHub, use the Download
button on the file's page, then open the downloaded file.

## `litestar-fullstack-react.html`

A page made from a public pull request:
[litestar-org/litestar-fullstack #237](https://github.com/litestar-org/litestar-fullstack/pull/237),
"feat: domain discovery and email event listeners" (about 1,900 changed lines of Python). That
project is MIT licensed. The page shows names, signatures and the code of changed functions
from it.

The map starts at packages. Click one to open it into modules, a module into functions, a
function to see its diff. "Summary" lists the parts of the change and "How it runs" lists the
routes and event listeners with their steps, before and now. The reader totals on it are 136
calls followed, 63 matched by name and 10 not followed (one source file could not be read, and
the page says so).

To make it again, from a clone of litestar-fullstack:

    changemap ce750ec~1 ce750ec --repo path/to/litestar-fullstack --out litestar-fullstack-react.html

(`ce750ec` is the last commit of the pull request. Run twice on the same commits, with the same
changemap version, it writes the same file byte for byte.) Or with no clone, which reads the
pull request's current head and so may differ:

    changemap https://github.com/litestar-org/litestar-fullstack/pull/237

## `plan.html`

The plan view. It draws [`plan/plan.json`](../plan/plan.json), the plan this repository was
built from, written before the code existed, on this repository's code at `d38f6c3`, the last
commit before the `changemap` command was written. (The page's title bar says "on c010aae"
because that is the commit the plan file names as its base.) Dashed boxes are planned; green
is to add, red to delete, amber to change. Open a box to accept, reject or ask a question about
it, and turn on "Edit the plan" to change it.

To make it again, from a clone of this repository at that commit:

    git checkout d38f6c3
    changemap --plan plan/plan.json --out plan.html

(Run on today's code the plan draws differently, because much of it now exists.)

## `plan-against-built.html`

The same plan judged against what was built: `d38f6c3` to `883f6e7`, the commits that made the
tool.

    changemap --plan plan/plan.json d38f6c3 883f6e7 --out plan-against-built.html

Each planned item shows as built or not found in the code, and the code that was built but never
planned is listed. The plan was written as a first guess. After the code was built, its module
paths and function names were corrected to the layout that was really built (the language readers
sit in `src/changemap/readers/`, and a `pipeline.py` and `snapshot.py` sit between the command and
the readers), so the page shows what the plan got right in intent. Planned things that were not
built, or not changed in this range, still show as "not found". Modules match by file path, so a
renamed file is not found.

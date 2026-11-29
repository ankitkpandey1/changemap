# Examples

Open any page in a browser. No server and no network are needed. On GitHub, use the Download
button on the file's page, then open the downloaded file.

## `litestar-fullstack-react.html`

A page made from a public pull request:
[litestar-org/litestar-fullstack #237](https://github.com/litestar-org/litestar-fullstack/pull/237),
"feat: domain discovery and email event listeners" (about 1,900 changed lines of Python). That
project is MIT licensed. The page shows names, signatures and the code of changed functions
from it.

The page draws the change by part, with the flows (routes and event listeners, with their
steps, before and now). "By folder" starts at packages. Click a box to open it into modules, a
module into functions, a function to see its diff. The reader totals on it are 848
calls followed, 9 matched by name and 1 not followed (one source file could not be read, and
the page says so).

To make it again, from a clone of litestar-fullstack:

    changemap ce750ec~1 ce750ec --repo path/to/litestar-fullstack --out litestar-fullstack-react.html

(`ce750ec` is the last commit of the pull request. Run twice on the same commits, with the same
changemap version, it writes the same file byte for byte.) Or with no clone, which reads the
pull request's current head and so may differ:

    changemap https://github.com/litestar-org/litestar-fullstack/pull/237

## `plan-loop.html`

A plan, before any code. It draws [`plan/plan-loop.json`](../plan/plan-loop.json), the plan for
answering a plan by clicking, on this repository's code at `a9293d1`, the commit the plan was
written on. The first screen is the plan's five parts with their reasons. Open a part to see
its functions in run order; open a function to see what it does and its steps. Dashed boxes
are planned: green is to add, red to delete, amber to change.

This page is a file, so its answer buttons work but it cannot send: it gives the answers as
text to copy. Opened by an agent with `changemap --plan FILE --watch --open`, the same page
sends them with one click.

To make it again, from a clone of this repository:

    git worktree add ../changemap-before a9293d1
    changemap --plan plan/plan-loop.json --repo ../changemap-before --out plan-loop.html

## `plan-loop-built.html`

The same plan against the code that was built from it: `a9293d1` to `caf6422`.

    changemap --plan plan/plan-loop.json a9293d1 caf6422 --out plan-loop-built.html

Each part of the plan shows what was built and what was not found in the code, and the changed
code that is in no part of the plan is listed as built but never planned. Three planned things
show as not found, and the page is right about each. The two entries are ways of running one
command, which the tool does not read as commands of their own. The call the plan drew from
`pipeline.py` to `plancheck.py` was written in `plan.py` instead.

## `plan.html`

An older plan, in version 1 of the plan format (files with function names, no parts or
steps). It draws [`plan/plan.json`](../plan/plan.json), the plan this repository was built
from, on the code at `c010aae`, the commit the plan names as its base. With no parts in the
file, the page makes one part for each build step.

To make it again:

    git worktree add ../changemap-start c010aae
    changemap --plan plan/plan.json --repo ../changemap-start --out plan.html

## `plan-against-built.html`

That plan against what was built: `c010aae` to `883f6e7`, the commits that made the tool.

    changemap --plan plan/plan.json c010aae 883f6e7 --out plan-against-built.html

Each planned item shows as built or not found in the code, and the code that was built but never
planned is listed. The plan was written as a first guess. After the code was built, its module
paths and function names were corrected to the layout that was really built (the language readers
sit in `src/changemap/readers/`, and a `pipeline.py` and `snapshot.py` sit between the command and
the readers), so the page shows what the plan got right in intent. Planned things that were not
built, or not changed in this range, still show as "not found". Files match by path, so a
renamed file is not found.

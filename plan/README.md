# The plan for this repo, as a plan file

`plan.json` is the plan for building changemap, written in the format the tool reads (see
`SPEC.md` section 9 and `skills/changemap/references/plan-file.md`). It was written by a model
before any code, so every item is a claim. Once the code was built, the module paths and function
names were corrected to the layout that was really built; nothing planned was removed because it
was not built.

Draw it with `changemap --plan plan/plan.json`. [`examples/plan.html`](../examples/plan.html) is
that plan drawn on this repository's code at `d38f6c3`, and
[`examples/plan-against-built.html`](../examples/plan-against-built.html) is the plan judged
against what was built. To see what was built against
what was planned, give the two commits:

    changemap --plan plan/plan.json BASE HEAD

The plan view shows three views on one fixed layout: **Today**, **After the plan**, **What the
plan changes**, and, with two commits, **Plan against built**. Planned boxes and arrows are
dashed. Green will be added, red will be deleted, amber will be changed; things that exist today
have a solid line. A line on screen says: a dashed line means planned by a model; it is a claim,
not computed.

The plan is a snapshot of the intent at the start. It is not kept in step with the code; do not
read it as a description of the code today.

# Two plans of this repo, as plan files

Both are written in the format the tool reads (see `SPEC.md` section 9 and
`skills/changemap/references/plan-file.md`). A model wrote each one before the code, so every
item in them is a claim.

- `plan-loop.json` is the plan for answering a plan by clicking: the check of a plan file, the
  answers, the server that hands them back, and the page. It is in version 2 of the format:
  parts, what each function does, its steps and its calls. Its base is the commit `a9293d1`.
- `plan.json` is the plan for building changemap itself, in version 1: files with function
  names, links and entries. Its base is `c010aae`. Once the code was built, its module paths
  and function names were corrected to the layout that was really built; nothing planned was
  removed because it was not built.

## Drawing them

A plan is checked against the code before it is drawn, and both plans are built now. So on
today's code the command refuses them, says which files already exist, and names the command
that shows the plan against the code:

    changemap --plan plan/plan-loop.json a9293d1 HEAD

That page opens on **Plan against built**: each part of the plan with what was built, what was
not found in the code, and what was built but never planned.

To see a plan as it looked before the code, draw it on the commit it was written on. A second
working tree does this without touching yours:

    git worktree add ../changemap-before a9293d1
    changemap --plan plan/plan-loop.json --repo ../changemap-before --out plan-loop.html

Use `c010aae` and `plan/plan.json` for the older plan. The four pages are in
[`examples/`](../examples/): `plan-loop.html`, `plan-loop-built.html`, `plan.html` and
`plan-against-built.html`.

## Reading the page

A plan page has three views on one fixed layout: **Today**, **After the plan**, **What the plan
changes**. Planned boxes and arrows are dashed: green will be added, red will be deleted, amber
will be changed; things that exist today have a solid line. The key says that dashed means
planned by the agent, not code yet.

A plan is a snapshot of the intent at the start. It is not kept in step with the code; do not
read it as a description of the code today.

# The plan for this repo, as a plan file

`plan.json` is the plan for building changemap, written in the format the tool itself will read
(SPEC.md section 10). It was written by a model before any code, so every item is a claim.

Not built yet: `changemap --plan` and the plan view in the page. Until they exist, this file
is the input they must draw.

It is here for two reasons:

1. It is the first input for `changemap --plan`. When that command is built, it must draw this
   file.
2. After each milestone, `changemap --plan plan/plan.json BASE HEAD` should show what was built,
   what was not, and what was built but not planned.

How the plan view should look and behave (the owner holds the interactive design):

- Three views on one fixed layout: **Today**, **After the plan**, **What the plan changes**.
- Planned boxes and arrows are dashed. Green will be added, red will be deleted, amber will be
  changed. Things that exist today have a solid line.
- A line on screen says: a dashed line means planned by a model; it is a claim, not computed.
- Commands are shown as entry points on the left, with arrows into the module that handles them.
- Click a box: its one-sentence purpose, the step it belongs to, the main functions planned,
  what it will call and what will call it. Each of those is a link to that box.
- With nothing selected, the panel shows the counts, the build order, and what happens after the
  code is written.

If the plan changes, change this file in the same commit.

# Naming the flows

`changemap` computes flows (see `data-file.md`). You can name them better: say what each part of
the change does, in the order a reader should take it. The tool checks what you wrote against
the code and says what it could not find. It never changes your words.

## Steps

1. Run the tool and read the outline. It is small (about 60 KB at most) and holds no code:

       changemap BASE HEAD --outline - --json /tmp/changemap.json

   With `--outline -` the outline goes to standard output and the page's path to standard
   error. `--outline FILE` writes a file. Read the outline instead of the data file; the data
   file can be many megabytes.
2. Write a flows file: one flow per part of the change.
3. Run again with `--flows FILE` (add `--outline -` to see what is left). The page opens on
   your flows first.

## The outline

Plain text. One id is `module:Function`, written in full wherever it appears, and you copy it
exactly. A package's own file (`__init__.py`, `index.js`) is named for its folder: `lib/auth/index.js`
is the module `lib.auth`, so its function is `lib.auth:login`. A line for a changed function reads

    <mark><id>  :<line>  +<added> -<removed>  ?<calls not followed>

Marks: `+` new, `-` deleted, `~` changed, `=` not changed. Fields are separated by two spaces.
`files` lines say which file each module is, so `:<line>` finds the code. `?name ...` lists
calls inside the function that the reader could not follow: a hop to or from such a call may be
missing in the map. Steps are indented one space per level of calls. A function's details are
printed once, where it first appears. After the flows comes the list of changed functions that
are in no flow. If the outline is over the limit it says what it left out: the flows and
functions with the fewest changed lines.

An example, from a change where `top` calls `mid`, which calls `leaf`; all three changed. An
unchanged function calls `top`. `alone` also changed and nothing changed calls it:

    change: Make top call mid twice  (1388201 to 0099d79)
    modules: 4 changed, 0 new, 0 deleted
    functions: 4 changed (0 new, 4 changed, 0 deleted), +6 -1 lines, 1 in no flow
    flows: 1 (1 computed), numbered as the page shows them
    calls: 6 followed, 0 by method name only, 1 not followed
    files  pkg.a  pkg/a.py
    files  pkg.alone  pkg/alone.py
    files  pkg.b  pkg/b.py
    files  pkg.c  pkg/c.py
    1  top  [group]  3 changed +5 -1  in pkg.b, pkg.c, pkg.a  reached from 1 other places
     ~pkg.a:top  :3  +1 -0
      ~pkg.b:mid  :3  +3 -0
       ~pkg.c:leaf  :1  +1 -1
    in no flow (changed functions with no changed neighbour and none in their file, off every entry flow)
    ~pkg.alone:alone  :3  +1 -0  ?work

## The flows file

JSON:

    {"flows": [
      {"title": "Everything about retries",
       "why": "the retry rules and the code that uses them",
       "skim": false,
       "functions": ["pkg.c:leaf", "pkg.a:top", "pkg.b:mid"]},
      {"title": "Top reaches the leaf", "steps": ["pkg.a:top", "pkg.b:mid", "pkg.c:leaf"]},
      {"title": "A chain with a typo", "steps": ["pkg.a:top", "pkg.c:leaf", "pkg.b:midd"]}
    ]}

- `title`: plain words, what the part does now. Required.
- `functions`: ids that belong together, in any order. Use this to group by theme. The tool orders
  them by the real calls and draws only calls that exist. Nothing is ever marked claimed.
- `steps`: ids in the order they run, a chain you know. Each step should call the next. Give
  `functions` or `steps` in a flow, not both.
- `why`: one line, optional. `skim`: true for a mechanical part (generated code, a rename) the
  reader may skip; optional.
- Name every changed function you can, so that `unclaimed` (in the data) and the last outline
  section end up empty. A function may be on more than one flow.

## What the tool checks

- An id (in `functions` or `steps`) that names nothing in the map is dropped, listed in the flow's `unknown`,
  and said on standard error with the closest real id: `Flow 2 (Runs through mid) names
  pkg.b:midd, which is not in the map. Left it out. The closest id is pkg.b:mid.`
- In `steps` only: a step the previous step does not call (no arrow in the code now; for deleted code, before)
  gets `claimed: true`. The page says "claimed by the agent, not found in the code". It stays in
  the flow. Above, `pkg.a:top` does not call `pkg.c:leaf` directly, so `leaf` is marked
  `(not found)` in the outline.
- Your flows come first, in your order, with `by: "agent"`. Computed flows follow; one whose
  every changed function you named has `covered: true`.
- `loose` stays the changed functions on no flow at all. `unclaimed` is the changed functions
  on none of your flows. The page shows both.
- A file that is not JSON, or has the wrong shape, stops the run with one sentence and exit code
  2. With `--watch` the file is read again on every rebuild; it may be missing or half written,
  and the page still builds, with the problem in `flow_notes`.

With `--plan FILE BASE HEAD`, `--flows` is read the same way and the flows and `loose` carry
into the judged page.

# The plan file

A plan file is JSON that says what you intend to build, before any code exists.
`changemap --plan plan.json` draws it on top of today's code. Dashed boxes and arrows are your
claim; the page says so on screen. A full example is `plan/plan.json` in the changemap
repository (the plan for building the tool itself).

The plan view in the real page is not built yet. Check `changemap --help`. If `--plan` is
missing or refused, say so and give the user the plan as a short list instead.

## Shape

```json
{
  "version": 1,
  "source": "planned",
  "title": "Short name of the work",
  "base_sha": "abc1234",
  "note": "Written by a model before any code. Every item here is a claim.",
  "entries": [
    {"label": "POST /invoices", "kind": "route", "status": "added",
     "module": "billing/api.py", "step": 1,
     "why": "One plain sentence on what this does."}
  ],
  "modules": [
    {"path": "billing/api.py", "group": "billing", "status": "new", "step": 1,
     "why": "One plain sentence on what this module is for.",
     "functions": ["create_invoice(request)"]}
  ],
  "links": [
    {"from": "billing/api.py", "to": "billing/service.py"}
  ]
}
```

## Fields

- `entries[]`: routes, jobs and commands. `kind` is `route`, `job` or `command`. `status` is
  `added`, `removed` or `changed`. `module` is the file that handles it.
- `modules[]`: `path`, `group` (its folder or package), `status` (`new`, `deleted`,
  `changed`), `why` (one plain sentence), `functions` (signatures you plan), `step` (build
  order, 1 first).
- `links[]`: `from` and `to` are module paths. One link means "calls".
- `note`: keep the sentence that says the plan is a claim.

## After the code is written

`changemap --plan plan.json BASE HEAD` compares the plan with what was really built from BASE to
HEAD (two commits or refs; BASE is usually the plan's `base_sha`). The page gets a "Plan against
built" view with three groups:

- Planned and built: a module whose file now exists (or is gone, if the plan deleted it), a function
  with that name whose code changed (or is gone, if planned for deletion), a link with a real call
  between the two modules (or no call left, if the plan removed it).
- Planned, not found in the code: the same items when the code does not show them.
- Built, never planned: modules, functions and calls that really changed and appear nowhere in the
  plan.

Modules match by file path; functions match by name inside the module, so write `name()` or
`Class.name` as the code spells it. A plan exported from the page keeps each function's signature,
a module's `group`, and `links[].status` (`removed` or `kept`; no status means a link to add).

## Rules

- One plain sentence of `why` for every module and entry. No marketing words.
- Use real paths for modules that exist today, so the plan lands on the real code.
- List only what you will build. Do not pad.
- After the user reviews, they may export Markdown notes. Read them, update this file, draw it
  again. Do not write code until they accept the plan.

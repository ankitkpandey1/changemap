# The plan file

A plan file is JSON that says what you intend to build, before any code exists.
`changemap --plan plan.json` checks it against today's code and draws it as a preview of the
change: the parts of the work, each function with what it does and its steps, and the calls
between them. Everything in it is your claim; the page says so on screen.

Two full examples are in the changemap repository: `plan/plan-loop.json` (version 2) and
`plan/plan.json` (version 1, still drawn).

## Shape

```json
{
  "version": 2,
  "title": "Add invoices",
  "note": "An order can be turned into an invoice. Written by a model. Every item is a claim.",
  "parts": [
    {
      "title": "Make an invoice for an order",
      "why": "A new route takes an order id, adds up the total and saves the invoice.",
      "steps": ["shop/api.py:create_invoice", "shop/invoices.py:make", "shop/orders.py:total", "shop/store.py:save"]
    },
    {
      "title": "Drop the old total",
      "why": "Nothing calls it after this.",
      "skim": true,
      "steps": ["shop/legacy.py:old_total"]
    }
  ],
  "modules": [
    {
      "path": "shop/api.py", "status": "changed", "why": "The new route.",
      "functions": [
        {
          "sig": "create_invoice(request, order_id)",
          "does": "Makes an invoice for one order.",
          "steps": [
            "Answer 404 when the order is not found",
            {"call": "shop/invoices.py:make"},
            "Answer with the invoice"
          ]
        }
      ]
    },
    {
      "path": "shop/invoices.py", "status": "new", "why": "Everything about an invoice in one place.",
      "functions": [
        {"sig": "make(order_id)", "does": "Builds the invoice and saves it.",
         "calls": ["shop/orders.py:total", "shop/store.py:save"]}
      ]
    },
    {
      "path": "shop/orders.py", "status": "changed", "why": "The total is worked out here now.",
      "functions": [{"sig": "total(order)", "status": "changed", "does": "Adds up the lines."}]
    },
    {"path": "shop/legacy.py", "status": "deleted", "why": "Replaced by orders.total.",
     "functions": ["old_total(order)"]}
  ],
  "links": [{"from": "shop/orders.py", "to": "shop/legacy.py", "status": "removed"}],
  "entries": [
    {"label": "POST /orders/{id}/invoice", "kind": "route", "status": "added",
     "module": "shop/api.py", "why": "Makes the invoice."}
  ]
}
```

A module may also list variables to add, change or delete (Python only): a value of the file, a
constant, a class field or an enum member. A variable is written like a function.

```json
{"path": "shop/settings.py", "why": "The tax rate goes up.", "variables": [
  {"name": "TAX_RATE", "status": "changed", "value": "TAX_RATE = 0.25",
   "does": "The new rate.", "used_by": ["shop/orders.py:total"]},
  {"name": "FEE", "status": "new", "value": "FEE = 1"}
]}
```

`name` is `RATE` or `Class.FIELD`. `status` is `new`, `changed` or `deleted`, as for a function;
leave it out and it is `changed` if the file has the variable today, else `new`. `value` is the
line that sets it, for `new` and `changed`. `does` and `used_by` are optional; `used_by` lists the
functions (`path:function`) that will read or write it, and the page draws them as uses, not calls.
A part may list a variable in its `steps` as `path:NAME`, or just list a function that uses it.
The check refuses a `new` variable the file has, a `changed` or `deleted` one it does not, and a
`used_by` function that is in neither the code nor the plan.

A function is named everywhere as `path:function`: the file's path from the repository root,
a colon, and the name as the code spells it (`Class.method` for a method).

## Fields

- `title`, `note`: the name of the work, and one or two sentences on what it is for.
- `base_sha` (optional): the commit you planned on. A different commit at draw time is a warning.
- `parts[]`: the separate jobs inside the work, in the order to read them. This is the first
  screen. `title` says what the part is for, not where it is. `why` is one or two plain
  sentences. `steps` are its functions in the order they run, changed or not. `skim: true` marks
  a mechanical part. Name every planned function in some part.
- `modules[]`: one for each file you will add, change or delete. `path`, `status` (`new`,
  `changed`, `deleted`), `why` (one plain sentence), `functions`, and optional `step` (build
  order, 1 first) and `group`.
- `functions[]`: text such as `"total(order)"`, or an object:
  - `sig`: the function as you will write it.
  - `status`: only in a changed file. `changed` or `deleted` for a function that is there today;
    leave it out and the tool works it out (`changed` when the name is there today, else `new`).
  - `does`: one plain sentence.
  - `steps`: what it does, in order. Each is plain words, or a call `{"call": "path:function"}`,
    or both `{"call": "...", "text": "When the order is paid"}`. Three to seven steps for a
    function that matters; none for a small one.
  - `calls`: functions it calls, when you do not write steps. A call in `steps` counts too.
- `links[]` (optional): a call between two files where you do not name the functions. `from`
  and `to` are paths. `"status": "removed"` for a call that goes away.
- `entries[]` (optional): routes, jobs and commands. `kind` is `route`, `job` or `command`.
  `status` is `added`, `removed` or `changed`. `module` is the file that handles it.

Version 1 files (modules with function signatures as text, links and entries; no `parts`, `does`,
`steps` or `calls`) are still drawn. The page then makes one part for each build step.

## The check

The file is checked against the code at HEAD before anything is drawn. If it does not fit, the
command prints the count and one line for each problem, and ends with code 2:

    changemap: The plan file plan.json has 2 problems. Nothing was drawn.
    modules[3] shop/legacy.py: is marked new, but the file exists today. Use changed.
    shop/invoices.py make calls: shop/store.py has no function sav today, and the plan does not add it. The closest is save.

Fix each line and run it again. The user is not shown a plan with problems. What is checked:

- a file marked `new` does not exist; one marked `changed` or `deleted` does;
- a function marked `changed` or `deleted` is in the file today;
- every call, every step of a part and every link names something in the plan or in today's code;
- a removed link is a call today's code really has; titles of parts are not repeated.

Warnings do not stop the drawing: a planned function in no part, and a `base_sha` that is not
the commit drawn on.

## The developer's answers

Run `changemap --plan plan.json --watch --open` (see SKILL.md). When the developer sends the
answers the command prints them and ends:

    changes asked  round 1  plan.json
    call instead  call  shop/invoices.py:make -> shop/store.py:save  use shop/store.py:put
    not needed  step  shop/api.py:create_invoice step 3: Answer with the invoice
    question  function  shop/orders.py:total  note: does this include tax?
    more detail  part  Make an invoice for an order
    accepted 2  no answer 11 (no objection)
    Change the plan file to answer each line, then run the same command again.

- First line: `changes asked` (change the plan, run again), `approved` (write the code),
  `approved with changes` (make the changes while you write the code; no new round). An
  approval ends with the command that compares the plan with the code once it is written.
- `not needed`: remove it from the plan. `call instead`: change the call to the one after `use`.
- `question`: answer it in the item's `why` or `does`, or change the plan so the question goes away.
- `more detail`: add `steps` to the function, or split the part.
- `no answer` means no objection. Do not change those items.

The answers are also in `plan.answers.json` beside the plan file. Do not edit that file.
`changemap --plan plan.json --answers` prints the last answers again.

## After the code is written

`changemap --plan plan.json BASE HEAD` compares the plan with what was built from BASE to HEAD.
BASE is the commit the plan was drawn on; the approval line prints the full command. The page
opens on "Plan against built":

- Planned and built: a file that now exists (or is gone, if the plan deleted it), a function
  with that name whose code changed, a planned call the code makes.
- Planned, not found in the code: the same items when the code does not show them.
- Built, never planned: files, functions and calls that changed and are nowhere in the plan.

The parts of the plan are the parts of the page, each with how many of its functions were built,
not found, or changed without being planned. A built function shows what the plan said beside
its code. Files match by path and functions by name, so a renamed item shows as not found.

Once files the plan marks `new` exist, `changemap --plan plan.json` alone is refused; use the
command with BASE and HEAD.

## Rules

- Name parts and functions for what they do. One plain sentence of `why` and `does`. No
  marketing words.
- Use real paths and real function names for code that exists today.
- List only what you will build. Do not pad.
- Write the top level first on a large plan: parts and `does`, steps only where the logic
  matters. The developer asks for more detail where they want it.
- Do not write code until the answers say `approved`.

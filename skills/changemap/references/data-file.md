# The data file

`changemap ... --json FILE` writes the data the page is drawn from. Read this file to answer
questions. It holds names, signatures, calls, and the full text of changed files.

The shape below is what the tool writes today. It is the page's own data shape. A cleaner
shape is planned (SPEC.md section 4); field names may change, so check the keys you find
before you rely on them.

## Top level

| Key | Meaning |
|---|---|
| `title` | The pull request title when known; else for a range of one commit its subject, and for more than one "N commits"; for a plan, its title. |
| `commits` | `[{id, subject}]`: the author's own commit subjects, oldest first, at most 200 (`commits_more`: how many more). Left out when git cannot list them (a shallow clone). Read these before the code: they are the author's own words. |
| `about` | Only when the pull request description is known without extra requests: plain text, comments removed, at most 2,000 characters. |
| `other` | `[{path, kind, lines?: [added, removed], state, from?, names?}]`: the changed files the map does not draw, sorted by kind then path (at most 1,000, except that a test file with `names` is always listed). `other_total` is `{files, kinds: {kind: count}}`: the true totals of all such files, listed or not; `other_more` counts the files not listed. `kind` is `test`, `ci`, `migration`, `docs`, `dependencies`, `config`, `source` (source the map does not read) or `data`, chosen from the path and name. `state` is `new`, `changed`, `deleted` or `renamed` (`from` is the old path). `lines` comes from `git diff --numstat` and is absent when git cannot count (a binary file); `[0, 0]` is a measured zero, as in a pure rename. A `test` file in a language the readers know also has `names`: the ids of all changed functions (same language) whose name it uses as a word (not capped). `tests_unknown` (absent when empty) lists the function ids no name search can answer for: a name under 3 characters, or a changed test file of their language that could not be read. A function id in no `names` and not in `tests_unknown` is named by no changed test file. It is a fact about names, not a verdict. |
| `repo` | The repository URL, when known (else an empty string). |
| `bsha`, `hsha` | The two commits: before and now. For a plan drawn on the code, `hsha` is `"plan"`. |
| `counts` | `{new, gone, changed}`: number of modules new, deleted and changed. |
| `hidden` | How many arrows between boxes the map leaves off because neither end changed and the call is the same before and now. |
| `reader` | `{scope, followed, guessed, missed, refs, languages}`: calls followed for certain, matched by method name only, and not followed; functions named but not called; and the languages read in these commits. Always tell the user the three numbers. They count the calls inside the functions the page draws; `scope` says so in words, and `refs` is counted over the same functions. `partial` (a sentence) and `read` (`[files read, source files]`) are present only when a very large repository was read in part. |
| `skipped` | Only present when not empty: a list of `{path, why}`, the source files that were not read and the reason (too large, generated, minified, broken). The map may lack what they hold. |
| `notice` | Only present when no source file changed (or none was found): a sentence saying so. |
| `mods` | Modules by id. See below. |
| `edges` | Links between two modules by id. See below. |
| `flows` | The parts of the change, each an ordered list of functions. See below. |
| `loose` | Ids of changed functions that are on no flow at all. |
| `unclaimed` | Only with `--flows`: ids of changed functions on no flow the agent wrote. |
| `flow_notes` | Only when something was wrong with the flows file: plain sentences, also printed on stderr. |
| `new_routes`, `gone_routes`, `touched_routes` | Entry points added, removed, or (routes, `main` and commands only) that now reach changed code. Each item is `[label, handler, module id, {before, now}]`, and `before` and `now` list the module ids (`nodes`) and link ids (`edges`) reached. |
| `plan`, `built` | Only with `--plan`: the plan's `title`, `note`, `base_sha`, `steps`, `entries` and `names`, and on a served page `round`; and, with two commits, `built: true`. See "With a plan" below. |
| `watch` | Only with `--watch`: what the server says about the build. |

## Modules (`mods`)

Each module: `name`, `module` (its full name, as function ids use it), `leaf` (its last part), `group` (its package, `null` for a package box),
`file` (its path, `null` for a package box), `status` (`new`, `gone`, `changed`, `other` = a
package box of modules not edited), `consts` (new named values, for languages whose variables
are not read; empty for Python), `file_before` and `file_now`
(the whole file on each side, `null` when absent; not present on `other` boxes), and `fns`.

Each function in `fns`:

- `name`, `kind`: `new`, `gone`, `sig` (signature changed) or `body` (code inside changed).
- `before`, `now`: the declaration on each side, `null` when absent. `bline`, `hline`: the line
  of the declaration in the file before and now.
- `bstart`, `bend`, `hstart`, `hend`: the first and last line of the function (decorators
  included) in `file_before` and `file_now`; `null` when the function or file is absent. The
  function's code is those lines of the file text: the file's lines are `file.split("\n")`, and
  the function is `lines[bstart - 1 : bend]`. The data file carries no separate copy of it.
- `route`: the route or entry label if the function is an entry point, else `null`.
- `main`: true for entry points, functions called from another module, and public names; false
  for helpers.
- `cb`, `ch`: what it calls before and now, as `"module · function"` text.
- `docs_only`: only comments or docstrings differ.
- `lines`: `[added, removed]` lines in this function.
- `missed`: calls inside it the script could not follow, as written in the code.
- `guessed`: callees linked by method name only.
- `refs`: functions it names without calling (a callback, an entry of a table).
- `uses`: the changed variables it reads or writes, as `"module · NAME"` text. Not calls.

A changed variable is an item of `fns` too, with `var: true` (Python only):

- `name`: `RATE`, or `Class.FIELD` for a class field or an enum member. `kind`: `new`, `gone`,
  or `body` (its value or annotation changed).
- `before`, `now`: the first line that sets it on each side (cut at 80 letters), `null` when
  absent: `"TAX_RATE = 0.2"`, `"TAX_RATE = 0.25"`. The line and span fields are as for a function.
- `used_before`, `used_now`: the functions that read or write it on each side, as
  `"module · function"` text, at most 200 of them. A function of a file that was not edited is
  listed too.
- `at_before`, `at_now`: beside `used_before` and `used_now`, in the same order: `[file, line, text]`,
  the first line of that function that reads or writes the variable (text cut at 80 letters).
- `users`: `[count before, count now]`, exact even when the lists are cut.

## Links (`edges`)

`a`, `b`: module ids. `when`: `before`, `now` or `both`. `first`: no call existed between these
two packages before. `before`, `now`: the caller and callee function pairs on each side.
`guessed`: pairs linked by method name only. `refs`: pairs where the caller only names the callee.
`uses`: pairs that are no call: the first is a function, the second a changed variable it reads
or writes. Such a pair is also in `before` or `now`, on the side where the use exists.

## Flows (`flows`)

A flow is one part of the change: a named, ordered path through the map. A function id is
`module:Function` (`module` is the module's `module` key; `Function` is `Class.method` for a
method). Three kinds sit in one list, in this order:

1. Flows an agent wrote (`--flows`, see `flows-file.md`), in the file's order. `by` is `"agent"`
   and `kind` is `"group"`.
2. Entry flows, most changed functions first. `kind` is `route`, `task`, `event`, `command` or
   `main`: a route or job and what it runs.
3. Parts of the rest of the change, most changed lines first. `kind` is `"group"`. The rule: **a part
   is one starting function and the changed code below it** (a starting function is a changed function
   that no other changed function calls; in a cycle with no such function, the lowest id). A changed
   function below several starting functions is shared: it belongs to none of those parts, and the same
   rule is applied among the shared functions, so shared code is cut into parts too. A part over 60
   functions is cut again the same way below its starting function. Steps list every member once, in the
   order the calls are written. A part is named by where it lives, then what starts it: `report, budget: run`
   (the modules with most changed lines, then the starting function); no two parts have one name.
   Changed functions that are on no part and call no changed function are grouped by module (by class in a
   module with over 60 of them) into a part `report: 14 separate edits`, which has `together`: `"module"` or
   `"class"`: the same file, and they do not call each other. A function alone in its module is in no
   part: see `loose`.
   A changed variable is a step of the one part whose functions use it, placed under the first step that
   uses it. The variables that no part, or more than one part, uses are one part labelled `Variables`
   with `together`: `"variables"`: each user of a variable, edited or not, then the variable.

Each flow has `label`, `kind`, (on a part, `title`: the label and `and N more`), `state` (`added`, `removed`, `moved`, `touched`) and ordered
`before` and `now` step lists. Fields:

- `changed`: how many changed functions and variables are on the flow. `lines`: `[added, removed]` over them.
  `spans`: the module names they are in, most changed lines first.
- `shared`: only on a part that other parts call: how many parts call into it. `uses`: labels of the shared
  parts this part calls (draw part to shared arrows from these). `parts`: labels of the parts a big part was
  cut into, and `of`: the label of the part this one was cut from. A part with `parts` still lists all of its
  functions; each child lists its own subset.
- `reached`: only on a group. How many functions outside it call into it, and did not have to
  change. These are not steps.
- `by`: `"agent"`, only on a flow the agent wrote. `why`: its one line. `skim`: true when the agent
  says the flow is mechanical and can be skipped. `unknown`: names in the agent's flow that
  are not in the map; they are not steps.
- `covered`: true, only with `--flows`, on a computed flow whose every changed function is on an
  agent flow.

A step has `id`, `mod` (the short name of the function's own file, also when the file was not edited), `fn`, `d` (depth in the call tree, 0 is the entry point; an agent flow is
flat, all 0), `st` (`same`, `changed`, `only`) and `g` (true when reached through a call matched
by name only), `r` (true when it is only named, not called), `v` (true when the step is a changed
variable that the step above it reads or writes; nothing is called). `claimed` (true) is on a step of an
agent flow when the step before it has no call to it in the code: the agent said so, the code
does not show it. Step order is the order calls are written in the code. It does not follow
branches or loops. Entry flows list at most 16 steps and go 4 calls deep; a group lists all its
members.

## With a plan (`--plan`)

A plan is drawn in the same shape as a change, so the fields above hold. What a plan adds:

- `plan`: the plan's `title`, `note`, `base_sha`, `steps` (build order), `entries` and `names`
  (every `path:function` a call may name). On a served page also `round`: `n`, `state`
  (`draft`, `sent` or `approved`), the `answers` so far, and what is `fresh` or `gone` since
  the answers were last sent.
- Modules and links from the plan carry `planned: true`, and a module its `why` and `step`.
- A planned function carries `sig`, `does`, `steps` (each with `text`, and `call` when the step
  is a call) and `calls`. `src_before` and `src_now` are `null`: there is no code yet.
- The plan's parts are in `flows`, each with `by: "agent"`, its `why`, and its functions as
  steps in run order.
- Every module, function, step, call, part and entry carries `key` and `dig`. `key` is made of
  names (`f:path:function`, `part:title`), so it is the same in the next plan; `dig` changes
  when the plan changes what it says there. The developer's answers are stored by `key`.

With two commits (`--plan FILE BASE HEAD`) the data has `built: true`. Each planned item then
has `built`: `"yes"` or `"no"` (found in the real change or not), and each item of the real
change that the plan never named has `unplanned: true`. `plan.entries[]` holds `label`, `kind`,
`status`, `module_id`, `step`, `why` and `built`.

The developer's answers are not in this file. Read them from the output of
`changemap --plan FILE --watch` or `changemap --plan FILE --answers` (see `plan-file.md`).

## Rules for using it

- Quote names exactly as in the file. Do not invent meanings for them.
- A call with `guessed` or in `missed` is not certain. Say so.
- Absence of an arrow is not proof that no call exists. The `reader.missed` count says how
  much the script could not follow.

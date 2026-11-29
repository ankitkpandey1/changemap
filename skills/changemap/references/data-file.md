# The data file

`changemap ... --json FILE` writes the data the page is drawn from. Read this file to answer
questions. It holds names, signatures, calls, and the full text of changed files.

The shape below is what the tool writes today. It is the page's own data shape. A cleaner
shape is planned (SPEC.md section 4); field names may change, so check the keys you find
before you rely on them.

## Top level

| Key | Meaning |
|---|---|
| `title` | The pull request title, or the subject of the head commit; for a plan, its title. |
| `repo` | The repository URL, when known (else an empty string). |
| `bsha`, `hsha` | The two commits: before and now. For a plan drawn on the code, `hsha` is `"plan"`. |
| `counts` | `{new, gone, changed}`: number of modules new, deleted and changed. |
| `hidden` | How many arrows between boxes the map leaves off because neither end changed and the call is the same before and now. |
| `reader` | `{scope, followed, guessed, missed, refs, languages}`: calls followed for certain, matched by method name only, and not followed; functions named but not called; and the languages read in these commits. Always tell the user the three numbers. They count the calls inside the functions the page draws; `scope` says so in words, and `refs` is counted over the same functions. `partial` (a sentence) and `read` (`[files read, source files]`) are present only when a very large repository was read in part. |
| `skipped` | Only present when not zero: how many source files could not be read (too large, minified or broken). The map may lack what they hold. |
| `notice` | Only present when no source file changed (or none was found): a sentence saying so. |
| `mods` | Modules by id. See below. |
| `edges` | Links between two modules by id. See below. |
| `flows` | Ordered "how it runs" lists. See below. |
| `new_routes`, `gone_routes`, `touched_routes` | Entry points added, removed, or (routes, `main` and commands only) that now reach changed code. Each item is `[label, handler, module id, {before, now}]`, and `before` and `now` list the module ids (`nodes`) and link ids (`edges`) reached. |
| `plan`, `built` | Only with `--plan`: the plan's `title`, `note`, `base_sha`, `steps` and `entries`; and, with two commits, `built: true`. |
| `watch` | Only with `--watch`: what the server says about the build. |

## Modules (`mods`)

Each module: `name`, `leaf` (its last part), `group` (its package, `null` for a package box),
`file` (its path, `null` for a package box), `status` (`new`, `gone`, `changed`, `other` = a
package box of modules not edited), `consts` (new named values), `file_before` and `file_now`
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
- `missed`: calls inside it the script could not follow, as written in the code.
- `guessed`: callees linked by method name only.
- `refs`: functions it names without calling (a callback, an entry of a table).

## Links (`edges`)

`a`, `b`: module ids. `when`: `before`, `now` or `both`. `first`: no call existed between these
two packages before. `before`, `now`: the caller and callee function pairs on each side.
`guessed`: pairs linked by method name only. `refs`: pairs where the caller only names the callee.

## Flows (`flows`)

Each flow has `label`, `kind` (`route`, `task`, `event`, `main`, `command`), `state` (`added`,
`removed`, `moved`, `touched`), and ordered `before` and `now` step lists. A step has `m` (module
id), `mod`, `fn`, `d` (depth in the call tree, 0 is the entry point), `st` (`same`, `changed`,
`only`: only on this side) and, when true, `g` (reached through a call matched by name only). A
list holds at most 16 steps, at most four calls deep. Step order is the order calls are written
in the code. It does not follow branches or loops.

## With a plan (`--plan`)

Modules, functions, links and entries from a plan carry `planned: true`, a `why` sentence and a
`step` number (build order). With two commits (`--plan FILE BASE HEAD`), each planned item also
has `built`: `"yes"` or `"no"` (found in the real change or not), and each item of the real
change that the plan never named has `unplanned: true`. A plan's functions also carry `sig`, `src_before` and `src_now` (always `null`).
`plan.entries[]` holds `label`, `kind`, `status`, `module_id`, `step`, `why` and `built`.

## Rules for using it

- Quote names exactly as in the file. Do not invent meanings for them.
- A call with `guessed` or in `missed` is not certain. Say so.
- Absence of an arrow is not proof that no call exists. The `reader.missed` count says how
  much the script could not follow.

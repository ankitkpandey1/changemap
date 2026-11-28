# The data file

`changemap ... --json FILE` writes the data the page is drawn from. Read this file to answer
questions. It holds names, signatures, calls, and the code of changed functions.

The shape below is what the tool writes today. It is the page's own data shape. A cleaner
shape is planned (SPEC.md section 4); field names may change, so check the keys you find
before you rely on them.

## Top level

| Key | Meaning |
|---|---|
| `title` | The pull request title, when there is one. |
| `repo` | The repository URL, when known. |
| `bsha`, `hsha` | The two commits: before and now. |
| `counts` | `{new, gone, changed}`: number of modules new, deleted and changed. |
| `hidden` | How many untouched or folded modules are left off the map. |
| `reader` | `{followed, guessed, missed}`: calls followed for certain, matched by method name only, and not followed. Always tell the user these. |
| `mods` | Modules by id. See below. |
| `edges` | Links between two modules by id. See below. |
| `flows` | Ordered "how it runs" lists. See below. |
| `new_routes`, `gone_routes`, `touched_routes` | Routes added, removed, or that now reach changed code. Each item is `[label, handler, module id, {before, now}]`, and `before` and `now` list the module ids (`nodes`) and link ids (`edges`) reached. |

## Modules (`mods`)

Each module: `name`, `file`, `group` (its package), `status` (`new`, `gone`, `changed`,
`other` = not edited), `consts` (new named values), `file_before` and `file_now` (the whole
file on each side, `null` when absent), and `fns`.

Each function in `fns`:

- `name`, `kind`: `new`, `gone`, `sig` (signature changed) or `body` (code inside changed).
- `before`, `now`: the signature on each side. `bline`, `hline`: line numbers.
- `route`: the route label if the function is an entry point.
- `main`: true for entry points and public names; false for helpers.
- `cb`, `ch`: what it calls before and now, as `"module · function"` text.
- `src_before`, `src_now`: the function's code on each side.
- `docs_only`: only comments or docstrings differ.
- `missed`: calls inside it the script could not follow, as written in the code.
- `guessed`: callees linked by method name only.

## Links (`edges`)

`a`, `b`: module ids. `when`: `before`, `now` or `both`. `first`: no call existed between these
two packages before. `before`, `now`: the caller and callee function pairs on each side.
`guessed`: pairs linked by method name only.

## Flows (`flows`)

Each flow has `label`, `kind` (`route`, `task`, `event`), `state` (`added`, `removed`,
`moved`, `touched`), and ordered `before` and `now` step lists. A step has `mod`, `fn`, `d`
(depth in the call tree, 0 is the entry point), `st` (`same`, `changed`, `only`) and `g`
(true when reached through a call matched by name only). Step order is the order calls are
written in the code. It does not follow branches or loops.

## Rules for using it

- Quote names exactly as in the file. Do not invent meanings for them.
- A call with `guessed` or in `missed` is not certain. Say so.
- Absence of an arrow is not proof that no call exists. The `reader.missed` count says how
  much the script could not follow.

# How the map is computed, and where it is blind

changemap reads source code. It never runs it, imports it or asks a model about it. The same
two commits give the same page and data file, byte for byte (with the same changemap version;
checked on repeated runs, with and without the cache).

## From two commits to a page

1. **Read git.** The two commits come straight from git objects. Nothing is checked out and the
   working tree is not touched. (`--watch` reads the working tree as one of the two sides.)
2. **Parse each file once.** A reader for the file's language turns it into a small record:
   its functions with their signatures and line ranges, a hash of each function's syntax tree
   (so comments and layout do not count), what each function calls, its imports, its entry
   points. Records are cached by the file's git blob id, which names its exact bytes, so a
   cached record is never out of date.
3. **Link the calls.** Rules that know no language turn each call into "this function runs that
   function". See below.
4. **Compare.** Modules and functions are new, deleted, changed or not edited. Calls are new,
   removed, or kept. Entry points (routes, background tasks, event listeners, commands, `main`)
   are listed with the ordered steps they run, before and now.
5. **Write the page.** The data goes inside one prebuilt HTML file. The page draws it in your
   browser. It makes no network request. (With a web address, step 1 reads from a throwaway
   repository in your cache, filled from the git server; see the README. A page served by
   `--watch` talks only to the command that serves it, on `127.0.0.1`: it asks for new
   drawings, and a plan page sends your answers there.)

## How a call is linked

Names are looked up in this order: the module itself, what it imports, then what its star
imports make visible, followed from module to module (and including the modules that include
or implement them, such as a header's source file). A name that more than one module offers is
never followed. A class's constructor is the function a call to the class runs. Methods are
looked up through the class, its parents (up to eight levels), and the types the code states:
annotated parameters, `x = Class()`, declared fields and constructor parameters.

A use of a variable (Python only) is linked the same way, but only where it is certain: the
module's own variable, one it imports by name, a variable of the module named
(`settings.RATE`), a field of the class named or of its parents (`Limits.MAX`, `self.MAX`), or
a field of an object whose class the code states. A use is not a call: it is never counted as
followed, matched by name or not followed.

Calls are linked within one language. The exceptions are the ones a reader names on purpose: a
star import, a request to a route (a template's `fetch("/x")` finds the handler with that
route in any language) and a `<script src>`. A route's path parameters (`<id>`, `{id}`, `:id`,
`[id]`) compare as equal. Entry points registered away from their handler (an axum
`.route("/x", get(users::list))`, an Express `app.get("/x", handler)` with the handler imported)
are marked on the handler, in whatever file it is.

When the receiver's type is unknown, a call is matched by method name only if exactly one class
of that language has the method and the name is not one that nearly every library object has
(`get`, `map`, `add`). In languages that write types exactly (TypeScript, Java, Rust, C++), a
call on an object whose type no file of the project declares is taken to be a library's and is
not counted.

Every call ends in one of three groups, and the page shows the totals:

| Group | Meaning | On the page |
|---|---|---|
| Followed | The name led to exactly one definition. | A normal arrow. |
| Matched by name | Only the method name pointed to one class. | A dotted arrow, marked "matched by name". |
| Not followed | It may be project code, and it could not be linked. | Counted, and listed under the function. |

A call on a value whose declared type is an interface or abstract class of the project, and
that has no method of that name itself, is followed when exactly one class of the project
implements the method. It is not followed when the type, or a parent of it, comes from a
library, because the library may add implementers the project does not show. If several
classes implement it, the call is not followed.

A function that is only named, stored or passed (a callback, an entry of a table) is not a call.
It is drawn as an arrow marked "refers to" and counted apart, so followed, matched by name and
not followed add up to the calls written.

Calls into libraries are not counted at all. The numbers count the calls made inside the
functions the map draws: the functions it lists (new, changed or deleted) and the steps of its
flows, each function as it is now, or as it was before if it is deleted. Unchanged functions in a
changed file that no flow reaches are not counted, so followed + guessed + missed is exactly the
number of counted calls in the drawn functions, and references are counted over the same functions.
The data file has them as `reader: {scope, followed, guessed, missed, refs}`; `scope` is that
sentence in plain words, for the page.

## What "how it runs" means

For each entry point, the page lists the functions it runs, depth first, each once, in the
order the calls are written in the code. It goes at most four calls deep and lists at most
sixteen steps. It does not follow branches or loops, so the order is the order of reading, not
a trace of one run. It marks steps that are new, changed, or run through a name-only match.

When the walk is longer than sixteen steps, the steps that are new or changed, and the calls that lead to them, are kept first; the rest fill what is left, in written order. A command whose first branches are long still shows the branch that runs changed code.

Entry points are found by patterns per language (see [`languages.md`](languages.md)). Routes get
the router or controller prefix where the code states it. A flow is listed when its entry point is new, removed, moved (the same label now handled by a
different function) or runs changed code; a flow whose steps are all unchanged is left out.

## Parts of the change that no entry point reaches

Many changes have no route or job in them. For the changed functions that no entry flow reaches,
the rule is one sentence: **a part is one starting function and the changed code below it.**

A starting function is a changed function that no other changed function calls (inside a cycle that
nothing else calls, the lowest id). Everything changed that it calls, directly or not, is its part. A
changed function below two or more starting functions is shared code: it does not join any of them and
does not glue them together. The same rule is applied to the shared functions, so they become parts
of their own, marked `shared` with how many parts call into them, and each part lists the shared parts
it `uses`. A part with more than 60 functions is cut again, the same way, below its starting function;
it keeps the whole list and names the `parts` it was cut into. A part is named by where it lives, then what starts it (`report, budget: run`), and no two parts share a
name. Changed functions that are in no part and call no changed function are grouped by module into
"N separate edits" (marked `together`: the same file, no calls between them). A changed function alone
in its module is in no part; the data lists it as `loose`.

A call counts whether it was followed, matched by name, or only named, before or now. Parts are
ordered after the entry flows, by changed lines. An agent can name the parts instead: see
`skills/changemap/references/flows-file.md`. The tool checks each step against the map and
marks a hop it cannot find as claimed by the agent. The page draws the parts ("By part"), and an agent's flows marked as written by the agent.

## What else changed, and what the author wrote

Files the map does not draw (tests, docs, configuration, dependencies, migrations, CI, data, source in a language it does not read) are listed in `other`, with kind chosen from the path and name and line counts from `git diff --numstat`. A test file also records which changed functions it names, as whole words, among the functions of its own language: a fact about names, not a verdict on coverage. A range of commits is titled "N commits", and the author's commit subjects are listed in `commits`; a pull request keeps its own title and, when the site's reply already holds it, its description (`about`).

## What is folded away

- Test files, generated folders and vendored code, by common conventions per language.
- Functions where only comments or documentation changed: drawn grey and counted.
- Files nobody wrote by hand: over 1.5 MB, marked as generated in the first lines, mostly made of very long
  lines (bundles, minified code), or with more syntax than any real file has. They are skipped and the page
  lists each with its reason, so a run gives the same page every time.
- Very large repositories (over 15,000 source files): only the files next to the change are read (the
  changed code's callers up to the entry points, what it calls, what these include or import); the page
  says so in `reader.partial`.

## Where it is blind

Static reading cannot see everything. Expect missing arrows where the code:

- calls through a value whose class the code does not state, such as an untyped parameter;
- calls through a function pointer, a callback table, reflection or a dependency-injection
  container configured elsewhere;
- builds names or URLs at run time;
- reads a field through an object whose class the code does not state: no "uses" arrow is drawn;
- calls code in another language, except where a reader links on purpose (a template to a route,
  a `<script src>` to its file).

A missing arrow is not proof that no call exists. Read the "not followed" total as how much the
reader could not see. Moved code is found in two places only: in a function's diff, where a run of
three or more removed lines that is added again elsewhere is tagged as moved, and in the
summary, where a deleted and a new module in one package that share function names are
reported as a move. Otherwise a move shows as one deleted and one new module.

## Why no model

A model call costs tokens, takes time, and can be wrong in ways that look confident. A script
costs nothing, runs offline and can be checked. When you want words, an agent can read the data
file (`--json`) and write them, labelled as written by a model; the page never contains them.

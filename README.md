# changemap

A clickable map of what a pull request changed. One offline HTML file, made by a script.
Deterministic. No model, no tokens, no network.

![changemap on a real pull request: packages open into modules and functions, with before and now](docs/screenshot.png)

> **Not on PyPI yet.** Until the first release, install from a clone: `uv tool install .`

## Install

    uv tool install changemap

Try it without installing: `uvx changemap`. Or use `pipx install changemap`.

Needs Python 3.9 or newer and `git`. The GitHub command-line tool `gh` is optional (only for
`changemap pr NUMBER`). You do not need Node, Java, a compiler or Graphviz.

### Tell your agent

Paste this into any coding agent:

> Install the `changemap` tool with `uv tool install changemap` (if `uv` is missing, use
> `pipx install changemap`). Check it with `changemap doctor`. Then install its skill: copy
> the folder `skills/changemap` from https://github.com/ankitkpandey1/changemap into your
> skills directory (in Claude Code: `/plugin marketplace add ankitkpandey1/changemap`, then
> `/plugin install changemap@changemap`). Then read the skill and use it when I ask what a
> pull request does. To remove everything later: `uv tool uninstall changemap` and delete the
> skill folder.

## Quickstart

In a git repository, on a branch:

    changemap --open

That compares your branch with where it left the default branch, writes `changemap.html`,
prints the path and opens it. Other ways in:

    changemap BASE HEAD          # two commits or refs
    changemap pr 123             # a GitHub pull request (needs gh)
    changemap --json data.json   # also write the data file agents read

Options: `--out FILE` (where to write the page), `--open` (open it in the browser),
`--json FILE`, `--repo DIR` (a repository other than the current folder).
`changemap doctor` checks your set-up. `changemap --version` prints the version.

See it first: open [`examples/litestar-fullstack-react.html`](examples/litestar-fullstack-react.html).
It is made from a public pull request,
[litestar-fullstack #237](https://github.com/litestar-org/litestar-fullstack/pull/237)
(MIT licence). No server needed.

## What it does and does not do

It does:

- Read two commits straight from git and draw the difference. It never checks anything out.
- Run offline and deterministically. The same two commits give the same page.
- Use no AI model and no network. The page is one HTML file with everything inside.
- Say what it could not follow, in numbers on the page and in the data file.

It does not:

- Give a verdict. It does not say a change is good, bad, safe or complete.
- Find bugs or comment on style.
- Guess meanings for names. It shows the names as the code has them.
- Follow every call. Calls through variables, parents or injected objects are sometimes missed.
  Calls matched by method name only are drawn differently and counted.

Languages: Python is the only language read today. TypeScript and JavaScript, C and C++, Java,
Rust and HTML are planned for the first release.

## Read the page

1. **Start at the map.** Boxes are packages. Click one and it opens in place into its modules;
   a module opens into its functions and the calls between them.
2. **Colour and word.** New is green, deleted is red, changed is amber, not edited is plain.
   Each colour also has its word.
3. **Before / Now / What changed.** The switch at the top keeps the same layout, so you see
   what appears and what goes.
4. **Click a function** for its diff, with Before, Now and a whole-file tab. Click an arrow for
   the calls behind it.
5. **How it runs.** Routes, tasks and event listeners are listed as ordered steps, before and
   now, side by side. Steps that changed are marked, and the path is numbered on the map.
6. **Find your way.** `/` searches, `Esc` returns to the whole picture, `j` and `k` go to the
   next or previous changed function. Back and Forward work. There is a light and a dark theme.
7. **The reader's totals.** The page shows how many calls were followed, matched by name only,
   and not followed.

## Flags and Markdown

Flag any box, arrow or flow and write a note. The notes stay in your browser. Copy them or
download them as Markdown:

    # Review notes: <title>

    ## 1. <what you flagged>

    Where: `module · function`

    Your note.

Hand that file to the author or to an AI agent. Each numbered item is something to answer or
fix.

## Use with agents

- **Claude Code.** `/plugin marketplace add ankitkpandey1/changemap`, then
  `/plugin install changemap@changemap`. The plugin adds the skill; install the command first.
- **Any other agent that reads Agent Skills.** Copy `skills/changemap` into its skills
  directory. The skill follows the open [Agent Skills](https://agentskills.io) format.
- **The data file.** `changemap --json data.json` writes what the page is drawn from. An agent
  can answer "what changed" and "what runs now" from it without reading the diff. The skill
  explains the shape in `skills/changemap/references/data-file.md`.

The skill never gives a verdict. It writes a model summary only when you ask, from the data
file, and labels it as written by a model.

## Plan before code

`changemap --plan plan.json` draws a plan file on today's code, before any code is written.
You see what an AI intends to build, with planned boxes dashed so nobody mistakes a plan for
computed fact. The plan file format is in `SPEC.md` section 10, and this repo's own plan is
[`plan/plan.json`](plan/plan.json).

Not built yet: the plan view in the page, editing a plan, and checking a plan against what was
built.

## Feedback

Problems with the tool (a wrong or missing arrow, a confusing screen, a crash, an idea) go to
[GitHub issues](https://github.com/ankitkpandey1/changemap/issues/new?template=feedback.yml).
`changemap feedback` drafts one for you. An agent drafts the issue, searches for duplicates,
adds `changemap doctor` output, leaves out your code, paths, names and URLs, shows you the
whole text, and files it only after you say yes. Without `gh`, or if you say no, it prints the
text and a pre-filled link.

Security problems never go in a public issue. See [`SECURITY.md`](SECURITY.md).

Flags are different: they are notes on your own pull request and never leave your machine.

## Privacy

Nothing leaves your machine. The tool makes no network requests and has no telemetry. The page
makes none either. Your flags live in your browser's local storage. `changemap pr` and
`gh issue` use `gh`, which talks to GitHub only when you run those commands.

## Uninstall

    uv tool uninstall changemap

(or `pipx uninstall changemap`). Delete the `skills/changemap` folder you copied, or run
`claude plugin uninstall changemap@changemap`.

## Related work

- [CG-Diff](https://arxiv.org/abs/2609.32057) (research paper): organises pull request review
  around call-graph subgraphs. changemap is a tool you can run, with a page and flows.
- calldiff: a call-tree diff with tree-sitter and
  JSON or Markdown output. It writes no page.
- [CodeBoarding](https://github.com/CodeBoarding/CodeBoarding): maps of a whole project's
  architecture, with a model. changemap maps one change and uses none.
- Diffcore: groups changed files into flows, with an
  optional model step. changemap draws before and now on a call map.
- [Greptile](https://www.greptile.com): hosted, with sequence diagrams written by a model.
  changemap runs on your machine.
- [difftastic](https://difftastic.wilfred.me.uk) and
  [SemanticDiff](https://semanticdiff.com): structural diffs of code. They show lines and
  syntax; changemap shows how the parts connect.

## For contributors

Read [`REQUIREMENTS.md`](REQUIREMENTS.md) first: it says what the tool must do and wins over
every other file. Then [`SPEC.md`](SPEC.md), then [`CONTRIBUTING.md`](CONTRIBUTING.md). Agents
working on this repo read [`AGENTS.md`](AGENTS.md).

## Licence

Apache-2.0. See [`LICENSE`](LICENSE).

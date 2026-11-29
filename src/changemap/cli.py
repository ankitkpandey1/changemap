"""The `changemap` command."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from changemap import __version__, answers, doctor, feedback, outline, page, pipeline, planwatch, remote, watch
from changemap.cache import Cache
from changemap.errors import ChangemapError
from changemap.git import Repo, run

DESCRIPTION = """\
Make one offline HTML page: a clickable map of what a pull request changed.

examples:
  changemap                          this branch against where it left the default branch
  changemap main topic               two commits, branches or tags
  changemap pr 123                   pull request 123 of this repository (uses gh; without it, reads origin)
  changemap https://github.com/OWNER/REPO/pull/123
                                     a pull request or compare link, read from the server with no clone
  changemap https://gitlab.com/GROUP/PROJECT/-/merge_requests/5
                                     also Gitea, Forgejo, Codeberg, Azure DevOps and Bitbucket Cloud
  changemap --remote URL BASE HEAD   two commits or refs on any git server, with no clone
  changemap --plan plan.json         a plan file drawn on the code at HEAD
  changemap --plan plan.json BASE HEAD
                                     the plan against what was built from BASE to HEAD
  changemap --plan plan.json URL     the same, for a pull request or compare link on a server
  changemap --plan plan.json --watch --open
                                     serve the plan, wait for the developer's answers, print them and end
  changemap --plan plan.json --answers
                                     print the developer's last answers again
  changemap --watch [BASE]           serve the working tree and redraw the page as files change
  changemap doctor                   check git, Python, the language packages, gh and the cache folder
  changemap feedback                 draft an issue about changemap itself
"""

EPILOG = """\
exit codes:
  0  the page was written, or the answers to a plan were printed
  1  `changemap doctor` found a problem
  2  a plain error (the message says what to do) or a command typed wrong; nothing was written

Without a clone, changemap keeps a small throwaway repository in your cache folder (deleted after 30 days
unused) and fetches into it only the two commits and the source files it reads, in one request. It contacts
only the git server, with your own git login, so private repositories work and git never asks for a
password; and, for a pull request link, that site's web API once or twice for the title and the base
(through gh if installed). Nothing else leaves the machine.
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="changemap",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("refs", nargs="*", metavar="BASE HEAD", help="two commits or refs; or: pr NUMBER")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("changemap.html"),
        metavar="FILE",
        help="where to write the page (default changemap.html)",
    )
    parser.add_argument("--open", action="store_true", help="open the page in the browser")
    parser.add_argument("--json", type=Path, metavar="FILE", help="also write the data file agents read")
    parser.add_argument(
        "--outline",
        type=Path,
        metavar="FILE",
        help="also write a short outline of the flows for an agent (- is stdout)",
    )
    parser.add_argument(
        "--flows", type=Path, metavar="FILE", help="flows an agent wrote: named paths through the changed functions"
    )
    parser.add_argument(
        "--repo", type=Path, default=Path(), metavar="DIR", help="a repository other than the current folder"
    )
    parser.add_argument("--remote", metavar="URL", help="read BASE HEAD from this git server, with no clone")
    parser.add_argument("--plan", type=Path, metavar="FILE", help="draw a plan file on the code at HEAD")
    parser.add_argument("--no-cache", action="store_true", help="do not keep or reuse parsed files between runs")
    parser.add_argument(
        "--watch", action="store_true", help="serve the working tree against BASE and redraw as files change"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        metavar="N",
        help="with --watch, the port to serve on (default: a free one; for a plan, one worked out from its path)",
    )
    parser.add_argument(
        "--stay", action="store_true", help="with --plan --watch, keep serving after the developer answers"
    )
    parser.add_argument(
        "--answers", action="store_true", help="with --plan, print the developer's last answers again and stop"
    )
    parser.add_argument("--version", action="version", version=f"changemap {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args[:1] == ["doctor"]:
            return _doctor("--clear-cache" in args[1:])
        if args[:1] == ["feedback"]:
            return _feedback(args[1:])
        return _compare(_parser().parse_args(args))
    except ChangemapError as problem:
        print(f"changemap: {problem}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def _doctor(clear_cache: bool = False) -> int:
    text, ok = doctor.report(clear_cache=clear_cache)
    print(text)
    return 0 if ok else 1


def _compare(args: argparse.Namespace) -> int:
    target = remote.parse(args.refs, args.remote)
    if target and args.watch:
        raise ChangemapError("--watch needs a local repository, not a web address or --remote.")
    gh_info = None
    if not target and args.refs[:1] == ["pr"] and not args.plan and not args.watch:
        number = _pr_number(args.refs)
        local = Repo.open(args.repo)
        gh_info = _gh_view(local, number)
        if gh_info is None:  # no gh, or gh cannot say: read the server the clone came from, as a web address
            target = remote.target_for_origin(local, number)
    repo = remote.bare_repo(target) if target else Repo.open(args.repo)
    if args.answers:
        if not args.plan:
            raise ChangemapError("--answers needs the plan they are about: changemap --plan FILE --answers.")
        print(answers.say(answers.read(answers.file_for(args.plan)), args.plan))
        return 0
    if args.stay and not (args.watch and args.plan):
        raise ChangemapError("--stay goes with a served plan: changemap --plan FILE --watch --stay.")
    if args.watch and args.plan:
        if args.refs or args.flows:
            raise ChangemapError(
                "--plan with --watch shows the plan and waits for the developer's answer, so it takes no commits: "
                "changemap --plan FILE --watch. To compare the plan with the code, leave --watch out."
            )
        return planwatch.run(
            repo, args.plan, port=args.port, open_browser=args.open, use_cache=not args.no_cache, stay=args.stay
        )
    if args.watch:
        if len(args.refs) > 1:
            raise ChangemapError("--watch takes at most one commit: changemap --watch [BASE].")
        base = repo.commit(args.refs[0]) if args.refs else repo.merge_base(repo.default_branch(), "HEAD")
        return watch.run(
            repo, base, port=args.port, open_browser=args.open, use_cache=not args.no_cache, flows=args.flows
        )
    cache = Cache(enabled=not args.no_cache)
    try:
        if args.plan:
            if not target and len(args.refs) not in (0, 2):
                raise ChangemapError(
                    "--plan takes no commits (it draws the plan on HEAD), two, or a web address: "
                    "--plan FILE [BASE HEAD | URL]."
                )
            data, said = _plan(repo, cache, args.plan, args.refs, target, args.flows)
        else:
            if target:
                base, head, title, url, said, about = remote.fetch(repo, target, cache)
            else:
                base, head, title, url, said, about = _commits(repo, args.refs, gh_info)
            data = pipeline.build(
                repo,
                base,
                head,
                cache=cache,
                title=title,
                url=url,
                agent_flows=args.flows,
                about=about,
                need=remote.needs(repo, target) if target else None,
            )
    finally:
        cache.close()
    out: Path = args.out
    try:
        page.write(data, out)
        if args.json:
            page.write_json(data, args.json)
        if args.outline:
            outline.write(data, args.outline)
    except OSError as problem:
        raise ChangemapError(
            f"Could not write {problem.filename}. Check that the folder exists and can be written."
        ) from None
    print(said, file=sys.stderr)
    if data.get("notice"):
        print(data["notice"], file=sys.stderr)
    for note in data.get("flow_notes", []):
        print(note, file=sys.stderr)
    skipped = data.get("skipped")
    if isinstance(skipped, list) and skipped:
        print(f"Skipped {len(skipped)} source file(s) that were not read; the page lists them.", file=sys.stderr)
    print(out.resolve(), file=sys.stderr if str(args.outline) == "-" else sys.stdout)
    if args.open:
        webbrowser.open(out.resolve().as_uri())
    return 0


def _plan(
    repo: Repo, cache: Cache, path: Path, refs: list[str], target: remote.Target | None, flows: Path | None
) -> tuple[dict[str, Any], str]:
    if target:
        base, head, _, url, said, _ = remote.fetch(repo, target, cache)
        data, warnings = pipeline.build_against_plan(
            repo, path, base, head, cache=cache, url=url, agent_flows=flows, need=remote.needs(repo, target)
        )
        said = f"{said} Judged the plan '{data['title']}' against it."
    elif refs:
        data, warnings = pipeline.build_against_plan(repo, path, refs[0], refs[1], cache=cache, agent_flows=flows)
        said = f"Judged the plan '{data['title']}' against what was built from {refs[0]} to {refs[1]}."
    else:
        if flows:
            raise ChangemapError("--flows needs a change to read: give BASE HEAD (or a web address) after the plan.")
        data, warnings = pipeline.draw_plan(repo, path, cache=cache)
        answers.attach(data, answers.read(answers.file_for(path)))
        said = f"Drew the plan '{data['title']}' on HEAD ({data['bsha'][:7]})."
    for line in warnings:
        print(line, file=sys.stderr)
    return data, said


def _pr_number(refs: list[str]) -> int:
    if len(refs) != 2 or not refs[1].isdigit():
        raise ChangemapError("Give the pull request number: changemap pr 123")
    return int(refs[1])


def _commits(repo: Repo, refs: list[str], gh_info: dict[str, str] | None = None) -> tuple[str, str, str, str, str, str]:
    """Work out (base sha, head sha, title, repo url, one line saying what is compared, description).

    The title and description are empty unless a pull request gave them."""
    if refs[:1] == ["pr"]:
        if gh_info is None:
            raise ChangemapError("Give the pull request number: changemap pr 123")
        return _pull_request(repo, _pr_number(refs), gh_info)
    if len(refs) == 2:
        base, head = repo.commit(refs[0]), repo.commit(refs[1])
        return base, head, "", "", f"Compared {refs[0]} ({base[:7]}) with {refs[1]} ({head[:7]}).", ""
    if refs:
        raise ChangemapError("Give two commits (changemap BASE HEAD), a pull request (changemap pr 123), or nothing.")
    head = repo.commit("HEAD")
    branch = repo.default_branch()
    base = repo.merge_base(branch, head)
    if base == head:
        raise ChangemapError(
            f"HEAD is already part of {branch}, so there is nothing to compare. "
            "Switch to your branch, or give two commits."
        )
    return (
        base,
        head,
        "",
        "",
        f"Compared where this branch left {branch} ({base[:7]}) with HEAD ({head[:7]}).",
        "",
    )


def _gh_view(repo: Repo, number: int) -> dict[str, str] | None:
    """What gh says about pull request `number`, or None when gh is missing or cannot say."""
    if not _has_gh():
        return None
    done = run(["gh", "pr", "view", str(number), "--json", "baseRefOid,headRefOid,title,url,body"], cwd=repo.path)
    if done.returncode != 0:
        return None
    info: dict[str, str] = json.loads(done.stdout)
    return info


def _pull_request(repo: Repo, number: int, info: dict[str, str]) -> tuple[str, str, str, str, str, str]:
    base, head = info["baseRefOid"], info["headRefOid"]
    for sha, ref in ((head, f"refs/pull/{number}/head"), (base, base)):
        if not repo.has_commit(sha):
            repo.git("fetch", "--quiet", "origin", ref)
    if not (repo.has_commit(base) and repo.has_commit(head)):
        raise ChangemapError(
            f"Could not fetch the commits of pull request {number}. "
            f"Run `git fetch origin pull/{number}/head` and try again."
        )
    url = info["url"].rsplit("/pull/", 1)[0]
    said = f"Compared pull request {number} ({base[:7]} to {head[:7]})."
    return base, head, info["title"], url, said, info.get("body") or ""


def _has_gh() -> bool:
    try:
        return run(["gh", "--version"]).returncode == 0
    except ChangemapError:
        return False


def _feedback(args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="changemap feedback", description="Draft an issue about changemap itself.")
    parser.add_argument(
        "--kind", choices=sorted(feedback.KINDS), default="other", help="arrow, screen, crash, idea or other"
    )
    parser.add_argument("--title", help="the issue title")
    parser.add_argument("--body-file", type=Path, metavar="F", help="a text file with what you want to say")
    parser.add_argument("--send", action="store_true", help="file the issue with gh, after you type yes")
    parser.add_argument("--yes", action="store_true", help="with --send, do not ask")
    opts = parser.parse_args(args)
    body = None
    if opts.body_file:
        try:
            body = opts.body_file.read_text(encoding="utf-8")
        except OSError:
            raise ChangemapError(f"Could not read {opts.body_file}. Check the path.") from None
    title = opts.title or f"feedback: {feedback.KINDS[opts.kind].lower()}"
    text, facts = feedback.draft(opts.kind, body)
    print(f"{title}\n\n{text}")
    print(f"To send it yourself: {feedback.link(title, facts)}")
    print("Check the text above for code, file paths, names and URLs from your own repository, and remove them.")
    if opts.send and (opts.yes or _agrees("File this issue on GitHub? Type yes to send: ")):
        print(feedback.send(title, text))
    return 0


def _agrees(question: str) -> bool:
    try:
        return input(question).strip().lower() == "yes"
    except EOFError:
        return False

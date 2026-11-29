# Security

## Report a problem privately

Do not open a public issue for a security problem. Use GitHub private vulnerability reporting:
open the repository's **Security** tab and choose **Report a vulnerability**, or go straight to
https://github.com/ankitkpandey1/changemap/security/advisories/new

Say what you found, the steps to see it, and the version (`changemap --version`). Do not
include private code or names from your own repository.

changemap has one maintainer. Replies and fixes are best effort, with no promised time. We will
credit you in the fix unless you ask us not to.

## What counts

- A page that runs code or loads anything from the network when opened.
- A crafted repository, branch name, path, web address or pull request that makes the command
  run something it should not, or write outside the output file.
- A `--watch` server that can be reached from another machine, or that lets a web page you
  visit read your files.
- Anything that makes the tool send your code or data off your machine.

## What the tool does with your data

The command reads git objects on your machine and writes one HTML file and, if asked, one JSON
file. It has no telemetry. On a local repository it makes no network request. It uses the
network only when you ask for it:

- `changemap URL` and `changemap --remote` fetch from the git server you name, into a small
  throwaway repository in your cache folder (deleted after 30 days unused). For a pull request
  link they also ask that site's web API once or twice for the title and the base commit,
  through `gh` if it is installed. This works for GitHub, GitLab, Gitea, Forgejo, Codeberg,
  Azure DevOps and Bitbucket Cloud.
- `changemap pr` uses the `gh` tool if it is installed; without it, it fetches the pull request
  from `origin` the same way. `changemap feedback` uses `gh`.
- `changemap --watch` serves the page on `127.0.0.1` (your own machine) while it runs.

The page makes no network request. Flags are kept in your browser's local storage.

## Supported versions

The latest release is supported.

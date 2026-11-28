# Security

## Report a problem privately

Do not open a public issue for a security problem. Use GitHub private vulnerability reporting:

https://github.com/ankitkpandey1/changemap/security/advisories/new

Say what you found, the steps to see it, and the version (`changemap --version`). Do not
include private code or names from your own repository.

We aim to reply within 7 days and to fix confirmed problems as soon as we can. We will credit
you in the fix unless you ask us not to.

## What counts

- A page that runs code or loads anything from the network when opened.
- A crafted repository, branch name, path or pull request that makes the command run
  something it should not, or write outside the output file.
- Anything that makes the tool send your code or data off your machine.

## What the tool does with your data

The command reads git objects on your machine and writes one HTML file and, if asked, one JSON
file. It makes no network requests and has no telemetry. `changemap pr` and `changemap
feedback` use the `gh` tool only when you run them. The page makes no network requests.
Flags are kept in your browser's local storage.

## Supported versions

Not released yet. Once there is a release, the latest one is supported.

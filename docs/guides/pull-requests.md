---
title: Pull requests
description: A GitHub Action that warns when a pull request breaks a note your team verified.
---

# Pull requests

The change check reads a pull request's diff against the `verified` [notes](notes.md) on the code
it touches, and warns when the new code contradicts one. It is
[`check_change`](mcp.md#check_changediff-repo-ref) run by a GitHub Action.

## Set up

1. Index the repository in Enigram and verify the notes that matter.
2. Make a key with the `viewer` role for the workspace, and add it to the repository's Actions
   secrets as `ENIGRAM_API_KEY`.
3. Add this workflow:

```yaml title=".github/workflows/enigram.yml"
name: Enigram
on: pull_request

permissions:
  contents: read

jobs:
  notes:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0 # the diff needs the commit the pull request started from
      - uses: ranggaaprilio/enigram/tools/check-change@main # better: a commit SHA
        with:
          url: https://enigram.example.com/api
          api-key: ${{ secrets.ENIGRAM_API_KEY }}
```

The runner must reach Enigram: a server on your own network needs a self-hosted runner.

| Input | Default | |
|---|---|---|
| `url` | | The address of the API, without `/check-change` |
| `api-key` | | Without one nothing is checked |
| `workspace` | the key's default | |
| `repo` | the repository's address on GitHub | Its URL as indexed in Enigram |
| `ref` | | The indexed branch or tag, when there are several |
| `fail-on-violation` | `false` | `true` fails the job on a violation, and when not everything could be checked |

## What you see

Each broken note is a warning on the changed file, and the job summary lists them with the reason.
Notes without a clear verdict are listed for you to read, unless the
code was as unclear before the change: those are only counted. The job itself passes, unless
`fail-on-violation` is `true`: start without it, as the verdicts are a model's and can be wrong.

:::warning

Warnings and summaries show the text of notes. On a public repository everyone can read them.

:::

## Limits

- **It costs tokens:** one model decision per verified note on the changed code (a second one when
  the verdict is not clear), up to 20 notes per request, on every push to the pull request. The
  caps of a query apply (`DAILY_TOKEN_BUDGET`,
  `PER_KEY_DAILY_TOKENS`).
- Code that differs from the indexed commit is not checked, and the summary counts such places.
  Keep the index up to date with the branch that pull requests go to: this never fails the job.
- Pull requests from forks get no secrets, so they are not checked.
- A diff is sent in parts of 200,000 characters; a single file above that is left out and named.
- Do not use `pull_request_target` to get around the fork limit: it gives secrets to a workflow
  that handles someone else's code.
